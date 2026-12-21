"""
Recovery of calls to inline functions.

Haxe copies an inline function's body into every caller, substituting the
arguments for the parameters. With default dead-code elimination the function
itself stays in the bytecode, and since every call was inlined nothing calls it
directly. Such a function is a *template*: its decompiled body, with its
parameters as placeholders, is matched against the IR of other functions, and
each copy found is put back as the call it came from.

Debug positions can't find the tiny ones: HL stamps every opcode with the
position of the last operand it evaluated, so an operation whose operands are
all substituted arguments (`v * v`, `this.base + a`) carries the caller's
line. Matching the body works either way; positions only add confidence.
"""

from __future__ import annotations

import copy
import threading
from enum import Enum
import weakref
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterator, List, Optional, Set, Tuple

from ..core import Bytecode, Fun, Function, Obj, Opcode, Type, destaticify, fIndex, tIndex
from ..stdlib.inline import is_std_inline
from .ir import (
    IRArrayAccess,
    IRArithmetic,
    IRAssign,
    IRBlock,
    IRBoolExpr,
    IRCall,
    IRCast,
    IRConditional,
    IRConst,
    IRExpression,
    IRField,
    IRForEachLoop,
    IRInlineCall,
    IRIntRangeLoop,
    IRLocal,
    IRNativeStub,
    IRNeg,
    IRNew,
    IRNot,
    IRPrimitiveLoop,
    IRRefSet,
    IRReturn,
    IRSwitch,
    IRStatement,
    IRStringConvert,
    IRTernary,
    IRThrow,
    IRTrace,
    IRTryCatch,
    IRUnliftedOpcode,
    IRWhileLoop,
)
from .opt import TraversingIROptimizer, _has_observable_effects, _structurally_equal
from .opt.inliner import _is_pure_numeric_cast_tree

#: Bodies larger than this (in opcodes) are not worth decompiling as templates:
#: inline functions are small, and a large body would rarely match exactly.
MAX_TEMPLATE_OPS = 60
#: A match needs this much structure unless debug positions confirm it: a lone
#: field read or store, or `x * 2`, is too common to attribute to a function.
MIN_UNCONFIRMED_WEIGHT = 2

# Methods the runtime or std library call by name, never through a Call opcode.
_CALLED_BY_NAME = frozenset(
    {"toString", "__string", "__compare", "__cast", "__get_field", "__set_field", "hashCode"}
)
_CALL_OPS = frozenset({"Call0", "Call1", "Call2", "Call3", "Call4", "CallN"})
_CLOSURE_OPS = frozenset({"StaticClosure", "InstanceClosure"})
# Nodes that count as structure for MIN_UNCONFIRMED_WEIGHT.
_WEIGHTED = (
    IRArithmetic,
    IRBoolExpr,
    IRField,
    IRCall,
    IRNew,
    IRArrayAccess,
    IRTernary,
    IRNeg,
    IRNot,
    IRStringConvert,
)
_SWAPPED = {
    IRBoolExpr.CompareType.LT: IRBoolExpr.CompareType.GT,
    IRBoolExpr.CompareType.GT: IRBoolExpr.CompareType.LT,
    IRBoolExpr.CompareType.LTE: IRBoolExpr.CompareType.GTE,
    IRBoolExpr.CompareType.GTE: IRBoolExpr.CompareType.LTE,
    IRBoolExpr.CompareType.EQ: IRBoolExpr.CompareType.EQ,
    IRBoolExpr.CompareType.NEQ: IRBoolExpr.CompareType.NEQ,
}

#: `p.op`'s complement as the lifter emits it on the other jump edge. Ordered
#: float comparisons are NOT complements (`a < b` and `a >= b` are both false on
#: NaN), matching `IRBoolExpr.invert`: LT↔NOT_LT etc. Integer comparisons also
#: negate to the `NOT_*` forms? No — Haxe lowers `!(a < b)` for Ints as `a >= b`
#: directly; the NOT_* ops are only produced for floats. We accept both: the
#: complement map covers the strict negations, and `_SWAPPED` covers operand
#: order. EQ/NEQ are exact complements.
_COMPLEMENT = {
    IRBoolExpr.CompareType.EQ: IRBoolExpr.CompareType.NEQ,
    IRBoolExpr.CompareType.NEQ: IRBoolExpr.CompareType.EQ,
    IRBoolExpr.CompareType.LT: IRBoolExpr.CompareType.GTE,
    IRBoolExpr.CompareType.GTE: IRBoolExpr.CompareType.LT,
    IRBoolExpr.CompareType.GT: IRBoolExpr.CompareType.LTE,
    IRBoolExpr.CompareType.LTE: IRBoolExpr.CompareType.GT,
    IRBoolExpr.CompareType.NULL: IRBoolExpr.CompareType.NOT_NULL,
    IRBoolExpr.CompareType.NOT_NULL: IRBoolExpr.CompareType.NULL,
    IRBoolExpr.CompareType.ISTRUE: IRBoolExpr.CompareType.ISFALSE,
    IRBoolExpr.CompareType.ISFALSE: IRBoolExpr.CompareType.ISTRUE,
}


def _flipped_ok(p: IRBoolExpr, t: IRBoolExpr) -> bool:
    """Whether `t` is `not p` under the same operand order — but only when the
    comparison is exact on the operand types (ints/bools/strings), since float
    NaN makes `a < b` and `a >= b` both false."""
    if _COMPLEMENT.get(p.op) != t.op:
        return False
    if p.op in (IRBoolExpr.CompareType.LT, IRBoolExpr.CompareType.GT, IRBoolExpr.CompareType.LTE,
                IRBoolExpr.CompareType.GTE) and any(
        side is not None and side.get_type().kind.value in (Type.Kind.F32.value, Type.Kind.F64.value)
        for side in (p.left, p.right)
    ):
        return False
    return True

_state = threading.local()


@contextmanager
def _collapsing_disabled() -> Iterator[None]:
    """Decompile template bodies as the compiler wrote them, not with other
    templates already folded back into calls."""
    depth = getattr(_state, "depth", 0)
    _state.depth = depth + 1
    try:
        yield
    finally:
        _state.depth = depth


@dataclass
class InlineTemplate:
    """One inline function, as a pattern to find its copies by."""

    #: The function, or None when it was rebuilt from its copies (see
    #: `_rebuilt_templates`): its body is then what the copies share.
    function: Optional[Function]
    owner: Obj
    name: str
    #: The receiver is parameter 0.
    instance: bool
    param_types: List[Type]
    #: Parameter register -> parameter index.
    param_regs: Dict[int, int]
    #: The body: a returned expression, or statements (a Void function).
    expression: Optional[IRExpression]
    statements: List[IRStatement]
    #: Debug (file, first line, last line) of the function's own code.
    span: Optional[Tuple[int, int, int]]
    weight: int = 0
    uses: Counter = field(default_factory=Counter)
    #: Another template has the same body: a copy can't be attributed.
    ambiguous: bool = False

    def root(self) -> IRStatement:
        return self.expression if self.expression is not None else self.statements[0]

    def findex(self) -> Optional[int]:
        return self.function.findex.value if self.function is not None else None


class InlineIndex:
    """Every template of one bytecode image, by the kind of node its body starts with."""

    def __init__(self, templates: List[InlineTemplate]) -> None:
        self.templates = sorted(templates, key=lambda t: -t.weight)
        self.by_findex = {t.function.findex.value: t for t in self.templates if t.function is not None}
        #: Rebuilt templates by the class they are declared in.
        self.rebuilt: Dict[int, List[InlineTemplate]] = {}
        for template in self.templates:
            if template.function is None:
                self.rebuilt.setdefault(id(template.owner), []).append(template)
        self.expressions: Dict[Tuple, List[InlineTemplate]] = {}
        self.statements: Dict[Tuple, List[InlineTemplate]] = {}
        for template in self.templates:
            if template.ambiguous:
                continue
            target = self.expressions if template.expression is not None else self.statements
            target.setdefault(_node_key(template.root()), []).append(template)


def _node_key(node: Any) -> Tuple:
    """What a template's first node and a candidate must share to be worth matching."""
    if isinstance(node, (IRArithmetic, IRNeg, IRNot)):
        return (type(node).__name__, getattr(node, "op", None))
    if isinstance(node, IRBoolExpr):
        # Comparisons match with their operands swapped too.
        op = node.op
        return ("IRBoolExpr", frozenset({op, _SWAPPED.get(op, op)}))
    if isinstance(node, IRField):
        return ("IRField", node.field_name)
    if isinstance(node, IRAssign):
        return ("IRAssign", _node_key(node.target))
    if isinstance(node, IRCall):
        return ("IRCall", node.call_type, _call_target_key(node))
    return (type(node).__name__,)


def _call_target_key(call: IRCall) -> Any:
    target = call.target
    if isinstance(target, IRConst) and isinstance(target.value, Function):
        return target.value.findex.value
    if isinstance(target, IRField):
        return target.field_name
    return None


# --- building the index ----------------------------------------------------------

# Keyed by id(code) with a weakref back to it, like `pseudo._method_registry`:
# Bytecode isn't hashable, and the check guards against a recycled id.
_cache: Dict[int, Tuple["weakref.ReferenceType[Bytecode]", InlineIndex]] = {}
_cache_lock = threading.Lock()


def inline_index(code: Bytecode) -> InlineIndex:
    """The templates of `code`, built once."""
    with _cache_lock:
        cached = _cache.get(id(code))
        if cached is not None and cached[0]() is code:
            return cached[1]
        index = InlineIndex(_build_templates(code))
        _cache[id(code)] = (weakref.ref(code), index)
        return index


def _called(code: Bytecode) -> Tuple[Set[int], Set[str]]:
    """Functions a Call or closure opcode names, and method names reached by
    dispatch (virtual calls, interfaces and dynamic access) or by the runtime."""
    from .. import disasm

    findexes: Set[int] = set()
    names: Set[str] = set(_CALLED_BY_NAME)
    for func in code.functions:
        if not isinstance(func, Function):
            continue
        for op in func.ops:
            name = op.op
            if name in _CALL_OPS or name in _CLOSURE_OPS:
                findexes.add(op.df["fun"].value)
                if name == "InstanceClosure":
                    continue
            if name in ("CallMethod", "CallThis", "VirtualClosure"):
                names.add(_dispatched_name(code, func, op, disasm))
            elif name in ("DynGet", "DynSet"):
                names.add(op.df["field"].resolve(code))
    entry = getattr(code, "entrypoint", None)
    if entry is not None:
        findexes.add(entry.value)
    return findexes, names


def _dispatched_name(code: Bytecode, func: Function, op: Opcode, disasm: Any) -> str:
    if op.op == "CallThis":
        receiver = func.regs[0].resolve(code)
    elif op.op == "VirtualClosure":
        receiver = func.regs[op.df["obj"].value].resolve(code)
    else:
        args = op.df["args"].value
        if not args:
            return ""
        receiver = func.regs[args[0].value].resolve(code)
    return disasm._method_name_for_field(code, receiver, op.df["field"].value)


def _overridden(code: Bytecode) -> Set[Tuple[int, str]]:
    """(class, method) pairs a subclass overrides or that override a parent's."""
    result: Set[Tuple[int, str]] = set()
    for typ in code.types:
        obj = typ.definition
        if not isinstance(obj, Obj) or obj.super is None or obj.super.value < 0:
            continue
        own = {proto.name.resolve(code) for proto in obj.protos}
        parent = obj.super.resolve(code).definition
        seen: Set[int] = set()
        while isinstance(parent, Obj) and id(parent) not in seen:
            seen.add(id(parent))
            for proto in parent.protos:
                name = proto.name.resolve(code)
                if name in own:
                    result.add((id(parent), name))
                    result.add((id(obj), name))
            if parent.super is None or parent.super.value < 0:
                break
            parent = parent.super.resolve(code).definition
    return result


def _build_templates(code: Bytecode) -> List[InlineTemplate]:
    from .. import disasm
    from ..pseudo import _method_registry

    called, dispatched = _called(code)
    overridden = _overridden(code)
    templates: List[InlineTemplate] = []
    for findex, (owner, name, instance) in _method_registry(code).items():
        if (
            findex in called
            or name in dispatched
            or name == "__constructor__"
            or (id(owner), name) in overridden
        ):
            continue
        func = code.fn(findex)
        if not isinstance(func, Function) or len(func.ops) > MAX_TEMPLATE_OPS:
            continue
        # The std keeps methods nothing calls for reflection; its sources say
        # which ones are inline.
        if disasm.is_std(code, func) and not is_std_inline(destaticify(owner.name.resolve(code)), name):
            continue
        template = _template(code, func, owner, name, instance)
        if template is not None:
            templates.append(template)
    templates.extend(_rebuilt_templates(code, templates))
    by_shape: Dict[str, List[InlineTemplate]] = {}
    for template in templates:
        by_shape.setdefault(_shape(template), []).append(template)
    for same in by_shape.values():
        if len(same) > 1:
            for template in same:
                template.ambiguous = True
    return templates


#: Copies of a function to see before rebuilding it: a function inlined once is
#: just code. Constants count as arguments only where copies of one shape differ.
MIN_REBUILD_COPIES = 2
#: Hosts larger than this aren't decompiled just to read a copy out of them.
MAX_REBUILD_HOST_OPS = 2000


def _rebuilt_templates(code: Bytecode, surviving: List[InlineTemplate]) -> List[InlineTemplate]:
    """Templates for inline functions that no longer exist, from the copies the
    debug positions find (see `inlines.InlineFinder`). In a copy, the code on the
    function's own lines is the body; what the caller computed in place, and the
    constants that differ between copies, are its arguments."""
    from .inlines import InlineFinder

    if not code.debugfiles or not code.debugfiles.value:
        return []
    try:
        finder = InlineFinder(code)
        found = finder.find()
    except Exception:
        return []
    owners = _classes_by_path(code)
    known = {(t.span[0], t.span[1]) for t in surviving if t.span is not None}
    type_index = {id(t): i for i, t in enumerate(code.types)}
    hosts: Dict[int, Any] = {}
    names: Set[Tuple[int, str]] = set()
    result: List[InlineTemplate] = []
    for inlined in found:
        if (
            inlined.kind != "source"
            or inlined.real_name is not None
            or (inlined.file, inlined.first_line) in known
        ):
            continue
        owner = _owner_of(owners, inlined.path)
        name = f"inlineL{inlined.first_line}"
        if owner is None or (id(owner), name) in names:
            continue
        if len(inlined.sites) < MIN_REBUILD_COPIES:
            continue
        shape = finder.shapes(inlined)[0]
        site = min(shape.sites, key=lambda s: len(getattr(code.fn(s.findex), "ops", ())))
        host = code.fn(site.findex)
        if not isinstance(host, Function) or len(host.ops) > MAX_REBUILD_HOST_OPS:
            continue
        if site.findex not in hosts:
            hosts[site.findex] = _decompile(code, host)
        ir = hosts[site.findex]
        if ir is None:
            continue
        varying = _varying_constant_ops(finder, site, shape)
        template = _rebuild(code, ir, set(site.ops), varying, owner, name, type_index)
        if template is None:
            continue
        template.span = (inlined.file, inlined.first_line, inlined.last_line)
        names.add((id(owner), name))
        result.append(template)
    return result


def _argument_types(code: Bytecode, node: Any) -> List[Type]:
    """Declared types of a call's arguments (`args`, without a method's receiver)."""
    if not isinstance(node, IRCall):
        return []
    target = node.target
    fun_type: Any = None
    if isinstance(target, IRConst) and isinstance(target.value, Function):
        fun_type = target.value.type.resolve(code).definition
        skip = 0
    elif isinstance(target, IRField):
        fun_type = target.get_type().definition
        skip = 1 if node.call_type == IRCall.CallType.METHOD else 0
    if not isinstance(fun_type, Fun):
        return []
    return [a.resolve(code) for a in fun_type.args[skip:]]


def _has_operation(node: Any) -> bool:
    if isinstance(node, _WEIGHTED) and not isinstance(node, IRField):
        return True
    return any(_has_operation(c) for c in node.get_children())


def _decompile(code: Bytecode, func: Function) -> Any:
    from .function import IRFunction

    try:
        with _collapsing_disabled():
            return IRFunction(code, func)
    except Exception:
        return None


def _classes_by_path(code: Bytecode) -> Dict[str, Obj]:
    """Classes by the path of the module that declares them (`tool/Cooldown.hx`)."""
    result: Dict[str, Obj] = {}
    for typ in code.types:
        obj = typ.definition
        if not isinstance(obj, Obj):
            continue
        parts = obj.name.resolve(code).split(".")
        if (
            parts[-1].startswith("$")
            or parts[-1].endswith("_Impl_")
            or any(p.startswith("_") for p in parts[:-1])
        ):
            continue
        result.setdefault("/".join(parts) + ".hx", obj)
    return result


def _owner_of(owners: Dict[str, Obj], path: str) -> Optional[Obj]:
    parts = path.replace("\\", "/").split("/")
    for i in range(len(parts)):
        owner = owners.get("/".join(parts[i:]))
        if owner is not None:
            return owner
    return None


def _varying_constant_ops(finder: Any, site: Any, shape: Any) -> Set[int]:
    """Opcodes of `site` loading a constant that other copies of the same shape
    load differently: an argument, not part of the body. Counts constants the
    way `InlineFinder._canonical` indexes them."""
    from .inlines import _VALUE_KINDS
    from ..opcodes import opcodes

    varying = {index for index, _, _ in shape.varying_constants}
    if not varying:
        return set()
    func = finder.code.fn(site.findex)
    ops: Set[int] = set()
    position = 0
    for k in site.ops:
        op = func.ops[k]
        kinds = opcodes.get(op.op or "", {})
        for key in op.df:
            if kinds.get(key) in _VALUE_KINDS:
                if position in varying:
                    ops.add(k)
                position += 1
    return ops


def _rebuild(
    code: Bytecode,
    ir: Any,
    body_ops: Set[int],
    varying: Set[int],
    owner: Obj,
    name: str,
    type_index: Dict[int, int],
) -> Optional[InlineTemplate]:
    """A copy's body as a template: the one expression built from `body_ops`,
    its other parts turned into parameters."""
    parents: Dict[int, Any] = {}
    nodes: List[Any] = []
    seen: Set[int] = set()
    pending: List[Tuple[Any, Any]] = [(s, None) for s in ir.block.statements]
    while pending:
        node, parent = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        parents[id(node)] = parent
        nodes.append(node)
        pending.extend((child, node) for child in node.get_children())

    def in_body(node: Any) -> bool:
        ops = node.src_op_idxs
        return bool(ops) and ops <= body_ops and not ops & varying

    roots: Dict[int, Any] = {}
    for node in nodes:
        if not isinstance(node, IRExpression) or isinstance(node, IRLocal) or not in_body(node):
            continue
        while isinstance(parents.get(id(node)), IRExpression) and in_body(parents[id(node)]):
            node = parents[id(node)]
        roots[id(node)] = node
    if len(roots) != 1:
        return None  # several statements: only expression bodies are rebuilt
    root = next(iter(roots.values()))
    # A conversion around the result is the caller's use of it (it carries the
    # body's position because the result was its last operand).
    while isinstance(root, IRCast) and in_body(root.expr):
        root = root.expr

    contains: Dict[int, bool] = {}

    def has_body(node: Any) -> bool:
        key = id(node)
        if key not in contains:
            contains[key] = in_body(node) or any(has_body(c) for c in node.get_children())
        return contains[key]

    def is_parameter(node: IRExpression) -> bool:
        if isinstance(node, IRLocal):
            return True
        if isinstance(node, IRConst):
            # Loaded by the caller, or differently by other copies: an argument.
            ops = node.src_op_idxs
            return bool(ops & varying) or bool(ops) and not ops <= body_ops
        return not has_body(node)

    params: List[IRExpression] = []
    param_types: List[Type] = []
    by_local: Dict[Tuple[str, Optional[int]], int] = {}

    def parameter(node: IRExpression, slot: Optional[Type]) -> Optional[IRLocal]:
        key = (node.name, node.reg_idx) if isinstance(node, IRLocal) else None
        index = by_local.get(key) if key is not None else None
        if index is None:
            index = len(params)
            params.append(node)
            # An untyped `null` takes the type of the argument it is passed as.
            typ = node.get_type()
            if isinstance(node, IRConst) and node.const_type == IRConst.ConstType.NULL and slot is not None:
                typ = slot
            param_types.append(typ)
            if key is not None:
                by_local[key] = index
        typ = param_types[index]
        if id(typ) not in type_index:
            return None
        return IRLocal(f"v{index}", tIndex(type_index[id(typ)]), code, reg_idx=index)

    def build(node: Any, slot: Optional[Type] = None) -> Optional[Any]:
        if isinstance(node, IRBlock) or not isinstance(node, IRStatement):
            return None
        if node is not root and isinstance(node, IRExpression) and is_parameter(node):
            return parameter(node, slot)
        copied = copy.copy(node)
        copied.src_op_idxs = set(node.src_op_idxs)
        slots = _argument_types(code, node)
        for attr, value in vars(node).items():
            if attr == "code":
                continue
            if isinstance(value, IRStatement):
                built = build(value)
                if built is None:
                    return None
                setattr(copied, attr, built)
            elif isinstance(value, list) and any(isinstance(v, IRStatement) for v in value):
                items = [
                    build(v, slots[i] if attr == "args" and i < len(slots) else None)
                    if isinstance(v, IRStatement)
                    else v
                    for i, v in enumerate(value)
                ]
                if any(item is None for item in items):
                    return None
                setattr(copied, attr, items)
        return copied

    expression = build(root)
    if not isinstance(expression, IRExpression) or not _has_operation(expression):
        # A lone constant is an `inline var`; a bare field chain is a receiver
        # another copy reads through, not a function.
        return None
    template = InlineTemplate(
        function=None,
        owner=owner,
        name=name,
        instance=False,
        param_types=param_types,
        param_regs={i: i for i in range(len(params))},
        expression=expression,
        statements=[],
        span=None,
    )
    if not _scan_node(template, expression, set()) or set(template.uses) != set(range(len(params))):
        return None
    template.weight += sum(n - 1 for n in template.uses.values())
    return template if template.weight > 0 else None


def _template(
    code: Bytecode, func: Function, owner: Obj, name: str, instance: bool
) -> Optional[InlineTemplate]:
    from .function import IRFunction

    fun_type = func.type.resolve(code).definition
    arg_types = [a.resolve(code) for a in getattr(fun_type, "args", [])]
    if any(t.kind.value == Type.Kind.REF.value for t in arg_types):
        return None  # default arguments: the copies substitute the defaults
    try:
        with _collapsing_disabled():
            ir = IRFunction(code, func)
    except Exception:
        return None
    if ir.default_args:
        return None
    statements = list(ir.block.statements)
    if statements and isinstance(statements[-1], IRReturn) and statements[-1].value is None:
        statements.pop()
    expression: Optional[IRExpression] = None
    if len(statements) == 1 and isinstance(statements[0], IRReturn):
        expression = statements[0].value
        if expression is None:
            return None
        statements = []
    elif not statements or not all(_statement_matchable(s) for s in statements):
        return None
    if expression is None:
        # Copies fold single-use compiler temps; the template's own pipeline
        # keeps some alive because parameters are user-named. Normalise the same
        # way so `_Match.seq` compares like with like.
        statements = _fold_template_temps(statements, set(range(len(arg_types))))
    template = InlineTemplate(
        function=func,
        owner=owner,
        name=name,
        instance=instance,
        param_types=arg_types,
        param_regs={reg: reg for reg in range(len(arg_types))},
        expression=expression,
        statements=statements,
        span=_own_span(func),
    )
    if expression is not None:
        defined: Set[int] = set()
        if not _scan_node(template, expression, defined) or set(template.uses) != set(
            range(len(arg_types))
        ):
            return None
    else:
        defined = set()
        if not _scan_seq(template, statements, defined):
            return None
        if set(template.uses) != set(range(len(arg_types))):
            return None  # an unused parameter's argument can't be recovered from a copy
    template.weight += sum(n - 1 for n in template.uses.values())
    if template.weight == 0:
        return None
    return template






def _expr_children(node: IRExpression) -> List[Tuple[str, Any]]:
    """(attribute name, child) pairs for an expression's expression-valued
    fields — used to count reads and to substitute folded temporaries."""
    out: List[Tuple[str, Any]] = []
    for name, value in vars(node).items():
        if name in ("code", "src_op_idxs", "comment", "src_line", "src_file_idx"):
            continue
        if isinstance(value, IRExpression):
            out.append((name, value))
        elif isinstance(value, list):
            for k, item in enumerate(value):
                if isinstance(item, IRExpression):
                    out.append((name, item))
    return out


def _iter_exprs(node: IRStatement):
    """Every IRExpression reachable inside a statement, including nested blocks."""
    stack: List[IRStatement] = [node]
    seen: Set[int] = set()
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        if isinstance(cur, IRExpression):
            yield cur
        for child in cur.get_children():
            if isinstance(child, IRStatement):
                stack.append(child)


def _count_local_reads_expr(expr: IRExpression, reg: int) -> int:
    count = 0
    stack: List[IRExpression] = [expr]
    seen: Set[int] = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRLocal) and node.reg_idx == reg:
            count += 1
        for _, child in _expr_children(node):
            stack.append(child)
    return count


def _subst_local_read(expr: IRExpression, local: IRLocal, replacement: IRExpression) -> bool:
    """Replace the (single) read of `local` inside `expr` with `replacement`,
    mutating in place. Returns True when a read was replaced."""
    for name, child in _expr_children(expr):
        if isinstance(child, IRLocal) and _local_key(child) == _local_key(local):
            _set_expr_child(expr, name, child, replacement)
            return True
        if _subst_local_read(child, local, replacement):
            return True
    return False


def _set_expr_child(parent: IRExpression, name: str, old: IRExpression, new: IRExpression) -> None:
    value = getattr(parent, name)
    if isinstance(value, list):
        for k, item in enumerate(value):
            if item is old:
                value[k] = new
                return
    else:
        setattr(parent, name, new)


def _clone_expr(node: IRExpression) -> IRExpression:
    """Deep-copy an IR expression tree, sharing `code` and the IRLocal
    identities (registers are the function's own)."""
    memo: Dict[int, Any] = {}
    return _clone_value(node, memo)


def _clone_value(value: Any, memo: Dict[int, Any]) -> Any:
    if value is None or isinstance(value, (int, float, str, bool, bytes, Enum)):
        return value
    vid = id(value)
    if vid in memo:
        return memo[vid]
    if isinstance(value, IRLocal):
        return value
    if isinstance(value, list):
        new_list: List[Any] = []
        memo[vid] = new_list
        new_list.extend(_clone_value(v, memo) for v in value)
        return new_list
    if isinstance(value, tuple):
        return tuple(_clone_value(v, memo) for v in value)
    if isinstance(value, dict):
        new_dict: Dict[Any, Any] = {}
        memo[vid] = new_dict
        for k, v in value.items():
            new_dict[_clone_value(k, memo)] = _clone_value(v, memo)
        return new_dict
    if isinstance(value, set):
        new_set: Set[Any] = set()
        memo[vid] = new_set
        new_set.update(_clone_value(v, memo) for v in value)
        return new_set
    if not hasattr(value, "__dict__"):
        return value
    new_obj = object.__new__(type(value))
    memo[vid] = new_obj
    for k, v in vars(value).items():
        setattr(new_obj, k, _clone_value(v, memo))
    return new_obj


def _local_key(node: IRLocal) -> Tuple[int, Any]:
    """Identity of a local for temp folding: the web when the lifter split the
    register, else the debug name — HL reuses one register for several logical
    temps (`var15` and a reassigned `frames` can share reg4)."""
    if node.web is not None:
        return (node.reg_idx, node.web)
    return (node.reg_idx, node.name)


def _fold_template_temps(statements: List[IRStatement], param_regs: Set[int]) -> List[IRStatement]:
    """Fold internal temporaries the way the decompiler folds compiler temps in
    a copy: `t = E` where `t` is read exactly once becomes `E` at the read site.
    The template function keeps such temps live because its parameters are
    user-named (protected from inlining); in a copy the same values are plain
    registers and the lifter folds them — normalising the template the same way
    is what lets `_Match.seq` compare shapes.

    Only straight-line-safe folds: pure expressions, the temp read once, and the
    fold never crosses a write to the temp or to anything `E` reads (checked per
    fold against the statements between definition and use)."""
    stmts = list(statements)
    for _ in range(20):
        # Map internal local key -> (assign index, expr); count reads by key.
        defs: Dict[Any, Tuple[int, IRExpression, IRLocal]] = {}
        reads: Dict[Any, int] = {}
        for i, s in enumerate(stmts):
            if isinstance(s, IRAssign) and isinstance(s.target, IRLocal):
                t = s.target
                if t.reg_idx is not None and t.reg_idx not in param_regs:
                    defs[_local_key(t)] = (i, s.expr, t)
            for e in _iter_exprs(s):
                if isinstance(e, IRLocal) and e.reg_idx is not None and not (
                    isinstance(s, IRAssign) and s.target is e
                ):
                    key = _local_key(e)
                    reads[key] = reads.get(key, 0) + 1
        folded = False
        for key, (di, expr, target) in sorted(defs.items(), key=lambda kv: -kv[1][0]):
            if reads.get(key, 0) != 1:
                continue
            if isinstance(expr, (IRLocal, IRConst)):
                continue
            if _expr_reads_local(expr, target):
                continue
            reg = target.reg_idx
            # Locate the single read in a later statement.
            for j in range(di + 1, len(stmts)):
                if _local_read_in_stmt(stmts[j], target) is None:
                    continue
                # Moving `expr` from the def to the use is only sound across a
                # window with no observable effects and no writes to the temp's
                # register or anything `expr` reads.
                if _window_has_effects(stmts[di + 1 : j]) or _writes_between(
                    stmts[di + 1 : j], reg, expr
                ):
                    break
                replacement = _clone_expr(expr)
                if not _subst_local_read_in_stmt(stmts[j], target, replacement):
                    break
                stmts.pop(di)
                folded = True
                break
            if folded:
                break
        if not folded:
            return stmts
    return stmts


def _expr_reads_local(expr: IRExpression, local: IRLocal) -> bool:
    stack: List[IRExpression] = [expr]
    seen: Set[int] = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRLocal) and _local_key(node) == _local_key(local):
            return True
        for _, child in _expr_children(node):
            stack.append(child)
    return False


def _expr_free_regs(expr: IRExpression) -> Set[int]:
    regs: Set[int] = set()
    stack: List[IRExpression] = [expr]
    seen: Set[int] = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRLocal) and node.reg_idx is not None:
            regs.add(node.reg_idx)
        for _, child in _expr_children(node):
            stack.append(child)
    return regs


def _window_has_effects(stmts: List[IRStatement]) -> bool:
    """Whether any statement in `stmts` can observe or mutate state — calls,
    allocations, checked divisions/casts, stores — so moving an expression
    across it could change what the expression sees."""
    for s in stmts:
        if isinstance(s, IRBlock):
            return True
        if isinstance(s, IRConditional):
            return True
        for e in _iter_exprs(s):
            if _has_observable_effects(e):
                return True
        # An assignment's target place can itself hold effects (a call in the
        # index) — the expr walk above covers those children.
        if isinstance(s, IRAssign) and not isinstance(s.target, IRLocal):
            for e in _iter_exprs(s.target):
                if _has_observable_effects(e):
                    return True
    return False


def _writes_between(stmts: List[IRStatement], reg: int, expr: IRExpression) -> bool:
    """Whether any statement in `stmts` writes register `reg` or a register
    `expr` reads. Register-granularity is deliberate: a write to any web of the
    register ends every temp living in it."""
    free = _expr_free_regs(expr)
    for s in stmts:
        stack: List[IRStatement] = [s]
        seen: Set[int] = set()
        while stack:
            node = stack.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
                t = node.target
                if t.reg_idx == reg or (t.reg_idx is not None and t.reg_idx in free):
                    return True
            for child in node.get_children():
                if isinstance(child, IRStatement):
                    stack.append(child)
    return False


def _local_read_in_stmt(stmt: IRStatement, local: IRLocal) -> Optional[IRLocal]:
    """The first read of `local` (by `_local_key`) inside `stmt`, or None."""
    stack: List[IRStatement] = [stmt]
    seen: Set[int] = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRExpression):
            for e in _iter_exprs(node):
                if isinstance(e, IRLocal) and _local_key(e) == _local_key(local):
                    return e
        for child in node.get_children():
            if isinstance(child, IRStatement):
                stack.append(child)
    return None


def _subst_local_read_in_stmt(stmt: IRStatement, local: IRLocal, replacement: IRExpression) -> bool:
    """Replace the single read of `local` anywhere inside `stmt` (including nested
    blocks and statement-level expressions)."""
    stack: List[IRStatement] = [stmt]
    seen: Set[int] = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRExpression):
            if _subst_local_read(node, local, replacement):
                return True
        for child in node.get_children():
            if isinstance(child, IRStatement):
                stack.append(child)
    return False


#: Statement forms a template body may contain for the copy matcher: straight-line
#: assignments (to locals or places) and calls, plus `if` branches whose bodies
#: recurse — loops, switches, try/catch and gotos stay out because their copies
#: don't decompile to the same shape reliably enough to attribute to one function.
def _statement_matchable(stmt: IRStatement) -> bool:
    if isinstance(stmt, IRBlock):
        return all(_statement_matchable(s) for s in stmt.statements)
    if isinstance(stmt, (IRWhileLoop, IRSwitch, IRTryCatch, IRPrimitiveLoop,
                       IRForEachLoop, IRIntRangeLoop)):
        return False
    if isinstance(stmt, IRConditional):
        # A branch body must itself be matchable; a guard that only returns is
        # the early-exit shape `_Match._match_guard_exit` handles.
        return _statement_matchable(stmt.true_block) and _statement_matchable(stmt.false_block)
    if isinstance(stmt, (IRReturn, IRThrow)):
        return stmt.value is None or _expression_matchable(stmt.value)
    if isinstance(stmt, (IRTrace, IRRefSet, IRNativeStub, IRUnliftedOpcode)):
        return False
    if isinstance(stmt, IRExpression):
        return True
    return isinstance(stmt, IRAssign)


def _expression_matchable(expr: Any) -> bool:
    """Every node kind inside a matched expression must be one `_Match` knows —
    same rule `_scan_node` enforces, applied up front so `_template` rejects
    early instead of building a template that can never match."""
    if expr is None:
        return True
    if isinstance(expr, (IRLocal, IRConst)):
        return True
    if isinstance(expr, IRBlock) or not isinstance(expr, IRStatement):
        return False
    if type(expr).__name__ not in _MATCHABLE:
        return False
    return all(
        _expression_matchable(child)
        for child in expr.get_children()
        if isinstance(child, IRStatement)
    )


_NUMERIC_KINDS = frozenset(
    k.value for k in (Type.Kind.U8, Type.Kind.U16, Type.Kind.I32, Type.Kind.I64, Type.Kind.F32, Type.Kind.F64)
)
_TRAPPING = frozenset(
    {
        IRArithmetic.ArithmeticType.SDIV,
        IRArithmetic.ArithmeticType.UDIV,
        IRArithmetic.ArithmeticType.SMOD,
        IRArithmetic.ArithmeticType.UMOD,
    }
)


def _node_effects(node: IRExpression) -> bool:
    """Effects of the node itself, not of its operands (see `_has_observable_effects`)."""
    if isinstance(node, (IRField, IRArrayAccess, IRCall, IRNew)):
        return True
    if isinstance(node, IRArithmetic):
        return node.op in _TRAPPING or node.get_type().kind.value not in _NUMERIC_KINDS
    return False


def _own_span(func: Function) -> Optional[Tuple[int, int, int]]:
    if not func.has_debug or not func.debuginfo or not func.debuginfo.value:
        return None
    refs = func.debuginfo.value
    file = Counter(r.value for r in refs).most_common(1)[0][0]
    lines = [r.line for r in refs if r.value == file]
    return file, min(lines), max(lines)


def _shape(template: InlineTemplate) -> str:
    """Text identifying a body up to its parameters, to find duplicate templates."""
    names = {reg: f"${index}" for reg, index in template.param_regs.items()}

    def text(node: Any) -> str:
        if isinstance(node, IRLocal):
            return names.get(node.reg_idx, "?")
        if isinstance(node, IRConst):
            return f"const({node.const_type}:{getattr(node.value, 'value', node.value)!r})"
        label = type(node).__name__
        for attr in ("op", "field_name", "call_type"):
            if hasattr(node, attr):
                label += f".{getattr(node, attr)}"
        return f"{label}({','.join(text(c) for c in node.get_children())})"

    body = [template.expression] if template.expression is not None else template.statements
    types = ",".join(str(id(t)) for t in template.param_types)
    return f"{types}|" + ";".join(text(n) for n in body)


#: Expression node types `_Match`/`_scan_node` can compare structurally. Anything
#: else (a statement, or an expression shape the matcher doesn't know) rejects
#: the template: a body we can't fully match can't be told apart from similar code.
_MATCHABLE = frozenset(
    {
        "IRArithmetic",
        "IRBoolExpr",
        "IRField",
        "IRArrayAccess",
        "IRCall",
        "IRCast",
        "IRClassCast",
        "IRDowncast",
        "IRNeg",
        "IRNot",
        "IRTernary",
        "IRNew",
        "IRStringConvert",
        "IRAssign",
        "IRBoundClosure",
        "IREnumConstruct",
        "IREnumIndex",
        "IREnumField",
        "IRNullCoalesce",
        "IRPosInfos",
        "IRObjectLiteral",
        "IRArrayLiteral",
        "IRNativeArrayNew",
        "IRNativeMapNew",
        "IRBytesNew",
        "IRTypeOf",
        "IRTypeKind",
        "IRRef",
        "IRRefNew",
        "IRRefGet",
        "IRStoreExpr",
        "IRPostIncrement",
        "IRUnliftedOpcode",
    }
)


def _scan_seq(template: InlineTemplate, statements: List[IRStatement], defined: Set[int]) -> bool:
    """Validate a statement sequence for `template`: count weight and parameter
    uses, and collect the registers the body assigns to (`defined`). A local read
    is a parameter use when its register is a parameter not yet assigned in the
    body; once the body writes that register the local is an internal temporary
    (the copy's own scratch), matched by register binding instead of by value.
    Anything else — a register read before the body defines it — is rejected:
    it would be a caller value the copy can't supply."""
    for stmt in statements:
        if not _scan_stmt(template, stmt, defined):
            return False
    return True


def _scan_stmt(template: InlineTemplate, stmt: IRStatement, defined: Set[int]) -> bool:
    if isinstance(stmt, IRBlock):
        # A branch body: registers it defines stay defined for what follows —
        # matching is positional, so treating them as live afterwards only makes
        # the scan more permissive, and `_Match` still binds each read to the
        # same candidate local.
        return _scan_seq(template, stmt.statements, defined)
    if isinstance(stmt, IRConditional):
        if not _scan_node(template, stmt.condition, defined):
            return False
        # Each branch is scanned on its own copy of `defined`: a register first
        # written inside a branch is internal there, and must not leak out as
        # "defined" for the code after the join (on the other path it was never
        # written, so a later read of it would be a caller value).
        true_defined = set(defined)
        false_defined = set(defined)
        ok = _scan_stmt(template, stmt.true_block, true_defined)
        ok = _scan_stmt(template, stmt.false_block, false_defined) and ok
        if not ok:
            return False
        defined |= true_defined & false_defined
        return True
    if isinstance(stmt, IRAssign):
        target = stmt.target
        # The stored value is computed before the write, so its reads still see
        # the register's previous (parameter) binding.
        if not _scan_node(template, stmt.expr, defined):
            return False
        if isinstance(target, IRLocal):
            if target.reg_idx is None:
                return False  # no register to bind by: can't appear in a copy
            defined.add(target.reg_idx)
            return True
        return _scan_node(template, target, defined)
    if isinstance(stmt, IRExpression):
        return _scan_node(template, stmt, defined)
    if isinstance(stmt, (IRReturn, IRThrow, IRTrace, IRRefSet)):
        return all(
            _scan_node(template, child, defined)
            for child in stmt.get_children()
            if isinstance(child, IRExpression)
        )
    return False


def _scan_node(template: InlineTemplate, node: Any, defined: Set[int]) -> bool:
    """Validate one expression subtree, counting weight and parameter uses."""
    if isinstance(node, IRLocal):
        reg = node.reg_idx
        if reg is None:
            return False
        if reg in defined:
            return True  # internal temporary: bound by register in `_Match`
        if reg not in template.param_regs:
            return False
        # A parameter read must be the parameter's own web: the register is
        # shared with temps the body assigns, and `reg_idx` alone can't tell
        # them apart.
        if node.web is not None:
            return False
        template.uses[template.param_regs[reg]] += 1
        return True
    if isinstance(node, IRConst):
        return True
    if isinstance(node, IRBlock) or not isinstance(node, IRStatement):
        return False
    if type(node).__name__ not in _MATCHABLE:
        return False
    if isinstance(node, _WEIGHTED):
        template.weight += 1
    return all(_scan_node(template, child, defined) for child in node.get_children() if isinstance(child, IRStatement))


# --- matching ----------------------------------------------------------------------


class _Match:
    def __init__(self, code: Bytecode, template: InlineTemplate) -> None:
        self.code = code
        self.template = template
        self.env: Dict[int, IRExpression] = {}
        #: Template register -> the candidate local that register's temporaries
        #: became in the copy. Internal scratch, not call arguments.
        self.locals_env: Dict[int, IRLocal] = {}
        #: Template registers already assigned by the part of the body matched so
        #: far: their reads are internal temporaries, not parameters.
        self.defined: Set[int] = set()
        #: In evaluation order: the index of each effectful argument, and -1 for
        #: each effect of the body itself.
        self.events: List[int] = []

    # -- expressions ---------------------------------------------------------

    def node(self, p: Any, t: Any) -> bool:
        """Match template expression/statement `p` against candidate `t`."""
        if isinstance(p, IRLocal):
            return self._local(p, t)
        if isinstance(p, IRAssign):
            # A store used as a value: match the place and the value.
            return self.node(p.target, t.target) and self.node(p.expr, t.expr)
        if not self._node(p, t):
            return False
        # Operands evaluate before the operation (children are matched in
        # evaluation order), so this records when the body's own effect happens.
        if isinstance(p, IRAssign) or (isinstance(p, IRExpression) and _node_effects(p)):
            self.events.append(-1)
        return True

    def _local(self, p: IRLocal, t: Any) -> bool:
        """A template local read: a parameter not yet overwritten binds by value;
        a register the body itself assigns binds to the candidate's local."""
        reg = p.reg_idx
        if reg is None or p.web is not None:
            return False
        index = self.template.param_regs.get(reg)
        if index is not None and reg not in self.defined:
            return self._bind(index, t)
        # Internal temporary: the copy must read the same local everywhere the
        # body does, and it must be a local (not an arbitrary expression).
        if not isinstance(t, IRLocal) or t.reg_idx is None:
            return False
        bound = self.locals_env.get(reg)
        if bound is not None:
            return bound.same_register(t)
        if not _assignable(self.code, t.get_type(), p.get_type()):
            return False
        self.locals_env[reg] = t
        return True

    def _node(self, p: Any, t: Any) -> bool:
        if p is None or t is None:
            return p is None and t is None
        if type(p) is not type(t):
            return False
        if isinstance(p, IRLocal):
            return self._local(p, t)
        if isinstance(p, IRConst):
            return _structurally_equal(p, t)
        if isinstance(p, IRArithmetic):
            # An Incr/Decr step is `++`/`--` in source, never a copied `x + 1`.
            if p.op != t.op or p.step != t.step:
                return False
            return self.node(p.left, t.left) and self.node(p.right, t.right)
        if isinstance(p, IRBoolExpr):
            if p.op == t.op and self.node(p.left, t.left) and self.node(p.right, t.right):
                return True
            return (
                _SWAPPED.get(p.op) == t.op
                and p.left is not None
                and p.right is not None
                and self.node(p.left, t.right)
                and self.node(p.right, t.left)
            )
        if isinstance(p, IRField):
            return p.field_name == t.field_name and self.node(p.target, t.target)
        if isinstance(p, IRArrayAccess):
            return self.node(p.array, t.array) and self.node(p.index, t.index)
        if isinstance(p, IRCall):
            return (
                p.call_type == t.call_type
                and len(p.args) == len(t.args)
                and self.node(p.target, t.target)
                and all(self.node(a, b) for a, b in zip(p.args, t.args))
            )
        if isinstance(p, IRCast):
            return p.target_type_idx.value == t.target_type_idx.value and self.node(p.expr, t.expr)
        if isinstance(p, (IRNeg, IRNot)):
            return self.node(p.expr, t.expr)
        if isinstance(p, IRTernary):
            return (
                self.node(p.condition, t.condition)
                and self.node(p.then_expr, t.then_expr)
                and self.node(p.else_expr, t.else_expr)
            )
        if isinstance(p, IRNew):
            return (
                p.alloc_type_idx.value == t.alloc_type_idx.value
                and len(p.constructor_args) == len(t.constructor_args)
                and all(self.node(a, b) for a, b in zip(p.constructor_args, t.constructor_args))
            )
        if isinstance(p, IRStringConvert):
            return self.node(p.value, t.value)
        if isinstance(p, IRAssign):
            return self.node(p.target, t.target) and self.node(p.expr, t.expr)
        return False

    # -- statements ------------------------------------------------------------

    def seq(self, template_stmts: List[IRStatement], cand_stmts: List[IRStatement]) -> bool:
        """Match a template statement sequence against a (prefix of the)
        candidate's. Returns True and records `self.consumed`, the number of
        candidate statements the copy occupies.

        An inlined body's `return`/`throw` is a jump to the join, not a return
        from the caller: the lifter expresses it by wrapping the body's rest in
        the *other* branch of the guard (`if (guard) {} else { rest }`), so a
        template `if (c) { return } REST` corresponds to a candidate conditional
        whose one branch is empty and whose other branch holds `REST`."""
        saved_defined = set(self.defined)
        saved_env = dict(self.locals_env)
        saved_events = list(self.events)
        ok, consumed = self._seq(template_stmts, cand_stmts, 0, 0)
        if not ok:
            self.defined = saved_defined
            self.locals_env = saved_env
            self.events = saved_events
            return False
        self.consumed = consumed
        return True

    def _seq(
        self, tstmts: List[IRStatement], cstmts: List[IRStatement], ti: int, ci: int
    ) -> Tuple[bool, int]:
        while ti < len(tstmts):
            p = tstmts[ti]
            if ci >= len(cstmts):
                return False, 0
            # A guard whose one branch just exits the inlined body.
            exit_form = self._early_exit(p)
            if exit_form is not None:
                matched = self._match_guard_exit(p, exit_form, tstmts[ti + 1 :], cstmts[ci:])
                if matched is not None:
                    return True, ci + matched
                # Otherwise fall through to ordinary conditional matching.
            if isinstance(p, IRBlock):
                if not self.stmt(p, cstmts[ci]):
                    return False, 0
            elif not self.stmt(p, cstmts[ci]):
                return False, 0
            ti += 1
            ci += 1
        return True, ci

    @staticmethod
    def _early_exit(stmt: IRStatement) -> Optional[Tuple[bool, bool]]:
        """If `stmt` is `if (c) { return/throw } else {}` (or the mirror), return
        (which_side_exits, exits_with_value?) — actually (true_exits, false_exits)
        restricted to one side exiting and the other empty."""
        if not isinstance(stmt, IRConditional):
            return None
        t_empty = not stmt.true_block.statements
        f_empty = not stmt.false_block.statements
        t_exit = _all_terminators(stmt.true_block.statements)
        f_exit = _all_terminators(stmt.false_block.statements)
        if t_exit and f_empty and not t_empty:
            return (True, False)
        if f_exit and t_empty and not f_empty:
            return (False, True)
        return None

    def _match_guard_exit(
        self, guard: IRConditional, form: Tuple[bool, bool], rest: List[IRStatement], cstmts: List[IRStatement]
    ) -> Optional[int]:
        """Match `guard` + `rest` against one candidate conditional that wraps
        `rest` in the branch opposite the exit. Returns candidate statements
        consumed (always 1) or None."""
        if not cstmts or not isinstance(cstmts[0], IRConditional):
            return None
        t = cstmts[0]
        true_exits, _ = form
        # The candidate's branch holding `rest` corresponds to the template's
        # EMPTY side; its empty side corresponds to the exit side.
        rest_block = t.false_block if true_exits else t.true_block
        empty_block = t.true_block if true_exits else t.false_block
        if empty_block.statements:
            return None
        # Condition polarity: the candidate's condition must select the same
        # edge — `if (c) {} else {rest}` and template `if (c) {exit}` agree when
        # c is the same; `if (!c) {rest} else {}` agrees when inverted. Try both.
        for need_inv in (False, True):
            saved = set(self.defined)
            env = dict(self.locals_env)
            events = list(self.events)
            cond_ok = self._inverted(guard.condition, t.condition) if need_inv else self.node(
                guard.condition, t.condition
            )
            if cond_ok and self._seq(rest, rest_block.statements, 0, 0)[0]:
                return 1
            self.defined = saved
            self.locals_env = env
            self.events = events
        return None

    def stmt(self, p: IRStatement, t: Any) -> bool:
        """Match one template statement against one candidate statement."""
        if t is None or type(p) is not type(t):
            return False
        if isinstance(p, IRBlock):
            return self._seq(p.statements, t.statements, 0, 0)[0]
        if isinstance(p, IRConditional):
            return self.conditional(p, t)
        if isinstance(p, IRAssign):
            if isinstance(p.target, IRLocal):
                # The value is computed before the store: match it while the
                # target register still reads as its previous (parameter) value.
                if not self.node(p.expr, t.expr):
                    return False
                # Definition of an internal temporary (or a rewritten parameter):
                # the candidate's target must be a local we can bind this reg to.
                if not self._define(p.target, t.target):
                    return False
                self.defined.add(p.target.reg_idx)
                return True
            if not self.node(p.target, t.target):
                return False
            return self.node(p.expr, t.expr)
        if isinstance(p, (IRReturn, IRThrow)):
            return self.node(p.value, t.value)
        if isinstance(p, IRTrace):
            return self.node(p.msg, t.msg) and len(p.extra_args) == len(t.extra_args) and all(
                self.node(a, b) for a, b in zip(p.extra_args, t.extra_args)
            )
        if isinstance(p, IRRefSet):
            return self.node(p.ref, t.ref) and self.node(p.value, t.value)
        # IRExpression used as a statement (a call whose result is discarded).
        return isinstance(p, IRExpression) and self.node(p, t)

    def conditional(self, p: IRConditional, t: IRConditional) -> bool:
        """Match `if` statements. Besides the same orientation, the candidate's
        guard may be the template's condition negated with the branches swapped
        (the lifter picks branch polarity from jump layout, which an inlined
        body's internal jumps don't preserve)."""
        saved = set(self.defined)
        if self.node(p.condition, t.condition):
            true_defined = set(self.defined)
            false_defined = set(self.defined)
            self.defined = set(true_defined)
            ok_t = self._seq(p.true_block.statements, t.true_block.statements, 0, 0)[0]
            self.defined = set(false_defined)
            ok_f = self._seq(p.false_block.statements, t.false_block.statements, 0, 0)[0]
            if ok_t and ok_f:
                # Registers defined on BOTH branches (or before the `if`) stay
                # defined after the join; one written on only one path is not
                # live on the other.
                self.defined = saved | (true_defined & false_defined)
                return True
        self.defined = saved
        inv = self._inverted(p.condition, t.condition)
        if not inv:
            return False
        true_defined = set(self.defined)
        false_defined = set(self.defined)
        self.defined = set(true_defined)
        ok_t = self._seq(p.true_block.statements, t.false_block.statements, 0, 0)[0]
        self.defined = set(false_defined)
        ok_f = self._seq(p.false_block.statements, t.true_block.statements, 0, 0)[0]
        if ok_t and ok_f:
            self.defined = saved | (true_defined & false_defined)
            return True
        self.defined = saved
        return False

    def _inverted(self, p: IRExpression, t: IRExpression) -> bool:
        """Whether `t` is `not p` (or `p` with operands/operands swapped)."""
        if isinstance(t, IRBoolExpr) and t.op == IRBoolExpr.CompareType.NOT:
            return self.node(p, t.left)
        if (
            isinstance(p, IRBoolExpr)
            and isinstance(t, IRBoolExpr)
            and p.left is not None
            and p.right is not None
            and t.left is not None
            and t.right is not None
        ):
            swapped = _SWAPPED.get(p.op)
            if swapped == t.op and self.node(p.left, t.right) and self.node(p.right, t.left):
                return True
            # Same operand order, complementary operator: only exact on non-float
            # comparisons (see `_flipped_ok`).
            if _flipped_ok(p, t) and self.node(p.left, t.left) and self.node(p.right, t.right):
                return True
        return False

    def _define(self, p: IRLocal, t: Any) -> bool:
        """Bind template register `p.reg_idx` to candidate target `t` (a local)."""
        reg = p.reg_idx
        if reg is None or not isinstance(t, IRLocal) or t.reg_idx is None:
            return False
        bound = self.locals_env.get(reg)
        if bound is not None:
            return bound.same_register(t)
        if not _assignable(self.code, t.get_type(), p.get_type()):
            return False
        self.locals_env[reg] = t
        return True


    def _bind(self, index: int, t: Any) -> bool:
        if not isinstance(t, IRExpression):
            return False
        bound = self.env.get(index)
        if bound is not None:
            return _structurally_equal(bound, t)
        if not _assignable(self.code, t.get_type(), self.template.param_types[index]):
            return False
        self.env[index] = t
        if _effectful(t):
            self.events.append(index)
        return True

    def valid(self) -> bool:
        """The call evaluates each argument once, in parameter order, before the
        body; the copy evaluated them where the body reads them. The two agree
        when the effectful arguments are read once each, in parameter order,
        before any effect of the body."""
        last = -1
        for event in self.events:
            if event < 0:
                last = len(self.template.param_types)
            elif event < last or self.template.uses[event] > 1:
                return False
            else:
                last = event
        return True


def _stmt_exits(stmt: IRStatement) -> FrozenSet[str]:
    """How control can leave `stmt`: "value" (return with a value), "plain"
    (return without one), "throw", "fallthrough" (reaches the next statement)."""
    if isinstance(stmt, IRReturn):
        return frozenset({"value" if stmt.value is not None else "plain"})
    if isinstance(stmt, IRThrow):
        return frozenset({"throw"})
    if isinstance(stmt, IRBlock):
        return _seq_exits(stmt.statements)
    if isinstance(stmt, IRConditional):
        return _seq_exits(stmt.true_block.statements) | _seq_exits(stmt.false_block.statements)
    return frozenset({"fallthrough"})


def _seq_exits(statements: List[IRStatement]) -> FrozenSet[str]:
    """The set of exits reachable by executing `statements` in order."""
    exits: FrozenSet[str] = frozenset({"fallthrough"})
    for stmt in statements:
        if "fallthrough" not in exits:
            break  # earlier statements already left on every path
        exits = frozenset(e for e in exits if e != "fallthrough") | _stmt_exits(stmt)
    return exits


def _yields_value(statements: List[IRStatement]) -> bool:
    """Whether every path through the body ends in `return <value>` or `throw`,
    with at least one valued return: the recovered call's result is what the
    copy's terminal statement produced, so the replacement must return it."""
    exits = _seq_exits(statements)
    return "value" in exits and exits <= {"value", "throw"}


def _all_terminators(statements: List[IRStatement]) -> bool:
    """Every statement exits the inlined body (return/throw), possibly nested
    in conditionals — the shape `if (c) return` takes when the lifter keeps both
    edges."""
    if not statements:
        return False
    for s in statements:
        if isinstance(s, (IRReturn, IRThrow)):
            continue
        if isinstance(s, IRConditional) and _all_terminators(s.true_block.statements) and _all_terminators(
            s.false_block.statements
        ):
            continue
        return False
    return True


def _effectful(expr: IRExpression) -> bool:
    """Whether evaluating `expr` once instead of where the body read it, or
    in another order, could be observed."""
    return _has_observable_effects(expr) and not _is_pure_numeric_cast_tree(expr)


def _assignable(code: Bytecode, value: Type, param: Type) -> bool:
    """Whether a value of type `value` can be passed for a parameter of type `param`."""
    if value is param:
        return True
    if value.kind.value != param.kind.value:
        return param.kind.value == Type.Kind.DYN.value
    if isinstance(param.definition, Obj) and isinstance(value.definition, Obj):
        current: Any = value.definition
        seen: Set[int] = set()
        while isinstance(current, Obj) and id(current) not in seen:
            if current is param.definition:
                return True
            seen.add(id(current))
            if current.super is None or current.super.value < 0:
                return False
            current = current.super.resolve(code).definition
        return False
    return True


# --- the pass ----------------------------------------------------------------------


class IRInlineCallRecovery(TraversingIROptimizer):
    """Puts copies of inline functions back as calls (see the module docstring)."""

    def should_run(self) -> bool:
        return getattr(_state, "depth", 0) == 0 and super().should_run()

    def optimize(self) -> None:
        self.index = inline_index(self.func.code)
        if not self.index.templates:
            return
        self.own = self.func.func.findex.value
        debug = self.func.func.debuginfo
        self.positions = debug.value if self.func.func.has_debug and debug else None
        super().optimize()

    def visit_block(self, block: IRBlock) -> None:
        stmts = block.statements
        result: List[IRStatement] = []
        i = 0
        while i < len(stmts):
            replaced = self._statement_call(stmts, i)
            if replaced is not None:
                call, span = replaced
                result.append(call)
                i += span
                continue
            stmt = stmts[i]
            self._rewrite_children(stmt)
            result.append(stmt)
            i += 1
        block.statements = result

    def _statement_call(self, stmts: List[IRStatement], i: int) -> Optional[Tuple[IRStatement, int]]:
        for template in self.index.statements.get(_node_key(stmts[i]), ()):
            if template.findex() == self.own:
                continue
            match = _Match(self.func.code, template)
            window = stmts[i :]
            if not match.seq(template.statements, window):
                continue
            # How many candidate statements the match consumed: seq matched a
            # prefix of `window`; recover the count by re-walking is fragile, so
            # seq returns it via the match object.
            span = match.consumed
            if span is None or span <= 0:
                continue
            nodes = stmts[i : i + span]
            if not self._accept(match, nodes):
                continue
            call = self._call(match)
            call.adopt(*nodes)
            if _yields_value(template.statements):
                # The copy ended by returning the body's value (or throwing);
                # a bare call statement would drop it. `return call` keeps
                # both: a throw inside the callee propagates before the
                # return completes.
                ret = IRReturn(self.func.code, call)
                ret.adopt(*nodes)
                return ret, span
            return call, span
        return None

    def _rewrite_children(self, node: IRStatement) -> None:
        for name, value in vars(node).items():
            if isinstance(value, IRBlock):
                self.visit_block(value)
            elif (
                name == "target"
                and isinstance(node, IRAssign)
                and isinstance(value, (IRField, IRArrayAccess))
            ):
                # A store's destination stays a place; only what it is read from can become a call.
                self._rewrite_children(value)
            elif isinstance(value, IRExpression) and not isinstance(value, IRLocal):
                setattr(node, name, self._rewrite(value))
            elif isinstance(value, list) and value and isinstance(value[0], IRExpression):
                setattr(node, name, [self._rewrite(v) if isinstance(v, IRExpression) else v for v in value])

    def _rewrite(self, expr: IRExpression) -> IRExpression:
        if isinstance(expr, (IRLocal, IRConst)):
            return expr
        for template in self.index.expressions.get(_node_key(expr), ()):
            if template.findex() == self.own:
                continue
            match = _Match(self.func.code, template)
            if match.node(template.expression, expr) and self._accept(match, [expr]):
                call = self._call(match)
                call.adopt(expr)
                # Arguments can hold further copies.
                self._rewrite_children(call)
                if isinstance(call, IRCall) and isinstance(call.target, IRField):
                    call.target.target = self._rewrite(call.target.target)
                return call
        self._rewrite_children(expr)
        return expr

    def _accept(self, match: _Match, nodes: List[IRStatement]) -> bool:
        if not match.valid():
            return False
        # A rebuilt body is only known from the copies positions found.
        if match.template.function is not None and match.template.weight >= MIN_UNCONFIRMED_WEIGHT:
            return True
        return self._positioned(match, nodes)

    def _positioned(self, match: _Match, nodes: List[IRStatement]) -> bool:
        """Whether an opcode of the copy (not of its arguments) sits on the
        template's own lines."""
        span = match.template.span
        if span is None or self.positions is None:
            return False
        file, first, last = span
        arguments = {id(v) for v in match.env.values()}
        pending: List[Any] = list(nodes)
        while pending:
            node = pending.pop()
            if id(node) in arguments or not isinstance(node, IRStatement):
                continue
            for op in node.src_op_idxs:
                if op < len(self.positions):
                    ref = self.positions[op]
                    if ref.value == file and first <= ref.line <= last:
                        return True
            pending.extend(node.get_children())
        return False

    def _call(self, match: _Match) -> IRExpression:
        template = match.template
        code = self.func.code
        args = [match.env[i] for i in range(len(template.param_types))]
        fun = template.function
        if fun is None:
            assert template.expression is not None
            owner = destaticify(template.owner.name.resolve(code))
            return IRInlineCall(code, owner, template.name, args, template.expression.get_type())
        if template.instance:
            target = IRField(code, args[0], template.name, fun.type)
            return IRCall(code, IRCall.CallType.METHOD, target, args[1:])
        index = fIndex()
        index.value = fun.findex.value
        return IRCall(code, IRCall.CallType.FUNC, IRConst(code, IRConst.ConstType.FUN, idx=index), args)


def is_inline_template(code: Bytecode, func: Function) -> bool:
    """Whether class output should declare `func` as `inline`."""
    if getattr(_state, "depth", 0):
        return False  # building the index: nothing is known yet
    from .. import disasm

    # The std isn't recompiled from decompiled output: it declares its own.
    return func.findex.value in inline_index(code).by_findex and not disasm.is_std(code, func)

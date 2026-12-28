"""
Switch-statement pattern optimizers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional, Set, Tuple, cast

if TYPE_CHECKING:
    pass

from ...core import (
    Bytecode,
    Enum,
    Fun,
)
from ..ir import (
    IRStatement,
    IRBlock,
    IRLocal,
    IRAssign,
    IRCast,
    IRExpression,
    IRBoolExpr,
    IRConst,
    IRConditional,
    IRSwitch,
    IREnumIndex,
    IREnumField,
    IREnumPattern,
    IRReturn,
    IRWhileLoop,
    IRPrimitiveLoop,
    IRForEachLoop,
    IRIntRangeLoop,
)
from . import (
    TraversingIROptimizer,
    _int_const_value,
    _signed_i32,
    _stmt_lists_structurally_equal,
)


class IRIntSwitchOptimizer(TraversingIROptimizer):
    """
    Recover IRSwitch statements from lowered chains of integer equality/inequality
    conditionals. HashLink compiles sparse or negative integer switches as nested
    `if (x != c1) { if (x == c2) ... } else { ... }` patterns; this pass raises them
    back into a switch.
    """

    def visit_block(self, block: IRBlock) -> None:
        made_change = True
        while made_change:
            made_change = False
            new_statements: List[IRStatement] = []
            i = 0
            while i < len(block.statements):
                stmt = block.statements[i]
                switch = self._try_int_switch(stmt)
                if switch is not None:
                    new_statements.append(switch)
                    i += 1
                    made_change = True
                    continue
                new_statements.append(stmt)
                i += 1
            block.statements = new_statements
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)

    def _try_int_switch(self, stmt: IRStatement) -> Optional[IRSwitch]:
        if not isinstance(stmt, IRConditional):
            return None
        cases: Dict[IRConst, IRBlock] = {}
        default: Optional[IRBlock] = None
        local: Optional[IRLocal] = None
        current: Optional[IRStatement] = stmt
        chain: List[IRStatement] = []
        while isinstance(current, IRConditional):
            chain.append(current)
            cond = current.condition
            if not isinstance(cond, IRBoolExpr) or cond.op not in (
                IRBoolExpr.CompareType.EQ,
                IRBoolExpr.CompareType.NEQ,
            ):
                return None
            left, right = cond.left, cond.right
            if (
                isinstance(left, IRLocal)
                and isinstance(right, IRConst)
                and right.const_type == IRConst.ConstType.INT
            ):
                cand_local, cand_const = left, right
            elif (
                isinstance(right, IRLocal)
                and isinstance(left, IRConst)
                and left.const_type == IRConst.ConstType.INT
            ):
                cand_local, cand_const = right, left
            else:
                return None
            if local is None:
                local = cand_local
            elif local.name != cand_local.name:
                return None
            val = _int_const_value(cand_const)
            if val is None:
                return None
            val = _signed_i32(val)
            if cond.op == IRBoolExpr.CompareType.NEQ:
                rest = current.true_block
                case_body = current.false_block
            else:
                rest = current.false_block
                case_body = current.true_block
            case_const = IRConst(self.func.code, IRConst.ConstType.INT, value=val)
            if any(_int_const_value(k) == val for k in cases):
                return None
            cases[case_const] = case_body
            rest_stmts = rest.statements
            if len(rest_stmts) == 1 and isinstance(rest_stmts[0], IRConditional):
                current = rest_stmts[0]
                continue
            default = rest
            break
        if local is None or len(cases) < 2:
            return None
        if default is None:
            default = IRBlock(self.func.code)
        return IRSwitch(self.func.code, local, cases, default).adopt(*chain)


def conjuncts(expr: IRExpression) -> List[IRExpression]:
    """The operands of a chain of `&&`, in evaluation order."""
    if isinstance(expr, IRBoolExpr) and expr.op == IRBoolExpr.CompareType.AND:
        assert expr.left is not None and expr.right is not None
        return conjuncts(expr.left) + conjuncts(expr.right)
    return [expr]


def parse_enum_match(
    parts: List[IRExpression], code: Bytecode
) -> Optional[Tuple[IRLocal, IREnumPattern, int]]:
    """The constructor pattern a leading run of `parts` tests: `enumIndex(e) == K`, then payload
    comparisons with constants and nested constructor tests (`enumIndex(e.param1) == J`) in the
    order the pattern matcher emits them, all reading the payloads straight from the value.
    Returns the matched local, the pattern (literals as IRConst slots) and how many parts it took."""

    def sides(part: IRExpression) -> Optional[Tuple[IRExpression, IRConst]]:
        if not (isinstance(part, IRBoolExpr) and part.op == IRBoolExpr.CompareType.EQ):
            return None
        if isinstance(part.right, IRConst):
            return cast(IRExpression, part.left), part.right
        if isinstance(part.left, IRConst) and part.right is not None:
            return part.right, part.left
        return None

    def path(node: IRExpression) -> Optional[Tuple[object, ...]]:
        if isinstance(node, IRLocal):
            return ("local", node.name)
        if isinstance(node, IREnumField) and node.field_name.startswith("param"):
            parent = path(node.value)
            return None if parent is None else (*parent, int(node.field_name.removeprefix("param")))
        return None

    head = sides(parts[0])
    if head is None or not isinstance(head[0], IREnumIndex):
        return None
    value, index = head[0].value, _int_const_value(head[1])
    enum_def = value.get_type().definition
    if not isinstance(value, IRLocal) or not isinstance(enum_def, Enum) or index is None:
        return None
    if not 0 <= index < len(enum_def.constructs):
        return None
    root = IREnumPattern(code, value.type, index)
    nodes: Dict[Tuple[object, ...], IREnumPattern] = {("local", value.name): root}
    used = 1
    for part in parts[1:]:
        pair = sides(part)
        if pair is None:
            break
        read, const = pair
        if isinstance(read, IREnumIndex):
            # A nested constructor test: the payload read here is the next pattern.
            nested = read.value
            key = path(nested)
            nested_def = nested.get_type().definition
            nested_index = _int_const_value(const)
            if not (
                isinstance(nested, IREnumField)
                and key is not None
                and isinstance(nested_def, Enum)
                and nested_index is not None
                and 0 <= nested_index < len(nested_def.constructs)
                and key[:-1] in nodes
                and nested.constructor_index == nodes[key[:-1]].constructor_index
                and key[-1] not in nodes[key[:-1]].slots
            ):
                break
            child = IREnumPattern(code, nested.field_type_idx, nested_index)
            nodes[key[:-1]].slots[cast(int, key[-1])] = child
            nodes[key] = child
            used += 1
            continue
        if isinstance(read, IRCast):
            read = read.expr
        key = path(read)
        if not (
            isinstance(read, IREnumField)
            and key is not None
            and key[:-1] in nodes
            and read.constructor_index == nodes[key[:-1]].constructor_index
            and key[-1] not in nodes[key[:-1]].slots
            and const.const_type in (IRConst.ConstType.INT, IRConst.ConstType.FLOAT, IRConst.ConstType.STRING)
        ):
            break
        nodes[key[:-1]].slots[cast(int, key[-1])] = const
        used += 1
    return (value, root, used) if used > 1 or len(parts) == 1 else None


def _enum_read(node: IRStatement) -> Optional[IREnumField]:
    """The enum field a statement reads: `e.paramN`, or `dst = e.paramN` / `dst = cast(e.paramN)`."""
    expr = node
    if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
        expr = node.expr
        if isinstance(expr, IRCast):
            expr = expr.expr
    return expr if isinstance(expr, IREnumField) else None


def _mentions(node: IRStatement, names: Set[str]) -> bool:
    """Whether any local named in `names` appears anywhere under `node`."""
    if isinstance(node, IRLocal):
        return node.name in names
    return any(_mentions(child, names) for child in node.get_children())


def _read_cast(node: IRStatement) -> Optional[IRCast]:
    """The cast wrapping a field read assigned to a local, if any."""
    if isinstance(node, IRAssign) and isinstance(node.target, IRLocal) and isinstance(node.expr, IRCast):
        return node.expr
    return None


class IREnumSwitchOptimizer(TraversingIROptimizer):
    """
    Transform switches on enum indices into switches on the enum value itself,
    using enum constructor names for the cases.
    """

    TARGET_OPCODES = {"EnumIndex", "EnumField"}

    # Rewrites accumulate in a separate list. Until it replaces the block, all
    # candidates in this sweep see the same paths to tag definitions and blocks.
    _parents: Optional[Dict[int, List[int]]] = None

    def _is_parameter(self, local: IRLocal) -> bool:
        signature = self.func.func.type.resolve(self.func.code).definition
        return isinstance(signature, Fun) and any(local is p for p in self.func.locals[: len(signature.args)])

    def visit_block(self, block: IRBlock) -> None:
        made_change = True
        while made_change:
            made_change = False
            new_statements: List[IRStatement] = []
            i = 0
            while i < len(block.statements):
                stmt = block.statements[i]
                match = self._try_enum_tree(block.statements, i)
                if match is None:
                    match = self._try_enum_switch(block.statements, i)
                if match is None:
                    match = self._try_conjunction_switch(block.statements, i)
                if match is None:
                    match = self._try_singleton_region(block.statements, i)
                if match:
                    switch_stmt, consumed = match
                    new_statements.append(switch_stmt)
                    i += consumed
                    made_change = True
                    continue
                new_statements.append(stmt)
                i += 1
            block.statements = new_statements
            self._parents = None

    def _try_conjunction_switch(self, stmts: List[IRStatement], start: int) -> Optional[Tuple[IRSwitch, int]]:
        """`if (idx(e) == K && e.p0 == c && idx(e.p1) == J) A else B` is the one-case switch it was
        compiled from: `switch (e) { case K(c, J): A; default: B }`."""
        stmt = stmts[start]
        if not (isinstance(stmt, IRConditional) and isinstance(stmt.condition, IRBoolExpr)):
            return None
        parts = conjuncts(stmt.condition)
        parsed = parse_enum_match(parts, self.func.code)
        if parsed is None or len(parts) < 2 or parsed[2] != len(parts):
            return None
        value, root, _ = parsed
        body = stmt.true_block
        if not self._literal_patterns(body, stmt.false_block, value, root):
            self._bind_expression_reads(body, value, root)
        key = IRConst(
            self.func.code,
            IRConst.ConstType.GLOBAL_STRING,
            value=cast(Enum, value.get_type().definition)
            .constructs[root.constructor_index]
            .name.resolve(self.func.code),
        )
        switch = IRSwitch(self.func.code, value, {key: body}, stmt.false_block).adopt(stmt)
        switch.enum_patterns[key] = root
        return switch, 1

    def _try_enum_switch(self, stmts: List[IRStatement], start: int) -> Optional[Tuple[IRSwitch, int]]:
        if start >= len(stmts):
            return None
        stmt = stmts[start]
        if not isinstance(stmt, IRAssign) or not isinstance(stmt.target, IRLocal):
            return None
        if not isinstance(stmt.expr, IREnumIndex):
            return None
        idx_var = stmt.target
        enum_value = stmt.expr.value

        if start + 1 >= len(stmts):
            return None
        next_stmt = stmts[start + 1]
        if not isinstance(next_stmt, IRSwitch):
            return None
        if not isinstance(next_stmt.value, IRLocal) or next_stmt.value.name != idx_var.name:
            return None
        if not isinstance(enum_value, IRLocal):
            return None
        enum_type = enum_value.get_type()
        if not isinstance(enum_type.definition, Enum):
            return None
        if self._index_escapes(idx_var.name, {id(stmt)}, set(), {id(next_stmt)}):
            return None

        enum_def = enum_type.definition

        def constructor_case(case_val: IRConst) -> Optional[Tuple[IRConst, IREnumPattern]]:
            if not isinstance(case_val, IRConst) or case_val.const_type != IRConst.ConstType.INT:
                return None
            idx = int(case_val.value.value if hasattr(case_val.value, "value") else case_val.value)
            if not 0 <= idx < len(enum_def.constructs):
                return None
            # A fresh IRConst naming the constructor, rather than repurposing the index constant.
            name = IRConst(
                self.func.code,
                IRConst.ConstType.GLOBAL_STRING,
                value=enum_def.constructs[idx].name.resolve(self.func.code),
            )
            return name, IREnumPattern(self.func.code, enum_value.type, idx)

        patterns: Dict[IRConst, IREnumPattern] = {}
        new_cases: Dict[IRConst, IRBlock] = {}
        new_aliases: Dict[IRConst, List[IRConst]] = {}
        for case_val, case_block in next_stmt.cases.items():
            primary = constructor_case(case_val)
            if primary is None:
                return None
            new_case_val, pattern = primary
            alias_cases: List[Tuple[IRConst, IREnumPattern]] = []
            for alias in next_stmt.case_aliases.get(case_val, ()):
                alias_case = constructor_case(alias)
                if alias_case is None:
                    return None
                alias_cases.append(alias_case)
            body = IRBlock(self.func.code)
            statements = case_block.statements
            # Locals every enum read defines: no statement may write one of them while it is skipped over.
            read_targets = {
                node.target.name
                for node in statements
                if isinstance(node, IRAssign)
                and isinstance(node.target, IRLocal)
                and _enum_read(node) is not None
            }
            # Names a skipped statement must not read yet: the enum value and reads not reached so far.
            pending = read_targets | {enum_value.name}
            consumed: List[IRStatement] = []
            position = 0
            while position < len(statements):
                node = statements[position]
                field = _enum_read(node)
                if field is None or field.value != enum_value:
                    if (
                        isinstance(node, IRAssign)
                        and isinstance(node.target, IRLocal)
                        and node.target.name not in read_targets
                        and not _mentions(node.expr, pending)
                    ):
                        body.statements.append(node)
                        position += 1
                        continue
                    break
                slot = self._valid_field(field, pattern)
                if slot is None or slot in pattern.slots:
                    break
                if isinstance(node, IRAssign):
                    node_target = cast(IRLocal, node.target)
                    pending.discard(node_target.name)
                    if node_target == enum_value:
                        break
                    if (
                        _read_cast(node) is not None
                        or not self._private_block(case_block)
                        or self._mentions_outside(node_target.name, {id(case_block)})
                    ):
                        binding = self._fresh_binding(field)
                        pattern.slots[slot] = binding
                        body.statements.append(
                            IRAssign(self.func.code, node_target, self._field_value(node, binding)).adopt(
                                node
                            )
                        )
                    else:
                        pattern.slots[slot] = node_target
                consumed.append(node)
                position += 1
            body.statements.extend(statements[position:])
            body.adopt(case_block, *consumed)
            if alias_cases:
                # Field bindings belong to one constructor; a body shared by several
                # (`case A, B:`) can only be recovered when it binds none.
                if consumed:
                    return None
                new_aliases[new_case_val] = [alias_val for alias_val, _ in alias_cases]
                patterns.update(alias_cases)
            new_cases[new_case_val] = body
            patterns[new_case_val] = pattern

        for key, body in new_cases.items():
            self._bind_expression_reads(body, enum_value, patterns[key])
        new_switch = IRSwitch(self.func.code, enum_value, new_cases, next_stmt.default, new_aliases)
        new_switch.adopt(stmt, next_stmt)
        new_switch.enum_patterns = patterns
        return new_switch, 2

    def _index_escapes(
        self,
        name: str,
        definitions: Set[int],
        excluded: Set[int],
        dispatches: Optional[Set[int]] = None,
    ) -> bool:
        """Follow tag definitions through joins; a write on one arm kills only that arm."""
        # With no incoming tag, only paths to a definition can change the result.
        # Include every parent of a shared continuation, not just the first one.
        parents = self._parent_edges()
        paths = set(definitions)
        pending = list(definitions)
        while pending:
            for parent in parents.get(pending.pop(), ()):
                if parent not in paths:
                    paths.add(parent)
                    pending.append(parent)

        memo: Dict[Tuple[int, bool], Tuple[bool, bool]] = {}

        def visit(node: IRStatement, live: bool) -> Tuple[bool, bool]:
            if not live and id(node) not in paths:
                return False, False
            key = (id(node), live)
            if key in memo:
                return memo[key]
            if id(node) in definitions:
                return True, False
            if id(node) in excluded:
                return live, False
            if isinstance(node, IRLocal):
                return live, live and node.name == name
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
                _, read = visit(node.expr, live)
                return live and node.target.name != name, read
            if isinstance(node, IRBlock):
                read = False
                for child in node.statements:
                    live, child_read = visit(child, live)
                    read |= child_read
                result = live, read
            elif isinstance(node, IRConditional):
                _, read = visit(node.condition, live)
                left, left_read = visit(node.true_block, live)
                right, right_read = visit(node.false_block, live)
                result = left or right, read or left_read or right_read
            elif isinstance(node, IRSwitch):
                read = False if dispatches and id(node) in dispatches else visit(node.value, live)[1]
                branches = [visit(child, live) for child in [node.default, *node.cases.values()]]
                result = any(end for end, _ in branches), read or any(read for _, read in branches)
            elif isinstance(node, (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop)) and not live:
                # A tag defined in the body is still live at its end, so it flows around
                # the back edge; that only matters if the next iteration reads it before
                # redefining it (the condition or body read it when entered live).
                children = [visit(child, False) for child in node.get_children()]
                read = any(child_read for _, child_read in children)
                if any(end for end, _ in children):
                    read = read or any(visit(child, True)[1] for child in node.get_children())
                result = any(end for end, _ in children), read
            else:
                # Unknown control structures cannot propagate a new tag fact
                # past a backedge or exception boundary. Expression children
                # still observe the incoming state normally.
                children = [visit(child, live) for child in node.get_children()]
                result = live, any(read or end != live for end, read in children)
            memo[key] = result
            return result

        return visit(self.func.block, False)[1]

    def _parent_edges(self) -> Dict[int, List[int]]:
        if self._parents is None:
            parents: Dict[int, List[int]] = {}
            pending: List[IRStatement] = [self.func.block]
            while pending:
                node = pending.pop()
                for child in node.get_children():
                    if isinstance(child, (IRLocal, IRConst)):
                        continue
                    edges = parents.get(id(child))
                    if edges is None:
                        parents[id(child)] = [id(node)]
                        pending.append(child)
                    else:
                        edges.append(id(node))
            self._parents = parents
        return self._parents

    def _private_block(self, block: IRBlock) -> bool:
        return len(self._parent_edges().get(id(block), ())) == 1

    def _literal_patterns(
        self, body: IRBlock, default: IRBlock, value: IRLocal, pattern: IREnumPattern
    ) -> bool:
        """`case Bar(0): return true; default: return false`: a case that only returns whether the
        payloads equal constants, against a default that returns false, is a pattern of literals."""
        if len(body.statements) != 1 or len(default.statements) != 1:
            return False
        result, fallback = body.statements[0], default.statements[0]
        if not (
            isinstance(result, IRReturn)
            and isinstance(fallback, IRReturn)
            and isinstance(fallback.value, IRConst)
            and fallback.value.const_type == IRConst.ConstType.BOOL
            and fallback.value.value is False
            and isinstance(result.value, IRBoolExpr)
        ):
            return False
        tests: List[Tuple[int, IRConst]] = []

        def collect(expr: Optional[IRExpression]) -> bool:
            if not isinstance(expr, IRBoolExpr):
                return False
            if expr.op == IRBoolExpr.CompareType.AND:
                return collect(expr.left) and collect(expr.right)
            if expr.op != IRBoolExpr.CompareType.EQ:
                return False
            read, const = expr.left, expr.right
            if isinstance(read, IRConst):
                read, const = const, read
            if isinstance(read, IRCast):
                read = read.expr
            if not (
                isinstance(read, IREnumField)
                and read.value == value
                and isinstance(const, IRConst)
                and const.const_type
                in (IRConst.ConstType.INT, IRConst.ConstType.FLOAT, IRConst.ConstType.STRING)
            ):
                return False
            slot = self._valid_field(read, pattern)
            if slot is None or slot in pattern.slots or any(slot == s for s, _ in tests):
                return False
            tests.append((slot, const))
            return True

        if not collect(result.value):
            return False
        for slot, const in tests:
            pattern.slots[slot] = const
        result.value = IRConst(self.func.code, IRConst.ConstType.BOOL, value=True)
        return True

    def _bind_expression_reads(self, body: IRBlock, value: IRLocal, pattern: IREnumPattern) -> None:
        """Bind the payload reads left inside a case (`x == 0` on `e.param0`, not assigned to a
        local first) to pattern variables. A constructor's payload cannot change and the case only
        runs once the constructor matched, so reading it on entry is the same as reading it where
        it is used; the enum value itself must stay the one tested."""
        reads: List[IREnumField] = []
        seen: Set[int] = set()

        def visit(node: IRStatement) -> bool:
            if id(node) in seen:
                return True
            seen.add(id(node))
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal) and node.target == value:
                return False  # the value is reassigned: later reads are of another one
            if isinstance(node, IREnumField) and node.binding is None and node.value == value:
                reads.append(node)
            return all(visit(child) for child in node.get_children())

        if not visit(body):
            return
        for field in reads:
            slot = self._valid_field(field, pattern)
            if slot is None:
                continue
            existing = pattern.slots.get(slot)
            if existing is None:
                binding = self._fresh_binding(field)
                pattern.slots[slot] = binding
            elif isinstance(existing, IRLocal) and existing.is_enum_binding:
                binding = existing
            else:
                continue
            field.binding = binding

    def _fresh_binding(self, field: IREnumField) -> IRLocal:
        names = {local.name for local in self.func.all_locals}
        number = len(names)
        while f"enumParam{number}" in names:
            number += 1
        local = IRLocal(f"enumParam{number}", field.field_type_idx, self.func.code)
        local.is_enum_binding = True
        self.func.all_locals.append(local)
        return local

    def _field_value(self, node: IRStatement, binding: IRLocal) -> IRExpression:
        """The value a field binding stands for at `node`: the cast around the read, if any."""
        cast_node = _read_cast(node)
        if cast_node is None:
            return binding
        value = IRCast(self.func.code, cast_node.target_type_idx, binding)
        value.untyped = cast_node.untyped
        return value

    def _reads(self, statements: List[IRStatement], name: str, excluded: Set[int]) -> bool:
        """Conservative read scan; writes on one DAG edge cannot kill another."""
        seen: Set[int] = set()

        def visit(node: IRStatement) -> bool:
            if id(node) in seen or id(node) in excluded:
                return False
            seen.add(id(node))
            if isinstance(node, IRLocal):
                return node.name == name
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
                return visit(node.expr)
            return any(visit(child) for child in node.get_children())

        return any(visit(node) for node in statements)

    def _mentions_outside(self, name: str, excluded: Set[int]) -> bool:
        seen: Set[int] = set()

        def visit(node: IRStatement) -> bool:
            if id(node) in seen or id(node) in excluded:
                return False
            seen.add(id(node))
            if isinstance(node, IRLocal):
                return node.name == name
            return any(visit(child) for child in node.get_children())

        return visit(self.func.block)

    def _decision(self, statements: List[IRStatement], start: int):
        """A test of an enum value's constructor at `start`: `idx = enumIndex(v);
        if (idx == k)`, or the same with the index folded into the condition, in
        which case the assignment is None."""
        if start >= len(statements):
            return None
        assignment: Optional[IRAssign] = None
        conditional = statements[start]
        first = statements[start]
        if (
            isinstance(first, IRAssign)
            and isinstance(first.target, IRLocal)
            and isinstance(first.expr, IREnumIndex)
            and start + 1 < len(statements)
        ):
            assignment, conditional = first, statements[start + 1]
        if not isinstance(conditional, IRConditional):
            return None
        condition = conditional.condition
        if not isinstance(condition, IRBoolExpr) or condition.op not in (
            IRBoolExpr.CompareType.EQ,
            IRBoolExpr.CompareType.NEQ,
        ):
            return None
        left, right = condition.left, condition.right
        tested = assignment.target if assignment is not None else None
        if isinstance(right, (IRLocal, IREnumIndex)):
            left, right = right, left
        if not isinstance(right, IRConst):
            return None
        if assignment is not None and left != tested:
            return None
        index_expr = assignment.expr if assignment is not None else left
        if not isinstance(index_expr, IREnumIndex) or not isinstance(index_expr.value, IRLocal):
            return None
        index = _int_const_value(right)
        value = index_expr.value
        enum = value.get_type().definition
        if index is None or not isinstance(enum, Enum) or not 0 <= index < len(enum.constructs):
            return None
        success, failure = conditional.true_block, conditional.false_block
        if condition.op == IRBoolExpr.CompareType.NEQ:
            success, failure = failure, success
        return assignment, conditional, value, index, success, failure

    def _valid_field(self, field: IREnumField, pattern: IREnumPattern) -> Optional[int]:
        if field.constructor_index != pattern.constructor_index:
            return None
        if field.value.get_type() is not pattern.enum_type.resolve(self.func.code):
            return None
        if not field.field_name.startswith("param") or not field.field_name[5:].isdigit():
            return None
        slot = int(field.field_name[5:])
        enum = cast(Enum, pattern.enum_type.resolve(self.func.code).definition)
        params = enum.constructs[pattern.constructor_index].params
        if slot >= len(params) or params[slot].resolve(self.func.code) is not field.get_type():
            return None
        return slot

    def _try_enum_tree(self, statements: List[IRStatement], start: int) -> Optional[Tuple[IRSwitch, int]]:
        decision = self._decision(statements, start)
        if decision is None:
            return None
        assignment, conditional, value, index, success, default = decision
        root = IREnumPattern(self.func.code, value.type, index)
        facts = {value.name: root}
        # Extraction records remain ordered; materialize real destinations in
        # the successful case instead of shadowing function locals in patterns.
        fields: List[Tuple[IRStatement, IREnumField, IREnumPattern, int]] = []
        removed: List[IRStatement] = [conditional.condition]
        indices: List[str] = []
        if assignment is not None:
            removed.insert(0, assignment)
            indices.append(cast(IRLocal, assignment.target).name)
        intermediates: Set[str] = set()
        seen_destinations: Set[str] = set()
        seen_slots: Set[Tuple[int, int]] = set()
        current = success
        while True:
            if not self._private_block(current):
                return None
            position = 0
            while position < len(current.statements):
                node = current.statements[position]
                field = _enum_read(node)
                if field is None or not isinstance(field.value, IRLocal):
                    break
                pattern = facts.get(field.value.name)
                if pattern is None:
                    break
                slot = self._valid_field(field, pattern)
                if slot is None or (id(pattern), slot) in seen_slots:
                    return None
                seen_slots.add((id(pattern), slot))
                if isinstance(node, IRAssign):
                    if node.target.name in facts or node.target.name in seen_destinations:
                        return None
                    seen_destinations.add(node.target.name)
                fields.append((node, field, pattern, slot))
                removed.append(node)
                position += 1
            nested = self._decision(current.statements, position)
            if nested is None:
                body_statements = current.statements[position:]
                break
            nested_assign, nested_cond, nested_value, nested_index, nested_success, failure = nested
            test_length = 1 if nested_assign is None else 2
            if position + test_length != len(current.statements) or not _stmt_lists_structurally_equal(
                default.statements, failure.statements
            ):
                return None
            source = next(
                (
                    entry
                    for entry in reversed(fields)
                    if isinstance(entry[0], IRAssign) and entry[0].target == nested_value
                ),
                None,
            )
            if source is None:
                return None
            child = IREnumPattern(self.func.code, nested_value.type, nested_index)
            source[2].slots[source[3]] = child
            facts[nested_value.name] = child
            intermediates.add(nested_value.name)
            removed.append(nested_cond.condition)
            if nested_assign is not None:
                removed.append(nested_assign)
                indices.append(cast(IRLocal, nested_assign.target).name)
            current = nested_success
        excluded = {id(node) for node in removed}
        # Index locals can be reused, but their old tag value must not escape.
        for name in indices:
            definitions = {
                id(node)
                for node in removed
                if isinstance(node, IRAssign)
                and isinstance(node.target, IRLocal)
                and node.target.name == name
                and isinstance(node.expr, IREnumIndex)
            }
            if self._index_escapes(name, definitions, excluded):
                return None
        for name in intermediates:
            if self._mentions_outside(name, excluded):
                return None
        # An extraction before a nested check was observable on that check's
        # failure edge. Never defer a destination that is live on such an edge.
        final_ids = {id(node) for node in current.statements}
        for node, field, pattern, slot in fields:
            if isinstance(node, IRAssign) and id(node) not in final_ids:
                node_target = cast(IRLocal, node.target)
                if node_target.name not in intermediates and self._mentions_outside(
                    node_target.name, excluded | {id(current)}
                ):
                    return None
        bindings: List[IRStatement] = []
        for node, field, pattern, slot in fields:
            if isinstance(pattern.slots.get(slot), IREnumPattern):
                continue
            if isinstance(node, IRAssign):
                node_target = cast(IRLocal, node.target)
                if (
                    _read_cast(node) is None
                    and self._private_block(current)
                    and not self._mentions_outside(node_target.name, excluded | {id(current)})
                ):
                    # The destination exists solely inside this successful case.
                    # Binding it directly cannot shadow an outer live value.
                    pattern.slots[slot] = node_target
                else:
                    binding = self._fresh_binding(field)
                    pattern.slots[slot] = binding
                    bindings.append(
                        IRAssign(self.func.code, node_target, self._field_value(node, binding)).adopt(node)
                    )
        body = IRBlock(self.func.code)
        body.statements = bindings + body_statements
        key = IRConst(
            self.func.code,
            IRConst.ConstType.GLOBAL_STRING,
            value=cast(Enum, value.get_type().definition).constructs[index].name.resolve(self.func.code),
        )
        if not self._literal_patterns(body, default, value, root):
            self._bind_expression_reads(body, value, root)
        switch = IRSwitch(self.func.code, value, {key: body}, default).adopt(*removed)
        switch.enum_patterns[key] = root
        return switch, 1 if assignment is None else 2

    def _try_singleton_region(
        self, statements: List[IRStatement], start: int
    ) -> Optional[Tuple[IRSwitch, int]]:
        fields: List[Tuple[IRStatement, IREnumField, int]] = []
        value: Optional[IRLocal] = None
        pattern: Optional[IREnumPattern] = None
        destinations: Set[str] = set()
        for position in range(start, len(statements)):
            node = statements[position]
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
                field = node.expr
            elif isinstance(node, IRReturn):
                field = node.value
            else:
                break
            if not isinstance(field, IREnumField) or not isinstance(field.value, IRLocal):
                break
            enum = field.value.get_type().definition
            # Anonymous singleton enums are HL's closure environments. Do not
            # infer constructor facts for arbitrary unguarded enum reads.
            if not isinstance(enum, Enum) or enum.name.value != 0 or len(enum.constructs) != 1:
                break
            # A closure's context parameter must stay a plain field read: the closure
            # renderer inlines a single-read lambda only while its body is that read.
            if self._is_parameter(field.value):
                break
            if value is None:
                value = field.value
                pattern = IREnumPattern(self.func.code, value.type, 0)
            if field.value != value or pattern is None:
                break
            slot = self._valid_field(field, pattern)
            if slot is None:
                break
            if isinstance(node, IRAssign):
                node_target = cast(IRLocal, node.target)
                if node_target.name == value.name or node_target.name in destinations:
                    break
                destinations.add(node_target.name)
            fields.append((node, field, slot))
            if isinstance(node, IRReturn):
                break
        if not fields or pattern is None or value is None:
            return None
        body = IRBlock(self.func.code)
        for node, field, slot in fields:
            binding = pattern.slots.get(slot)
            if binding is None:
                binding = self._fresh_binding(field)
                pattern.slots[slot] = binding
            assert isinstance(binding, IRLocal)
            body.statements.append(
                IRAssign(self.func.code, node.target, binding).adopt(node)
                if isinstance(node, IRAssign)
                else IRReturn(self.func.code, binding).adopt(node)
            )
        enum = cast(Enum, value.get_type().definition)
        key = IRConst(
            self.func.code,
            IRConst.ConstType.GLOBAL_STRING,
            value=enum.constructs[0].name.resolve(self.func.code),
        )
        switch = IRSwitch(self.func.code, value, {key: body}, IRBlock(self.func.code))
        switch.enum_patterns[key] = pattern
        switch.adopt(*(node for node, _, _ in fields))
        return switch, len(fields)

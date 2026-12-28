"""Recover array element access, traversal inputs and allocation staging from paired instructions.

Every rule is gated by a difference between the original and rebuilt instruction
lists and rewrites one generated source shape. The result is only a candidate:
accept it after recompilation and strict verification.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_REG = r"r\d+"
# A local read: not a field access, but still a range end as in `0...count`.
_LOCAL = r"(?<!\w)(?<![^.]\.)"


def _count(ops: Sequence[str], pattern: str) -> int:
    """Number of instruction windows matching a newline-joined pattern."""
    return len(re.findall(rf"(?m)^(?={pattern})", "\n".join(ops)))


def _more(orig: Sequence[str], rebuilt: Sequence[str], pattern: str) -> bool:
    return _count(orig, pattern) > _count(rebuilt, pattern)


def _uses(src: str, name: str) -> int:
    return len(re.findall(rf"{_LOCAL}{name}(?!\w)", src))


def _typed(name: str, ref: str) -> str:
    """A generated local declared with its value, or declared and then assigned."""
    return rf"var {name}: [^\n=]+?(?:;\n +{ref})? = "


# --- element access -----------------------------------------------------------

_PICK = re.compile(
    rf"^(?P<i> +){_typed(f'(?P<a>{_ID})', '(?P=a)')}(?:cast )?(?P<arr>{_PATH});\n"
    rf"(?: +{_typed(f'(?P<b>{_ID})', '(?P=b)')}(?:cast )?(?P=arr);\n)?"
    rf" +{_typed(f'(?P<r>{_ID})', '(?P=r)')}Std\.random\((?P=arr)\.length\);\n"
    rf"(?P<head>[^\n]*?)(?<![\w.])(?P=a)\[(?P=r)\]",
    re.M,
)


def element_picks(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Index the concrete array directly instead of through erased array locals."""
    if not _more(orig, rebuilt, r"JULt\. "):
        return src

    def pick(m: re.Match[str]) -> str:
        names = [m["a"], m["r"]] + ([m["b"]] if m["b"] else [])
        rest = src[m.end() :]
        if any(_uses(rest, name) for name in names):
            return m[0]
        indent = m["i"]
        return f"{indent}{m['head'].lstrip()}{m['arr']}[Std.random({m['arr']}.length)]"

    return _PICK.sub(pick, src)


_RECEIVER = re.compile(
    rf"^ +var (?P<a>{_ID}): [^\n=]+ = (?P<av>this\.{_ID});\n"
    rf" +var (?P<b>{_ID}): [^\n=]+ = (?P<bv>this\.{_ID});\n"
    rf"(?P<head>[^\n]*?)(?<![\w.])(?P=a)\.(?P<m>{_ID})\((?P=b), ",
    re.M,
)


def receiver_inputs(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Null-check a field receiver before its field argument is loaded."""
    if not _more(orig, rebuilt, rf"GetThis\. ({_REG})\. \d+\nNullCheck\. \1\nGetThis\. "):
        return src

    def inline(m: re.Match[str]) -> str:
        if any(_uses(src[m.end() :], name) for name in (m["a"], m["b"])):
            return m[0]
        return f"{m['head']}{m['av']}.{m['m']}({m['bv']}, "

    return _RECEIVER.sub(inline, src)


# --- evaluation order ---------------------------------------------------------

_RANDOM_TERM = re.compile(
    rf"^ +var (?P<v>{_ID}): Float(?:;\n +(?P=v))? = (?P<draw>Math\.random\(\) \* [\d.]+);\n"
    rf"(?P<head> +[^\n]*?= )(?P<base>-?\d+\.\d+ \+ )(?P=v);$",
    re.M,
)
_CONSTANT_DRAW = rf"Float\. {_REG}\. [^\n]+\nCall0\. {_REG}\. \$Math\.random$"


def constant_first(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """The constant of `c + random * k` is loaded before the draw."""
    if not _more(orig, rebuilt, _CONSTANT_DRAW):
        return src
    return _RANDOM_TERM.sub(
        lambda m: m[0] if _uses(src[m.end() :], m["v"]) else f"{m['head']}{m['base']}{m['draw']};", src
    )


def reused_sums(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """A sum already held in a local is not computed again by its sign test."""
    if not _more(rebuilt, orig, r"Add\. "):
        return src
    for m in list(re.finditer(rf"var (?P<t>{_ID}): Float(?:;\n +(?P=t))? = (?P<sum>{_ID} \+ {_ID});", src)):
        src = src.replace(f"({m['sum']} > 0.0 ? {m['t']} + 0.5", f"({m['t']} > 0.0 ? {m['t']} + 0.5")
    return src


def reloaded_receiver(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """A field receiver and the same field in its arguments are both loaded first."""
    if not _more(orig, rebuilt, rf"Field\. {_REG}\. ({_REG})\. (\d+)\nField\. {_REG}\. \1\. \2\nFloat\. "):
        return src
    m = re.search(
        rf"^(?P<i> +)var (?P<x>{_ID}): (?P<t>[\w.]+) = (?P<path>{_ID}\.{_ID});\n"
        rf" +(?P=x)\.{_ID}\([^\n]*(?P<read> \* (?P=path)\.{_ID})[^\n]*;$",
        src,
        re.M,
    )
    if not m:
        return src
    copy = f"{m['x']}Reload"
    field = m["read"].rsplit(".", 1)[1]
    call = m[0].split("\n", 1)[1].replace(m["read"], f" * {copy}.{field}")
    decl = m[0].split("\n", 1)[0]
    return src[: m.start()] + f"{decl}\n{m['i']}var {copy}: {m['t']} = {m['path']};\n{call}" + src[m.end() :]


_COMPARATOR = re.compile(
    rf"^ +var (?P<list>{_ID}): [^\n]+ = cast (?P<field>this\.{_ID});\n"
    rf"(?P<i> +)if \(\((?P<fn>[^\n]+)\) == null\) \{{\n +(?P<v>{_ID}) = null;\n +\}} else \{{\n"
    rf" +(?P=v) = (?P=fn);\n +\}}\n +(?P=list)\.sort\((?P=v)\);$",
    re.M,
)


def comparators(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Pass a comparator directly so the receiver is checked before it is built."""
    if not _more(orig, rebuilt, rf"NullCheck\. {_REG}\nStaticClosure\. "):
        return src
    for m in list(_COMPARATOR.finditer(src))[::-1]:
        if _uses(src, m["list"]) != 2 or _uses(src, m["v"]) != 4:
            continue
        src = src[: m.start()] + f"{m['i']}{m['field']}.sort({m['fn']});" + src[m.end() :]
        src = re.sub(rf"^ +var {m['v']}: \(\(Dynamic, Dynamic\) -> Int\);\n", "", src, flags=re.M)
    return src


def branch_polarity(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Test the accepted values first, as the original conditional jumps do."""
    if not _more(orig, rebuilt, r"JNotEq\. "):
        return src
    test = rf"(?P<x>{_PATH}(?: % \d+)?) != (?P<a>\d+) && (?P<y>{_PATH}) != (?P<b>\d+)"

    def positive(m: re.Match[str]) -> str:
        return f"{m['x']} == {m['a']} || {m['y']} == {m['b']}"

    src = re.sub(
        rf"^(?P<i> +)if \({test}\) \{{\n(?P<none>(?P=i) +{_ID} = \d+;\n)(?P=i)\}} else \{{\n"
        rf"(?P<body>(?:(?P=i) +[^\n]*\n)+?)(?P=i)\}}$",
        lambda m: f"{m['i']}if ({positive(m)}) {{\n{m['body']}{m['i']}}} else {{\n{m['none']}{m['i']}}}",
        src,
        flags=re.M,
    )
    return re.sub(
        rf"\({test} \? (?P<no>[\w.]+) : (?P<yes>[^():?]+)\)",
        lambda m: f"({positive(m)} ? {m['yes']} : {m['no']})",
        src,
    )


# --- staged and dead generated locals -----------------------------------------


def dead_loads(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Drop unused field copies, then fold an alias that had one remaining use."""
    if len(rebuilt) <= len(orig) and not _more(rebuilt, orig, r"Field\. |GetThis\. "):
        return src
    decl = re.compile(
        rf"^ +var (?P<v>{_ID}): [^\n=]+(?:;\n +(?P=v))? = (?P<path>{_ID}(?:\.{_ID})+);\n",
        re.M,
    )
    loads = list(decl.finditer(src))
    if not loads:
        return src
    uses = Counter(re.findall(rf"{_LOCAL}{_ID}", src))
    # A split declaration names the local twice before anything reads it.
    own = [2 if m[0].count(";\n") == 2 else 1 for m in loads]
    dead: set[int] = set()
    found = True
    while found:
        found = False
        for i, m in enumerate(loads):
            if i not in dead and uses[m["v"]] == own[i]:
                dead.add(i)
                uses[m["path"].split(".", 1)[0]] -= 1
                found = True
    pieces = []
    end = 0
    for i, m in enumerate(loads):
        if i in dead:
            pieces.append(src[end : m.start()])
            end = m.end()
    src = "".join([*pieces, src[end:]])
    for m in list(decl.finditer(src))[::-1]:
        if m[0].count(";\n") != 2 or uses[m["v"]] != 3 or not m["path"].startswith("this."):
            continue
        stop = src.find(";\n", m.end())
        if re.fullmatch(rf" +var {_ID}: [^\n=]+", src[m.end() : stop]):
            stop = src.find(";\n", stop + 2)
        statement = src[m.end() : stop]
        if _uses(statement, m["v"]) == 1:
            folded = re.sub(rf"{_LOCAL}{m['v']}(?!\w)", m["path"], statement)
            src = src[: m.start()] + folded + src[stop:]
    return src


def staged_stores(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Fold literal, constructor and index temporaries into their array store."""
    if list(orig) == list(rebuilt):
        return src
    src = re.sub(
        rf"^(?P<i> +)var (?P<a>{_ID}): (?P<t>Array<Array<[^\n;]+>>);\n +(?P=a) = cast (?P<field>this\.{_ID});\n"
        rf" +var (?P<v>{_ID}): [^\n;]+;\n +(?P=v) = (?P<lit>\(\[\] : [^\n;]+\));\n"
        rf" +(?P=a)\[(?P<k>{_ID})\] = (?P=v);$",
        r"\g<i>\g<field>[\g<k>] = \g<lit>;",
        src,
        flags=re.M,
    )
    src = re.sub(
        rf"^ +var (?P<v>{_ID}): [^\n;]+;\n +(?P=v) = (?P<lit>\(\[\] : [^\n;]+\));\n"
        rf"(?P<i> +)(?P<a>{_ID}\[{_ID}\]) = (?P=v);$",
        r"\g<i>\g<a> = \g<lit>;",
        src,
        flags=re.M,
    )
    return re.sub(
        rf"^(?P<i> +)var (?P<t>{_ID}): Int;\n +(?P=t) = (?P<n>{_ID});\n +(?P=n)\+\+;\n"
        rf" +var (?P<e>{_ID}): [^\n;]+;\n +(?P=e) = (?P<new>new [^\n;]+);\n +(?P<a>{_ID})\[(?P=t)\] = (?P=e);$",
        r"\g<i>\g<a>[\g<n>++] = \g<new>;",
        src,
        flags=re.M,
    )


def erased_results(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Keep the element type of a returned or received array instead of converting it."""
    if not _more(rebuilt, orig, r"SafeCast\. "):
        return src
    head = re.match(rf"[^\n]*?function (?P<name>{_ID})\([^\n]*?\): (?P<t>Array<Dynamic>) \{{", src)
    returned = re.search(rf"^ +return (?P<v>{_ID});\n\s*}}\s*$", src, re.M)
    if head and returned:
        local = re.search(rf"var {returned['v']}: (Array<(?!Dynamic>)[^\n=;]+>)(?: =|;)", src)
        if local:
            src = src[: head.start("t")] + local[1] + src[head.end("t") :]
    return re.sub(rf"(var {_ID}: Array<{_ID}> = )cast (this\.{_ID}\(\);)", r"\1\2", src)


def grid_updates(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Write `grid[x][y] = value` with the row read and checked before the value."""
    if not _more(orig, rebuilt, rf"SafeCast\. ({_REG})\. {_REG}\nNullCheck\. \1\nCall"):
        return src
    store = re.compile(
        rf"^(?P<i> +)var (?P<row>{_ID}): Array<[^\n;]+>;\n +(?P=row) = (?P<grid>this\.{_ID})\[(?P<x>{_ID})\];\n"
        rf" +var (?P<v>{_ID}): (?P<t>[^\n]+);\n +(?P=v) = (?P<call>this\.{_ID}\([^\n;]*\));\n"
        rf" +(?P=row)\[(?P<y>{_ID})\] = (?P=v);$",
        re.M,
    )
    first = store.search(src)
    if not first:
        return src
    src = store.sub(r"\g<i>\g<grid>[\g<x>][\g<y>] = \g<call>;", src)
    head = re.match(r"[^\n]*?\): (?P<t>Array<Dynamic>) \{", src)
    if head and f"return {first['grid']};" in src:
        src = src[: head.start("t")] + f"Array<Array<{first['t']}>>" + src[head.end("t") :]
        src = src.replace(f"return {first['grid']};", f"return cast {first['grid']};")
    return src


def clamped_bounds(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Restore the inline lower-zero clamp whose result feeds a loop bound."""
    if not _more(rebuilt, orig, rf"Int\. ({_REG})\. 0\nMov\. {_REG}\. \1$"):
        return src
    clamp = re.compile(
        rf"^(?P<i> +){_typed(f'(?P<v>{_ID})', '(?P=v)')}(?P<value>[^\n;]+);\n"
        rf" +{_typed(f'(?P<m>{_ID})', '(?P=m)')}(?P<max>[^\n;]+);\n"
        rf" +var (?P<r>{_ID}): Int;\n"
        rf" +if \((?P=v) < 0\) \{{\n +(?P=r) = 0;\n +\}} else \{{\n"
        rf" +if \((?P=m) < (?P=v)\) \{{\n +(?P=r) = (?P=m);\n +\}} else \{{\n +(?P=r) = (?P=v);\n"
        rf" +\}}\n +\}}$",
        re.M,
    )
    if not clamp.search(src):
        return src
    src = clamp.sub(r"\g<i>var \g<r>: Int = boundInput(\g<value>, \g<max>);", src)
    # Loop over the two results themselves; bound locals would be copied again.
    src = re.sub(
        rf"^ +var (?P<lo>{_ID}): Int = (?P<first>boundInput\([^\n]*\));\n"
        rf" +var (?P<hi>{_ID}): Int = (?P<second>boundInput\([^\n]*\));\n"
        rf"(?P<head> +for \({_ID} in )(?P=lo)\.\.\.(?P=hi)\)",
        r"\g<head>\g<first>...\g<second>)",
        src,
        flags=re.M,
    )
    body = src.index("{\n") + 2
    helper = (
        "        inline function boundInput(v: Int, max: Int): Int {\n"
        "            return v < 0 ? 0 : (max < v ? max : v);\n"
        "        }\n"
    )
    return src[:body] + helper + src[body:]


def nullable_branches(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Give each arm of a nullable selection its own assignment."""
    if not _more(orig, rebuilt, rf"Null\. {_REG}\nMov\. "):
        return src
    return re.sub(
        rf"^(?P<i> +)var (?P<v>{_ID}): (?P<t>Null<\w+>) = \((?P<x>{_ID}) < 0 \? null : (?P=x)\);",
        r"\g<i>var \g<v>: \g<t>;\n\g<i>if (\g<x> < 0) {\n\g<i>    \g<v> = null;\n"
        r"\g<i>} else {\n\g<i>    \g<v> = \g<x>;\n\g<i>}",
        src,
        flags=re.M,
    )


_DYNAMIC_BUILD = re.compile(
    rf"^(?P<i> +)var (?P<a>{_ID}): hl\.NativeArray<Dynamic> = new hl\.NativeArray<Dynamic>\((?P<n>\d+)\);\n"
    rf"(?P<fill>(?:(?: +var {_ID}: [^\n=]+ = [^\n]+;\n)? +(?P=a)\[\d+\] = [^\n]+;\n)+)"
    rf"(?P<head> +[^\n]*?)cast hl\.types\.ArrayDyn\.alloc\(\(@:privateAccess \(cast cast hl\.types\.ArrayObj\.alloc"
    rf"\((?P=a)\) : hl\.types\.ArrayDyn\)\.array\), true\)",
    re.M,
)


def dynamic_literals(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Rebuild an `Array<Dynamic>` literal from its native-array staging."""
    if not _more(rebuilt, orig, r"SafeCast\. "):
        return src

    def literal(m: re.Match[str]) -> str:
        values: dict[str, str] = {}
        items: dict[int, str] = {}
        for line in m["fill"].splitlines():
            local = re.fullmatch(rf" +var ({_ID}): (Null<\w+>) = \((.+)\);", line)
            if local:
                values[local[1]] = f"({local[3]} : {local[2]})"
                continue
            slot = re.fullmatch(rf" +{m['a']}\[(\d+)\] = (.+);", line)
            if not slot:
                return m[0]
            items[int(slot[1])] = values.get(slot[2], slot[2])
        if sorted(items) != list(range(int(m["n"]))):
            return m[0]
        return f"{m['head']}([{', '.join(items[i] for i in range(len(items)))}] : Array<Dynamic>)"

    return _DYNAMIC_BUILD.sub(literal, src)


# --- traversal ----------------------------------------------------------------

_LIST_WALK = re.compile(
    rf"^(?P<i> +)var (?P<n>{_ID}): Dynamic;\n +(?P=n) = \(@:privateAccess (?P<list>[\w.]+)\.h\);\n"
    rf" +while \((?P=n) != null\) \{{\n +var (?P<item>{_ID}): Dynamic;\n +(?P=item) = (?P=n)\.item;\n"
    rf" +var (?P<v>{_ID}): [\w.]+;\n +(?P=v) = (?P=n)\.item;\n +var (?P<next>{_ID}): Dynamic;\n"
    rf" +(?P=next) = (?P=n)\.next;\n +(?P=n) = (?P=n)\.next;\n",
    re.M,
)


def list_walks(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Iterate a `haxe.ds.List` instead of its erased nodes."""
    if not _more(rebuilt, orig, r"DynGet\. "):
        return src
    return _LIST_WALK.sub(r"\g<i>for (\g<v> in \g<list>) {\n", src)


def counted_maps(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Read a counter through its typed map and stage it before the update receiver."""
    if not _more(orig, rebuilt, rf"UnsafeCast\. {_REG}\. {_REG}\nSafeCast\. "):
        return src
    return re.sub(
        rf"^(?P<i> +)(?P<map>this\.{_ID})\.set\((?P<k>{_ID}), \(cast\((?P=map)\.get\((?P=k)\), Int\) : Int\)"
        rf" (?P<op>[+-] \d+)\);$",
        r"\g<i>var \g<k>Count: Int = (cast \g<map> : haxe.Constraints.IMap<String, Int>).get(\g<k>) \g<op>;"
        r"\n\g<i>\g<map>.set(\g<k>, \g<k>Count);",
        src,
        flags=re.M,
    )


def record_elements(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Type an erased array parameter from the record field its elements fill."""
    if not _more(orig, rebuilt, r"JULt\. "):
        return src
    head = src.split("\n", 1)[0]
    for m in re.finditer(rf"({_ID}): (Array<Dynamic>)(?=[,)])", head):
        name = m[1]
        stored = re.search(rf"\b({_ID}): {name}\[{_ID}\]", src)
        if not stored:
            continue
        typed = re.search(rf"var {stored[1]}: ([\w.]+);", src)
        if typed and typed[1] != "Dynamic":
            return src[: m.start(2)] + f"Array<{typed[1]}>" + src[m.end(2) :]
    return src


def copied_traversals(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Iterate a once-loaded copy of an array the method reassigns or a closure reads."""
    if not _more(orig, rebuilt, r"(?:Mov|EnumField)\. [^\n]+\nLabel$"):
        return src
    closure = re.search(r"-> \{|function ?\([^\n]*\{", src)
    for v in re.findall(rf"^ +var ({_ID}): [^\n]*Array<[^\n]+ = ", src, re.M):
        captured = closure is not None and _uses(src[closure.start() :], v)
        if not captured and not re.search(rf"^ +{v} = ", src, re.M):
            continue
        src = re.sub(
            rf"^(?P<i> +)for \((?P<x>{_ID}) in {v}\) \{{$",
            rf"\g<i>var \g<x>Source = {v};\n\g<i>for (\g<x> in \g<x>Source) {{",
            src,
            flags=re.M,
        )
    return src


def tagged_elements(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Give dynamic database entries the record type their field read requires."""
    if not _more(rebuilt, orig, rf"Call2\. {_REG}\. _DynElem\.\$DynElem_Impl_\.get\."):
        return src
    for m in re.finditer(rf"for \((?P<v>{_ID}) in {_ID}\.(?P<list>{_ID})\)", src):
        fields = sorted(set(re.findall(rf'(?<![\w.]){m["v"]}\.({_ID}) == "', src)))
        if fields:
            record = " ".join(f"var {name}: String;" for name in fields)
            src = src.replace(f"var {m['list']}: Array<DynElem>;", f"var {m['list']}: Array<{{ {record} }}>;")
    return src


# --- abstract attachment maps and erased containers ----------------------------


def typed_map_writes(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Store through the same typed map view the lookup already uses."""
    if list(orig) == list(rebuilt):
        return src
    view = re.search(rf"\(cast this : haxe\.ds\.IntMap<(?P<t>[^\n]+?)>\)\.get\((?P<k>{_ID})\)", src)
    if not view:
        view = re.search(rf"var {_ID}: (?P<t>(?:std\.)?Array<[^\n]+>) = cast this\.get\((?P<k>{_ID})\);", src)
    if not view:
        return src
    typed = f"(cast this : haxe.ds.IntMap<{view['t']}>)"
    src = src.replace(f"cast this.get({view['k']})", f"{typed}.get({view['k']})")
    return src.replace(f"this.set({view['k']}, ", f"{typed}.set({view['k']}, ")


def checked_keys(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Restore the checked cast of a parameter copied for structural equality."""
    if not _more(orig, rebuilt, rf"SafeCast\. {_REG}\. r1$"):
        return src
    param = re.match(rf"[^\n]*?function {_ID}\((?P<p>{_ID}): (?P<t>[\w.]+)[,)]", src)
    if not param:
        return src
    return re.sub(
        rf"(var (?P<v>{_ID}): {re.escape(param['t'])};\n +(?P=v) = ){param['p']};",
        rf"\g<1>cast({param['p']}, {param['t']});",
        src,
    )


def map_elements(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Treat a map of erased arrays as arrays of the class picked from it."""
    if not _more(rebuilt, orig, r"Call2\. r\d+\. hl\.types\.ArrayDyn\.push\."):
        return src
    pick = re.search(
        rf"(?P<v>{_ID}) = this\.rng\.arrayPick\(\(cast (?P<map>this\.{_ID})\.get\((?P<k>{_ID})\) : Array<Dynamic>\)\);",
        src,
    )
    if not pick:
        return src
    typed = re.search(rf"var {pick['v']}: ([\w.]+);", src)
    if not typed:
        return src
    get = f"(cast {pick['map']} : haxe.ds.IntMap<Array<{typed[1]}>>).get({pick['k']})"
    plain = f"{pick['map']}.get({pick['k']})"
    src = src.replace(f"arrayPick((cast {plain} : Array<Dynamic>))", f"arrayPick({get})")
    src = src.replace(f"({plain} : Array<Dynamic>)", get)
    return src.replace(f"if ({plain} != null)", f"if ({get} != null)")


def generic_picks(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """A generic array result passes through a nullable before its `Int` use."""
    if not _more(orig, rebuilt, rf"Call2\. ({_REG})\. [\w.]+\.arraySplice\.[^\n]+\nUnsafeCast\. {_REG}\. \1"):
        return src
    return re.sub(
        rf"cast\((this\.rng\.arraySplice\(\(cast this\.{_ID} : Array<Dynamic>\)\)), Int\)",
        r"(\1 : Null<Int>)",
        src,
    )


def chained_results(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Check a call result as receiver before its argument is selected."""
    if list(orig) == list(rebuilt):
        return src
    return re.sub(
        rf"^(?P<i> +)var (?P<a>{_ID}): [\w.]+;\n +(?P=a) = (?P<call>{_ID}\.{_ID}\([^\n;]*\));\n"
        rf" +var (?P<v>{_ID}): [\w.]+ = (?P<value>[^\n;]+);\n +(?P=a)\.(?P<m>{_ID})\((?P=v)\);$",
        lambda m: m[0]
        if _uses(src, m["a"]) != 3 or _uses(src, m["v"]) != 2
        else f"{m['i']}{m['call']}.{m['m']}({m['value']});",
        src,
        flags=re.M,
    )


# --- sprite factory inputs ----------------------------------------------------


def layer_parents(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """The factory parent is an `h2d.Object`, so attachment dispatches virtually."""
    pattern = rf"Call2\. {_REG}\. h2d\.Layers\.addChild\."
    if not _more(rebuilt, orig, pattern):
        return src
    for name in set(re.findall(rf"if \(({_ID}) != null\) \{{\n +\1\.addChild\(", src)):
        src = re.sub(rf"(var {name}: )h2d\.Layers(?=;| = )", r"\1h2d.Object<Dynamic>", src)
    return src


def early_sprite_options(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Declare the omitted `smooth` value where the factory arguments are bound."""
    if not _more(rebuilt, orig, rf"Null\. ({_REG})\nJNull\. \1\."):
        return src
    for m in list(re.finditer(rf"^ +var ({_ID}): Null<Bool> = null;\n", src, re.M)):
        line, name = m[0], m[1]
        at = src.find(line)
        parents = list(re.finditer(rf"^ +(?:var )?{_ID}(?:: h2d\.[\w<>]+)? = this\.root;\n", src[:at], re.M))
        if parents and f"if ({name} != null)" in src[at:]:
            start = parents[-1].start()
            indent = parents[-1][0][: len(parents[-1][0]) - len(parents[-1][0].lstrip())]
            src = src[:start] + indent + line.lstrip() + src[start:at] + src[at + len(line) :]
    return src


def stored_products(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Check the object being stored into before its factors are evaluated."""
    if not _more(orig, rebuilt, rf"CallN\. ({_REG})\. [^\n]+\nNullCheck\. \1\nFloat\. "):
        return src
    return re.sub(
        rf"^(?P<i> +)var (?P<a>{_ID}): Float;\n +(?P=a) = (?P<first>[^\n;]+);\n"
        rf" +var (?P<b>{_ID}): Float;\n +(?P=b) = (?P<second>[^\n;]+);\n"
        rf" +(?P<target>(?:{_ID}\.{_ID} = )+)(?P=a) \* (?P=b) \* (?P<last>{_ID});$",
        lambda m: m[0]
        if _uses(src, m["a"]) != 3 or _uses(src, m["b"]) != 3
        else f"{m['i']}{m['target']}({m['first']}) * ({m['second']}) * {m['last']};",
        src,
        flags=re.M,
    )


def direct_setters(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Invalidate the position before the coordinate operands are read."""
    if not _more(orig, rebuilt, rf"Bool\. ({_REG})\. True\nSetField\. {_REG}\. \d+\. \1\nField\. "):
        return src
    return re.sub(
        rf"^(?P<i> +)var (?P<v>{_ID}): Int;\n +(?P=v) = (?P<value>[^\n;]+);\n +(?P<obj>{_ID}\.[xy]) = (?P=v);$",
        lambda m: m[0] if _uses(src, m["v"]) != 3 else f"{m['i']}{m['obj']} = {m['value']};",
        src,
        flags=re.M,
    )


def random_frames(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Apply the frame picker straight to the looked-up group length."""
    if not _more(orig, rebuilt, rf"JNotNull\. {_REG}\. 2\nStaticClosure\. {_REG}\. \$Std\.random"):
        return src
    return re.sub(
        rf"^ +var (?P<g>{_ID}): [^\n;]+;\n +(?P=g) = (?P<lib>{_ID})\.groups;\n"
        rf" +var (?P<get>{_ID}): (?P<type>[\w.]+);\n +(?P=get) = (?P=lib)\.groups\.get\((?P<key>\"\w+\")\);\n"
        rf" +var (?P<frames>{_ID}): [^\n;]+;\n +(?P=frames) = (?P=get)\.frames;\n"
        rf" +var (?P<len>{_ID}): Int;\n +(?P=len) = (?P=get)\.frames\.length;\n"
        rf" +(?P=len) = (?P<pick>{_ID})\((?P=get)\.frames\.length\);\n"
        rf"(?P<decl> +var (?P<out>{_ID}): Null<Int>;\n +(?P=out) = )(?P=len);$",
        r"\g<decl>\g<pick>((\g<lib>.groups.get(\g<key>) : \g<type>).frames.length);",
        src,
        flags=re.M,
    )


def guard_order(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> str:
    """Read the frame count first; its register is the one later passed by reference."""
    shared = rf"JSLt\. {_REG}\. ({_REG})\. \d+\n(?:[^\n]*\n)*?Ref\. {_REG}\. \1$"
    if not _more(orig, rebuilt, shared):
        return src
    return re.sub(
        rf"\|\| (?P<n>{_ID}) >= (?P<len>\({_ID}\.groups\.get\(\"\w+\"\) : [\w.]+\)\.frames\.length)\)",
        r"|| \g<len> <= \g<n>)",
        src,
    )


RULES = (
    element_picks,
    receiver_inputs,
    constant_first,
    reused_sums,
    reloaded_receiver,
    comparators,
    branch_polarity,
    random_frames,
    guard_order,
    dead_loads,
    clamped_bounds,
    staged_stores,
    erased_results,
    grid_updates,
    dynamic_literals,
    nullable_branches,
    list_walks,
    counted_maps,
    record_elements,
    copied_traversals,
    tagged_elements,
    typed_map_writes,
    checked_keys,
    map_elements,
    generic_picks,
    chained_results,
    layer_parents,
    early_sprite_options,
    direct_setters,
    stored_products,
)


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str = "") -> str:
    """Offer a candidate for one method; unchanged when the instructions agree."""
    if not rebuilt or list(orig) == list(rebuilt):
        return src
    for rule in RULES:
        src = rule(src, orig, rebuilt)
    return src

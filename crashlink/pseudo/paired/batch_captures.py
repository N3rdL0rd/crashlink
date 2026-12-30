"""Restore native mutable captures and case-local temporaries."""

import re

from .batch_inline import sink


def particle(s):
    t = (
        s.replace(
            "    var __dcNp: Null<h2d.Object<Dynamic>> = null;\n    var __dcNs: Null<Bool> = null;\n", ""
        )
        .replace(
            "    if (var31 == null)",
            "    var __dcNp: Null<h2d.Object<Dynamic>> = null;\n    var __dcNs: Null<Bool> = null;\n    if (var31 == null)",
        )
        .replace(" + colorLiquid);", " + colorLiquid, 0);")
        .replace("var t: h2d.Tile = cast null;", "var t: h2d.Tile;")
    )
    return t


def particles(s):
    t = reuse_id(particle(s))
    k = t.index("    if (var43 == null)")
    return (
        t[:k]
        + "    var rtObject: h2d.Object<Dynamic> = null;\n    var rtSmooth: Null<Bool> = null;\n"
        + t[k:].replace("__dcNp", "rtObject").replace("__dcNs", "rtSmooth")
    )


def reuse_id(s):
    return re.sub(
        r'^( +)(?:var )?(\w+)(?:: String)? = ("[^"\n]+");\n\1if \((\w+) == \3\)',
        lambda m: m[0].replace("== " + m[3], "== " + m[2]),
        s,
        flags=re.MULTILINE,
    )


def item_slot(s):
    def local(m):
        return re.sub(r"\b" + m[2] + r"\b", "rtItem", m[0])

    s = re.sub(
        r"^( +)switch \(iiKind\d+\) \{\n[\s\S]*?\n\1\}\n\1ii._itemData = dataItem\d*.byId.get\((\w+)\);",
        local,
        s,
        flags=re.MULTILINE,
    )
    s = re.sub(
        r"^( +)var (\w+): String;\n",
        lambda m: "" if not re.search(r"\b" + m[2] + r"\b", s[m.end() :]) else m[0],
        s,
        flags=re.MULTILINE,
    )
    return s


def saveuser(s):
    t = (
        s.replace("var user: Array<User> = [null];", "var user: User = null;")
        .replace("var var14: Array<User> = user;\n    var14[0] = ref;", "user = ref;")
        .replace("user[0]", "user")
    )
    return t.replace("var s: hxbit.Serializer = cast null;", "var s: hxbit.Serializer;").replace(
        "var var5: Dynamic = null;", "var var5: Dynamic;"
    )


def saved(s):
    s = saveuser(s)

    def fix(m):
        pad, stmt, cls, rest = m.groups()
        v = "rtClass" + str(m.start())
        return (
            pad
            + "var "
            + v
            + " = "
            + cls
            + ";\n"
            + pad
            + stmt
            + v
            + ", cast(("
            + v
            + " : Dynamic).__clid, Int)"
            + rest
        )

    s = re.sub(
        r"^( +)([^\n]*?s.getRef\()([\w.]+), cast\(\(\3 : Dynamic\).__clid, Int\)(.*)$",
        fix,
        s,
        flags=re.MULTILINE,
    )
    s = re.sub(
        r"^( +)var102 = User;\n(?:\1[^\n]+\n){8}\1user.mainGameData = var5;",
        r"""\1var rtUser = User;
\1user = (cast s.getRef(rtUser, cast((rtUser : Dynamic).__clid, Int)) : User);
\1var rtData = tool.GameData;
\1user.mainGameData = (cast s.getRef(rtData, cast((rtData : Dynamic).__clid, Int)) : tool.GameData);""",
        s,
        flags=re.MULTILINE,
    )
    return s


def userslot(t):
    t = t.replace(
        "user = (cast s.getRef(rtUser, cast((rtUser : Dynamic).__clid, Int)) : User);",
        "var rtU = (cast s.getRef(rtUser, cast((rtUser : Dynamic).__clid, Int)) : User);\n            user = rtU;",
    )
    return t.replace(
        "user.mainGameData = (cast s.getRef(rtData, cast((rtData : Dynamic).__clid, Int)) : tool.GameData);",
        "var rtRef: tool.GameData = cast s.getRef(rtData, cast((rtData : Dynamic).__clid, Int));\n            user.mainGameData = rtRef;",
    )


def flask(s):
    t = item_slot(particles(s))
    t = re.sub(
        r"^( +)switch \(iiKind(\d+)\) \{",
        r"\1var rtItem:String;\n\1switch (iiKind\2) {",
        t,
        flags=re.MULTILINE,
    )
    return sink(t)


def restore_user(s):
    # A captured mutable value already gets a reference cell from Haxe.
    # Materialize each read before assigning through that cell.
    return userslot(saved(s))


def guikeys(s):
    def key(m):
        pad, start, key, tail, check = m.groups()
        ident = "rtGui" + str(m.start())
        return f"{pad}var {ident} = {key};\n" + pad + start + ident + tail + check + ident + ";"

    return re.sub(
        r'^( +)([^\n]*Data\.gui\.byId\.get\()("[^"\n]+")(\)[^\n]+)(\n\1if \([^\n]* == null\) \{\n\1    throw [^\n]+ \+ )\3;',
        key,
        s,
        flags=re.MULTILINE,
    )


def scroller(s):
    """Release the width before allocating the optional sprite frame."""
    from .batch_frames import bound

    t = (
        guikeys(s)
        .replace("    var zzSmooth3: Null<Bool> = null;\n", "")
        .replace("    var cbmpScroller2:", "    var zzSmooth3: Null<Bool> = null;\n    var cbmpScroller2:")
        .replace('Assets.ui, "sliderButtonOff");', 'Assets.ui, "sliderButtonOff", 0);')
    )
    t = t.replace(
        "boxScroller3.posChanged = true;\n    boxScroller3.x = var153 - var157;",
        "var rtX: Float = var153 - var157;\n    boxScroller3.posChanged = true;\n    boxScroller3.x = rtX;",
    ).replace("var cbmpScroller2: h2d.Mask =", "var cbmpScroller2: h2d.Object<Dynamic> =")
    t = bound(t, "var scrollerFlow2:", "scrollerFlow2.set_paddingBottom(var29);")
    t = re.sub(
        r"    var29 = Pkg_libs_Process.CUSTOM_STAGE_WIDTH;[\s\S]+?    var var145: Float = var29;",
        r"    var rtStage: Int = (Pkg_libs_Process.CUSTOM_STAGE_WIDTH > 0 ? Pkg_libs_Process.CUSTOM_STAGE_WIDTH : hxd.Window.getInstance().get_width());\n    var var145: Float = rtStage;",
        t,
    )
    t = t.replace("var29 = Std.int(var140 * var145);", "var rtWidth = Std.int(var140 * var145);").replace(
        "= var29 - (boxScroller2", "= rtWidth - (boxScroller2"
    )
    return bound(t, "var var140:", "this.cbmpScroller.addChild(this.boxScroller);")

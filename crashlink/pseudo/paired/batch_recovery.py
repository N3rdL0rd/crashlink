"""Opt-in Haxe proposals for paired recovery.

The shapes here are specific to generated code. The caller must validate
source hashes and recompile and score the result, including anonymous children.
This module never writes to either input image.
"""

import re

from . import batch_captures as captures
from . import batch_flows as flows
from . import batch_frames as frames
from . import batch_grid as grid
from . import batch_inline as inline
from . import batch_scopes as scopes

# A generated class declares a generic shader field at its base type. Recover
# only this typed field access without introducing a runtime checked downcast.
FIELD_HELPER = """import haxe.macro.Expr;
#if macro
import haxe.macro.Context;
import haxe.macro.Type;
#end

class RecoveredField {
    public static macro function read(e:Expr, expected:Expr):Expr {
        var field = Context.typeExpr(e);
        var proto = Context.typeExpr(expected);
        switch field.expr {
            case TField(_, FInstance(_, _, f)) if (f.get().name == "shader" && Context.unify(proto.t, field.t)):
                return Context.storeTypedExpr({expr: field.expr, pos: field.pos, t: proto.t});
            default: return Context.error("Expected a compatible shader field", e.pos);
        }
    }
}
"""


def lanterns(src):
    return src.replace(
        "for (var59 in 0...2)",
        "var rtRows: Int = 2;\n        var rtCols = 1;\n        for (var59 in 0...rtRows)",
    ).replace("for (var62 in 0...1)", "for (var62 in 0...rtCols)")


def shader(src):
    return frames.fog(src).replace(
        "(cast this.level.scroller.lightCombine.shader : CombineLight)",
        "RecoveredField.read(this.level.scroller.lightCombine.shader, (null : CombineLight))",
    )


def generic_text(src):
    return src.replace("readNextMo(", "readNextMo<RTString:String>(").replace(
        "var v: String = this.texts.get(k1);", "var v: RTString = cast this.texts.get(k1);"
    )


def item_block(src):
    return scopes.bind(src, "var item3:", "16760576);", ["kind4", "dataItem2", "var107"])


def difficulty(src):
    return src.replace(": true }", ": (true : Null<Bool>) }")


# Match independent structural anchors before trying a pass. Keep all rules
# outside the default decompilation path. A recipe is never a passing verdict.
RULES = (
    (
        "read-user-flags",
        (
            "this.heroHeadSkin = var389;",
            "var group2: Int",
            "this.flags = new hxbit.EnumFlagsProxy.EnumFlagsData(v);",
        ),
        flows.deserialize,
    ),
    (
        "scroller-width",
        (
            "var zzSmooth3:",
            "scrollerFlow2.set_paddingBottom(var29);",
            "var var140:",
            "this.cbmpScroller.addChild(this.boxScroller);",
        ),
        captures.scroller,
    ),
    (
        "captured-user",
        (
            "var user: Array<User> = [null];",
            "var var14: Array<User> = user;",
            "var102 = User;",
            "user[0].mainGameData = var5;",
        ),
        captures.restore_user,
    ),
    (
        "item-slot",
        ("var __dcNp:", "var colorLiquid: String", "if (var43 == null)", "switch (iiKind2)"),
        captures.flask,
    ),
    (
        "segment-test",
        ("function getTransitionSegments(", "sA.earlyFilter", "if (nrm == 3)", "if (nrm == 0)"),
        grid.transition,
    ),
    (
        "beam-grid",
        ("function renderStructures(", "var var215: Bool;", "woodenBeamTop", "infosFlagsProps.visualFlags"),
        grid.pillars,
    ),
    (
        "platform-flags",
        ("function parsePlatforms(", "var var74: Int;", "var var130:", "var var189:"),
        grid.bitfields,
    ),
    (
        "threat-guards",
        ("this.attackReceivedMemory.melee", "this.attackReceivedMemory.ranged", "grenadeDx"),
        lambda s: inline.sink(inline.queen(s)),
    ),
    (
        "loot-switch",
        (
            "for (metaItem in this._infos.metaItems)",
            "for (blueprint in this._infos.blueprints)",
            "var210 = hasDlc;",
        ),
        inline.loot_switch,
    ),
    (
        "vector-lerp",
        ("fallingObjFilterLength:", "color2.x = x2", "color4.x = x3", "new HSprite("),
        inline.parallax,
    ),
    ("lantern-loops", ("for (var59 in 0...2)", "for (var62 in 0...1)"), lanterns),
    ("shader-field", ("var fogColorBlend:", "this.level.scroller.lightCombine.shader"), shader),
    ("item-block", ("var item3:", "16760576);", "var var107:"), item_block),
    ("name-arms", (".getOnlyName(", ": LocaleString).add(", "case Weapon(_):"), scopes.item_names),
    ("input-paths", ("padIs", "controller", "get_bindings("), scopes.controls),
    ("boat-scope", ("var boats2:", "var scrollX:", "boats2.push("), frames.boats),
    ("alcove-guard", ("hasZoneDecoFlag2", "groupBackWallProps2.add(", "posX + tWidth"), frames.alcoves),
    ("marker-loop", ("if (!this.inStone)", "var33.minDifficulty", "var19.push(var33);"), flows.mobs),
    ("generic-text", ("readNextMo(", "var v: String = this.texts.get(k1);"), generic_text),
    ("optional-bool", ("function applyDifficulty(", ": true }"), difficulty),
    ("collision-probes", (".collisions[", "dirToAmmo"), flows.teleport),
    ("collision-probes", (".collisions[", "dirToE", "e.sightCheckCase("), flows.teleport),
    ("damage-arms", ("atk.carrier", "this.parent.affects[120]", "getDamageReduction("), flows.damage),
    ("statue-frame", ("fireFxSprName", "groups2 = levelSlib.groups;", "var13 = rng3.seed;"), frames.statues),
    ("floor-controls", ("downButtonArea2:", "upButtonArea2:", "this.currentFloor"), flows.floors),
    ("key-join", ("var1810 != null", "controlIconsType", "var1810 = k;"), scopes.control_icons),
    ("read-map", ("this.bonusQuarterScrollLevels = var63;", "var63.set(k0, get2 != 0);"), flows.deserialize),
    ("read-links", ("this.links = var305;", "this.children = var280;"), flows.deserialize),
    ("nested-array", ("affects2: Array<Dynamic> = this.affects;", "var var1263: Int;"), flows.serialize),
)


def candidates(src, original, rebuilt, module=""):
    """Yield named, untrusted source proposals only for a differing pair."""
    if not src or not original.get("ops") or not rebuilt.get("ops"):
        return
    if original.get("reason") or rebuilt.get("reason"):
        return
    if not original.get("digest") or not rebuilt.get("digest"):
        return
    if original["digest"] == rebuilt["digest"]:
        return
    if not original.get("type") or original["type"] != rebuilt.get("type"):
        return
    if "var computeMovement = " in src and "if (dx != 0)" in src and module:
        m = re.search(r"var computeMovement = \((\w+)\).bind\(ctx,", src)
        if m and "public static function " + m[1] + "(" in module:
            try:
                yield "movement-bind", scopes.movement(src, module)
            except (ValueError, IndexError):
                pass
    for recipe, anchors, rule in RULES:
        if all(k in src for k in anchors):
            try:
                value = rule(src)
            except (ValueError, IndexError):
                # A required ordered marker was absent.
                continue
            if value and value != src:
                yield recipe, re.sub(r"^[ \t]+$", "", value, flags=re.MULTILINE)

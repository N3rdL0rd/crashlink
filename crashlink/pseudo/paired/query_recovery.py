"""Opt-in recovery of typed queries and local lifetimes in one Haxe build.

Each recipe is a source delta against a specific generated method after
compaction. Both the input and the intermediate form are pinned. The line
spans are zero-based and half-open. An incompatible normalizer or template
must invalidate a recipe before any edit runs. Use only on trusted sources.
A candidate still requires a clean rebuild and recursive comparison.
"""

from hashlib import sha256
import re
from . import scope_recovery as scope


def _hash(text):
    return sha256(text.encode("utf8")).hexdigest()


def _reuse_read(t):
    """Reuse a local field read in the following statement on pinned inputs."""
    p = re.compile(r"^( +)(?:var )?(\w+)(?:: [\w<>.]+)? = ((?:(?:this|\w+)\.)+\w+);$")
    a = t.splitlines()
    for i, line_text in enumerate(a):
        m = p.match(line_text)
        if not m:
            continue
        key = m[2]
        expr = m[3]
        for j in range(i + 1, min(i + 3, len(a))):
            if not a[j].startswith(m[1]) or '"' in a[j] or "{" in a[j] or "(" in expr:
                break
            if re.match(r"^\s*" + re.escape(expr) + r"\s*[+\-*/]?=", a[j]):
                break
            if expr in a[j] and key not in a[j]:
                a[j] = re.sub(
                    r"(?<![\w.])" + re.escape(expr) + r"\b(?!\s*(?:\(|[+*/-]?=(?!=)))", key, a[j], count=1
                )
                break
    return "\n".join(a)


def _normalize(src, mode, area):
    body = scope.compress(src)
    if mode != "compact":
        body = _reuse_read(body)
    if mode == "area":
        if not area or _hash(area) != scope._AREA_DIGEST:
            return None
        body = scope.areas(body, area)
    return body


def _apply(body, edits):
    lines = body.splitlines()
    end = len(lines)
    for start, stop, replacement in reversed(edits):
        if not 0 <= start <= stop <= end:
            return None
        lines[start:stop] = replacement
        end = start
    return "\n".join(lines)


def _animation_slots(lines):
    for start, stop in ((505, 748), (255, 498), (10, 253)):
        lines[start:stop] = ["__TRACK_SLOT__"]


def _expand_tracks(text):
    """Use the complete idle transition for the other three animation changes."""
    start = text.index("        var sprite5:")
    stop = text.index('\n    }\n    if (name == "introduction")', start)
    template = text[start:stop]
    for name, loop in (("atkKindleFireLoop", False), ("atkKindleFireEnd", False), ("hangTheTower", True)):
        block = template.replace('"idle"', '"' + name + '"')
        if not loop:
            block = block.replace(".loop = true;", ".loop = false;")
        text = text.replace(
            "__TRACK_SLOT__", "    " + block.replace("\n", "\n    ") if name != "hangTheTower" else block, 1
        )
    return text


# pr.Level.dropMobLoots
# Capture the level before the search radius and retain the typed sort adapter.
_LOOT_SEARCH = (
    (
        1,
        3,
        (
            "    var rpOwner = this;",
            "    all.sort(((((a:LootType, b:LootType) -> -Reflect.compare(cast((Reflect.field(haxe.rtti.Meta.getFields(LootType), Type.enumConstructor(a)) : Dynamic).dropPrio[0], Int), cast((Reflect.field(haxe.rtti.Meta.getFields(LootType), Type.enumConstructor(b)) : Dynamic).dropPrio[0], Int))) == null ? null : (a:LootType, b:LootType) -> -Reflect.compare(cast((Reflect.field(haxe.rtti.Meta.getFields(LootType), Type.enumConstructor(a)) : Dynamic).dropPrio[0], Int), cast((Reflect.field(haxe.rtti.Meta.getFields(LootType), Type.enumConstructor(b)) : Dynamic).dropPrio[0], Int))) : (Dynamic, Dynamic) -> Int));",
        ),
    ),
    (8, 12, ("    var initCxs: (Void -> Void) = function(): Void {",)),
    (
        13,
        16,
        ("    for (x in cx - maxDist...(cx + maxDist + 1)) {", "        var map2: LevelMap = rpOwner.map;"),
    ),
    (18, 19, ("            var var56: pr.Level = rpOwner;",)),
    (20, 21, ("            var var58 = cy;",)),
    (
        25,
        49,
        (
            "            if (var57 >= 0 && var57 < map3.wid && var58 >= 0 && var58 < map3.hei && (!map3.hasColl(var57, var58) || map3.collisions[var57 + var58 * map3.wid] & 4 != 0)) {",
            "                    var var17 = var56.map;",
            "                    var123 = !(x >= 0 && x < var17.wid && var14 >= 0 && var14 < var17.hei && (!(var17.hasColl(x, var14)) || var17.collisions[x + var14 * var17.wid] & 4 != 0));",
        ),
    ),
    (60, 61, ("                if (var129) {",)),
    (84, 86, ("                    for (var139 in var57...(var59 + 1)) {",)),
    (
        87,
        90,
        (
            "                        if (!(var28 >= 0 && var28 < map4.wid && var139 >= 0 && var139 < map4.hei && !(map4.hasColl(var28, var139) && map4.collisions[var28 + var139 * map4.wid] & 4 == 0))) {",
        ),
    ),
    (93, 94, ()),
    (100, 104, ()),
    (106, 108, ("                    for (var178 in var57...(var59 + 1)) {",)),
    (
        109,
        112,
        (
            "                        if (!(var178 >= 0 && var178 < map5.wid && var28 >= 0 && var28 < map5.hei && !(map5.hasColl(var178, var28) && map5.collisions[var178 + var28 * map5.wid] & 4 == 0))) {",
        ),
    ),
    (115, 116, ()),
    (122, 126, ()),
    (
        148,
        161,
        (
            "        this.newLoots.push({ cx: tx, cy: this.map.getGroundY(tx, cy) - cy <= 3 ? this.map.getGroundY(tx, cy) : cy, k: l, t: t });",
        ),
    ),
)

# en.mob.boss.DookuBeast.onAnimEnd
# Restore track resizing and reuse the same queue handling in each transition.
_TRACK_RESET = (
    (0, 1, ("@:analyzer(ignore) public function onAnimEnd(name: String): Void {",)),
    (4, 6, ()),
    (
        36,
        40,
        (
            "            var var908: spine.AnimationState.TrackEntry = 0 < animState4.tracks.length ? animState4.tracks[0] : {",
        ),
    ),
    (41, 41, ("                var ctlSize = 1;",)),
    (
        42,
        44,
        (
            "                if (ctlSize < length2) {",
            "                    tracks11.splice(ctlSize, ctlSize - length2);",
        ),
    ),
    (
        45,
        47,
        (
            "                    if (length2 < ctlSize) {",
            "                        tracks11[ctlSize - 1] = null;",
        ),
    ),
    (49, 51, ("                null;", "            };")),
    (65, 66, ("                        var objects14 = queue25.objects;",)),
    (77, 78, ("                        var objects15 = queue26.objects;",)),
    (
        123,
        127,
        (
            "                    var var1006 = 0;",
            "                    var length3 = get5.length;",
            "                    while (var1006 < length3) {",
            "                        var ctlSlot = var1006++;",
            "                        var var1008: spine.support.utils.AnimationStateMap.Entry_AnimationStateMap<spine.AnimationStateData.AnimationStateDataKey> = get5[ctlSlot];",
        ),
    ),
    (
        137,
        141,
        (
            "            var var1022: spine.AnimationState.TrackEntry = 0 < animState4.tracks.length ? animState4.tracks[0] : {",
        ),
    ),
    (142, 142, ("                var ctlSize = 1;",)),
    (
        143,
        145,
        (
            "                if (ctlSize < length4) {",
            "                    tracks12.splice(ctlSize, ctlSize - length4);",
        ),
    ),
    (
        146,
        148,
        (
            "                    if (length4 < ctlSize) {",
            "                        tracks12[ctlSize - 1] = null;",
        ),
    ),
    (150, 152, ("                null;", "            };")),
    (
        162,
        163,
        (
            "                    var ctlMix = var1022.mixTime / var1022.mixDuration;",
            "                    obtain5.interruptAlpha *= Std.int(Math.min(1.0, Std.int(ctlMix)));",
        ),
    ),
    (
        183,
        255,
        (
            "                    while (true) {",
            "                        if (var1085 == 0) {",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.start(var1089);",
            "                            }",
            "                            var var1094: Int = 0;",
            "                            while (var1094 < listeners5.length) {",
            "                                listeners5[var1094].start(var1089);",
            "                                var1094++;",
            "                            }",
            "                            break;",
        ),
    ),
    (
        256,
        256,
        (
            "                        if (var1085 == 1) {",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.interrupt(var1089);",
            "                            }",
            "                            var var1103: Int = 0;",
            "                            while (var1103 < listeners5.length) {",
            "                                listeners5[var1103].interrupt(var1089);",
            "                                var1103++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        if (var1085 == 2) {",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.end(var1089);",
            "                            }",
            "                            var var1112: Int = 0;",
            "                            while (var1112 < listeners5.length) {",
            "                                listeners5[var1112].end(var1089);",
            "                                var1112++;",
            "                            }",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.dispose(var1089);",
            "                            }",
            "                            var var1120: Int = 0;",
            "                            while (var1120 < listeners5.length) {",
            "                                listeners5[var1120].dispose(var1089);",
            "                                var1120++;",
            "                            }",
            "                            var var1125 = queue29.AnimationState_this;",
            "                            var1125.trackEntryPool.free(var1089);",
            "                            break;",
            "                        }",
            "                        if (var1085 == 3) {",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.dispose(var1089);",
            "                            }",
            "                            var var1130: Int = 0;",
            "                            while (var1130 < listeners5.length) {",
            "                                listeners5[var1130].dispose(var1089);",
            "                                var1130++;",
            "                            }",
            "                            var var1136 = queue29.AnimationState_this;",
            "                            var1136.trackEntryPool.free(var1089);",
            "                            break;",
            "                        }",
            "                        if (var1085 == 4) {",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.complete(var1089);",
            "                            }",
            "                            var var1141: Int = 0;",
            "                            while (var1141 < listeners5.length) {",
            "                                listeners5[var1141].complete(var1089);",
            "                                var1141++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        if (var1085 == 5) {",
            "                            var dyn12: Dynamic = objects16[var1082++ + 2];",
            "                            var var1152: spine.Event = dyn12;",
            "                            if (var1089.listener != null) {",
            "                                var1089.listener.event(var1089, var1152);",
            "                            }",
            "                            var var1155: Int = 0;",
            "                            while (var1155 < listeners5.length) {",
            "                                listeners5[var1155].event(var1089, var1152);",
            "                                var1155++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        break;",
        ),
    ),
    (
        278,
        282,
        (
            "            var var1197: spine.AnimationState.TrackEntry = 0 < animState5.tracks.length ? animState5.tracks[0] : {",
        ),
    ),
    (283, 283, ("                var ctlSize = 1;",)),
    (
        284,
        286,
        (
            "                if (ctlSize < length5) {",
            "                    tracks13.splice(ctlSize, ctlSize - length5);",
        ),
    ),
    (
        287,
        289,
        (
            "                    if (length5 < ctlSize) {",
            "                        tracks13[ctlSize - 1] = null;",
        ),
    ),
    (291, 293, ("                null;", "            };")),
    (307, 308, ("                        var objects18 = queue32.objects;",)),
    (319, 320, ("                        var objects19 = queue33.objects;",)),
    (
        365,
        369,
        (
            "                    var var1296 = 0;",
            "                    var length6 = get6.length;",
            "                    while (var1296 < length6) {",
            "                        var ctlSlot = var1296++;",
            "                        var var1298: spine.support.utils.AnimationStateMap.Entry_AnimationStateMap<spine.AnimationStateData.AnimationStateDataKey> = get6[ctlSlot];",
        ),
    ),
    (
        379,
        383,
        (
            "            var var1312: spine.AnimationState.TrackEntry = 0 < animState5.tracks.length ? animState5.tracks[0] : {",
        ),
    ),
    (384, 384, ("                var ctlSize = 1;",)),
    (
        385,
        387,
        (
            "                if (ctlSize < length7) {",
            "                    tracks14.splice(ctlSize, ctlSize - length7);",
        ),
    ),
    (
        388,
        390,
        (
            "                    if (length7 < ctlSize) {",
            "                        tracks14[ctlSize - 1] = null;",
        ),
    ),
    (392, 394, ("                null;", "            };")),
    (
        404,
        405,
        (
            "                    var ctlMix = var1312.mixTime / var1312.mixDuration;",
            "                    obtain6.interruptAlpha *= Std.int(Math.min(1.0, Std.int(ctlMix)));",
        ),
    ),
    (
        425,
        497,
        (
            "                    while (true) {",
            "                        if (var1375 == 0) {",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.start(var1379);",
            "                            }",
            "                            var var1384: Int = 0;",
            "                            while (var1384 < listeners6.length) {",
            "                                listeners6[var1384].start(var1379);",
            "                                var1384++;",
            "                            }",
            "                            break;",
        ),
    ),
    (
        498,
        498,
        (
            "                        if (var1375 == 1) {",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.interrupt(var1379);",
            "                            }",
            "                            var var1393: Int = 0;",
            "                            while (var1393 < listeners6.length) {",
            "                                listeners6[var1393].interrupt(var1379);",
            "                                var1393++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        if (var1375 == 2) {",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.end(var1379);",
            "                            }",
            "                            var var1402: Int = 0;",
            "                            while (var1402 < listeners6.length) {",
            "                                listeners6[var1402].end(var1379);",
            "                                var1402++;",
            "                            }",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.dispose(var1379);",
            "                            }",
            "                            var var1410: Int = 0;",
            "                            while (var1410 < listeners6.length) {",
            "                                listeners6[var1410].dispose(var1379);",
            "                                var1410++;",
            "                            }",
            "                            var var1416 = queue36.AnimationState_this;",
            "                            var1416.trackEntryPool.free(var1379);",
            "                            break;",
            "                        }",
            "                        if (var1375 == 3) {",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.dispose(var1379);",
            "                            }",
            "                            var var1421: Int = 0;",
            "                            while (var1421 < listeners6.length) {",
            "                                listeners6[var1421].dispose(var1379);",
            "                                var1421++;",
            "                            }",
            "                            var var1427 = queue36.AnimationState_this;",
            "                            var1427.trackEntryPool.free(var1379);",
            "                            break;",
            "                        }",
            "                        if (var1375 == 4) {",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.complete(var1379);",
            "                            }",
            "                            var var1432: Int = 0;",
            "                            while (var1432 < listeners6.length) {",
            "                                listeners6[var1432].complete(var1379);",
            "                                var1432++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        if (var1375 == 5) {",
            "                            var dyn15: Dynamic = objects20[var1372++ + 2];",
            "                            var var1443: spine.Event = dyn15;",
            "                            if (var1379.listener != null) {",
            "                                var1379.listener.event(var1379, var1443);",
            "                            }",
            "                            var var1446: Int = 0;",
            "                            while (var1446 < listeners6.length) {",
            "                                listeners6[var1446].event(var1379, var1443);",
            "                                var1446++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        break;",
        ),
    ),
    (
        519,
        523,
        (
            "            var var1488: spine.AnimationState.TrackEntry = 0 < animState6.tracks.length ? animState6.tracks[0] : {",
        ),
    ),
    (524, 524, ("                var ctlSize = 1;",)),
    (
        525,
        527,
        (
            "                if (ctlSize < length8) {",
            "                    tracks15.splice(ctlSize, ctlSize - length8);",
        ),
    ),
    (
        528,
        530,
        (
            "                    if (length8 < ctlSize) {",
            "                        tracks15[ctlSize - 1] = null;",
        ),
    ),
    (532, 534, ("                null;", "            };")),
    (548, 549, ("                        var objects22 = queue39.objects;",)),
    (560, 561, ("                        var objects23 = queue40.objects;",)),
    (
        606,
        610,
        (
            "                    var var1587 = 0;",
            "                    var length9 = get7.length;",
            "                    while (var1587 < length9) {",
            "                        var ctlSlot = var1587++;",
            "                        var var1589: spine.support.utils.AnimationStateMap.Entry_AnimationStateMap<spine.AnimationStateData.AnimationStateDataKey> = get7[ctlSlot];",
        ),
    ),
    (
        620,
        624,
        (
            "            var var1603: spine.AnimationState.TrackEntry = 0 < animState6.tracks.length ? animState6.tracks[0] : {",
        ),
    ),
    (625, 625, ("                var ctlSize = 1;",)),
    (
        626,
        628,
        (
            "                if (ctlSize < length10) {",
            "                    tracks16.splice(ctlSize, ctlSize - length10);",
        ),
    ),
    (
        629,
        631,
        (
            "                    if (length10 < ctlSize) {",
            "                        tracks16[ctlSize - 1] = null;",
        ),
    ),
    (633, 635, ("                null;", "            };")),
    (
        645,
        646,
        (
            "                    var ctlMix = var1603.mixTime / var1603.mixDuration;",
            "                    obtain7.interruptAlpha *= Std.int(Math.min(1.0, Std.int(ctlMix)));",
        ),
    ),
    (
        666,
        738,
        (
            "                    while (true) {",
            "                        if (var1666 == 0) {",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.start(var1670);",
            "                            }",
            "                            var var1675: Int = 0;",
            "                            while (var1675 < listeners7.length) {",
            "                                listeners7[var1675].start(var1670);",
            "                                var1675++;",
            "                            }",
            "                            break;",
        ),
    ),
    (
        739,
        739,
        (
            "                        if (var1666 == 1) {",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.interrupt(var1670);",
            "                            }",
            "                            var var1684: Int = 0;",
            "                            while (var1684 < listeners7.length) {",
            "                                listeners7[var1684].interrupt(var1670);",
            "                                var1684++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        if (var1666 == 2) {",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.end(var1670);",
            "                            }",
            "                            var var1693: Int = 0;",
            "                            while (var1693 < listeners7.length) {",
            "                                listeners7[var1693].end(var1670);",
            "                                var1693++;",
            "                            }",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.dispose(var1670);",
            "                            }",
            "                            var var1701: Int = 0;",
            "                            while (var1701 < listeners7.length) {",
            "                                listeners7[var1701].dispose(var1670);",
            "                                var1701++;",
            "                            }",
            "                            var var1707 = queue43.AnimationState_this;",
            "                            var1707.trackEntryPool.free(var1670);",
            "                            break;",
            "                        }",
            "                        if (var1666 == 3) {",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.dispose(var1670);",
            "                            }",
            "                            var var1712: Int = 0;",
            "                            while (var1712 < listeners7.length) {",
            "                                listeners7[var1712].dispose(var1670);",
            "                                var1712++;",
            "                            }",
            "                            var var1718 = queue43.AnimationState_this;",
            "                            var1718.trackEntryPool.free(var1670);",
            "                            break;",
            "                        }",
            "                        if (var1666 == 4) {",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.complete(var1670);",
            "                            }",
            "                            var var1723: Int = 0;",
            "                            while (var1723 < listeners7.length) {",
            "                                listeners7[var1723].complete(var1670);",
            "                                var1723++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        if (var1666 == 5) {",
            "                            var dyn18: Dynamic = objects24[var1663++ + 2];",
            "                            var var1734: spine.Event = dyn18;",
            "                            if (var1670.listener != null) {",
            "                                var1670.listener.event(var1670, var1734);",
            "                            }",
            "                            var var1737: Int = 0;",
            "                            while (var1737 < listeners7.length) {",
            "                                listeners7[var1737].event(var1670, var1734);",
            "                                var1737++;",
            "                            }",
            "                            break;",
            "                        }",
            "                        break;",
        ),
    ),
)

# en.Grenade.block
# Normalize color clamps and capture the mutable velocity components.
_SPRITE_VELOCITY = (
    (
        6,
        7,
        (
            "        var var9: Null<Float> = 0.5;",
            "        var rpSmooth: Null<Bool> = null;",
            "        var rpParent: h2d.Object<Dynamic> = null;",
        ),
    ),
    (17, 19, ("        if (rpParent != null) {", "            rpParent.addChild(s);")),
    (25, 27, ("        if (rpSmooth != null) {", "            s.smooth = rpSmooth;")),
    (45, 45, ("    var rpMin0 = 0.0;", "    var rpMax0 = 1.0;")),
    (46, 48, ("        if (w2 < rpMin0) {", "            var31 = rpMin0;")),
    (49, 51, ("            if (w2 > rpMax0) {", "                var31 = rpMax0;")),
    (57, 57, ("    var rpMin1 = 0.0;", "    var rpMax1 = 1.0;")),
    (58, 60, ("        if (x2 < rpMin1) {", "            var36 = rpMin1;")),
    (61, 63, ("            if (x2 > rpMax1) {", "                var36 = rpMax1;")),
    (69, 69, ("    var rpMin2 = 0.0;", "    var rpMax2 = 1.0;")),
    (70, 72, ("        if (y2 < rpMin2) {", "            var42 = rpMin2;")),
    (73, 75, ("            if (y2 > rpMax2) {", "                var42 = rpMax2;")),
    (81, 81, ("    var rpMin3 = 0.0;", "    var rpMax3 = 1.0;")),
    (82, 84, ("        if (z2 < rpMin3) {", "            var47 = rpMin3;")),
    (85, 87, ("            if (z2 > rpMax3) {", "                var47 = rpMax3;")),
    (105, 105, ("                var rpHalf = 0.020833333333333332;",)),
    (
        106,
        107,
        (
            "                var var165: Float = this.cy + this.yr - rpHalf * this.hei - (by.cy + by.yr - rpHalf * by.hei);",
        ),
    ),
    (
        113,
        127,
        (
            "    var sdx: Float = ((by.cx + by.xr) * 24.0 > (this.cx + this.xr) * 24.0 ? -1 : 1) * (4.0 + Math.random()) * (1.0 - distR);",
            "    var sdy: Float = -(2.0 + Math.random()) - Math.random() * 4.0 * (1.0 - distR);",
            "    var sdr: Float = (0.5 + Math.random() * 0.30000000000000004) * ((by.cx + by.xr) * 24.0 > (this.cx + this.xr) * 24.0 ? -1 : 1);",
        ),
    ),
    (129, 130, ("        var t: Float = 60.0 * (0.2 + Math.random() * 0.2);",)),
    (134, 135, ("var var22: Float = var18.rotation + sdr * this.get_tmod();",)),
    (138, 139, ("var var36: Float = var24.x + sdx * this.get_tmod();",)),
    (142, 143, ("var var50: Float = var38.y + sdy * this.get_tmod();",)),
    (
        145,
        161,
        (
            "        sdy += g * this.get_tmod();",
            "        sdx *= Math.pow(0.99, this.get_tmod());",
            "        sdy *= Math.pow(0.98, this.get_tmod());",
            "        sdr *= Math.pow(0.95, this.get_tmod());",
        ),
    ),
    (169, 175, ("        t -= this.get_tmod();", "        if (t <= 0.0) {")),
)

# pr.Game.update
# Fold socket state and preserve separate key-down and key-press reads.
_INPUT_EDGES = (
    (7, 10, ("        for (e in this.twitchVotes) {",)),
    (
        25,
        26,
        (
            "        if (this.twitchServerSocket.connected || this.twitchServerSocket.connecting) {",
            "            this.twitchServerSocket.update();",
            "        } else {",
        ),
    ),
    (27, 29, ()),
    (
        39,
        78,
        (
            "    if (!({ var rpCtlDown = this.controller; (!rpCtlDown.isInputLocked() && rpCtlDown.parent.keyIsDown(17)); }) && ({ var rpCtlPressed = this.controller; (!rpCtlPressed.isInputLocked() && rpCtlPressed.parent.keyIsPressed(112)); })) {",
        ),
    ),
    (
        100,
        109,
        (
            "    var controller4 = this.controller;",
            "    if (!controller4.isInputLocked() && controller4.parent.keyIsPressed(114)) {",
        ),
    ),
    (118, 119, ()),
    (
        132,
        134,
        (
            "                var242 = !(var229 || var40.forCinematic || var40._level.game.hasCinematic() || var40.cd.fastCheck.exists(255852544) || var40.cd.fastCheck.exists(801112064));",
        ),
    ),
    (145, 196, ("        var312 = this.controller.isPressed(8);",)),
    (
        218,
        220,
        (
            "                var354 = !(var340 || var322.forCinematic || var322._level.game.hasCinematic() || var322.cd.fastCheck.exists(255852544) || var322.cd.fastCheck.exists(801112064));",
        ),
    ),
    (229, 275, ("    if (var354 && this.controller.isPressed(9) && !this.hero.lockMap) {",)),
)

# level.CritterGen.generate
# Keep independent counters and evaluate spot flags in receiver order.
_CRITTER_PLACEMENT = (
    (1, 1, ("    var rpOwner = this;",)),
    (10, 12, ()),
    (
        13,
        17,
        (
            "    for (r in rooms) {",
            "        if (r.flags.value & 8 != 0 || r.flags.value & 1024 != 0) continue;",
        ),
    ),
    (
        19,
        21,
        (
            "                var rpBitvar104: Int = 5;",
            "                var var97: Int = pf.left + pf.walkY * levelMap4.wid;",
        ),
    ),
    (
        26,
        32,
        (
            "                    var28 = var29 != null && (31 < rpBitvar104 ? var29.high : var29.low) & 1 << rpBitvar104 != 0;",
        ),
    ),
    (
        38,
        43,
        (
            "                    var31 = pfLeft2 >= 0 && pfLeft2 < levelMap.wid && pfCollY >= 0 && pfCollY < levelMap.hei && levelMap.collisions[pfLeft2 + pfCollY * levelMap.wid] & 32 != 0;",
        ),
    ),
    (
        50,
        52,
        (
            "                var rpBitvar139: Int = 23;",
            "                var var130: Int = pf.left + pf.walkY * levelMap5.wid;",
        ),
    ),
    (
        57,
        63,
        (
            "                    var37 = var135 != null && (31 < rpBitvar139 ? var135.high : var135.low) & 1 << rpBitvar139 != 0;",
        ),
    ),
    (83, 84, ("                var i = 0;",)),
    (88, 89, ("                    var var174: Int = pf.left + pf.wid - 1;",)),
    (95, 96, ()),
    (105, 106, ("    var rpCrowCount: Int = 0;",)),
    (107, 108, ("        if (r.flags.value & 8 == 0 || r.flags.value & 1024 != 0) continue;",)),
    (
        113,
        118,
        (
            "            while (pfCount > 0 && all.length > 0) {",
            "                var pf: Platform = this.rseed.arraySplice((cast all : Array<Dynamic>));",
        ),
    ),
    (119, 119, ("                var rpBitvar255: Int = 5;",)),
    (
        125,
        131,
        (
            "                    var248 = var251 != null && (31 < rpBitvar255 ? var251.high : var251.low) & 1 << rpBitvar255 != 0;",
        ),
    ),
    (
        137,
        142,
        (
            "                    var279 = pfLeft3 >= 0 && pfLeft3 < levelMap7.wid && pfCollY2 >= 0 && pfCollY2 < levelMap7.hei && levelMap7.collisions[pfLeft3 + pfCollY2 * levelMap7.wid] & 32 != 0;",
        ),
    ),
    (149, 149, ("                var rpBitvar297: Int = 23;",)),
    (
        155,
        161,
        (
            "                    var290 = var293 != null && (31 < rpBitvar297 ? var293.high : var293.low) & 1 << rpBitvar297 != 0;",
        ),
    ),
    (183, 185, ("                rpCrowCount += n;", "                var i = 0;")),
    (189, 190, ("                    var var352: Int = pf.left + pf.wid - 1;",)),
    (197, 198, ()),
    (199, 200, ("    if (rpCrowCount > 0) {",)),
    (
        204,
        205,
        (
            '        CritterGen.LAST_LOG.push({ str: Std.string(rpCrowCount + " crows"), c: cast(var369, Int) });',
        ),
    ),
    (207, 208, ("    var rpBatCount: Int = 0;",)),
    (213, 214, ("    var nests: Int = var396 + (-1 + ((Std.int(var402) & 1073741823) : Int) % 3);",)),
    (
        221,
        226,
        (
            "        var spots: Array<tool.CPoint> = this.level.map.getSpots(11).copy();",
            "        while (nests > 0 && spots.length > 0) {",
        ),
    ),
    (
        238,
        239,
        (
            "                    var rpAy = ptCy - var459;",
            "                    var var480: Bool = (ptCx >= 0 && ptCx < levelMap10.wid && rpAy >= 0 && rpAy < levelMap10.hei ? levelMap10.collisions[ptCx + (rpAy) * levelMap10.wid] & 1 != 0 : true);",
        ),
    ),
    (257, 257, ("            var rpBitvar525: Int = 23;",)),
    (
        263,
        269,
        (
            "                var518 = var521 != null && (31 < rpBitvar525 ? var521.high : var521.low) & 1 << rpBitvar525 != 0;",
        ),
    ),
    (276, 277, ("                var levelMap2: LevelMap = rpOwner.level.map;",)),
    (281, 282, ("                    var levelMap3: LevelMap = rpOwner.level.map;",)),
    (290, 291, ("                    var levelMap13: LevelMap = rpOwner.level.map;",)),
    (297, 298, ("                    var levelMap14: LevelMap = rpOwner.level.map;",)),
    (316, 317, ("            var rpBatN: Int = 20 + ((Std.int(var632) & 1073741823) : Int) % 6;",)),
    (
        321,
        330,
        (
            "            CritterGen.LAST_LOG.push({ str: Std.string('Added nest around ${pt.cx},${pt.cy} n=' + rpBatN), c: cast(var640, Int) });",
            "            var i = 0;",
            "            while (i < rpBatN) {",
        ),
    ),
    (334, 335, ("            rpBatCount += rpBatN;",)),
    (345, 346, ("    if (rpBatCount > 0) {",)),
    (
        350,
        351,
        (
            '        CritterGen.LAST_LOG.push({ str: Std.string(" -> " + rpBatCount + " bats"), c: cast(var696, Int) });',
        ),
    ),
)

# level.disp.CastleAlchemy.addHoleBackground
# Group tile selection and inline coordinate expressions at the consuming call.
_BACKGROUND_TILES = (
    (18, 19, ("    var tile: h2d.Tile = null;",)),
    (20, 20, ("    var name: String = null;",)),
    (21, 22, ("    var smokeLayers: Array<Bool> = [false, false, false, false, true, true, true];",)),
    (25, 28, ()),
    (
        29,
        41,
        (
            "        var maxDelta = Std.int(movementRatio * roomWidth * (layerCount - 1 - i) / layerCount);",
            '        name = "parallaxMonster" + (layerCount - 1 - i) + "Left";',
        ),
    ),
    (
        42,
        64,
        (
            "        this.addShelvesScroller(Std.int(roomX + roomWidth * 0.5 - tile.width + 20.0 - (i + 1) * 20), Std.int(roomY - tile.height), maxDelta, name, roomX, roomWidth);",
            '        name = "parallaxMonster" + (layerCount - 1 - i) + "Right";',
        ),
    ),
    (
        65,
        77,
        (
            "        var shelf = this.addShelvesScroller(Std.int(roomX + roomWidth * 0.5 - 20.0 + (i + 1) * 20), Std.int(roomY - tile.height), maxDelta, name, roomX, roomWidth);",
        ),
    ),
    (78, 82, ('            name = "parallaxMonsterSmoke" + smokeLayerID;',)),
    (83, 87, ("            var count = Math.ceil(roomWidth / tile.width) + 1;",)),
    (
        94,
        95,
        (
            "            this.smokes.push( { speed: smokeSpeeds[i], width: tile.width, sprites: cast array, roomX: roomX, roomWidth: roomWidth, shelf: shelf });",
        ),
    ),
    (100, 102, ("    bgAddMask.x = (room.x * 24);",)),
    (103, 105, ("    bgAddMask.y = (room.y * 24);",)),
    (113, 115, ("    hSpriteBatch.x = (-room.x * 24);",)),
    (116, 118, ("    hSpriteBatch.y = (-room.y) * 24;",)),
    (122, 123, ("    var var299: Null<Float> = 0.5;",)),
    (
        143,
        145,
        (
            "    var rtChannelWeight170: Float = 1.0;",
            "    var var349: Float = (((16777215 : UInt) >>> 16) : UInt);",
            "    var var355: Float = var349 + (((addColor >>> 16) : UInt) - var349) * rtChannelWeight170;",
        ),
    ),
    (
        146,
        148,
        (
            "    var var370: Float = (((16777215 : UInt) >>> 8 & 255) : UInt);",
            "    var var377: Float = var370 + (((addColor >>> 8 & 255) : UInt) - var370) * rtChannelWeight170;",
        ),
    ),
    (
        149,
        151,
        (
            "    var var389: Float = (((16777215 : UInt) & 255) : UInt);",
            "    var var394: Float = var389 + (((addColor & 255) : UInt) - var389) * rtChannelWeight170;",
        ),
    ),
    (152, 152, ("    var var42 = (xmax - xmin) * 4;",)),
    (153, 157, ("        for (i in 0...var42) {",)),
    (167, 172, ("            hSpriteBatch.tile.setTexture(assetsFx3.pages[0].innerTex);",)),
    (173, 175, ('        var be1: HSpriteBE = new HSpriteBE(hSpriteBatch, assetsFx3, "fxGodray", 0);',)),
    (
        185,
        186,
        (
            "        var cx: Float = xmin + ((Std.int(var441) & 1073741823) : Int) % 10007 / 10007.0 * ((xmax : Float) - (xmin : Float));",
        ),
    ),
    (
        206,
        208,
        (
            "        var rtChannelWeight233: Float = 1.0;",
            "        var var529: Float = (((16777215 : UInt) >>> 16) : UInt);",
            "        var var534: Float = (((addColor >>> 16) : UInt) - var529) * rtChannelWeight233;",
        ),
    ),
    (
        209,
        212,
        (
            "        be1.r = Std.int((var535 > 0.0 ? var535 + 0.5 : (var535 < 0.0 ? var535 - 0.5 : 0.0))) / 255.0;",
            "        var var549: Float = (((16777215 : UInt) >>> 8 & 255) : UInt);",
            "        var var556: Float = var549 + (((addColor >>> 8 & 255) : UInt) - var549) * rtChannelWeight233;",
        ),
    ),
    (
        213,
        215,
        (
            "        var var568: Float = (((16777215 : UInt) & 255) : UInt);",
            "        var var572: Float = (((addColor & 255) : UInt) - var568) * rtChannelWeight233;",
        ),
    ),
    (
        216,
        217,
        (
            "        be1.b = Std.int((var573 > 0.0 ? var573 + 0.5 : (var573 < 0.0 ? var573 - 0.5 : 0.0))) / 255.0;",
        ),
    ),
    (
        221,
        222,
        ("        var var594: Float = ((Std.int(var586) & 1073741823) : Int) % 10007 / 10007.0 * 6.28;",),
    ),
    (
        226,
        236,
        (
            "        rays.push({ be: be1, t: var594, x: be1.x, y: be1.y, z: z, speed: 1.0 + ((Std.int(var601) & 1073741823) : Int) % 10007 / 10007.0 });",
        ),
    ),
)

# tool.Weapon.autoAimSpecialModeAuto
# Compare absolute positions and evaluate the hit predicate on each ray.
_AIM_DIRECTION = (
    (9, 10, ()),
    (11, 12, ("        var e1 = e.next();",)),
    (
        19,
        32,
        (
            "                var var21 = (e1 == null ? owner3.dir : ((e1.cx + e1.xr) * 24.0 < (owner3.cx + owner3.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        42,
        59,
        (
            "                            var rpMid = 0.020833333333333332;",
            "                            var rpDX = owner4.cx + owner4.xr - (e1.cx + e1.xr);",
            "                            var rpDY = owner4.cy + owner4.yr - rpMid * owner4.hei - (e1.cy + e1.yr - rpMid * e1.hei);",
            "                            var77 = rpDX * rpDX + rpDY * rpDY;",
        ),
    ),
    (63, 64, ()),
    (
        83,
        96,
        (
            "                var var38 = (e1 == null ? owner5.dir : ((e1.cx + e1.xr) * 24.0 < (owner5.cx + owner5.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        100,
        101,
        (
            "                        if (e1.life <= 0 || e1.destroyed) {",
            "                            var135 = false;",
            "                        } else {",
        ),
    ),
    (320, 322, ()),
    (
        333,
        354,
        (
            "                                var rpMid = 0.020833333333333332;",
            "                                var rpDX = owner6.cx + owner6.xr - (e1.cx + e1.xr);",
            "                                var rpDY = owner6.cy + owner6.yr - rpMid * owner6.hei - (e1.cy + e1.yr - rpMid * e1.hei);",
            "                                var769 = rpDX * rpDX + rpDY * rpDY;",
        ),
    ),
    (
        370,
        385,
        (
            "                    var var813 = (owner7 == null ? e1.dir : ((owner7.cx + owner7.xr) * 24.0 < (e1.cx + e1.xr) * 24.0 ? -1 : 1));",
            "                    var843 = (e1Dir == var813 ? e1.affects[96].length > 0 || e1.affects[100].length > 0 : false);",
            "                    var843 = !var843;",
        ),
    ),
    (
        395,
        408,
        (
            "                var var846 = (owner8 == null ? e1.dir : ((owner8.cx + owner8.xr) * 24.0 < (e1.cx + e1.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        412,
        414,
        (
            "            if ((Std.is(e1, en.Mob) || Std.is(e1, en.inter.GoldNugget) || Std.is(e1, en.inter.ShieldPylon) || Std.is(e1, en.inter.KingsHandBomb)) && canHitTarget) {",
            "            return 1;",
        ),
    ),
    (415, 416, ()),
    (
        433,
        436,
        (
            "            var e1 = e.next();",
            "            if ((Std.is(e1, en.Mob) || Std.is(e1, en.inter.GoldNugget) || Std.is(e1, en.inter.ShieldPylon) || Std.is(e1, en.inter.KingsHandBomb)) && this.canHit(e1, null)) {",
            "            return 2;",
        ),
    ),
    (437, 438, ()),
    (446, 446, ("    var rpGen: Null<Int> = null;", "    var rpLoot: Null<Int> = null;")),
    (447, 447, ("    var rpMeta: Null<Int> = null;", "    var rpVisual: Null<Int> = null;")),
    (
        449,
        451,
        (
            "    if (rpGen != null) {",
            "        var918 = infosFlagsProps.genFlags & 1 << cast(rpGen, Int) != 0;",
        ),
    ),
    (
        452,
        454,
        (
            "        if (rpLoot != null) {",
            "            var918 = infosFlagsProps.lootFlags & 1 << cast(rpLoot, Int) != 0;",
        ),
    ),
    (
        458,
        460,
        (
            "                if (rpMeta != null) {",
            "                    var918 = infosFlagsProps.metaFlags & 1 << cast(rpMeta, Int) != 0;",
        ),
    ),
    (
        461,
        462,
        (
            "                    if (rpVisual != null) {",
            "                        var918 = infosFlagsProps.visualFlags & 1 << cast(rpVisual, Int) != 0;",
            "                    } else {",
            "                        var918 = true;",
            "                    }",
        ),
    ),
    (
        475,
        488,
        (
            "                var var960 = (entity == null ? owner12.dir : ((entity.cx + entity.xr) * 24.0 < (owner12.cx + owner12.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        498,
        519,
        (
            "                            var rpMid = 0.020833333333333332;",
            "                            var rpDX = owner13.cx + owner13.xr - (entity.cx + entity.xr);",
            "                            var rpDY = owner13.cy + owner13.yr - rpMid * owner13.hei - (entity.cy + entity.yr - rpMid * entity.hei);",
            "                            var977 = rpDX * rpDX + rpDY * rpDY;",
        ),
    ),
    (523, 524, ()),
)

# tool.weap.BehemothHammer.onExecute
# Recover the clamped charge predicate and captured attack parameters.
_CHARGE_LIMIT = (
    (
        4,
        5,
        (
            '    if (((var94 < 0.0 ? 0.0 : (var94 > 1.0 ? 1.0 : var94)) >= 1.0) || this.item.hasAffix("InstantCharge")) {',
            "        this.owner._level.viewport.shakeS(0.7, 1.0, 0.6);",
            "    } else {",
        ),
    ),
    (6, 8, ()),
    (10, 12, ("    var var113: Float = 0.2 * this.owner.dir;",)),
    (
        13,
        16,
        ("    if (owner3.life > 0 && !owner3.destroyed) {", "        var var7 = (var113 > 0.0 ? 1 : -1);"),
    ),
    (37, 38, ("        var owner5: en.Hero = this.owner;",)),
    (
        106,
        107,
        (
            "        var rpSoftp: Null<Bool> = null;",
            "        var p: HSprite = new HSprite(Assets.fxWeapon, atkFx2, 0);",
        ),
    ),
    (115, 117, ("        if (rpSoftp != null) {", "            p.smooth = rpSoftp;")),
    (132, 133, ("        super.playReleaseSfx(null, null);",)),
    (
        136,
        139,
        (
            '    if ((((var228 < 0.0 ? 0.0 : (var228 > 1.0 ? 1.0 : var228)) >= 1.0) || this.item.hasAffix("InstantCharge")) && super.get_curSkill() != null) {',
        ),
    ),
    (149, 150, ("    } else { var265 = false; }",)),
    (
        161,
        162,
        (
            "            var rpMap = ownerSpr.map;",
            "    if (cx >= 0 && cx < rpMap.wid && cy >= 0 && cy < rpMap.hei) {",
        ),
    ),
    (196, 197, ("        var owner8: en.Hero = this.owner;",)),
    (
        198,
        201,
        (
            "        for (d in 0...Std.int(cast(super.get_curSkillInf().props.limit, Float) + cast(super.get_curSkillInf().props.range, Float))) {",
            "            var cx = this.owner.cx + d * this.owner.dir;",
        ),
    ),
    (218, 219, ()),
    (
        220,
        221,
        (
            "                var rpDelayer = this.owner.delayer;",
            "                var rpX = (cx + 0.5) * 24.0;",
            "                var rpY: Float = (this.owner._level.map.getGroundY(cx, this.owner.cy) + 1) * 24;",
            "                rpDelayer.addS(null, function(): Void { shockWaveHit(rpX, rpY); }, (d - 1) * 0.05);",
        ),
    ),
)

# en.mob.S_Worm.behaviourAi
# Keep the owner captured and evaluate the ground and target queries in place.
_WORM_TARGET = (
    (1, 1, ("    var rpOwner = this;",)),
    (
        3,
        53,
        (
            "        var var21: Bool = this._level != null && (this._level == null ? null : this._level.map) != null && ((this._level == null ? null : this._level.map).hasColl(this.cx, this.cy + 1) && this.yr >= (this._level == null ? null : this._level.map).getGroundYr(this.cx, this.cy, this.xr, this.yr) && this.dy == 0.0 || !this.ignoreSlopes && Math.abs(this.dy) < 0.1 && ({ var slopeMap: LevelMap = (this._level == null ? null : this._level.map); var slopeX: Int = this.cx; var slopeY: Int = this.cy; slopeX >= 0 && slopeX < slopeMap.wid && slopeY >= 0 && slopeY < slopeMap.hei && slopeMap.collisions[slopeX + slopeY * slopeMap.wid] & 512 != 0; }));",
        ),
    ),
    (57, 58, ("    if (var132 || super.hasSkillCharging()) return;",)),
    (
        61,
        114,
        (
            "            var var196: Bool = this._level != null && (this._level == null ? null : this._level.map) != null && ((this._level == null ? null : this._level.map).hasColl(this.cx, this.cy + 1) && this.yr >= (this._level == null ? null : this._level.map).getGroundYr(this.cx, this.cy, this.xr, this.yr) && this.dy == 0.0 || !this.ignoreSlopes && Math.abs(this.dy) < 0.1 && ({ var slopeMap: LevelMap = (this._level == null ? null : this._level.map); var slopeX: Int = this.cx; var slopeY: Int = this.cy; slopeX >= 0 && slopeX < slopeMap.wid && slopeY >= 0 && slopeY < slopeMap.hei && slopeMap.collisions[slopeX + slopeY * slopeMap.wid] & 512 != 0; }));",
        ),
    ),
    (117, 117, ("            var var28: Float;",)),
    (
        124,
        128,
        (
            "                        var ctlHalf = 0.020833333333333332;",
            "                        var var34 = this.cx + this.xr - (aTarget3.cx + aTarget3.xr);",
            "                        var var211: Float = this.cy + this.yr - ctlHalf * this.hei;",
            "                        var var36: Float = aTarget3.cy + aTarget3.yr - ctlHalf * aTarget3.hei;",
            "                        var rpDy = var211 - var36;",
            "                        var28 = var34 * var34 + rpDy * rpDy;",
        ),
    ),
    (138, 139, ("                var rpFrames = 0.3 * this.cd.baseFps;",)),
    (143, 144, ("                    cd2._setF(-2092957696, rpFrames, false);",)),
    (160, 162, ("                for (var265 in 0...dh.elementsCount) {",)),
    (
        164,
        168,
        (
            "                    var272.score += (cast(dh.all[var265].item, Int) == rpOwner.aTarget.cx ? -10.0 : 0.0);",
        ),
    ),
    (170, 172, ("                for (var287 in 0...dh.elementsCount) {",)),
    (176, 177, ("                        var aTarget4: Entity = rpOwner.aTarget;",)),
    (182, 184, ("                for (var316 in 0...dh.elementsCount) {",)),
    (
        189,
        206,
        (
            "                        if (rpOwner.aTarget.cx < item6) {",
            "                            var aTarget5: Entity = rpOwner.aTarget;",
            "                            var var333 = (aTarget5 == null ? rpOwner.dir : ((rpOwner.cx + rpOwner.xr) * 24.0 > (aTarget5.cx + aTarget5.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        212,
        229,
        (
            "                            if (item6 < rpOwner.aTarget.cx) {",
            "                                var aTarget6: Entity = rpOwner.aTarget;",
            "                            var var346 = (aTarget6 == null ? rpOwner.dir : ((rpOwner.cx + rpOwner.xr) * 24.0 > (aTarget6.cx + aTarget6.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (240, 242, ("                for (var364 in 0...dh.elementsCount) {",)),
    (246, 247, ("                        var aTarget7: Entity = rpOwner.aTarget;",)),
    (252, 253, ("            var x1: Null<Int> = (cast dh : tool.DecisionHelper<Null<Int>>).getBest();",)),
    (
        265,
        315,
        (
            "            var var465: Bool = this._level != null && (this._level == null ? null : this._level.map) != null && ((this._level == null ? null : this._level.map).hasColl(this.cx, this.cy + 1) && this.yr >= (this._level == null ? null : this._level.map).getGroundYr(this.cx, this.cy, this.xr, this.yr) && this.dy == 0.0 || !this.ignoreSlopes && Math.abs(this.dy) < 0.1 && ({ var slopeMap: LevelMap = (this._level == null ? null : this._level.map); var slopeX: Int = this.cx; var slopeY: Int = this.cy; slopeX >= 0 && slopeX < slopeMap.wid && slopeY >= 0 && slopeY < slopeMap.hei && slopeMap.collisions[slopeX + slopeY * slopeMap.wid] & 512 != 0; }));",
        ),
    ),
    (
        319,
        320,
        (
            "                var var468: Int = (aTarget8 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (aTarget8.cx + aTarget8.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        329,
        331,
        (
            "                var rpDistance: Float = var491;",
            '                var var34 = cast(super.getOldSkillInfos("jumpAbove").props.distance, Float);',
            "                var61 = rpDistance >= var34;",
        ),
    ),
    (
        337,
        387,
        (
            "                var var65: Bool = this._level != null && (this._level == null ? null : this._level.map) != null && ((this._level == null ? null : this._level.map).hasColl(this.cx, this.cy + 1) && this.yr >= (this._level == null ? null : this._level.map).getGroundYr(this.cx, this.cy, this.xr, this.yr) && this.dy == 0.0 || !this.ignoreSlopes && Math.abs(this.dy) < 0.1 && ({ var slopeMap: LevelMap = (this._level == null ? null : this._level.map); var slopeX: Int = this.cx; var slopeY: Int = this.cy; slopeX >= 0 && slopeX < slopeMap.wid && slopeY >= 0 && slopeY < slopeMap.hei && slopeMap.collisions[slopeX + slopeY * slopeMap.wid] & 512 != 0; }));",
        ),
    ),
    (
        391,
        392,
        (
            "                    var var566: Int = (aTarget9 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (aTarget9.cx + aTarget9.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        417,
        467,
        (
            "                    var var722: Bool = this._level != null && (this._level == null ? null : this._level.map) != null && ((this._level == null ? null : this._level.map).hasColl(this.cx, this.cy + 1) && this.yr >= (this._level == null ? null : this._level.map).getGroundYr(this.cx, this.cy, this.xr, this.yr) && this.dy == 0.0 || !this.ignoreSlopes && Math.abs(this.dy) < 0.1 && ({ var slopeMap: LevelMap = (this._level == null ? null : this._level.map); var slopeX: Int = this.cx; var slopeY: Int = this.cy; slopeX >= 0 && slopeX < slopeMap.wid && slopeY >= 0 && slopeY < slopeMap.hei && slopeMap.collisions[slopeX + slopeY * slopeMap.wid] & 512 != 0; }));",
        ),
    ),
    (
        471,
        472,
        (
            "                        var var725: Int = (aTarget10 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (aTarget10.cx + aTarget10.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (
        499,
        500,
        (
            "                        var var827: Int = (aTarget11 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (aTarget11.cx + aTarget11.xr) * 24.0 ? -1 : 1));",
        ),
    ),
    (511, 511, ("                                    var ctlHalf = 0.020833333333333332;",)),
    (
        512,
        513,
        (
            "                                    var var864: Float = this.cy + this.yr - ctlHalf * this.hei - (aTarget2.cy + aTarget2.yr - ctlHalf * aTarget2.hei);",
        ),
    ),
    (542, 542, ("                                    var ctlHalf = 0.020833333333333332;",)),
    (
        543,
        544,
        (
            "                                    var var924: Float = this.cy + this.yr - ctlHalf * this.hei - (aTarget12.cy + aTarget12.yr - ctlHalf * aTarget12.hei);",
        ),
    ),
    (
        549,
        550,
        (
            "            var rpGoal = this.aTarget.cx;",
            "                                if (this.cx < rpGoal) {",
        ),
    ),
    (
        557,
        560,
        (
            "                                        move2.goto((var944 < aTargetCx ? var944 : aTargetCx), super.get_pf().walkY);",
        ),
    ),
    (
        562,
        563,
        (
            "                var rpHere = this.cx;",
            "                                    if (super.get_pf().left < rpHere) {",
        ),
    ),
    (
        566,
        569,
        (
            "                                        move3.goto((aTargetCx2 < left2 ? left2 : aTargetCx2), super.get_pf().walkY);",
        ),
    ),
    (579, 581, ()),
)

# pr.Level.generateSecretExit
# Preserve platform bounds, typed scoring reads and the second candidate search.
_EXIT_CANDIDATES = (
    (1, 1, ("    var rpOwner = this;",)),
    (6, 9, ("            for (pf in pfs) {",)),
    (15, 16, ("            while (var23 < var83) { var cx = var23++;",)),
    (
        17,
        20,
        (
            "                    if (!(pf.occupations != null && pf.occupations.exists(cx - pf.left) || cx - pf.left < 1 || pf.left + pf.wid - 1 - cx < 1)) {",
        ),
    ),
    (
        26,
        27,
        (
            "                                    var rpAbove = pfCollY - 1;",
            "                                    var37 = cx >= 0 && cx < map3.wid && rpAbove >= 0 && rpAbove < map3.hei && map3.collisions[cx + rpAbove * map3.wid] & 512 != 0;",
        ),
    ),
    (37, 38, ("                } else { var145 = false; }",)),
    (41, 41, ("                            var spotK10: Int = 25;",)),
    (47, 48, ()),
    (62, 64, ("            for (var171 in 0...dh.elementsCount) {",)),
    (70, 72, ("            for (var194 in 0...dh.elementsCount) {",)),
    (84, 86, ("            for (var225 in 0...dh.elementsCount) {",)),
    (91, 93, ("            for (var249 in 0...dh.elementsCount) {",)),
    (98, 100, ("            for (var276 in 0...dh.elementsCount) {",)),
    (105, 107, ("            for (var303 in 0...dh.elementsCount) {",)),
    (112, 114, ("            for (var330 in 0...dh.elementsCount) {",)),
    (119, 121, ("            for (var357 in 0...dh.elementsCount) {",)),
    (
        123,
        124,
        (
            "                    var rpItem: { var cx: Int; var cy: Int; var pf: Platform; } = dh.all[var357].item;",
        ),
    ),
    (146, 147, ("            while (var402 < var410) { var cx = var402++;",)),
    (
        148,
        151,
        (
            "                    if (!(pf.occupations != null && pf.occupations.exists(cx - pf.left) || cx - pf.left < 2 || pf.left + pf.wid - 1 - cx < 2)) {",
        ),
    ),
    (152, 152, ("                            var spotK11: Int = 25;",)),
    (158, 159, ()),
    (162, 163, ("                } else { var446 = false; }",)),
    (169, 171, ("            for (var453 in 0...dh.elementsCount) {",)),
    (185, 187, ("            for (var490 in 0...dh.elementsCount) {",)),
    (
        191,
        192,
        (
            "                    var map6: LevelMap = rpOwner.map;",
            "                        var spotK12: Int = 0;",
        ),
    ),
    (198, 199, ()),
    (
        202,
        203,
        (
            "                        var map2: LevelMap = rpOwner.map;",
            "                            var spotK13: Int = 1;",
        ),
    ),
    (208, 209, ()),
    (223, 225, ("            for (var557 in 0...dh.elementsCount) {",)),
    (234, 236, ("            for (var596 in 0...dh.elementsCount) {",)),
    (
        238,
        239,
        (
            "                    var rpItem: { var cx: Int; var cy: Int; var pf: Platform; } = dh.all[var596].item;",
        ),
    ),
    (244, 246, ("            for (var634 in 0...dh.elementsCount) {",)),
    (
        251,
        252,
        (
            "                    var var59: Null<Int> = (cx4 - pf2.left < 0 || cx4 - pf2.left >= pf2.heights.length ? null : pf2.heights[cx4 - pf2.left]);",
        ),
    ),
    (
        258,
        259,
        (
            "                        var var676: Null<Int> = (cx5 - pf3.left < 0 || cx5 - pf3.left >= pf3.heights.length ? null : pf3.heights[cx5 - pf3.left]);",
        ),
    ),
)

# en.mob.boss.Collector.spawnMob
# Recover typed mob names and the three independent door callbacks.
_DOOR_CALLBACKS = (
    (
        2,
        15,
        (
            "    var mobs: Array<String> = this.rseed.arrayPick((cast (this.stepPhase2 == 1 ? this.arMobLevel1 : this.stepPhase2 == 2 ? this.arMobLevel2 : this.arMobLevel3) : Array<Dynamic>));",
        ),
    ),
    (16, 17, ()),
    (25, 26, ('        var lSpot = var15.getMarker("CustomSpot", "spawnMobLeft");',)),
    (27, 28, ("            var cadCx: Int;", "            cadCx = cad.cx;")),
    (36, 37, ("                var cadCy: Int;", "                cadCy = cad.cy;")),
    (
        45,
        80,
        (
            "                    cad.open(function(): Void {",
            "                        var var5: String = mobs[0];",
            "                        var var8: pr.Level = this._level;",
            "                        var cx2: Int = cad.cx;",
            "                        var cy2: Int = cad.cy;",
            "                        var var13: LevelMap = (this._level == null ? null : this._level.map);",
            "                        var id2: String = var13.id;",
            "                        var var15: User = (this._level == null ? null : this._level.game.user);",
            "                        var m: en.Mob = en.Mob.create(var5, var8, cx2, cy2, Cdb.getMobTier(id2, var15.br_numActivated()));",
            "                        m.spr.alpha = m.set_sprAlpha(0.0);",
            "                        m.lockAiS(1.0);",
            "                        var tw2: Tweenie = this.tw;",
            "                        var _tween: Tween = Tweenie.inlineL357(tw2, function(): Dynamic { return m.sprAlpha; }, function(_setV: Dynamic): Void { m.set_sprAlpha(cast(_setV, Float)); }, cast 0, 1.0, 250.0);",
            "                        this.unlockAi();",
            "                    });",
        ),
    ),
    (
        93,
        107,
        (
            '        var lSpot = var73.getMarker("CustomSpot", "spawnMobMiddle");',
            "        for (var22 in (cast pr.Level.inlineL41(this._level.entitiesByClass, 33199) : Array<en.deco.CollectorAddDoor>)) {",
            "            var cx3: Int;",
            "            cx3 = var22.cx;",
        ),
    ),
    (115, 116, ("                var cy3: Int;", "                cy3 = var22.cy;")),
    (
        124,
        125,
        (
            "                    var22.open(function(): Void {",
            "                        var var5: String = mobs[1];",
            "                        var var8: pr.Level = this._level;",
            "                        var cx2: Int = var22.cx;",
            "                        var cy2: Int = var22.cy;",
            "                        var var13: LevelMap = (this._level == null ? null : this._level.map);",
            "                        var id2: String = var13.id;",
            "                        var var15: User = (this._level == null ? null : this._level.game.user);",
            "                        var m: en.Mob = en.Mob.create(var5, var8, cx2, cy2, Cdb.getMobTier(id2, var15.br_numActivated()));",
            "                        m.spr.alpha = m.set_sprAlpha(0.0);",
            "                        m.lockAiS(1.0);",
            "                        var tw2: Tweenie = this.tw;",
            "                        var _tween: Tween = Tweenie.inlineL357(tw2, function(): Dynamic { return m.sprAlpha; }, function(_setV: Dynamic): Void { m.set_sprAlpha(cast(_setV, Float)); }, cast 0, 1.0, 250.0);",
            "                        this.unlockAi();",
            "                    });",
        ),
    ),
    (
        138,
        152,
        (
            '        var lSpot = var121.getMarker("CustomSpot", "spawnMobRight");',
            "        for (var221 in (cast pr.Level.inlineL41(this._level.entitiesByClass, 33199) : Array<en.deco.CollectorAddDoor>)) {",
            "            var cx4: Int;",
            "            cx4 = var221.cx;",
        ),
    ),
    (160, 161, ("                var cy4: Int;", "                cy4 = var221.cy;")),
    (
        169,
        170,
        (
            "                    var221.open(function(): Void {",
            "                        var var5: String = mobs[2];",
            "                        var var8: pr.Level = this._level;",
            "                        var cx2: Int = var221.cx;",
            "                        var cy2: Int = var221.cy;",
            "                        var var13: LevelMap = (this._level == null ? null : this._level.map);",
            "                        var id2: String = var13.id;",
            "                        var var15: User = (this._level == null ? null : this._level.game.user);",
            "                        var m: en.Mob = en.Mob.create(var5, var8, cx2, cy2, Cdb.getMobTier(id2, var15.br_numActivated()));",
            "                        m.spr.alpha = m.set_sprAlpha(0.0);",
            "                        m.lockAiS(1.0);",
            "                        var tw2: Tweenie = this.tw;",
            "                        var _tween: Tween = Tweenie.inlineL357(tw2, function(): Dynamic { return m.sprAlpha; }, function(_setV: Dynamic): Void { m.set_sprAlpha(cast(_setV, Float)); }, cast 0, 1.0, 250.0);",
            "                        this.unlockAi();",
            "                    });",
        ),
    ),
)

# tool.mod.CDBManager.expand
# Recover nested sheet types, comparator parameters and guarded iteration.
_SHEET_RECORDS = (
    (0, 0, ("@:analyzer(no_optimize)",)),
    (
        2,
        3,
        (
            "    var json: { var compress: Bool; var customTypes: Array<DynElem>; var format: String; var sheets: Array<{ var columns:Array<String>; var lines:Array<Dynamic>; var name:String; var props:{ var displayColumn:String; var displayIcon:String; var hasGroup:Null<Bool>; var hasIndex:Null<Bool>; var hide:Null<Bool>; var isProps:Null<Bool>; var level:{ var tileSets:Dynamic; }; var separatorTitles:Array<String>; }; var separators:Array<Int>; }>; } = (@:privateAccess (@:privateAccess new haxe.format.JsonParser(_cdbJson)).doParse());",
        ),
    ),
    (5, 6, ("        var columnNames: Array<String> = new Array();",)),
    (
        12,
        17,
        (
            '        _filesContent.set(subDir + "/" + "__STRUCTURE__.json", { content: haxe.format.JsonPrinter.print(sheetStruct, null, null), additionalData: "" });',
        ),
    ),
    (21, 23, ("            for (i in 0...sheet.separators.length) {",)),
    (
        29,
        30,
        (
            "            var var39: ((Dynamic, Dynamic) -> Int) = (a:tool.mod.CDBManager.CDBSeparator, b:tool.mod.CDBManager.CDBSeparator) -> Reflect.compare(a.lineIndex, b.lineIndex);",
        ),
    ),
    (
        34,
        44,
        (
            '        value = this.stringReplace(this.stringReplace(value, "\\"separatorTitles\\":null,", ""), "\\"separatorTitles\\":null", "");',
            '        _filesContent.set(subDir + "/" + "__PROPS__.json", { content: value, additionalData: "" });',
        ),
    ),
    (
        51,
        60,
        (
            "            while (separatorsCount > 0 && currentGroup + 1 < separatorsCount && lineIndex >= separators[currentGroup + 1].lineIndex) {",
            "                currentGroup++;",
        ),
    ),
    (
        71,
        76,
        ("                var i = 0;", "                while (i < lineids.length && fileName == null) {"),
    ),
    (
        106,
        112,
        (
            "            var content = haxe.format.JsonPrinter.print(line, null, null);",
            '            _filesContent.set(subDir + "/" + fileName + ".json", { content: content, additionalData: groupName + ";" + Std.string(currentGroup) });',
            '            fileList.push(fileName + ".json");',
        ),
    ),
)

# $Options.load
# Use a recursive local function and defer mask selection until after cache refresh.
_OPTIONS_RECURSION = (
    (1, 4, ("    function setObjectFields(obj: Dynamic, other: Dynamic): Void {",)),
    (6, 7, ("            var field = Reflect.field(other, fieldName);",)),
    (8, 9, ("                setObjectFields(Reflect.field(obj, fieldName), field);",)),
    (14, 16, ("    }",)),
    (
        17,
        18,
        (
            "    var readFile: ((String) -> Void) = function(rtLiftedArg0: String): Void {",
            "        var d: Dynamic;",
            "        try {",
            "            d = (@:privateAccess (@:privateAccess new haxe.format.JsonParser(tool.File.getBytes(rtLiftedArg0).toString())).doParse());",
            "        } catch (var3:Dynamic) {",
            "            d = null;",
            "        }",
            "        if (d != null) {",
            "            for (f in Reflect.fields(d)) {",
            "                var var11: Int;",
            '                if (f == "fullscreen") {',
            "                    var11 = (Reflect.field(d, f) == false ? 0 : 2);",
            "                    o.displayMode = var11;",
            "                } else {",
            "                    if (Reflect.hasField(o, f)) {",
            "                        try {",
            "                            var field: Dynamic = Reflect.field(d, f);",
            "                            if (Std.is(field, hl.types.ArrayBase)) {",
            "                                var savedArray: Array<Dynamic> = field;",
            "                                if (savedArray.length == 0) {",
            "                                    continue;",
            "                                }",
            "                                if (!(Reflect.isObject(savedArray[0]) && !Std.is(savedArray[0], String) && !Std.is(savedArray[0], hl.BaseType.Enum))) {",
            "                                    Reflect.setField(o, f, field);",
            "                                    continue;",
            "                                }",
            "                                    var localArray: Array<Dynamic> = Reflect.field(o, f);",
            "                                    var i: Int = 0;",
            "                                    while (i < savedArray.length) {",
            "                                        setObjectFields(localArray[i], savedArray[i]);",
            "                                        i++;",
            "                                    }",
            "                            } else {",
            "                                if (Reflect.isObject(field) && !Std.is(field, String) && !Std.is(field, hl.BaseType.Enum) && Reflect.field(o, f) != null) {",
            "                                        var fieldToSet: Dynamic = Reflect.field(o, f);",
            "                                        setObjectFields(fieldToSet, field);",
            "                                } else {",
            "                                    Reflect.setField(o, f, field);",
            "                                }",
            "                            }",
            "                        } catch (var8:Dynamic) {",
            "                        }",
            "                    }",
            "                }",
            "            }",
            "        }",
            "        if (o.genUniqId()) {",
            "            o.save();",
            "        }",
            "    };",
        ),
    ),
    (418, 420, ("        if (tool.DLC.installMaskCacheDirty) {",)),
    (429, 430, ()),
    (433, 433, ("        var var352: Bool;",)),
    (449, 450, ('        var a: Array<Null<Int>> = Reflect.field(o.get_keyboard(), "ui_prev");',)),
    (453, 454, ('        var a: Array<Null<Int>> = Reflect.field(o.get_keyboard(), "ui_next");',)),
)

# en.mob.boss.MamaTick.fixedUpdate
# Keep the grounded predicate in the attack scope.
_HARVEST_GROUND = (
    (0, 0, ("@:analyzer(ignore)",)),
    (1, 2, ()),
    (17, 17, ("                var rpHalf = 0.020833333333333332;",)),
    (
        18,
        19,
        (
            "                var var73: Float = this.cy + this.yr - rpHalf * this.hei - (hero2.cy + hero2.yr - rpHalf * hero2.hei);",
        ),
    ),
    (
        32,
        33,
        (
            "            var x = (this.cx + this.xr) * 24.0 + this.dir * cast(this.harvestInf.props.distance, Float) * 24.0 / cast(this.harvestInf.props.duration, Float) / 30.0 * super.getMoveSpeedMul();",
        ),
    ),
    (41, 47, ("                arm.rx += (this.cx + this.xr) * 24.0 - var83;",)),
    (
        60,
        61,
        (
            "            if (e1.life <= 0 || e1.destroyed) {",
            "                var137 = false;",
            "            } else {",
        ),
    ),
    (
        211,
        215,
        (
            "                        var rpHit0Var438 = (e1.cx + e1.xr) * 24.0;",
            "                        var rpHit0Var448 = (e1.cy + e1.yr) * 24.0 - e1.hei * 0.5;",
        ),
    ),
    (280, 282, ()),
    (
        289,
        293,
        (
            "                var var645: Float = cast(tick2, Float) * e1.cd.baseFps;",
            "                    var var10: Float;",
        ),
    ),
    (297, 299, ("                    var10 = Math.ffloor(var645 * 1000.0) / 1000.0;",)),
    (301, 302, ("                    if (!(get2 != null && var10 < get2.frames && false)) {",)),
    (304, 305, ()),
    (
        335,
        348,
        (
            "                    var var680: Float = cast(bump2, Float) * this.dir;",
            "                    var var734 = if (e1._level != null && (e1._level == null ? null : e1._level.map) != null){",
            "                            if (!(({ var var684: LevelMap;",
        ),
    ),
    (
        358,
        360,
        (
            "                                var702 = var684.collisions[e1Cx10 + var689 * var684.wid] & 1 != 0;",
        ),
    ),
    (
        363,
        410,
        (
            "                            var702; }) && e1.yr >= (e1._level == null ? null : e1._level.map).getGroundYr(e1.cx, e1.cy, e1.xr, e1.yr) && e1.dy == 0.0)) { if (!e1.ignoreSlopes && Math.abs(e1.dy) < 0.1) { var var716 = (e1._level == null ? null : e1._level.map); var var718 = e1.cx; var var719 = e1.cy; var718 >= 0 && var718 < var716.wid && var719 >= 0 && var719 < var716.hei && var716.collisions[var718 + var719 * var716.wid] & 512 != 0; } else { false; } } else { true; }",
        ),
    ),
    (411, 413, ("                        false;", "                    };")),
    (
        425,
        426,
        ("            var740 = ((this.cx + this.xr) * 24.0 > (hero3.cx + hero3.xr) * 24.0 ? -1 : 1);",),
    ),
)

_RECIPES = {
    "dc98eb92a51ebfff687aeee2a243752c845616774057241d771d9b9c9478cb60": (
        "loot_search",
        "local",
        "2252ec03d9d17258cf7c0fd74e40f0e3472989e9fb9fd98bcdbfff6d78874c3d",
        _LOOT_SEARCH,
    ),
    "8c50fd72716424e44aa78feabda18007f12d617ac91d51d140030cbe442658ab": (
        "track_reset",
        "local",
        "69ecc8fed8b577b45c900179bf60eee55c7a5f3a68b6ed3da86c238f53076051",
        _TRACK_RESET,
    ),
    "5fe10cb26a1a4376fd24c43bafe9bfb719b42fba62b0f498ce78c771390ef91f": (
        "sprite_velocity",
        "local",
        "ec8e265ba55ab09682046a28b79e81c44e982bfe303df415a645ae61b8288de2",
        _SPRITE_VELOCITY,
    ),
    "1041ecff846ef46a573b423bd7166af83057d73977ada5582d92a0e289fe78f1": (
        "input_edges",
        "compact",
        "23308ae65e0a99033a24e51ef80f6412a6bab96e0442d4fcc302a6961807d7b0",
        _INPUT_EDGES,
    ),
    "38a1687b11a82c245c898d0389a5c2a06ee09a0fb14fed5c00039de753a3acc6": (
        "critter_placement",
        "local",
        "fca89478a5e563a63e75b22c5220a672531591dd613f015367384526292ba335",
        _CRITTER_PLACEMENT,
    ),
    "32158b47bc9c0409dfc03e31f5c4eb38c7139d055cb67142021150c8e76f40dc": (
        "background_tiles",
        "local",
        "5d7d82cc3fc0f96adbd8e671386f11ee1234d027cc1204abf05f172581d72363",
        _BACKGROUND_TILES,
    ),
    "643a4450fae52cd0632ce9fd10a62c62e7228aa953c5b618b1e1829e1665c893": (
        "aim_direction",
        "area",
        "8ffc3b7c79e5174bdbe30caff14f17821f440750ca2b793365da1e32294fdf39",
        _AIM_DIRECTION,
    ),
    "48a6225df816f00454c280ede5db5c1f65a1c2644f08e47297b669898da5b04c": (
        "charge_limit",
        "local",
        "074d194407b5958d8c18ce4c82404e76ef35c4d2928438e58dba1d44591e5a04",
        _CHARGE_LIMIT,
    ),
    "525b3e8efc9c50f35492ad810f2bd8f6de740b8b0b0c7dd8d6749149a3c9e741": (
        "worm_target",
        "local",
        "e07979ed0e9ff393ef1a478a2b6ecf270b9aae03474397d6c7df54d2672d2365",
        _WORM_TARGET,
    ),
    "290d1b5b437cd8ffc5f6c3adff4698debc18d7bc2e695a0f8c3dc6e17ef92b43": (
        "exit_candidates",
        "local",
        "266182d53cf90953a89c1cb71fa4bf93f8af2ca051c3bd3440161b477c733690",
        _EXIT_CANDIDATES,
    ),
    "65499ff768a1eb4aeba3b237fdcdbad1d7ad5f8c763e098389b76601a93e7d7e": (
        "door_callbacks",
        "local",
        "5031b2e9a89c51bbebb730cc1a745e43b25d3bd57a8a6ad6e52445563ad3f798",
        _DOOR_CALLBACKS,
    ),
    "99f80e9e344598fe6684e6dda1cc1baae4399ddad8a24e8d19e0c7e72a1ba5d8": (
        "sheet_records",
        "local",
        "b51f80cd1e45250a2d5874de5b72e7c24878789995a0c3d9871218ccace07725",
        _SHEET_RECORDS,
    ),
    "82915f920d3bab50a449390a924393a954f4c2e803e5dd4d8d20e4fa386c488c": (
        "options_recursion",
        "local",
        "d4eaaddf6de4dafbe5a36d71aa6f60e89cafa08bf16c48b8a44c24abd9469dc1",
        _OPTIONS_RECURSION,
    ),
    "2531c62e63c946d46cbb8f869f232e07913a9c2c6f4fc6acb9aa72db949e739e": (
        "harvest_ground",
        "area",
        "cc060f01355a040da6dc4df4ed008c2a58dd233c6e81e4473112496da149374d",
        _HARVEST_GROUND,
    ),
}


def accepts_source(src):
    return isinstance(src, str) and _hash(src) in _RECIPES


def candidates(src, original, rebuilt, module="", *, area=None, **context):
    """Emit at most one source proposal for a supported paired mismatch."""
    if not accepts_source(src):
        return
    for record in (original, rebuilt):
        if not record or record.get("reason") or not all(record.get(k) for k in ("ops", "type", "digest")):
            return
    if original["type"] != rebuilt["type"] or original["digest"] == rebuilt["digest"]:
        return
    label, mode, expected, edits = _RECIPES[_hash(src)]
    body = _normalize(src, mode, area)
    if body is None or _hash(body) != expected:
        return
    if label == "track_reset":
        lines = body.splitlines()
        _animation_slots(lines)
        body = chr(10).join(lines)
    result = _apply(body, edits)
    if result and label == "track_reset":
        result = _expand_tracks(result)
    if result and result != src and result.count("{") - result.count("}") == src.count("{") - src.count("}"):
        yield label, result

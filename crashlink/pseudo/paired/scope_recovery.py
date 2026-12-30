"""Opt-in Haxe source proposals for inline calls, captured values and lexical scope.

These patterns target one generated project. They do not run as optimizations
on arbitrary Haxe input. The caller has to rebuild each proposed edit and
compare the entire affected closure tree. The normal decompiler is unchanged.
"""

import hashlib
import re
import textwrap

from . import branch_recovery as br
from . import callback_emitters as em
from . import channel_inputs
from . import ground_inputs as ground
from . import input_calls as ic
from . import lifetime_recovery as lr
from . import shape_recovery as sh
from .batch_inline import sink
from .shape_recovery import _eligible

_AREA_DIGEST = "6442ea364eb9ab7a780adc536ddb2319fb81ad8af6458befd7546cc0a7b2970a"


def area_template(source):
    """Recognize the previously verified predicate inside a local helper."""
    start = "            if (opponent1.life > 0 && !opponent1.destroyed) {"
    end = "            if (var34) {"
    if source.count(start) != 1:
        return None
    a = source.index(start)
    b = source.find(end, a)
    if b < 0:
        return None
    result = textwrap.dedent(source[a:b]).rstrip()
    return result if hashlib.sha256(result.encode()).hexdigest() == _AREA_DIGEST else None


def compress(t):
    return sink(sh.compact(t))


def hit_predicates(t, area, count):
    """Keep the loop and its effects, rebuilding only the inlined hit tests."""
    if not area or hashlib.sha256(area.encode()).hexdigest() != _AREA_DIGEST:
        return None
    result = areas(t, area)
    if len(set(re.findall(r"\brpHit(\d+)\w*", result))) != count:
        return None
    return result


def plant(t, area):
    return hit_predicates(compress(ground._ground_support(t)), area, 3)


def shock(t, area):
    t = hit_predicates(compress(t), area, 1)
    if t is None:
        return None
    t = t.replace(
        "var survivalTier2: Int = this.survivalTier;",
        "var rpTier = this.brutalityTier;\n                        var survivalTier2: Int = this.survivalTier;",
    ).replace("this.brutalityTier +", "rpTier +")
    t = t.replace("cd4._setF(", "cd4._setS(").replace(
        "0.039999999999999994) * this.cd.baseFps", "0.039999999999999994)"
    )
    return disc_alias(wid_read(t))


def jumping(t, area):
    t = hit_predicates(compress(ground._ground_support(t)), area, 1)
    if t is None:
        return None
    t = lr.half_height(br.reversepos(t))
    t = t.replace("this, oldSkillInfos.power, null, e1", "this, power3, null, e1")
    for dst, src, amount in [("dir3", "dir2", "0.6"), ("dir5", "dir4", "0.03")]:
        t = t.replace("var " + dst + ": Float = this.dir;", "var " + dst + ": Float = " + src + ";")
        t = t.replace(dst + " * " + amount, dst + " * var31")
    return target_reads(touch_traps(hit_cooldown(t)))


def bird(t):
    # End the direction temporary before the next call takes a reference.
    t = turning(escape_order(early_cd(switch_mode(compress(t)))))
    return t.replace("var rpCrow356", "{ var rpCrow356", 1).replace(
        "var cd9: Cooldown =", "}\n                var cd9: Cooldown =", 1
    )


def castle_room(t):
    t = "@:analyzer(ignore) " + compress(sh.spriteopts(t))
    t = t.replace(
        "if (specificJunkName == null || 0 < 0 ||",
        "var rpFrame = 0;\n                if (specificJunkName == null || rpFrame < 0 ||",
    )
    t = t.replace(".frames.length <= 0)", ".frames.length <= rpFrame)")
    return right_slot(left_slot(room_light(room_grid(t))))


def garden(t):
    t = compress(t).replace("if (0 < 0 ||", "var rpFrame = 0;\n    if (rpFrame < 0 ||")
    t = re.sub(
        r"^( +)var (\w+): Int = (\w+\.(?:length|wid|hei));\n\1for \((\w+) in 0\.\.\.\2\)",
        r"\1for (\4 in 0...\3)",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(r"^( +)var26 = grid.leftPos;\n", "", grid_edges(t), flags=re.MULTILINE)
    t = t.replace(".frames.length <= 0)", ".frames.length <= rpFrame)")
    return grid_scope(grid_locals(t))


def life_bar(t, o, b, module):
    t = compress(channel_inputs.recover(t, o["ops"], b["ops"], ""))
    return capture_order(scale_steps(step_sprite(t, module)))


def charged(t, module):
    t = compress(lr.multictx(t, module))
    return charge_bindings(join_charge(t))


def water_effects(t):
    t = compress(t)
    t = t.replace("var t: Array<Int> = [0];", "var t: Int = 0;")
    t = re.sub(r"var (var\d+): Array<Int> = t;\s+\1\[0\]\+\+;", "t++;", t)
    t = t.replace("t[0]", "t")
    if len(em._VIEW.findall(t)) != len(em._INIT.findall(t)) or len(em._VIEW.findall(t)) < 2:
        return None
    return em._VIEW.sub(em._view, em._INIT.sub(em._init, t)).replace(
        "Float, ?Null<Bool>) -> Float", "Float, ?Bool) -> Float"
    )


def water_pools(t):
    t = water_effects(t)
    if not t:
        return None
    t = t.replace("in (cast p : Array<{ var b: h2d.Bitmap; var dx: Float; }>)", "in p")
    t = t.replace(
        "this.waterPools = [];",
        "this.waterPools = cast ([] : Array<Array<{ var b: h2d.Bitmap; var dx: Float; }>>);",
    )
    t = t.replace("<< 24 | lmapBiome.water;", "<< 24 | water2;")
    t = re.sub(
        r"^( +)var mWidth: Int = m.width;\n\1for \(i in 0\.\.\.mWidth\)",
        r"\1for (i in 0...m.width)",
        t,
        flags=re.MULTILINE,
    )
    for n in ("2", "3"):
        t = t.replace(f"(rng{n}.seed * 16807.0)", f"(seed{n} * 16807.0)", 1)
        t = t.replace(f"levelFx{n}.emitters.push(", f"emitters{n}.push(")
    t = re.sub(
        "var var201: Null<Int> = (.*);\\s+var bitmap: h2d.Bitmap = new h2d.Bitmap\\(h2d.Tile.fromColor\\(cast\\(var201, Int\\)",
        r"var bitmap: h2d.Bitmap = new h2d.Bitmap(h2d.Tile.fromColor(cast((\1 : Null<Int>), Int)",
        t,
    )
    t = t.replace("var var254: Int;", "var rpAmp = var236 * 10.0;\n            var var254: Int;").replace(
        "x + var236 * 10.0 * var254", "x + rpAmp * var254"
    )
    return surface(t)


def ship(t):
    t = water_effects(t)
    if not t:
        return None
    t = re.sub(
        r"bubblesEmitter.onUpdate = \(\) -> (this.level.fx.shipwreckSeaBubbles\(.*\));",
        r"bubblesEmitter.onUpdate = function(): Void { \1; };",
        t,
    )
    return surface(t)


_SPRITE_DIGEST = "44f11ad5939a873ee84615e54819efbaad2f7cd21df6c6f2ee5a72f1458f60b1"


def sprite_template(source):
    """Require the expected inline setter from the local Haxe project."""
    header = "    public inline function set(l: SpriteLib,"
    if source.count(header) != 1:
        return None
    a = source.find("\n", source.index(header)) + 1
    b = source.find("\n    }", a)
    if a <= 0 or b < 0:
        return None
    body = textwrap.dedent(source[a:b])
    return body if hashlib.sha256(body.encode()).hexdigest() == _SPRITE_DIGEST else None


def local_ui(t, m):
    # Restore the wrapper before folding input calls and unboxing mutable locals.
    t = compress(ic.fold(compress(lr.multictx(t, m))))
    if "__anon_" in t:
        raise ValueError("unresolved callback")
    return boxed(t)


def widget(t, module, sprite):
    if not sprite or hashlib.sha256(sprite.encode()).hexdigest() != _SPRITE_DIGEST:
        raise ValueError("setter mismatch")
    t = local_ui(t, module)
    if "function addListWidget(" in t:
        u = list_new(lr.gui_key(sprite_new(t)))
        return flowguard(maxw(adjustentry(spritecall(u, sprite))))
    t = spritecall(tile_new(sprite_new(t)), sprite)
    if "function createSliderWidget(" in t:
        return clamp_slider(slidebar(t))
    if "function createNumberWidget(" in t:
        return numeric_entry(t)
    t = re.sub(r"var var9: Int = (.*);\s+value = var9;", r"value = \1;", t)
    a = t.index("iconFlow.reflow();")
    return t[:a] + t[a:].replace("(curNum >= i ? 1.0 : 0.25)", "i <= curNum ? 1.0 : 0.25", 1)


def slopes(t):
    t = compress(t)
    for pos, size in (("cx", "wid"), ("cy", "hei")):
        sym = "lmap" + size.capitalize()
        t = re.sub(
            r"var "
            + sym
            + r": Int = this\.lmap\."
            + size
            + r";\s+for \("
            + pos
            + r" in 0\.\.\."
            + sym
            + r"\)",
            f"for ({pos} in 0...this.lmap.{size})",
            t,
        )
    if t.count("cy - 1") < 4 or t.count("cy + 1") < 4 or t.count(" & 512 ") < 7:
        return None
    return slope_pivots(probe_neighbors(t))


def pet_shot(t):
    """Fold the fast-check fallback while preserving repeated receiver loads."""
    t = boxed(compress(sh.ranges(t, 3)))
    if t.count("var rpRng:") != 1 or "var shootAng: Float = 0.0;" not in t:
        return None
    t = t.replace(
        "createFromHeroItem(var578, var55.item, dps * t)", "createFromHeroItem(var578, item18, dps * t)"
    )
    u = fold_cooldowns(t)
    if t.count("if (this.cd != null)") - u.count("if (this.cd != null)") != 3:
        return None
    u = buff_reads(u)
    if u.count(" = this._buffedInfCache = ") != 3:
        return None
    return u


def mandibles(s):
    t = compress(s)
    t = mandible_pivots(t)
    if t.count("var rpSoft") != 12 or t.count("Rand = this.rseed;") != 6:
        return None
    return animation_owner(t)


def minimap(s):
    t = compress(s)
    t = re.sub(r"var var11: Int = cellsScale;\s+for \(px in 0\.\.\.var11\)", "for (px in 0...cellsScale)", t)
    t = t.replace("curColor2, var46.cells.tile);", "curColor2, cells2.tile);").replace(
        "curColor3, var70.cells.tile);", "curColor3, cells5.tile);"
    )
    if t.count("x * cellsScale, y * cellsScale,") < 2 or t.count("var31 = false;") != 3:
        return None
    t = map_flags(map_grid(cell_colors(t)))
    return re.sub(r"\n\s*\n", "\n", t)


def pause_resize(s):
    if s.count("this.options[this.curOptionId].t.set_textColor(16777215);") != 2:
        return None
    t = pause_title(s)
    if "var itemDescHei:" in t:
        return pause_layout(t)
    t = pause_layout(backpack_size(t))
    t = amulet_width(icon_width(t))
    t = color_scope(menu_height(release_locals(t)))
    # Let the three lookups use one error path, reloading the key each time.
    t = t.replace("var var219: String =", "rpGuiKey =").replace("var219", "rpGuiKey")
    return t.replace("var rpGuiKey2 =", "rpGuiKey =").replace("rpGuiKey2", "rpGuiKey")


def water_mask(s):
    t = water_test(compress(s))
    if t.count("var rpBit") != 8 or t.count("var rpMap =") != 1:
        return None
    return t


def tower_layout(s):
    t = compress(s)
    if t.count("getBestFit(c.wid * 24,") != 4 or t.count("for (i in 0...nramps)") != 1:
        return None
    return tile_indices(tower_windows(corner_tiles(t)))


def title_scene(s):
    t = compress(s)
    t = t.replace(
        "if (0 < 0 || !titleLib2.groups.exists(",
        "var rpFrame = 0;\n        if (rpFrame < 0 || !titleLib2.groups.exists(",
    )
    t = t.replace(
        'groups.get("titleFrontGrass") : LibGroup).frames.length <= 0',
        'groups.get("titleFrontGrass") : LibGroup).frames.length <= rpFrame',
    )
    if t.count(".smooth = null;") != 6 or t.count("var rpFrame") != 1:
        return None
    return title_grass(title_sprites(t))


_BE_DIGEST = "2679bbdb012b2ef4f3a80d1310f1b2a7d04c14fd98c1e5486c76623da803aefe"


def batch_template(source):
    """Read the local batch-element setter only when its body is known."""
    header = "    public function set(l: SpriteLib,"
    if source.count(header) != 1:
        return None
    a = source.find("\n", source.index(header)) + 1
    b = source.find("\n    }", a)
    if a <= 0 or b < a:
        return None
    body = textwrap.dedent(source[a:b])
    return body if hashlib.sha256(body.encode()).hexdigest() == _BE_DIGEST else None


def torch_glow(s, batch):
    if not batch or hashlib.sha256(batch.encode()).hexdigest() != _BE_DIGEST:
        return None
    return use_batch_sprite(compress(s), batch)


def forgebase(t):
    t = lr.gui_key(t)
    a = t.index("    var var35: Float")
    b = t.index("    this.fb =", a)
    t = t[:a] + "    cd2._setCd(33554432, 0.15 * this.cd.baseFps, false, null);\n" + t[b:]
    t = (
        t.replace("    var zzSmooth0: Null<Bool> = null;\n", "")
        .replace(
            "    var fb2: FlowBox", "    var zzSmooth0: Null<Bool> = null;\n    var fb2: h2d.Object<Dynamic>"
        )
        .replace('new HSprite(Assets.ui, "walterWhite")', 'new HSprite(Assets.ui, "walterWhite", 0)')
    )
    a = t.index("    var var176:")
    b = t.index("    this.fCount =", a)
    z = t[t.index("cast { acts: [14]", a) : t.index(";\n    super.createControlLabel", a)].replace(
        ";\n    var176[1] = cast {", ",\n        cast {"
    )
    t = t[:a] + "    super.createControlLabel([" + z + "]);\n" + t[b:]
    t = t.replace(
        "() -> this.fBars.set_verticalSpacing(Std.int(this.get_pixelScale() * 5.0));",
        "function(): Void { this.fBars.set_verticalSpacing(Std.int(this.get_pixelScale() * 5.0)); };",
    )
    t = t.replace(
        "while (this.currentIdx < this.choices.length) {\n            if (!this.choices[this.currentIdx].isDisabled) {\n                break;\n            }",
        "while (this.currentIdx < this.choices.length && this.choices[this.currentIdx].isDisabled) {",
    )
    a = t.index("    var fbY:")
    b = t.index("    var _tween:", a)
    return t[:a] + t[b:].replace(
        "fbY + var327",
        "this.fb.y + (Pkg_libs_Process.CUSTOM_STAGE_HEIGHT > 0 ? Pkg_libs_Process.CUSTOM_STAGE_HEIGHT : hxd.Window.getInstance().get_height())",
    )


def areas(t, pattern):
    reg = re.compile(
        r"^( +)if \((\w+)\.life > 0 && !\2\.destroyed\) \{\n\1    if \(\2\.useRectHitbox\) \{\n\1        if \((\w+)\.isCircle\) \{",
        re.MULTILINE,
    )
    for j, m in reversed(list(enumerate(reg.finditer(t)))):
        pad, e, area = m.groups()
        end = re.compile(
            r"^" + pad + r"\} else \{\n" + pad + r"    (\w+) = false;\n" + pad + r"}$", re.MULTILINE
        ).search(t, m.end())
        if not end:
            continue
        old = t[m.start() : end.end()]
        if (
            old.count(area + ".isCircle") != 2
            or old.count(area + ".relativeTo") < 15
            or old.count(".useRectHitbox") != 1
            or len(old.splitlines()) > 1300
            or old.count(end[1] + " = ") < 4
        ):
            continue
        ren = {s: f"rpHit{j}" + s.title() for s in re.findall(r"\bvar (\w+)", pattern)}
        ren.update(area2=area, opponent1=e, var34=end[1])
        new = re.sub(r"(?<!\.)\b\w+\b", lambda m, ren=ren: ren.get(m[0], m[0]), pattern)
        t = t[: m.start()] + textwrap.indent(new, pad) + t[end.end() :]
    return t


def wid_read(t):
    return re.sub(
        r"^( +)var (\w+): Int = (\w+)\.wid;\n\1([^\n]*?\3\.collisions\[.*? \* )\2\]",
        r"\1\4\3.wid]",
        t,
        flags=re.MULTILINE,
    )


def disc_alias(t):
    a = t.index("for (var55 in Bresenham.getDisc")
    b = t.index("this.pts =", a)
    t = t[:a] + t[a:b].replace("this._level", "rpOwner._level") + t[b:]
    return t.replace("    super.fixedUpdate();", "    var rpOwner = this;\n    super.fixedUpdate();", 1)


def switch_mode(t):
    a = t.index("if (!this.fixed && !this.cd.fastCheck.exists(331350016)) {")
    b = t.index("\n", a)
    c = t.index("\n        } else {\n            if (!this.cd.fastCheck.exists(360710144)", b)
    d = t.index("\n        }", c + 18)
    return (
        t[:a]
        + "if (this.fixed || this.cd.fastCheck.exists(331350016)) {"
        + t[c + len("\n        } else {") : d]
        + "\n        } else {"
        + t[b:c]
        + t[d:]
    )


def early_cd(t):
    def emit(m):
        pad, owner, prefix, _func = m.groups()
        k = "rpFps" + owner
        return (
            m[0]
            .replace(prefix, prefix + pad + "var " + k + " = this.cd;\n", 1)
            .replace("this.cd.baseFps", k + ".baseFps")
        )

    return re.sub(
        r"^( +)var (cd\d+): Cooldown = this\.cd;\n((?:\1var var\d+: Float;\n)?)(\1\2\._setCd\([^\n]*?this\.cd\.baseFps[^\n]+)",
        emit,
        t,
        flags=re.MULTILINE,
    )


def escape_order(t):
    for j in ["356", "474"]:
        a = t.index("var var" + j + ":")
        b = t.index("\n", t.index("this.dir = var", a))
        t = (
            t[:a]
            + "var rpCrow"
            + j
            + " = this;\n                "
            + t[a:b].replace("this.dir", "rpCrow" + j + ".dir")
            + t[b:]
        )
    t = t.replace("var rpFpscd13 = this.cd;", "").replace("rpFpscd13.baseFps", "this.cd.baseFps")
    t = re.sub(
        r"if \(this.fleeDist2 >= (.*?) && e.canBeDetected",
        r"var rpDist = \1;\n            if (this.fleeDist2 >= rpDist && e.canBeDetected",
        t,
    )
    return t.replace(
        "-((this.cx + this.xr) * 24.0 < (e.cx + e.xr) * 24.0 ? 1 : -1)",
        "{ var rpEx = (e.cx + e.xr) * 24.0; -((this.cx + this.xr) * 24.0 < rpEx ? 1 : -1); }",
    )


def turning(t):
    for j in ["356", "474"]:
        dst = "var" + str(int(j) + 2)
        a = t.index("var " + dst + ":")
        b = t.index("rpCrow" + j + ".dir = " + dst + ";", a) + len("rpCrow" + j + ".dir = " + dst + ";")
        t = (
            t[:a]
            + "rpCrow"
            + j
            + ".dir = var"
            + j
            + " > 0 ? 1 : var"
            + j
            + " < 0 ? -1 : rpCrow"
            + j
            + ".dir;"
            + t[b:]
        )
    return t


def hit_cooldown(t):
    a = t.index("var var709:")
    b = t.index("var739 = !var717;", a) + len("var739 = !var717;")
    t = (
        t[:a]
        + "var739 = !cd4._hasSetF(1728053248 | (e1.__uid & 2097151), 2.0 * this.cd.baseFps, false);"
        + t[b:]
    )
    return t


def touch_traps(t):
    a = t.index("if (!Std.is(trap,")
    b = t.index(" || trap.cx", a)
    c = t.index("trap.onTouch(this);", b) + len("trap.onTouch(this);")
    return (
        t[:a]
        + "if (("
        + t[a + 4 : b].replace("!Std.is", "Std.is").replace(" && ", " || ")
        + ") && trap.cx == this.cx && trap.cy == this.cy) {\n            trap.onTouch(this);\n        }"
        + t[c:]
    )


def target_reads(t):
    t = t.replace("var aTarget6: Entity = aTarget5;", "var aTarget6: Entity = this.aTarget;").replace(
        "aTargetCx: Float = aTarget7.cx", "aTargetCx: Float = this.aTarget.cx"
    )
    t = re.sub(
        "if \\(var806 && !super.isUnconscious\\(\\)\\) \\{\\s+if \\((.*?)\\) \\{(.*?)\\s+} else \\{\\s+var820 = false;\\s+}\\s+} else \\{",
        "if (var806 && !super.isUnconscious() && \\1) {\\2\\n    } else {",
        t,
        flags=re.DOTALL,
    )
    t = re.sub(
        "if \\((aTarget\\d) == null\\) \\{\\s+(var\\d+) = this.dir;\\s+} else \\{\\s+\\2 = \\((.*?) \\? -1 : 1\\);\\s+}",
        "if (\\1 == null) { \\2 = this.dir; } else if (\\3) { \\2 = -1; } else { \\2 = 1; }",
        t,
    )
    return t


def light_bits(t):
    t = t.replace("    var var41: Int;\n", "").replace(
        "var41 = Std.int(this.lastStable.y", "var var41: Int = Std.int(this.lastStable.y"
    )
    for ix, x, y, id_, v, b in [
        ("2", "l", "l", "290", "46", "45"),
        ("3", "lastStable", "l", "347", "352", "55"),
        ("4", "l", "lastStable", "408", "413", "60"),
    ]:
        start = t.index("\n", t.index("var levelMap" + ix + ": LevelMap"))
        end = t.index("if (var" + id_ + " >=", start)
        pad = t[t.rindex("\n", start, end) + 1 : end]
        bit = "rpBit" + ix
        t = (
            t[:start]
            + "\n"
            + pad
            + f"var {bit} = 0;\n"
            + pad
            + f"var var{id_}: Int = Std.int(this.{x}.x / 24.0) + Std.int(this.{y}.y / 24.0) * levelMap{ix}.wid;\n"
            + pad
            + t[end:]
        )
        if ix == "2":
            t = t[:start] + "\n" + pad + "var var45: Bool;" + t[start:]
        a = t.index("\n", t.index("var var" + v + ": SpotFlags", start))
        z = t.index("\n" + pad + "}", a)
        check = f"var{v} != null && (31 < {bit} ? var{v}.high : var{v}.low) & (1 << {bit}) != 0"
        expr = f"var{b} = {check};"
        t = t[:a] + "\n" + pad + "    " + expr + t[z:]
    return t


def pivotfirst(t):
    return re.sub(
        r"^((?:([ ]+)if \(\w+ == null\) \{\n\2    \w+ = 0(?:\.0)?;\n\2}\n)(?:\2if \(\w+ == null\) \{\n\2    \w+ = 0(?:\.0)?;\n\2}\n)*)(\2var \w+: Null<Bool> = null;\n\2var \w+: h2d.Object<Dynamic> = null;\n)",
        r"\3\1",
        t,
        flags=re.MULTILINE,
    )


def ranges(t):
    def emit(m):
        pad, _name, expr, mid, idx, lower = m.groups()
        return mid + pad + "for (" + idx + " in " + lower + "...(" + expr + ")) {"

    return re.sub(
        r"^( +)var (\w+): Int = ([\w.]+ [+-] [\w.]+);\n((?:\1var \w+: \w+;\n)*)\1for \((\w+) in ([\w.]+)\.\.\.\2\) \{",
        emit,
        t,
        flags=re.MULTILINE,
    )


def room_grid(t):
    t = ranges(pivotfirst(t))
    t = re.sub("^( +)var (tile2|tWidth): .*?;\\n", "", t, flags=re.MULTILINE)
    t = re.sub(
        "var var18: Int = var130.stack.length;\\s+var18 = var130.stack.length - 1;\\s+var130.stack\\[var18\\]",
        "var130.stack[var130.stack.length - 1]",
        t,
    )
    t = t.replace("var var62: Int = 0;", "var var62: Int;")
    for m, x in [("3", "cx - 1"), ("4", "cx - 1"), ("6", "cx + 1")]:
        a = t.index("var lmap" + m + ": LevelMap")
        a = t.index("\n", a)
        b = t.index("\n", t.index("}", a) if m == "3" else a + 1)
        t = (
            t[:a]
            + "\n                    var rpDx"
            + m
            + " = "
            + x
            + ";"
            + t[a:b].replace(x, "rpDx" + m)
            + t[b:]
        )
    t = t.replace("var62 = rpDx3 + cy * lmap3.wid;\n", "").replace(
        "var62 = lmap3.decoGrid[var62];", "var62 = lmap3.decoGrid[rpDx3 + cy * lmap3.wid];"
    )
    return t


def room_light(t):
    t = t.replace("            var var20: Float;\n", "")
    a = t.index("var20 = posX;")
    z = t.index("\n", t.index("super.addDecoLight(", a))
    t = (
        t[:a]
        + 'super.addDecoLight((posX : Float) + m.width * 0.5 * 24.0, posY + (m.height - 1) * 24, "CastleAlcoveLight");'
        + t[z:]
    )
    t = re.sub(
        "var20 = Math\\.random\\(\\);\\s+var20 = \\(var20 > 0\\.5 \\? 0\\.9 : 1\\.0\\);\\s+glow\\.alpha = var20;",
        "glow.alpha = Math.random() > 0.5 ? 0.9 : 1.0;",
        t,
    )
    t = (
        t.replace("    var px: Float;\n", "")
        .replace("                px = 0.0;", "                var px: Float = 0.0;")
        .replace(
            "                    px = (cx + 0.5) * 24.0;\n                    var py: Int",
            "                    var px = (cx + 0.5) * 24.0;\n                    var py: Int",
        )
    )
    a = t.index("if (!this.lmap.hasZoneDecoFlag(DecoFlag.OnGround")
    z = t.index("if (!this.lmap.hasZoneDecoFlag(DecoFlag.Water", a)
    t = (
        t[:a]
        + "if ((this.lmap.hasZoneDecoFlag(DecoFlag.OnGround, cx, cy, cWidth, 1, true) || this.lmap.hasZoneDecoFlag(DecoFlag.OnOneWay, cx, cy, cWidth, 1, true)) && "
        + t[z + 4 :]
    )
    t = t.replace(
        "var rngRandom: ((Int) -> Int);\n                rngRandom = this.rng.random;",
        "var rngRandom: ((Int) -> Int) = this.rng.random;",
    )
    return t


def left_slot(t):
    t = t.replace("            var var62: Int;\n", "").replace(
        "var62 = cx + cy * lmap13.wid;", "var var62 = cx + cy * lmap13.wid;"
    )
    a = t.index("if (rpDx3 >=")
    z = t.index("var hasLeftSpace:", a)
    t = (
        t[:a]
        + "var var62 = ("
        + t[a + 4 : t.index(") {", a)]
        + " ? lmap3.decoGrid[rpDx3 + cy * lmap3.wid] : 0) & 512;\n                    "
        + t[z:]
    )
    t = re.sub(
        "var var62 = \\((.*)\\) & 512;\\s+var hasLeftSpace: Bool;\\s+if \\(var62 != 0\\)",
        "var hasLeftSpace: Bool;\\n                    if ((\\1) & 512 != 0)",
        t,
    )
    return t


def right_slot(t):
    t = t.replace("var var229: Int = (", "rpDx6 = (").replace("if (var229 &", "if (rpDx6 &")
    return t


def no_seed(t):
    t = re.sub(
        r"^( +)((?:var )?(\w+)(?:: Float)? = )(\w+\.seed);\n\1\3 = \4 \* 16807\.0;",
        r"\1\2\4 * 16807.0;",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)(\w+) = (\w+\.(?:leftPos|rightPos|x|y|wid|hei|length));\n(?=\1\w+ = \3 [+\-*/])",
        "",
        t,
        flags=re.MULTILINE,
    )
    return t


def gridreads(t):
    t = re.sub(
        r"^( +)(?:var )?(\w+)(?:: Int)? = (\w+ \+ \w+ \* (\w+)\.wid);\n\1\2 = \4\.(decoGrid|collisions)\[\2\];",
        r"\1\2 = \4.\5[\3];",
        t,
        flags=re.MULTILINE,
    )
    return t


def collbool(t):
    return re.sub(
        r"^( +)if \((\w+) >= 0 && \2 < (\w+)\.wid && (\w+) >= 0 && \4 < \3\.hei\) \{\n((?:\1    [^\n]*\n){1,18}?)\1} else \{\n\1    (\w+) = true;\n\1}",
        lambda m: (
            m[1] + m[6] + " = " + m[3] + ".hasColl(" + m[2] + ", " + m[4] + ");"
            if ".collisions" in m[5] and " & 1;" in m[5]
            else m[0]
        ),
        t,
        flags=re.MULTILINE,
    )


def grid_edges(t):
    t = collbool(no_seed(t)).replace("            var25 = 1073741823;\n", "")
    t = t.replace(
        "var28 = curGrid.get_length();\n            if (var26 + holeLength < var28)",
        "if (var26 + holeLength < curGrid.get_length())",
    )
    t = re.sub(
        "var var106: Int = (.*);\\s+var28 = (.*);\\s+var30 = (.*);\\s+var30 -= (.*);\\s+var rightGrid: Grid = new Grid\\(var106, var28, var30\\);",
        "var rightGrid: Grid = new Grid(\\1, \\2, \\3 - (\\4));",
        t,
    )
    t = t.replace(
        "var25 = curGrid.get_length();\n            var25 += 1;\n            var25 -= holeLength;",
        "var25 = curGrid.get_length() + 1 - holeLength;",
    )
    t = t.replace(
        "var gridRightPos: Int = grid.rightPos;\n        for (x1 in grid.leftPos + 1...gridRightPos)",
        "for (x1 in grid.leftPos + 1...grid.rightPos)",
    )
    t = t.replace("var lmapRooms: Array<Room> = cast this.lmap.rooms;", "").replace(
        "in lmapRooms)", "in (cast this.lmap.rooms : Array<Room>))"
    )
    t = gridreads(t)
    t = sink(
        t.replace("    var var26: Int;\n", "")
        .replace("var26 = Std.int(var42);", "var var26 = Std.int(var42);")
        .replace("var26 = grid.leftPos - 1;", "var var26 = grid.leftPos - 1;")
    )
    return t


def grid_locals(t):
    t = re.sub("^( +)var (?:cx|cy|var28|var30|var25): Int;\\n", "", t, flags=re.MULTILINE)
    t = t.replace("cx = room.x + x;", "var cx = room.x + x;").replace(
        "cy = room.y + y;", "var cy = room.y + y;"
    )
    a = t.index("if (cx >= 0")
    z = t.index("addToGrids(cx, cy);", a)
    test = t[a + 4 : t.index(") {", a)]
    t = (
        t[:a]
        + "if (("
        + test
        + " ? lmap3.decoGrid[cx + cy * lmap3.wid] : 0) & flagsToTest == expectedResult) {\n                        "
        + t[z:]
    )
    a = t.index("var var97: Int")
    z = t.index("if (curGrid.get_length() < holeLength)", a)
    t = (
        t[:a]
        + "var holeLength: Int = (Std.int(var41) & 1073741823) % (length2 < var96 ? length2 : var96) + minHoleLength;\n            "
        + t[z:]
    )
    t = t.replace(
        "var25 = curGrid.get_length() + 1 - holeLength;", "var var25 = curGrid.get_length() + 1 - holeLength;"
    )
    t = re.sub(
        "var var26 = Std.int\\(var42\\);\\s+var26 = var26 & 1073741823;\\s+var26 = var26 % var25;",
        "var var26 = (Std.int(var42) & 1073741823) % var25;",
        t,
    )
    return t


def grid_scope(t):
    t = t.replace("var lmap4:", "{\n        var lmap4:")
    return t.replace("        for (x1 in grid.leftPos", "        }\n        for (x1 in grid.leftPos")


def step_sprite(t, module):
    t = lr.multictx(t, module)
    if t.count("if (!(0.0 < infectionValue))") != 1:
        raise ValueError("unrecognized reflow callback")
    return (
        t.replace(": HSpriteBE = cast null;", ": HSpriteBE;")
        .replace('new HSprite(Assets.ui, "walterWhite")', 'new HSprite(Assets.ui, "walterWhite", 0)')
        .replace("                var zzSmooth0: Null<Bool> = null;\n", "")
        .replace(
            "var fInfection2: h2d.Flow =",
            "var zzSmooth0: Null<Bool> = null;\n                var fInfection2: h2d.Object<Dynamic> =",
        )
    )


def scale_steps(t):
    a = t.index("if (!(0.0 < infectionValue))")
    z = t.index("var31 = this.oldState", a)
    u = t.index("this.fInfection.set_horizontalSpacing", z)
    u = t.index("\n", u)
    b = t.index("    };", u)
    body = t[z:u]
    body = re.sub(
        "var56 = 0;\\s+while \\(true\\) \\{\\s+var18 = steps.length;\\s+if \\(var56 >= var18\\) \\{\\s+break;\\s+}\\s+s = steps\\[var56\\];\\s+var56\\+\\+;",
        "for (s in steps) {",
        body,
    )
    body = re.sub(
        "(var\\d+) = (be\\w+);\\s+(var\\d+) = \\2.frameData.hei;\\s+\\1.scaleY = h / \\3;",
        "\\2.scaleY = h / \\2.frameData.hei;",
        body,
    )
    t = (
        t[:a]
        + "if (infectionValue > 0.0 || isAlwaysShown) {\n                "
        + body
        + "\n            }\n"
        + t[b:]
    )
    a = t.index("var var80:")
    b = t.index("var assetsUi3:")
    c = t.index("var var140:")
    z = t.index("this.fInfection.addChild(hSpriteBatch);")
    t = (
        t[:a]
        + "{\n                "
        + t[a:b]
        + "}\n                "
        + t[b:c]
        + "{\n                "
        + t[c:z]
        + "}\n                "
        + t[z:]
    )
    return re.sub(
        r"var106 = this.fInfection;\s+if \(isAlwaysShown\) \{\s+var108 = h;\s+} else \{\s+var108 = null;\s+}\s+var106.set_minHeight\(var108\);",
        "this.fInfection.set_minHeight(isAlwaysShown ? h : null);",
        t,
    )


def capture_order(t):
    t = re.sub(r"^    var be(?:ActiveStep|Background): HSpriteBE;\n", "", t, flags=re.MULTILINE)
    return t.replace(
        "    var stepMax:",
        "    var beActiveStep: HSpriteBE;\n    var beBackground: HSpriteBE;\n    var stepMax:",
    )


def join_charge(t):
    a = t.index("var var7:")
    b = t.index("this.animIndex = 0;")
    rows = re.findall("var7\\[\\d+\\] = cast (\\{.*?\\});", t[a:b])
    t = (
        t[:a]
        + "this.animations = ["
        + ",\n        ".join(rows).replace("animSpd: cast 1", "animSpd: (1 : Float)")
        + "];\n    "
        + t[b:]
    )
    t = t.replace("Array<Dynamic>", "Array<" + "Null<Bool>" + ">").replace(
        "var var160: Array<" + "Null<Bool>" + ">;", "var var160: Array<HSprite>;"
    )
    a = t.index("if (frame >= 0)")
    b = t.index("var var109:", a)
    match = re.search("var var88: .*? = (.*?);", t[a:b])
    if match is None:
        raise ValueError("Missing preload field")
    field = match[1]
    t = (
        t[:a]
        + "if (frame >= 0 && frame < "
        + field
        + ".preloadFrames) {\n                this.preloadFx.setFrame(frame);\n            } else "
        + t[t.rindex("if (this.preloadFx != null)", a, b) : b].replace(
            "            }\n            }\n", "            }\n"
        )
        + t[b:]
    )
    a = t.index("if (!((var109")
    b = t.index("var119 = wasDeclaredReady", a)
    c = t.index("            } else {", b)
    t = (
        t[:a]
        + t[a : t.index(")) {", a)].replace("if (!(", "if (")
        + ' || this.item.hasAffix("InstantCharge")) {\n                '
        + t[t.index("var119 = wasDeclaredReady", c) :]
    )
    return t.replace("playChargeSfx(null, null, false, null, null)", "playChargeSfx(null, null)")


def charge_bindings(t):
    t = t.replace(
        "wasDeclaredReady: Array<Null<Bool>> = [false];", "wasDeclaredReady: Bool = false;"
    ).replace("loadFX: Array<HSprite> = [null];", "loadFX: HSprite = null;")
    t = re.sub("^( +)var (?:var139|var160): Array<[^;]*;\\n", "", t, flags=re.MULTILINE)
    t = re.sub("var139 = wasDeclaredReady;\\s+var139\\[0\\]", "wasDeclaredReady", t)
    t = re.sub("var160 = loadFX;\\s+var160\\[0\\]", "loadFX", t)
    t = re.sub("var var2: Array<Null<Bool>> = wasDeclaredReady;\\s+var2\\[0\\]", "wasDeclaredReady", t)
    t = (
        t.replace("wasDeclaredReady[0]", "wasDeclaredReady")
        .replace("loadFX[0]", "loadFX")
        .replace(".loadFx, 1.0, null, null, null);", ".loadFx, (null : Array<Int>), null, null);")
    )
    t = re.sub(
        "var parent2: h2d.Object<Dynamic> = loadFX.parent;\\s+var var61: HSprite = loadFX;\\s+parent2.removeChild\\(var61\\);",
        "loadFX.parent.removeChild(loadFX);",
        t,
    )
    t = re.sub("var119 = wasDeclaredReady;\\s+if \\(!var119\\)", "if (!wasDeclaredReady)", t)
    return t


def surface(t):
    t = re.sub(
        "^( +)(var \\w+: Int = )Std.int\\(255.0\\) << 24",
        "\\1var rpAlpha = 255.0;\\n\\1\\2Std.int(rpAlpha) << 24",
        t,
        flags=re.MULTILINE,
    )
    if "function renderWaterPools(" in t:
        t = t.replace(
            "in this.waterPools)",
            "in (cast this.waterPools : Array<Array<{ var b: h2d.Bitmap; var dx: Float; }>>))",
        )
        a = t.index("var var103:")
        z = t.index("\n", t.index("levelFx.waterPoolSurface(", a))
        t = (
            t[:a]
            + "this.level.fx.waterPoolSurface(e1.x + rnd(14.0, e1.wid - 14.0), e1.y + rnd(0.0, 1.0, true));"
            + t[z:]
        )
        return t
    a = t.index("var x2: Float = e1.x;", t.index("while (i < var21)"))
    b = t.index("var var196:", a)
    t = (
        t[:a]
        + "pixelX = e1.x + rnd(14.0, e1.wid - 14.0);\n                pixelY = e1.y + rnd(0.0, 1.0, true);\n                var levelViewport2: Viewport = this.level.viewport;\n                "
        + t[b:].replace("pixelX - x3", "pixelX - levelViewport2.x")
    )
    t = t.replace("var wid3: Int = levelViewport2.wid;", "")
    for j in ("", "2", "3", "4"):
        s = "levelViewport" + j
        t = t.replace(
            "var " + s + ": Viewport = this.level.viewport;",
            "var " + s + ": Viewport = this.level.viewport;\n            var rpPad" + j + " = 100;",
        )
        for key in ("wid", "hei"):
            t = t.replace("(" + s + "." + key + " >> 1) + 100", "(" + s + "." + key + " >> 1) + rpPad" + j)
        t = re.sub(
            "if \\(\\(\\("
            + s
            + "\\.wid >> 1\\) \\+ (rpPad\\d*) : Float\\) >= \\((var\\d+) < 0.0 \\? -\\2 : \\2\\)\\)",
            "var rpAbs\\2 = \\2 < 0.0 ? -\\2 : \\2;\\n            if ((("
            + s
            + ".wid >> 1) + \\1 : Float) >= rpAbs\\2)",
            t,
        )
    return t


def boxed(t):
    items = re.findall("^ +var (\\w+): Array<([\\w.]+)> = \\[([-\\w.]+)\\];$", t, re.MULTILINE)
    for x, ty, v in items:
        if x not in ("v", "curNum", "mouseIsDown", "i", "shootAng") or t.count(x + "[0]") < 1:
            continue
        typ = ty if ty != "Dynamic" else "Bool" if v in ("true", "false") else "Dynamic"
        u = t.replace(f"var {x}: Array<{ty}> = [{v}];", f"var {x}: {typ} = {v};", 1)
        for y in re.findall("^ +(?:var )?(\\w+)(?:: Array<[\\w.]+>)? = " + x + ";$", u, re.MULTILINE):
            if not re.match("var\\d+", y) or u.count(y + "[0]") == 0:
                continue
            u = re.sub(
                "^( +)(?:var )?" + y + "(?:: Array<[\\w.]+>)? = " + x + ";\\n", "", u, flags=re.MULTILINE
            )
            u = re.sub("\\b" + y + "\\[0\\]", x, u)
        u = re.sub("(?<![\\w.])" + x + "\\[0\\]", x, u)
        t = u
    return t


def spritecall(t, pattern):
    pat = pattern

    def emit(m):
        pad, decl, group, owner = m.groups()
        z = re.sub(r"    if \(stopAllAnims.*?\n    \}", "", pat, flags=re.DOTALL)
        z = z.replace(
            "var pivot2: SpritePivot;",
            "var rpDefY = this.lib.defaultCenterY;\n        var pivot2: libs.heaps.slib.SpritePivot;",
        ).replace("pivot2.centerFactorY = this.lib.defaultCenterY;", "pivot2.centerFactorY = rpDefY;")
        z = re.sub(r"var var59: FrameData = (.*);\s+this.frameData = var59;", r"this.frameData = \1;", z)
        z = z.replace(": SpriteLib", ": libs.heaps.slib.AnimManager.SpriteLib").replace(
            ": LibGroup", ": libs.heaps.slib.SpriteLib.LibGroup"
        )
        z = re.sub(
            r"(?<![.\w])(?:l|g|frame|this)\b",
            lambda r: (
                {"l": "rpLib", "g": group, "frame": "rpFrame", "this": owner}[r[0]]
                if z[r.end() : r.end() + 2] != ": "
                else r[0]
            ),
            z,
        )
        return (
            pad
            + "{\n"
            + textwrap.indent(
                "var rpLib: libs.heaps.slib.AnimManager.SpriteLib = null;\n"
                + decl
                + "\nvar rpFrame = 0;\n"
                + z,
                pad + "    ",
            )
            + "\n"
            + pad
            + "}"
        )

    return re.sub(
        r"^( +)(var (\w+): String = [^;\n]+;)\n +(\w+)\.set\(null, \3\);", emit, t, flags=re.MULTILINE
    )


def sprite_new(t):
    def emit(m):
        pad, target, first, args, parent, mid, smooth = m.groups()
        if first + ".smooth = " not in t[m.end() : m.end() + 164]:
            return m[0]
        if args.count(", ") == 1:
            args += ", 0"
        return (
            pad
            + smooth
            + "\n"
            + (parent or "")
            + pad
            + target
            + "new HSprite("
            + args
            + ");\n"
            + mid.rstrip()
        )

    t = re.sub(
        r"^( +)((?:var )?(\w+)(?:: HSprite)? = )new HSprite\(([^;\n]+)\);\n(\1var \w+: h2d\.Object<Dynamic> = null;\n)?((?:\1[^\n]*\n){3,12}?)\1(var \w+: Null<Bool> = null;)",
        emit,
        t,
        flags=re.MULTILINE,
    )
    return pivotfirst(lr.gui_sprite(t))


def tile_new(t):
    t = re.sub(
        r"var tile2: h2d.Tile = bitmap.tile;\s+var tileWidth: Float = bitmap.tile.width;\s+var tile3: h2d.Tile = bitmap.tile;\s+var inter: h2d.Interactive = new h2d.Interactive\(tileWidth,",
        r"var inter: h2d.Interactive = new h2d.Interactive(bitmap.tile.width,",
        t,
    )
    t = re.sub(
        r"^( +)var (\w+): Int = (\w+\.length);\n((?:\1var \w+: [^=;]+;\n)*)\1for \((\w+) in 0\.\.\.\2\)",
        r"\4\1for (\5 in 0...\3)",
        t,
        flags=re.MULTILINE,
    )
    return t


def list_new(t):
    t = re.sub(
        "var var17: h2d.Object<Dynamic> = (.*);\\s+var optionWidget: (.*) = new (.*)\\(this, var17\\);",
        "var optionWidget: \\2 = new \\3(this, \\1);",
        t,
    )
    t = re.sub(
        "^( +)if \\((var\\d+) == null\\) \\{\\n((?:\\1[^\\n]*\\n){5})(\\1var zzSmooth\\d+: Null<Bool> = null;\\n)",
        "\\4\\1if (\\2 == null) {\\n\\3",
        t,
        flags=re.MULTILINE,
    )
    return t


def adjustentry(t):
    t = re.sub("var (var(?:70|95)): Int = i;\\s+if \\(\\1 ", "if (i ", t)
    return t


def maxw(t):
    def emit(m):
        pad, x, v = m.groups()
        r = "rpMax" + x
        a = [
            "var " + r + ": Float = " + v + ";",
            "var " + r + " = (" + v + " : Float);",
            "var " + r + ": Float; " + r + " = " + v + ";",
            "var " + r + ": Float = 0.0; " + r + " = " + v + ";",
        ][0 % 4]
        return pad + a + "\n" + pad + x + ".maxWidthWanted = " + r + ";"

    return re.sub("^( +)(mt|st|stateText)\\.maxWidthWanted = (.*);", emit, t, flags=re.MULTILINE)


def flowguard(t):
    for j, x in enumerate(["mt", "st", "stateText"]):
        if not 1 & 1 << j:
            continue
        a = t.index("var rpGuiKey" + ["", "4", "7"][j] + " = ")
        b = t.index(x + ".onResize();", a) + len(x + ".onResize();")
        t = t[:a] + "{\n        " + t[a:b] + "\n        }" + t[b:]
    return t


def slidebar(t):
    t = t.replace("(e) -> mouseIsDown = false;", "function(e: hxd.Event): Void { mouseIsDown = false; };")
    t = t.replace("var zzSmooth11: Null<Bool> = null;\n", "").replace(
        "if (var51 == null) {", "var zzSmooth11: Null<Bool> = null;\n    if (var51 == null) {"
    )
    t = t.replace(
        "st.maxWidthWanted = Std.int(var42 * 0.75);",
        "var rpMaxSt: Float = Std.int(var42 * 0.75);\n        st.maxWidthWanted = rpMaxSt;",
    )
    t = re.sub(
        "var var29: Int;\\s+if \\(bmpPivot < min\\).*?v = var29;",
        "v = bmpPivot < min ? min : max < v ? max : v;",
        t,
        flags=re.DOTALL,
    )
    t = re.sub(
        "var var41: Int = v;\\s+var var138: Bool;\\s+if \\(var41 < max\\)",
        "var var138: Bool;\\n    if (v < max)",
        t,
    )
    t = re.sub(
        "var var352: Int = v;\\s+var var466: Bool;\\s+if \\(min < var352\\)",
        "var var466: Bool;\\n    if (min < v)",
        t,
    )
    t = t.replace("var var100: Int =", "{ var var100: Int =").replace(
        "minWidth = var104;", "minWidth = var104; }"
    )
    return t


def clamp_slider(t):
    t = t.replace("var bmpPivot: Int = v;\n", "").replace(
        "v = bmpPivot < min ? min : max < v ? max : v;", "v = v < min ? min : v > max ? max : v;"
    )
    return t.replace("if (min < v) {", "if (v > min) {")


def numeric_entry(t):
    t = re.sub(
        r"var var442: Int;\s+if \(var436\).*?curNum = var442;",
        r"curNum = var436 ? nums.length - 1 : 0;",
        t,
        flags=re.DOTALL,
    )
    t = re.sub(
        r"var var\d+: CustomGame = this;\s+var waitingForSeed\d+: Bool = this.waitingForSeed;\s+var\d+.waitingForSeed = !waitingForSeed\d+;",
        "this.waitingForSeed = !this.waitingForSeed;",
        t,
    )
    a = t.index("var var485: tool.Controller.ControllerAccess;")
    b = t.index("if (var507) {", a)

    def key_check(receiver, key):
        token = "if (!" + receiver + ".manualLock"
        pos = t.index(token, a)
        guard = t[pos + 4 : t.index(") {", pos)]
        if "suspendTimer" not in guard or "exclusiveId" not in guard:
            raise ValueError("controller guards changed")
        return (
            "("
            + guard
            + " && ("
            + receiver
            + ".parent.mode & tool.Controller.ENABLE_KEY == 0 || "
            + key
            + " < 0 ? false : hxd.Key.isPressed("
            + key
            + ")))"
        )

    first = key_check("controller9", "var464")
    second = key_check("var485", "var487")
    t = (
        t[:a]
        + "var var507: Bool;\n                if ("
        + first
        + " || { var var485 = this.controller; var var487 = 96 + i; "
        + second
        + "; }) { var507 = true; } else { var507 = false; }\n                "
        + t[b:]
    )
    t = re.sub(
        r"var var529: Array<Dynamic> = nums;\s+var length2: Int = var529.length;\s+if \(var525 < var529.length - 1\)",
        "if (var525 < nums.length - 1)",
        t,
    )
    for q, i, cmp, x in [("3410", "++", "> 9", "0"), ("3411", "--", "< 0", "9")]:
        a = t.index("var var" + ("968" if q == "3410" else "1112") + ": Int")
        b = t.index("var var" + ("976" if q == "3410" else "1121") + ": Int", a)
        t = (
            t[:a]
            + "n"
            + i
            + ";\n                if (n "
            + cmp
            + ") n = "
            + x
            + ";\n                "
            + t[b:].replace("Std.string(var" + q + ")", "Std.string(n)")
        )
    return t


def probe_neighbors(t):
    a = t.index("var lmap3: LevelMap = this.lmap;")
    b = t.index("if (isTop && isBot &&", a)
    pad = t[t.rfind("\n", 0, a) + 1 : a]

    def test(x, y):
        return f"!rpOccupied(this.lmap, cx {x} 1, cy {y} 1)"

    seq = []
    for name, y in [("isTop", "-"), ("isBot", "+")]:
        left = test("+", y)
        right = test("-", y)
        pred = left + " && " + right
        seq.append(f"var {name}: Bool = {pred};")
    s = t[:a] + ("\n" + pad).join(seq + [""]) + t[b:]
    return s.replace(
        "{\n",
        "{\n    inline function rpOccupied(lm: LevelMap, x: Int, y: Int): Bool {\n        return x >= 0 && x < lm.wid && y >= 0 && y < lm.hei && lm.collisions[x + y * lm.wid] & 512 != 0;\n    }\n",
        1,
    )


def slope_pivots(t):
    t = t.replace(", 0.0, this.rng.random, flipMode,", ", this.rng.random, flipMode,")
    return re.sub(
        r"var (var\d+): Int;\s+if \(isFlipped\) \{\s+\1 = tile.width - 24;\s+\} else \{\s+\1 = 0;\s+\}\s+(.*? = cx \* 24 - )\1;",
        r"\2(isFlipped ? tile.width - 24 : 0);",
        t,
    )


def fold_cooldowns(t):
    a = t.index("this.shoot.dynOnExecute = ")
    s = t[a:]
    lines = s.splitlines(True)
    for i in reversed(
        [
            i
            for i, line in enumerate(lines)
            if line.strip() == "if (this.cd != null) {"
            and "if (this.cd.fastCheck.exists(230686720))" in lines[i + 1]
        ]
    ):
        pad = lines[i].split("if")[0]
        z = lines.index(pad + "}\n", i + 1)
        c = lines.index(pad + "} else {\n", i + 1, z)
        b = lines.index(pad + "    } else {\n", i + 1, c)

        def norm(b):
            return re.sub("enumParam[0-9]+", "X", "".join(q.strip() for q in b))

        if norm(lines[b + 1 : c - 1]) != norm(lines[c + 1 : z]):
            continue
        lines[i:c] = [pad + "if (this.cd != null && this.cd.fastCheck.exists(230686720)) {\n"] + [
            q[4:] for q in lines[i + 2 : b]
        ]
    s = "".join(lines)
    s = s.replace(': String = "";', ": String;", 1)

    def f(m):
        pad, _owner, x, rhs, field = m.groups()
        return f"{pad}{x} = this.{field} = {rhs};"

    s = re.sub(
        "^( +)(?:var )?(var\\d+)(?:: en.pet.\\w+)? = this;\\s+(\\w+) = (\\(cast \\w+\\._itemData\\));\\s+\\2\\.(_baseInfCache) = \\3;",
        f,
        s,
        flags=re.MULTILINE,
    )
    return t[:a] + s


def buff_reads(t):
    def buff(m):
        pad, _local, _prop, src, _item, dst = m.groups()
        val = "(cast ((cast " + src + ".commonProps : Data.Item_commonProps).item))"
        return f"{pad}{dst} = this._buffedInfCache = {val};"

    t = re.sub(
        "^( +)(?:var )?(\\w+)(?:: en.pet.\\w+)? = this;\\s+(\\w+) = (\\w+)\\.commonProps;\\s+(\\w+) = \\(cast \\(\\(cast \\3 : Data.Item_commonProps\\).item\\)\\);\\s+\\2\\._buffedInfCache = \\5;\\s+(\\w+) = \\5;",
        buff,
        t,
        flags=re.MULTILINE,
    )
    line_text = t.splitlines(True)
    i = next((i for i, s in enumerate(line_text) if "!= hl.types.ArrayBase)" in s))
    pad = line_text[i].split("if")[0]
    z = line_text.index(pad + "}\n", i + 1)
    b = line_text.index(pad + "} else {\n", i + 1, z)
    st = line_text[i + 4 : b - 1]
    cond = line_text[i + 1].strip().replace("!=", "==")
    line_text[i:z] = (
        [line_text[i].replace("!=", "==")]
        + line_text[b + 1 : z]
        + [pad + "} else " + cond + "\n"]
        + [x[4:] for x in st]
        + [pad + "} else {\n", line_text[i + 2][4:]]
    )
    return "".join(line_text)


def mandible_pivots(t):
    line_text = t.splitlines(True)
    for j in reversed(
        [i for i, x in enumerate(line_text) if re.search("= new HSprite\\([^,]+, [^,]+\\);", x)]
    ):
        sym = re.search("(\\w+): HSprite = new HSprite", line_text[j])
        if not sym:
            continue
        z = next(
            (
                a
                for a in range(j + 1, min(j + 19, len(line_text)))
                if sym[1] + ".smooth = null;" in line_text[a]
            ),
            None,
        )
        if not z or "if (null != null)" not in line_text[z - 1]:
            continue
        pad = line_text[j].split("var ")[0]
        f = "rpSoft" + sym[1]
        line_text[z - 1] = line_text[z - 1].replace("null !=", f + " !=")
        line_text[z] = line_text[z].replace("= null", "= " + f)
        line_text[j] = line_text[j].replace(");", ", 0);")
        a = j
        if j >= 7 and " = this." in line_text[j - 7]:
            a = j - 7
            line_text[a] = line_text[a].replace("h2d.Layers", "h2d.Object<Dynamic>")
        line_text.insert(a, pad + "var " + f + ": Null<Bool> = null;\n")
    return "".join(line_text)


def animation_owner(t):
    t = t.replace("super.initGfx();", "super.initGfx();\n    var rpOwner = this;")
    return t.replace("Rand = this.rseed;", "Rand = rpOwner.rseed;", 6).replace(
        "this.affects[24]", "rpOwner.affects[24]", 6
    )


def cell_colors(t):
    a = t.index("if (colorGrid[x][y] >")
    z = t.index("if (this.level.game.isScoring()", a)
    t = t[:a] + t[a:z].replace("this.cells", "rpOwner.cells") + t[z:]
    t = t.replace("var lMap: LevelMap =", "var rpOwner = this;\n    var lMap: LevelMap =", 1)
    t = re.sub(
        "var (\\w+): h2d.TileGroup.TileLayerContent = ((?:rpOwner|this)\\.\\w+\\.content);\\s+\\w+ = (\\w+) >> 16;\\s+\\w+ /= 255.0;\\s+\\w+ = \\3 >> 8 & 255;\\s+\\w+ /= 255.0;\\s+\\1\\.add\\(x \\* cellsScale, y \\* cellsScale, \\w+, \\w+, ",
        "\\2.add(x * cellsScale, y * cellsScale, (\\3 >> 16) / 255.0, (\\3 >> 8 & 255) / 255.0, ",
        t,
    )
    for v, x in [("spotK", "var152"), ("spotK2", "var233")]:
        t = re.sub("^ +var " + v + ": Int = 24;\\n", "", t, flags=re.MULTILINE)
        t = t.replace("var " + x + ": Int =", f"var {v}: Int = 24;\n                    var {x}: Int =")
    t = re.sub("^\\s*var31 = false;\\n", "\n", t, flags=re.MULTILINE)
    t = t.replace("var31 = var254 & 1024 != 0;", "")
    return t


def map_grid(t):
    t = t.replace("var altColorGrid: Array<Dynamic> =", "var altColorGrid =")
    t = t.replace("this.altCells.content.add", "rpOwner.altCells.content.add").replace(
        "this.altCells.tile", "rpOwner.altCells.tile"
    )
    t = re.sub(
        "var var254: Int = (lMap.collisions\\[x \\+ y \\* lMap.wid\\]);\\s+drawSlope\\(x, y, var254",
        "drawSlope(x, y, \\1",
        t,
    )
    t = re.sub(
        "(if \\(x >= 0 && x < lMap.wid && y >= 0 && y < lMap.hei)\\) \\{\\s+if \\((lMap.collisions\\[x \\+ y \\* lMap.wid\\] & 512 != 0)",
        "\\1 && \\2",
        t,
    )
    t = re.sub("\\} else \\{\\s+var248 = false;\\s+\\}\\s+\\} else \\{", "} else {", t)
    return t


def map_flags(t):
    a = t.index("var var31: Bool;")
    b = t.index("if (var54)", a)
    c = t.index("if (!var31", b)
    rhs = t[t.index("var31 = ", b) + 8 : t.index(";", t.index("var31 = ", b))]
    t = t[:b] + t[c:].replace("if (!var31 &&", f"if (!(var54 ? {rhs} : true) &&", 1)
    t = t.replace("var spotK: Int =", "var rpFlag: Bool;\n                var spotK: Int =")
    a = t.index("var rpFlag:")
    b = t.index("var54 = !var54;", a)
    t = t[:a] + t[a:b].replace("var54", "rpFlag") + t[b:].replace("!var54;", "!rpFlag;", 1)
    t = t.replace("var var31: Bool;", "")
    return t


def log_divider(t):
    t = t.replace('var var25: String = "Pokebomb";', "var var25: String;")
    a = t.index("var itemGen2: ItemGen =")
    b = t.index("if (!var36)", a)
    match = re.search("var var36: Bool = (.+);", t[a:b])
    if match is None:
        raise ValueError("Missing item stats expression")
    expr = match[1]
    t = (
        t[:a]
        + f"var var36 = this.itemGen.generateStats(i, this.user, 0, {expr}, colorless, forceAdvanced, (null : Array<String>));\n            "
        + t[b:]
    )
    a = t.index("if (null == null)", t.index("Failed to generate affixes"))
    b = t.index("} else {", a)
    match = re.search('var235.str = (".*?");', t[a:b])
    if match is None:
        raise ValueError("Missing log label")
    lit = match[1]
    t = (
        t[:a]
        + "var rpLabel: String = null;\n                if (rpLabel == null) {\n                    level.LootGen.LAST_LOG.push({ icon: null, str: "
        + lit
        + ", c: 4935796 });\n                "
        + t[b:].replace('"====== " + null', '"====== " + rpLabel')
    )
    t = re.sub("^ +var var(234|235): .*?;\\n", "", t, flags=re.MULTILINE)
    return t


def level_retry(t):
    a = t.index("var var261: Int = tries;")
    z = t.index("break;", a) + 6
    t = t[:a] + "if (!(tries-- > 0 && !this.isUnique(i))) { break; }" + t[z:]
    t = t.replace("    var var24: String;\n", "")
    pt = "var curLootLevel:"
    end = "i.setItemLevel(itemLevel);"
    t = t.replace(pt, "var var24: String;\n    {\n    " + pt).replace(end, end + "\n    }")
    return t


def item_keys(t):
    t = t.replace("    var var25: String;\n", "")
    t = t.replace("var25 = k;\n            ", "")
    p = "^( +)switch \\(iKind\\d+\\)"

    def ins(m):
        if "var25 = " not in t[m.end() : m.end() + 176]:
            return m[0]
        return m[1] + "var var25: String;\n" + m[0]

    t = re.sub(p, ins, t, flags=re.MULTILINE)
    return t


def water_bits(t):
    line_text = t.splitlines(True)
    for j in reversed([i for i, q in enumerate(line_text) if " = (31 < " in q]):
        m = re.search("var (\\w+): Int = \\(31 < (\\d+) \\? (\\w+).high : \\3.low\\);", line_text[j])
        if (
            not m
            or m[3] + " != null" not in line_text[j - 1]
            or m[1] + " & 1 << " + m[2] + " != 0;" not in line_text[j + 1]
        ):
            continue
        pad = line_text[j - 1].split("if")[0]
        sym = m[3]
        out = line_text[j + 1].strip().split(" = ")[0]
        slot = "rpBit" + m[1]
        if line_text[j + 3].strip() != out + " = false;":
            continue
        b = next(i for i in range(j - 2, j - 20, -1) if ".fastSpots.length" in line_text[i])
        a = next(
            (
                i
                for i in range(b - 1, max(b - 12, -1), -1)
                if line_text[b].strip().split()[1][1:] + ": Int" in line_text[i]
            ),
            None,
        )
        if a is None:
            continue
        line = f"{sym} != null && (31 < {slot} ? {sym}.high : {sym}.low) & 1 << {slot} != 0"
        line = f"{out} = {line};"
        line_text[j - 1 : j + 5] = [pad + line + "\n"]
        line_text.insert(a, pad[4:] + "var " + slot + ": Int = " + m[2] + ";\n")
    return "".join(line_text)


def water_test(t):
    t = water_bits(t)
    t = t.replace(
        "if (cx >= 0 && cx < level_.map.wid && cy >= 0 && cy < level_.map.hei)",
        "var rpMap = level_.map;\n            if (cx >= 0 && cx < rpMap.wid && cy >= 0 && cy < rpMap.hei)",
    )
    t = re.sub(
        "cx < 0 \\|\\| cx >= (level_Map\\d+).wid \\|\\| cy \\+ 1 < 0 \\|\\| cy \\+ 1 >= \\1.hei \\|\\| \\1.collisions\\[cx \\+ \\(cy \\+ 1\\) \\* \\1.wid\\] & 1 != 0",
        "\\1.hasColl(cx, cy + 1)",
        t,
    )
    return t


def pause_title(t):
    t = lr.gui_key(compress(t))
    t = re.sub("var (\\w+): Int = (Std.int\\(.*title2.get_textWidth.* >> 1;)", "var \\1: Float = \\2", t)
    t = re.sub(
        "var (\\w+): Null<Int> = (\\w+);\\s+properties.minWidth = \\1;",
        "var \\1: Null<Int> = properties.minWidth = \\2;",
        t,
    )
    t = re.sub(
        "var properties2: h2d.Flow.FlowProperties = (this.botMenu.getProperties\\(\\w+.t\\));\\s+var minWidth2: Null<Int> = properties2.minWidth;\\s+inter2.width = cast\\(properties2.minWidth,",
        "inter2.width = cast(\\1.minWidth,",
        t,
    )
    t = re.sub(
        "^( +)(botMenu\\d+.set_minHeight\\(botMenu\\d+.set_maxHeight\\(Std.int\\()(\\w+ \\* \\w+)(\\)\\)\\);)",
        "\\1var rpHeight = \\3;\\n\\1\\2rpHeight\\4",
        t,
        flags=re.MULTILINE,
    )
    a = t.index("if (Main.ME.options.assistMode.enabled)")
    b = t.index("var selection3:", a)
    z = t[a:b].splitlines(True)
    cond = z[1].strip()[4:-3]
    t = (
        t[:a]
        + z[0].rstrip()[:-3]
        + " && "
        + cond
        + ") {\n"
        + "".join(q[4:] for q in z[2 : next((j for j, v in enumerate(z) if "} else {" in v))])
        + "".join(z[next((j for j, v in enumerate(z) if v == "    } else {\n")) :])
        + t[b:]
    )
    return t


def pause_layout(t):
    t = re.sub(
        "var (\\w+): Float = (cast\\(v02, Float\\) .*?);\\n( +title4.posChanged = true;\\n +title4.y = \\1) \\* 0.5;",
        "var \\1: Float = (\\2) * 0.5;\\n\\3;",
        t,
    )
    t = re.sub(
        "var (\\w+): Null<Int> = properties.minWidth = (\\w+);\\s+t2.maxWidthWanted = cast\\(\\1, Int\\);",
        "var rpWanted: Float = cast((properties.minWidth = \\2), Int);\\n        t2.maxWidthWanted = rpWanted;",
        t,
    )
    t = re.sub(
        "var var184: Float = (.*?);\\s+var var15: Float = (.*?);\\s+var var189: Int = (.*?);\\s+var15 \\*= var189;\\s+var itemDescHei: Float = .*?;",
        "var itemDescHei: Float = (\\1 - \\2 * \\3) * 0.6;",
        t,
    )
    t = (
        t.replace("var title3:", "{\n    var title3:")
        .replace("title4.y = var129;", "title4.y = var129;\n    }")
        .replace("title4.y = var144;", "title4.y = var144;\n    }")
    )
    return t


def backpack_size(t):
    a = t.index("var51 = cast(v09, Float)")
    z = t.index("amulet4.onResize(var50, var51);", a)
    t = (
        t[:a]
        + "amulet4.onResize(var383 - cast(v09, Float) * this.get_pixelScale(), this.hasBackpack ? this.weaRight.hei - backpackFlowHeight - padV : -1.0);"
        + t[z + len("amulet4.onResize(var50, var51);") :]
    )
    t = t.replace(
        "var amuletWid:",
        "var rpTextA = this.backpackTextFlow;\n        var rpTextB = this.backpackTextFlow;\n        var amuletWid:",
    )
    t = t.replace(
        "this.backpackTextFlow.set_minWidth(this.backpackTextFlow.set_maxWidth(amuletWid - Std.int(skillBackpack4.get_pixelScale() * (var447 + var59))))",
        "var rpIcon: Float = var447 + var59;\n        var rpSize = skillBackpack4.get_pixelScale() * rpIcon;\n        rpTextA.set_minWidth(rpTextB.set_maxWidth(amuletWid - Std.int(rpSize)))",
    )
    return t


def icon_width(t):
    t = (
        t.replace("var var447: Int = Skill.ICONBG_SIZE;", "")
        .replace("var var59: Int = (skillBackpack4.mainBg == null ? 0 : 2);", "")
        .replace("var447 + var59", "Skill.ICONBG_SIZE + (skillBackpack4.mainBg == null ? 0 : 2)")
    )
    return t


def amulet_width(t):
    t = t.replace("var amulet2:", "{\n    var amulet2:").replace("var amulet3:", "}\n    var amulet3:")
    t = re.sub(
        "var var379: Int = (.+);\\s+var var383: Float = var379 - this.amulet.x;",
        "var var383: Float = \\1 - this.amulet.x;",
        t,
    )
    return t


def release_locals(t):
    t = t.replace("var botMenu2:", "{\n    var botMenu2:").replace(
        "botMenu2.set_paddingRight(var547);", "botMenu2.set_paddingRight(var547);\n    }"
    )
    t = t.replace("var flowMiddleSki3:", "{\n    var flowMiddleSki3:").replace(
        "this.skillRight.onResize();", "}\n    this.skillRight.onResize();"
    )
    t = t.replace("var skillRight2:", "{\n    var skillRight2:").replace(
        "var skillRight3:", "}\n    var skillRight3:"
    )
    return t


def menu_height(t):
    t = re.sub(
        "var var640: Int = (.*);\\s+var rpHeight = var635 \\* var640;", "var rpHeight = var635 * \\1;", t
    )
    t = t.replace("var botMenu5:", "{\n    var botMenu5:").replace(
        "var selection2:", "}\n    var selection2:"
    )
    return t


def color_scope(t):
    t = t.replace("var var819: Int;\n    ", "").replace("var819 = Std.int", "var var819: Int = Std.int")
    t = t.replace("var selectionColor:", "{\n        var selectionColor:").replace(
        "this.options[this.curOptionId].t.set_textColor(10060031);",
        "}\n        this.options[this.curOptionId].t.set_textColor(10060031);",
    )
    t = t.replace("var var809: Null<Float>;\n    ", "").replace(
        "        var809 = 1.0;", "        var var809: Null<Float> = 1.0;", 1
    )
    return t


def corner_tiles(t):
    a = t.index("var6 = r.wid;", t.index("if (r.wid >= 6 && r.hei >= 6)"))
    b = t.index("var147 - 3, var6,", a)
    t = (
        t[:a]
        + 'super.addTile(this.groupBackWalls, "windowSquare", r.x + (r.wid >> 1) - 3, r.y + (r.hei >> 1) - 3,'
        + t[b + len("var147 - 3, var6,") :]
    )
    a = t.index("var var183: Int = 0;")
    b = t.index("var flip: Bool = false;", a)
    t = t[:a] + "var t1: h2d.Tile;\n    for (c in corners) {\n        " + t[b:]
    t = re.sub("^\\s*var6 = c.hei.*;\\n", "\n", t, flags=re.MULTILINE)
    t = t.replace("getBestFit(c.wid * 24, var6)", "getBestFit(c.wid * 24, c.hei * 24)")
    t = t.replace("var tTile: h2d.Tile = t.tile;", "")
    a = t.index("var6 = c.x;")
    b = t.index("var18, c.y * 24,", a)
    t = (
        t[:a]
        + "super.addPixelTile(this.groupFrontWalls, t1, c.x * 24, c.y * 24,"
        + t[b + len("var18, c.y * 24,") :]
    )
    for j, x in [(207, "topCornerTiles"), (221, "botCornerTiles")]:
        a = t.index(f"var var{j}: hl.NativeArray")
        b = t.index("\n", t.index(f"var {x}:", a))
        items = re.findall("= cast (\\{.*?\\});", t[a:b])
        t = (
            t[:a]
            + f"var {x}: Array<{{ var angleSize: Int; var tileName: String; }}> = ["
            + ", ".join(items)
            + "];"
            + t[b:]
        )
    a = t.index("var20 = 0;", t.index("var cornerTiles:"))
    b = t.index("var levelSlib: SpriteLib", a)
    t = t[:a] + "for (ct in cornerTiles) {\n            " + t[b:]
    a = t.index("if (ct.tileName != null", a)
    b = t.index(") {", a)
    cond = (
        t[a + 4 : b]
        .replace("ct.tileName", "rpName")
        .replace("0 >= 0", "rpFrame >= 0")
        .replace(".frames.length > 0", ".frames.length > rpFrame")
    )
    t = (
        t[:a]
        + "var rpName = ct.tileName;\n            var rpFrame = 0;\n            if (!("
        + cond
        + ")) { continue; }"
        + t[b + 3 :]
    )
    t = t.replace(
        "break;\n            }\n        }\n    }\n    for (dp", "break;\n        }\n    }\n    for (dp"
    )
    t = t.replace("var wid2: Int = lmap4.wid;", "")
    a = t.index("if (i != nramps - 1 &&")
    b = t.index("            }\n", t.index('"rampBrokenR"', a)) + 13
    calls = re.findall("super.addTile\\(.*?;", t[a:b])
    mid = "if (i == ispace) { cx--; } else { " + calls[0] + " }"
    t = (
        t[:a]
        + "if (i == nramps - 1 || (i + 1 == ispace && i + 1 < nramps)) { "
        + calls[2]
        + " } else if (i == 0 || (i - 1 == ispace && i - 1 >= 0)) { "
        + calls[1]
        + " } else "
        + mid
        + t[b:]
    )
    return t


def tower_windows(t):
    a = t.index("var18 = r.wid;")
    b = t.index("for (i in 0...nwindows)", a)
    t = (
        t[:a]
        + "var nwindows: Int = Math.floor(r.wid / 6.0);\n            var windowWid: Int = Math.floor(r.wid / nwindows);\n            "
        + t[b:]
    )
    t = t.replace("    var var18: Float;\n", "")
    t = t.replace("    var var20: Int;\n", "").replace(
        "var20 = Type.enumIndex(c.type);", "var var20: Int = Type.enumIndex(c.type);"
    )
    t = t.replace("    var var6: Int;\n", "")
    t = (
        t.replace("    var cx: Int;\n", "")
        .replace("    var cy: Int;\n", "")
        .replace("cx = r.x + windowWid", "var cx = r.x + windowWid")
        .replace("cy = r.y + r.hei", "var cy = r.y + r.hei")
        .replace("cx = dp.cx;", "var cx = dp.cx;")
    )
    return t


def tile_indices(t):
    for j in ("var186", "var20"):
        t = re.sub(
            "var " + j + ": Int = Type.enumIndex\\(c.type\\);\\s+switch \\(" + j + "\\)",
            "switch (Type.enumIndex(c.type))",
            t,
        )
    return re.sub("\\n\\s*\\n", "\n", t)


def title_sprites(t):
    t = re.sub(
        "\\.push\\(cast \\{ e: (.+)",
        lambda m: ".push({ e: " + re.sub("([xy]): cast (\\d+)", "\\1: (\\2 : Float)", m[1]),
        t,
    )
    line_text = t.splitlines(True)
    for j in reversed([i for i, x in enumerate(line_text) if ".smooth = null;" in x]):
        sym = "rpFilter" + line_text[j].strip().split(".")[0]
        a = next(
            i for i in range(j - 1, j - 40, -1) if ": h2d.Object<Dynamic> = this.wrapper;" in line_text[i]
        )
        if line_text[a].strip().startswith("var arg0Wrapper"):
            a += 1
        line_text[j] = line_text[j].replace("= null", "= " + sym)
        line_text[j - 1] = line_text[j - 1].replace("null !=", sym + " !=")
        line_text.insert(a, line_text[a].split("var ")[0] + f"var {sym}: Null<Bool> = null;\n")
    return "".join(line_text)


def title_grass(t):
    t = t.replace(
        "var rpFiltere: Null<Bool> = null;\n        var wrapper6:",
        "var rpRandom: (Int -> Int) = null;\n        var wrapper6:",
    )
    a = t.index("var var46: ((Int) -> Int);")
    b = t.index("if (var431 == null)", a)
    t = (
        t[:a]
        + 'var var431: Null<Int> = (rpRandom == null ? Std.random : rpRandom)((titleLib2.groups.get("titleFrontGrass") : LibGroup).frames.length);\n        var rpFiltere: Null<Bool> = null;\n        '
        + t[b:]
    )
    a = t.index("var grass2:")
    b = t.index("grass2.push(var48);", a)
    items = re.findall("var48\\.(\\w+) = (.+);", t[a:b])
    t = (
        t[:a]
        + "this.grass.push({ "
        + ", ".join((key + ": " + val for key, val in items))
        + " });"
        + t[b + len("grass2.push(var48);") :]
    )
    return t


def use_batch_sprite(t, pat):
    for v in ("var22", "var81"):
        a = t.index("var " + v + ": hl.NativeArray")
        b = t.index("\n", t.index("cast hl.types.ArrayObj.alloc(" + v + ")", a))
        chunk = t[a:b]
        decl = next(
            line_text.strip() for line_text in chunk.splitlines() if "ArrayObj.alloc" in line_text
        ).split(" = cast")[0]
        item = next(line_text.strip() for line_text in chunk.splitlines() if "[0] = cast" in line_text).split(
            " = cast "
        )[1][:-1]
        t = t[:a] + decl + " = [" + item + "];" + t[b:]
    t = t.replace("((-16777216 | groundSmoke) >>", "(var153 >>")
    z = re.sub("    if \\(stopAllAnims.*?\\n    \\}", "", pat, flags=re.DOTALL)
    z = z.replace("var pivot2: SpritePivot;", "var pivot2: libs.heaps.slib.SpritePivot;")
    z = re.sub("var var66: FrameData = (.*);\\s+this.frameData = var66;", "this.frameData = \\1;", z)
    z = z.replace(": SpriteLib", ": libs.heaps.slib.AnimManager.SpriteLib").replace(
        ": LibGroup", ": libs.heaps.slib.SpriteLib.LibGroup"
    )
    z = re.sub(
        "(?<![.\\w])(?:l|g|f|this)\\b",
        lambda r: {"l": "assetsFx", "g": "lightFxTile", "f": "rpFrame", "this": "fx"}[r[0]],
        z,
    )

    return t.replace("fx.set(assetsFx, lightFxTile);", "var rpFrame = 0;\n" + textwrap.indent(z, "        "))


def widget_defaults(t):
    def line(m):
        s = m[0]
        typ = "Float" if "Slider" in s else "Int"
        s = re.sub(
            "\\(v\\) -> (Main\\.ME\\.options\\.\\w+ = v),", "function(v: " + typ + "): Void { \\1; },", s
        )
        if "Slider" in s:
            s = s.replace("this.scrollerFlow, true, false, 0.0, 1.0, null)", "this.scrollerFlow, true)")
            s = s.replace("this.scrollerFlow, true, false, 0.1, 1.0, null)", "this.scrollerFlow, true, 0.1)")
            s = s.replace("this.scrollerFlow, true, false, ", "this.scrollerFlow, true, ")
        return s

    return re.sub("^ +super.add(?:Slider|HSVColor)Widget\\(.*$", line, t, flags=re.MULTILINE)


def outline_updates(t):
    t = re.sub(
        "var options2: std.Options = Main.ME.options;\\s+var (\\w+): Bool = Main.ME.options.(\\w+);\\s+options2.\\2 = !\\1;",
        "Main.ME.options.\\2 = !Main.ME.options.\\2;",
        t,
    )

    def outline(m):
        pad, method, entities, rest = m.groups()
        return (
            pad
            + "{ var rpEntities = "
            + entities
            + ";\n"
            + pad
            + "this."
            + method
            + "(rpEntities, "
            + rest
            + "; }"
        )

    t = re.sub(
        "^( +)this\\.(toggleOutlineFor|setOutlineColorFor)\\((pr.Level.inlineL41\\([^;]+\\)), (Main.ME.options.[^;]+);$",
        outline,
        t,
        flags=re.MULTILINE,
    )
    return t


def font_choices(t):
    t = re.sub("\\(\\) -> (Main.ME.options.displayMode = [01]),", "function(): Void { \\1; },", t)
    t = re.sub("\\(v\\) -> (Main.ME.options.\\w+ = v),", "function(v: Int): Void { \\1; },", t)
    t = t.replace("            var24 = false;\n", "")
    for x in ("var152", "var269", "var302"):
        a = t.index("var options", t.rfind("var var", 0, t.index("var " + x + ": hl.NativeArray")))
        b = t.index("super.addListWidget(", a)
        m = re.search("var (\\w+): Int = ([^;]+);", t[a:b])
        if m is None:
            raise ValueError("Missing font choice index")
        labels = re.findall(x + '\\[\\d+\\] = GetText.inlineL113\\(\\w+, (".*?"), null\\);', t[a:b])
        body = "[" + ", ".join("GetText.inlineL113(Lang.t, " + s + ", null)" for s in labels) + "]"
        t = t[:a] + t[b:].replace("cast hl.types.ArrayObj.alloc(" + x + ")", body).replace(
            m[1] + ",", m[2] + ","
        )
    t = t.replace(
        "var var189: Int = -1;", "var rpFonts = Lang.CUSTOM_FONTS;\n            var var189: Int = -1;"
    ).replace("(var192 in Lang.CUSTOM_FONTS)", "(var192 in rpFonts)")
    t = t.replace(
        "var available_fontsLength: Int = available_fonts.length;\n            for (i in 0...available_fontsLength)",
        "for (i in 0...available_fonts.length)",
    )
    return t


def font_owner(t):
    t = t.replace(
        "super.createScroller(0.0);", "var rpMenu = this;\n        super.createScroller(0.0);"
    ).replace("this.onResize();", "rpMenu.onResize();")
    t = t.replace(
        "var var24: Bool = tool.DLC.installMaskCacheDirty;\n        if (var24)",
        "if (tool.DLC.installMaskCacheDirty)",
    ).replace("var var115:", "var var24: Bool;\n        var var115:")
    return t


def _rules(s, o, b, module, area=None, sprite=None, batch=None):
    yield (
        "forge-flow-construction",
        (
            '"sawForge"',
            '"walterWhite"',
            "var var176: hl.NativeArray",
            "this.fBars.set_verticalSpacing",
            "var fbY:",
        ),
        lambda: forgebase(s),
    )
    yield (
        "repeated-contact-predicate",
        ("function fixedUpdate()", "hitArea4", "1965031424", ".useRectHitbox"),
        lambda: plant(s, area),
    )
    yield (
        "disc-owner-and-cooldown",
        ("function fixedUpdate()", "Bresenham.getDisc", "0.039999999999999994", "-2109734912", "this.pts ="),
        lambda: shock(s, area),
    )
    yield (
        "contact-and-target-branches",
        ("function fixedUpdate()", "this.jumpHit", "1728053248", "this.swapSkill", "var var739: Bool;"),
        lambda: jumping(s, area),
    )
    yield (
        "flight-and-direction-scopes",
        ("this.fleeDist2", "this.fleeing", "331350016", "var var346:", "this.sndSpace"),
        lambda: bird(s),
    )
    yield (
        "light-collision-bits",
        ("this.lastStable.y", "var var286:", "levelMap4.fastSpots", "DEBUG_LIGHTS"),
        lambda: light_bits(compress(s)),
    )
    yield (
        "alcove-decoration-grid",
        ('"alcoveEntranceGlow"', "specificJunkGlowName", "var lmap13:", "var var62:", "var var18:"),
        lambda: castle_room(s),
    )
    yield (
        "background-grid-lifetimes",
        ("function renderBgGrids()", '"bgGrille"', "var gridsLength:", "maxHoleLength", "lmap6.collisions"),
        lambda: garden(s),
    )
    yield (
        "infection-reflow-captures",
        (
            "function setInfection(",
            "beActiveStep:",
            "beBackground:",
            "onBeforeReflow = () -> __anon_37739(",
            "zzSmooth0",
        ),
        lambda: life_bar(s, o, b, module),
    )
    yield (
        "charged-weapon-state",
        (
            "var wasDeclaredReady: Array<Dynamic>",
            '"loadAtkMinimothHammerB"',
            "var loadFX: Array<HSprite>",
            "skill.dynOnCharging = function(",
        ),
        lambda: charged(s, module),
    )
    yield (
        "pool-emitter-frame",
        (
            "function renderWaterPools()",
            "this.waterPools = [];",
            "waterPoolSurface(",
            "var var201:",
            "var t: Array<Int>",
        ),
        lambda: water_pools(s),
    )
    yield (
        "sea-emitter-visibility",
        (
            "function renderWaterInBackground(",
            "shipwreckSeaBubbles",
            "waterPoolSurfaceWithSpriteBatch",
            "var t: Array<Int>",
        ),
        lambda: ship(s),
    )
    yield (
        "numeric-widget-keys",
        (
            "function createNumberWidget(",
            "var curNum: Array<Int> = [0];",
            "bmp.set(null, var3);",
            "this.waitingForSeed",
            "__anon_36732",
        ),
        lambda: widget(s, module, sprite),
    )
    yield (
        "tile-slider-selection",
        (
            "function createCustomSlider(",
            "var curNum: Array<Int> = [value];",
            "bmp.set(null, var3);",
            "iconFlow.reflow();",
        ),
        lambda: widget(s, module, sprite),
    )
    yield (
        "option-list-callbacks",
        (
            "function addListWidget(",
            "var i: Array<Int> = [curEntry];",
            "arrowL.set(null, var241);",
            "arrowR.set(null, var360);",
        ),
        lambda: widget(s, module, sprite),
    )
    yield (
        "slider-bound-checks",
        (
            "function createSliderWidget(",
            "var mouseIsDown: Array<Dynamic> = [false];",
            "bmp.set(null, var6);",
            "var var41: Int = v[0];",
        ),
        lambda: widget(s, module, sprite),
    )
    yield (
        "slope-neighbor-masks",
        (
            "function renderSlopes()",
            "lmap3.collisions",
            "var isTop: Bool;",
            "var isBot: Bool;",
            '"stairsCornerTrBot"',
            "tileUnderName",
        ),
        lambda: slopes(s),
    )
    yield (
        "pet-shot-cache",
        (
            "this.shoot.dynOnExecute = ",
            "var shootAng: Array<Float> = [0.0];",
            "this.cd.fastCheck.exists(230686720)",
            "._buffedInfCache = ",
            "null.seed",
            "hl.types.ArrayBase",
            "this._baseInfCache",
        ),
        lambda: pet_shot(s),
    )
    yield (
        "mandible-animation-owner",
        (
            "function initGfx()",
            "DynamicLoadAtlas.FxBeholder",
            "this.contMandible",
            '"giggle"',
            "this.contEye",
            "hSprite12.smooth",
        ),
        lambda: mandibles(s),
    )
    yield (
        "minimap-cell-flags",
        (
            "function renderRooms(",
            "var drawSlope:",
            "var var152: Int",
            "spotK2: Int = 24;",
            "var altColorGrid: Array<Dynamic>",
            "getAltColorGrid(",
        ),
        lambda: minimap(s),
    )
    yield (
        "loot-key-scope",
        (
            "function finalizeItem(",
            "var235.icon = null;",
            "var235.c = 4935796;",
            "var261 = tries;",
            "itemGen2.generateStats(",
            "var25: String",
            "this.isUnique(i)",
        ),
        lambda: item_keys(level_retry(log_divider(compress(s)))),
    )
    yield (
        "area-water-mask",
        (
            "function isValidPosFor(",
            "level_Map13:",
            "level_.fastAoeAccess",
            "isWaterSurface",
            "level_Map11.collisions",
            "31 < 5 ?",
        ),
        lambda: water_mask(s),
    )
    yield (
        "pause-menu-measurements",
        (
            "function onResize()",
            "var itemDescHei:",
            "var var129: Float = cast(v02, Float)",
            "this.botMenu",
            "selectionColor.w",
            "title4.posChanged",
        ),
        lambda: pause_resize(s),
    )
    yield (
        "pause-backpack-measurements",
        (
            "function onResize()",
            "var var819: Int;",
            "var var681: Int",
            "this.hasBackpack",
            "selectionColor.w",
            "title4.posChanged",
            "this.backpackTextFlow",
        ),
        lambda: pause_resize(s),
    )
    yield (
        "tower-corner-index",
        (
            "function decorateLevel()",
            "var var183: Int = 0;",
            "var var221: hl.NativeArray",
            '"windowSquare"',
            '"rampBrokenR"',
            '"rampBrokenL"',
            "ct.tileName",
        ),
        lambda: tower_layout(s),
    )
    yield (
        "title-sprite-records",
        (
            "function initTitleScreen()",
            '"titleLeaves"',
            '"titleFrontGrass"',
            "var48.alpha",
            "this.grass",
            "grass2.push",
            "var makeBird:",
        ),
        lambda: title_scene(s),
    )
    yield (
        "torch-glow-records",
        (
            "function setAltColor(",
            "var var81: hl.NativeArray",
            "this.torchLights",
            "glowAnimationMask",
            "fx.set(assetsFx, lightFxTile);",
        ),
        lambda: torch_glow(s, batch),
    )
    yield (
        "accessibility-outline-receivers",
        (
            "function showAccessibility()",
            "U29_ENABLE_BRIGHT_FLASHES_DESC",
            "U29_SECRETS_OUTLINE",
            "this.toggleOutlineFor(",
            "this.setOutlineColorFor(",
            "this.particleLimiterChanged",
        ),
        lambda: outline_updates(widget_defaults(lr.gui_key(compress(s)))),
    )
    yield (
        "video-font-owner",
        (
            "function showVideo()",
            "Lang.CUSTOM_FONTS",
            "var var269: hl.NativeArray<String>",
            "var var302: hl.NativeArray<String>",
            "var var152: hl.NativeArray<String>",
            "__anon_37186",
            "this.scrollerFlow",
        ),
        lambda: font_owner(font_choices(lr.multictx(widget_defaults(lr.gui_key(compress(s))), module))),
    )


def accepts_source(src):
    """Test only the source anchors, before computing image signatures."""
    if not _eligible(src) or not src.strip().endswith("}"):
        return False
    return any(all(marker in src for marker in markers) for _, markers, _ in _rules(src, None, None, ""))


# Each proposal has both a structural source guard and a paired-image guard.
# Keep this module opt-in. The manifest belongs to the caller.
def candidates(
    src, original, rebuilt, module="", *, walk=None, number=None, area=None, sprite=None, batch=None
):
    """Propose rewrites for a mismatch in a generated Haxe method.

    Requires complete paired records, including strict digests. The caller
    must recompile and validate changes, including their effects on callers.
    A recipe name is a suggestion and does not imply a successful match.
    """
    if (
        not accepts_source(src)
        or not original
        or not rebuilt
        or not original.get("ops")
        or not rebuilt.get("ops")
    ):
        return
    if not original.get("type") or original["type"] != rebuilt.get("type"):
        return
    if original.get("reason") or rebuilt.get("reason"):
        return
    if not original.get("digest") or not rebuilt.get("digest"):
        return
    if original["digest"] == rebuilt["digest"]:
        return
    for label, markers, emit in _rules(src, original, rebuilt, module, area, sprite, batch):
        if not all(marker in src for marker in markers):
            continue
        try:
            candidate = emit()
        except (ValueError, IndexError, AttributeError, TypeError, StopIteration):
            # Incomplete source shape, including missing inner statements.
            continue
        if not candidate or candidate.count("{") - candidate.count("}") != src.count("{") - src.count("}"):
            continue
        cleaned = re.sub(r"[ \t]+$", "", candidate, flags=re.MULTILINE)
        if cleaned != src and not re.search(r"\b__slice\d+\(", cleaned):
            yield label, cleaned

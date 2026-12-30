"""Self-contained Haxe fragments and paired synthetic instruction records."""

import unittest

from crashlink.pseudo.paired import site_callbacks as callbacks
from crashlink.pseudo.paired import site_inputs as inputs
from crashlink.pseudo.paired import site_recovery as sites
from crashlink.pseudo.paired import site_walks as walks


def record(key, *ops, children=None):
    return {"type": "method", "ops": list(ops), "children": children or {}, "digest": key}


PARAMETER = """public override function setup(size: Int = 3): Void {
    var count: Int = switch (state) {
        case Small: 1;
        default: 4;
    };
    super.setup(count);
}"""


class Sites(unittest.TestCase):
    def test_unused_parameter(self):
        original = record("a", "JNotNull. r1. 2", "Unref. r4. r1")
        rebuilt = record("b", "Ref. r6. r5")
        output = dict(sites.candidates(PARAMETER, original, rebuilt, {}))
        self.assertEqual(set(output), {"parameter"})
        self.assertIn("size = switch", output["parameter"])
        self.assertIn("super.setup(size);", output["parameter"])
        read = PARAMETER.replace("switch (state)", "switch (size)")
        self.assertFalse(list(sites.candidates(read, original, rebuilt, {})))
        for image in (
            None,
            {},
            original,
            dict(rebuilt, reason="unsupported"),
            dict(rebuilt, type="other"),
            dict(rebuilt, digest=None),
        ):
            self.assertFalse(list(sites.candidates(PARAMETER, original, image, {})))

    def test_direct_buffer_requires_matching_stores(self):
        block = """    var buffer{0}: Array<Single> = this.values;
    var idx{0}: Int = pos;
    pos++;
    buffer{0}[idx{0}] = sample;"""
        s = block.format(0) + "\n" + block.format(1)
        store = "Field. r1. r0. 1\nInt. r4. 2\nShl. r2. r3. r4\nToSFloat. r5. r6\nSetMem. r1. r2. r5\n"
        expand = "Call2. r0. hl.types.ArrayBytes_Single.__expand. r1. r2\n"
        q = inputs._stores(s, store * 2, expand * 2)
        self.assertEqual(q.count(".bytes[pos++]"), 2)
        self.assertEqual(inputs._stores(s, store, expand * 2), s)
        self.assertEqual(inputs._stores(s, store * 2 + expand, expand * 2), s)
        reused = s + "\n    trace(buffer0);"
        self.assertEqual(inputs._stores(reused, store * 2, expand * 2), reused)
        mixed = s.replace("buffer1: Array<Single> = this.values", "buffer1: Array<Single> = this.other")
        self.assertEqual(inputs._stores(mixed, store * 2, expand * 2), mixed)

    def test_join_is_required(self):
        sample = """    data.inPos += 1;
    var destination: Array<Int>;
    if (len == 0) {
        destination = null;
    } else {
        var n: Int = len - 1;
        var local: Array<Int> = [];
        if (n > 0) {
            local[n - 1] = cast null;
        }
        for (i in 0...n) {
            var value = read();
            local[i] = value;
        }
        destination = local;
    }
    this.output = destination;"""
        join = "JAlways. -6\nMov. r8. r9\nSetThis. 2. r8"
        self.assertIn("destination = local;\n        local = null;", inputs._arrays(sample, join, ""))
        self.assertEqual(inputs._arrays(sample, join, join), sample)
        alias = sample.replace("var value = read();", "var value = read(local);")
        self.assertEqual(inputs._arrays(alias, join, ""), alias)

    def test_frame_lookup_preserves_key_and_receiver(self):
        sample = """    var choice: ((Int) -> Int) = random;
    var table: haxe.ds.StringMap<LibGroup> = atlas.groups;
    var group: LibGroup = table.get("key");
    var pick: Int = choice(group.frames.length);
    result = atlas.getTile("key", pick, 0.0);"""
        src = "CallClosure. r2. r4. [2]\nGetThis. r1. 8\nRef. r3. r2\n"
        dst = src.replace("Ref. r3. r2", "Mov. r6. r2\nRef. r3. r6")
        self.assertIn(
            'pick = choice(atlas.groups.get("key").frames.length);', inputs._frames(sample, src, dst)
        )
        changed = sample.replace('getTile("key"', 'getTile("other"')
        self.assertEqual(inputs._frames(changed, src, dst), changed)
        self.assertEqual(inputs._frames(sample, dst, src), sample)

    def test_velocity_needs_checked_receiver_and_same_inputs(self):
        s = """    a = Math.atan2(y, x);
    x0 = this.dx;
    ux = Math.cos(a);
    this.dx = x0 + ux * cast(cfg.props.speed, Float);
    y0 = this.dy;
    uy = Math.sin(a);
    this.dy = y0 + uy * cast(cfg.props.speed, Float);
    var limit: Float;
    if (slow < fast) {
        limit = slow;
    } else {
        limit = fast;
    }
    actor.setAffectS(2, limit, 1.0, null);"""
        a = "Call2. r1. std.math_atan2. r2. r3\nNullCheck. r0\nField. r1. r0. 9\nSetField. r0. 9. r2\nSetField. r0. 8. r3"
        self.assertEqual(inputs._velocity(s, a, a), s)
        q = inputs._velocity(s, a, "")
        self.assertIn("rtBody.dy = y0 + uy", q)
        self.assertIn("actor.setAffectS(2, slow < fast ? slow : fast,", q)
        other = s.replace("y0 + uy", "y0 + ux")
        self.assertEqual(inputs._velocity(other, a, ""), other)

    def test_constant_threshold_requires_both_axes(self):
        src = """    for (v in this.points) {
        var view = v.view;
        var dx = v.x;
        var dy = v.y;
        if (((view.wid >> 1) + 6 : Float) >= (dx < 0.0 ? -dx : dx)) {
            var ok = true;
            var d = dy;
            ok = d <= ((view.hei >> 1) + 6 : Float);
        }
    }"""
        self.assertEqual(inputs._margin(src, "", "Int. r1. 6").count("rtMargin"), 3)
        other = src.replace("hei >> 1) + 6", "hei >> 1) + 9")
        self.assertEqual(inputs._margin(other, "", "Int. r1. 6"), other)


class Callbacks(unittest.TestCase):
    def test_typed_tween_accessors(self):
        s = """var get: (Void -> Dynamic) = () -> state.y;
var set: ((Dynamic) -> Void) = (v) -> state.y = cast(v, Float);"""
        q = callbacks._tween(s)
        self.assertIn("function(): Dynamic { return state.y; }", q)
        self.assertIn("function(v: Dynamic): Void { state.y = cast(v, Float); }", q)
        self.assertEqual(callbacks._tween(q), q)
        self.assertEqual(callbacks.cinematic(s, record("a", "Ret"), record("b", "Ret"), {}), s)

    def test_hidden_adapter_with_effects_is_rejected(self):
        literal = "__anon_32(get); __anon_33(set, v);"
        module = """public static function __anon_32(g: (Void -> Dynamic)): Float {
    return cast(g(), Float);
}
public static function __anon_33(s: ((Dynamic) -> Void), v: Float): Void {
    s(v);
}"""
        self.assertTrue(callbacks._adapters(literal, module))
        self.assertFalse(callbacks._adapters(literal, module.replace("s(v);", "tick(); s(v);")))
        self.assertFalse(callbacks._adapters(literal, module + module))

    def test_inferred_optional_float_inside_callback(self):
        target = "GameCinematic.heroWalkUntil"
        call = "CallN. r9. " + target + ". [0, 1, 2, 3, 4, 5]"
        a = record("a", "Null. r4", "Null. r5", call)
        b = record("b", "Float. r8. 2.0", "Ref. r4. r8", "Null. r5", call)
        info = {target: (5, {3: "2.0"}, ["E", "Float", "Null<Int>", "Float", "(Void -> Void)"], False)}
        src = "this.heroWalkUntil(e, f(a, b), dir, 2.0, null);"
        left = record("oa", "Ret", children={"9": a})
        right = record("rb", "Ret", children={"5": b})
        self.assertEqual(
            callbacks._optional_time(src, left, right, info),
            "this.heroWalkUntil(e, f(a, b), dir, (null : (Void -> Void)));",
        )
        wrong = src.replace("2.0", "3.0")
        self.assertEqual(callbacks._optional_time(wrong, left, right, info), wrong)
        self.assertEqual(callbacks._optional_time(src * 2, left, right, info), src * 2)
        self.assertEqual(callbacks._optional_time(src, left, right, {}), src)

    def test_closure_register_definitions_do_not_leak(self):
        node = record(
            "outer",
            "Null. r1",
            children={
                "10": record("innermost", "Call2. r3. dummy. r1. r2"),
                "2": record("earlier", "Null. r2", "Call2. r3. dummy. r1. r2"),
            },
        )
        self.assertEqual(callbacks._calls(node)[("Call2", "dummy", 2)], [[None, "null"], [None, None]])

    def test_bounds_folding_requires_same_index(self):
        s = """if ((i : UInt) >= (a.length : UInt)) {
    value = null;
} else {
    var x: pkg.Element;
    x = a[i];
    value = x;
}"""
        self.assertEqual(callbacks._bounds(s), "value = a[i];")
        t = s.replace("a[i]", "a[j]")
        self.assertEqual(callbacks._bounds(t), t)

    def test_array_capture_limited_to_single_scalars(self):
        s = "var box: Array<Float> = [0.0];"
        self.assertIn("(untyped [0.0])", callbacks._boxes(s))
        for bad in ("[0.0, 1.0]", "[read()]", "[other]"):
            other = s.replace("[0.0]", bad)
            self.assertEqual(callbacks._boxes(other), other)

    def test_lift_forwards_the_argument_once(self):
        body = """    public static function __anon_12(c: __ClosureCtx_42, f: Float): Bool {
        return f >= (switch (c) { case __ClosureCtx_42.Ctx(__param, _): __param; }) && f <= (switch (c) { case __ClosureCtx_42.Ctx(_, __param): __param; });
    }"""
        s = "(x: Float) -> __anon_12(__ClosureCtx_42.Ctx(lo, hi), x)"
        self.assertIn("return f >= lo && f <= hi;", walks._forward(s, body))
        bad = s[:-2] + "z)"
        self.assertEqual(walks._forward(bad, body), bad)
        self.assertEqual(walks._forward(s, body + "\n" + body), s)

    def test_incomplete_donors_are_skipped(self):
        self.assertIsNone(walks.learn_disc("function sightCheckCase() { return true; }"))
        s = "Bresenham.iterateDisc(x, y, radius, callback);"
        self.assertEqual(walks.disc(s, {}, {}, None), s)
        self.assertEqual(walks.skill_walk(s, {}, {}, "", None), s)


class Composition(unittest.TestCase):
    def test_controller_and_tween(self):
        source = """    var read: (Void -> Dynamic) = () -> this.y;
    var size: Int = (P.CUSTOM_STAGE_HEIGHT > 0 ? P.CUSTOM_STAGE_HEIGHT : hxd.Window.getInstance().get_height());
    var tw: Tween = api.create_(get, set, (size : Float), dst, kind, length);
    var result: Bool;
    if (!pad.manualLock && !pad.parent.isLocked && (pad.parent.exclusiveId == null || pad.parent.exclusiveId == pad.id) && !(Sys.time() < pad.parent.suspendTimer)) {
        var p: Controller = pad.parent;
        if (!p.padIsPressed(p.get_bindings().padA[3]) && !p.padIsPressed(p.get_bindings().padB[3]) && !p.padIsPressed(p.get_bindings().padC[3])) {
            result = p.mode & KEY != 0 && hxd.Key.isPressed(p.get_bindings().primary[3]) || p.mode & KEY != 0 && hxd.Key.isPressed(p.get_bindings().secondary[3]) || p.mode & KEY != 0 && hxd.Key.isPressed(p.get_bindings().third[3]);
        } else {
            result = true;
        }
    } else {
        result = false;
    }
    use(result);"""
        a = record("a", "CallN. r0. Tweenie.create_. [1]", "Call2. r1. Controller.padIsPressed. r2. r3")
        b = record("b", *a["ops"], "InstanceClosure. r9. f. r2")
        proposal = callbacks.input_tween(source, a, b, {}, "")
        self.assertIn("pad.isPressed(3)", proposal)
        self.assertIn("get_height()) : Int) : Float)", proposal)
        self.assertIn("function(): Dynamic", proposal)
        mixed_actions = source.replace(".primary[3]", ".primary[2]")
        self.assertEqual(callbacks.input_tween(mixed_actions, a, b, {}, ""), mixed_actions)
        unguarded = source.replace("p.mode & KEY != 0 && ", "", 1)
        self.assertEqual(callbacks.input_tween(unguarded, a, b, {}, ""), unguarded)

    def test_wrong_call_context_preserves_axis(self):
        s = """var hero: en.Hero = this.actor;
    var speed: Float;
    if (neutral) {
        speed = 0.0;
    } else {
        speed = this.actor.dir * cast(cfg.power, Float) * cast(cfg.pct, Float);
    }
    hero.dx = speed;"""
        op = "Call2. r2. ControllerAccess.getMovementSticks. r1. r3"
        self.assertEqual(inputs._input_axis(s, op, op), s)

    def test_count_and_duration_need_both_reference_sites(self):
        s = """    var rate: Float;
    var ref: hl.Ref<Float>;
    var d: Float = cast(opts.props.duration, Float);
    rate = clock.baseFps;
    var frames: Float = d * rate;
    var duration: Float = cast(time, Float);
    var n: Null<Int> = opts.props.count;
    if (n == null) {
        ref = null;
    } else {
        rate = cast(n, Int);
        ref = new hl.Ref(rate);
    }
    other.setAffectS(2, duration, n, null);
    if (super.sightCheckCase(t.dx + t.e.cx, t.dy + t.e.cy, false, null)) { use(); }"""
        call = "CallN. r0. Entity.sightCheckCase. [0, 1, 2, 3, 4]"
        original = "Null. r3\nNull. r4\n" + call
        rebuilt = "Ref. r7. r8\nBool. r5. False\nRef. r3. r5\nNull. r4\n" + call
        result = inputs._affect(s, original, rebuilt)
        self.assertIn("cast(opts.props.duration, Float) * clock.baseFps", result)
        self.assertIn("other.setAffectS(2, cast(time, Float), opts.props.count, null);", result)
        self.assertNotIn("new hl.Ref", result)
        self.assertIn("(null : Null<Int>)", result)
        self.assertEqual(
            inputs._affect(s + "\n    consume(ref);", original, rebuilt), s + "\n    consume(ref);"
        )
        self.assertEqual(inputs._affect(s, original, rebuilt.replace("False", "True")), s)

    def test_disc_preserves_outer_callback_exit(self):
        block = """    if (ignoreSpotType != null) {
        clear = ignoreOneWay && probe();
    }
"""
        method = (
            """public function sightCheckCase(tx: Int, ty: Int, ignoreOneWay: Bool = false, ignoreSpotType: Null<Int>): Bool {
    var self = this;
    var startX = this.cx;
    var startY = this.cy;
    var clear = true;
"""
            + block * 4
            + """    if (blocked) {
        return false;
    }
    var clearPath = test(startX, startY, tx, ty);
    return clearPath;
}"""
        )
        template = walks.learn_disc(method)
        self.assertIn("rtWalk = false;", template)
        self.assertIn("rtWalk = clearPath;", template)
        self.assertNotIn("return ", template)
        self.assertIsNone(walks.learn_disc(method.replace("return false;", "return true;")))
        self.assertIsNone(walks.learn_disc(method.replace(block, "", 1)))

    def test_charge_check_precedes_closure_allocation(self):
        s = """    var get: (Void -> AnimManager) = () -> {
        return load();
    };
    var cb: (Void -> Void);
    cb = get;
    state.dynOnChargeStart = cb;"""
        self.assertIn("state.dynOnChargeStart = function(): AnimManager {", walks._charge(s))
        other = s.replace("cb = get;", "cb = other;")
        self.assertEqual(walks._charge(other), other)


class Idioms(unittest.TestCase):
    def test_unsigned_vector_requires_isolated_jump_change(self):
        left = "Call2. r2. hl.types.$ArrayDyn.alloc. r5. r7\nInt. r3. 0\nJUGte. r3. r1. 5\nNullCheck. r4"
        right = left.replace("JUGte", "JSGte")
        src = """public function new(count: Int) {
    var a: Array<Dynamic> = [];
    if (count > 0) {
        a[count - 1] = null;
    }
    this.cache = a;
}"""
        fn = inputs.RULES["vector"]
        self.assertIn("var rtLength: UInt = count;", fn(src, left, right))
        self.assertIn("cast new haxe.ds.Vector<Dynamic>(rtLength)", fn(src, left, right))
        self.assertEqual(fn(src, left, right + "\nRet. r0"), src)
        for bad in (src.replace("a;", "a;\n    consume(a);"), src.replace("a[count - 1]", "a[0]")):
            self.assertEqual(fn(bad, left, right), bad)

    def test_mutated_bool_capture(self):
        left = "Call2. r4. std.alloc_array. r1. r6\nSetArray. r4. r5. r2\nGetArray. r2. r4. r5"
        right = "Call2. r2. hl.types.$ArrayDyn.alloc. r5. r7"
        src = """function create(active: Bool) {
    var boxed: Array<Dynamic> = [active];
    var mark: HSprite = new HSprite(sheet, (boxed[0] ? "yes" : "no"));
    var smooth: Null<Bool> = null;
    if (smooth != null) {
        mark.smooth = smooth;
    }
    if (boxed[0]) refresh();
    button.click = () -> {
        var next: Bool = read();
        var out: Array<Dynamic> = boxed;
        out[0] = next;
    };
}"""
        fn = inputs.RULES["flag"]
        candidate = fn(src, left, right)
        self.assertIn('new HSprite(sheet, (active ? "yes" : "no"), 0)', candidate)
        self.assertIn("active = read();", candidate)
        self.assertLess(candidate.index("var smooth"), candidate.index("var mark"))
        self.assertEqual(fn(src, right, left), src)
        for bad in (
            src.replace("refresh();", "refresh(boxed);"),
            src.replace("next;", "next;\n        use(out);"),
        ):
            self.assertEqual(fn(bad, left, right), bad)

    def test_guarded_foreach_requires_returning_alternative(self):
        left = "JSGte. r3. r7. 1\nJAlways. -18"
        right = "SafeCast. r1. r2\nSafeCast. r3. r4"
        src = """public override function visit(xs: Array<Dynamic>): Void {
    for (item in (cast xs : Array<Entity>)) {
        if (item.cx == this.cx && item.cy >= this.cy - height && this.cy >= item.cy) {
            if (clear) {
                draw();
            } else {
                var pos: Float;
                if (canStep()) {
                    item.cx -= item.dir;
                    pos = (item.dir == 1 ? 0.6 : 0.4);
                } else {
                    stop();
                    return;
                }
                item.xr = pos;
            }
        }
    }
}"""
        fn = inputs.RULES["entity-guard"]
        candidate = fn(src, left, right)
        self.assertIn("visit(xs: Array<Entity>)", candidate)
        self.assertIn("@:overload(function<T:Entity>(xs: Array<T>): Void {})", candidate)
        self.assertIn("continue;", candidate)
        self.assertLess(candidate.index("item.xr ="), candidate.index("stop();"))
        for bad in (src.replace("return;", "next();"), src.replace("stop();", "use(pos);")):
            self.assertEqual(fn(bad, left, right), bad)

    def test_reuse_only_in_nested_area_arm(self):
        src = """function run(zone: Box) {
    var power: Float;
    if (ready) {
        var hero: en.Hero = this.user;
        var data: tool.InventItem = this.tool;
        power = 0.2 + Math.random() * 0.8;
        power *= cast(config.factor, Float);
        hero.tryToKickGrenades(zone, data, power, extra);
    }
    if (other) {
        for (p in list) {
            var ok: Bool;
            if (p.life > 0 && !p.destroyed) {
                if (enabled) {
                    ok = true;
                } else {
                    if (zone.isCircle) {
                        if (zone.relativeTo == null) {
                            power = zone.x;
                        }
                    }
                    ok = false;
                }
            } else {
                ok = false;
            }
            if (ok && allowed) consume(p);
        }
    }
}"""
        left = (
            "GetThis. r4. 0\nNullCheck. r4\nGetThis. r3. 1\n"
            "JSGte. r5. r9. 2\nField. r6. r1. 8\nJFalse. r6. 3\nBool. r4. False\nMov. r6. r4\nJAlways. 17"
        )
        right = "JSGte. r5. r9. 21\nField. r6. r1. 8\nJTrue. r6. 18"
        fn = inputs.RULES["area"]
        candidate = fn(src, left, right)
        self.assertIn("if (p.life <= 0 || p.destroyed)", candidate)
        self.assertIn("this.user.tryToKickGrenades(zone, this.tool, (0.2 + Math.random()", candidate)
        self.assertGreater(candidate.index("var power: Float"), candidate.index("if (enabled)"))
        bad = src.replace("consume(p);", "consume(power);")
        self.assertEqual(fn(bad, left, right), bad)
        self.assertEqual(fn(src, left, left), src)

    def test_sprite_parts_require_same_bound_register(self):
        site = """    if (a == null) {
        a = 0.0;
    }
    if (b == null) {
        b = 0.0;
    }
    var obj = new HSprite(sheet, "bird");
    if (parent != null) {
        parent.addChild(obj);
    }
    if (filterFlag != null) {
        obj.smooth = filterFlag;
    }
"""
        src = (
            """function fill() {
    var parent: Null<h2d.Object<Dynamic>> = null;
    var filterFlag: Null<Bool> = null;
    var count: Int = 0;
    if (0 < 0 || !sheet.groups.exists("bird") || (sheet.groups.get("bird") : LibGroup).frames.length <= 0) {
        return;
    }
    info = owner._infos;
    var sample: Int;
    sample = cast(owner._infos.speed, Int);
"""
            + site
            + site.replace("obj", "second")
            + """    for (index in 0...count) {
        visit(12 * index / (6 - 1));
    }
}"""
        )
        left = (
            "Int. r6. 0\nInt. r7. 0\nJSLt. r6. r7. 4\n"
            "Int. r1. 6\nInt. r2. 0\nMov. r3. r1\nLabel\nJSGte. r2. r3. 29\nMov. r5. r2\nIncr. r2\n"
            "Int. r6. 1\nSub. r7. r1. r6\nToSFloat. r8. r7"
        )
        right = "Null. r5\nNull. r9"
        fn = inputs.RULES["parts"]
        candidate = fn(src, left, right)
        self.assertIn("var count: Int = 6;", candidate)
        self.assertIn("12 * index / (count - 1)", candidate)
        self.assertIn("rtParent1.addChild(second);", candidate)
        self.assertIn("cast(info.speed, Int)", candidate)
        self.assertEqual(fn(src, left.replace("Sub. r7. r1", "Sub. r7. r2"), right), src)
        self.assertEqual(fn(src, left.replace("r1. 6", "r1. 7"), right), src)


class LinkedRecovery(unittest.TestCase):
    def test_color_and_event_methods_require_both_sides(self):
        from crashlink.pseudo.paired import site_pair

        caller = """public function paint(rgb: Int) {
    var lo: Int = rgb & 255;
    var x: Float = (rgb >>> 16 & 255) / 255.0;
    var y: Float = (rgb >>> 8 & 255) / 255.0;
    var z: Float = lo / 255.0;
}"""
        helper = """function widget() {
    var held: Array<Dynamic> = [false];
    obj.events.onMove = (e: hxd.Event) -> __anon_1(__ClosureCtx_1.Ctx(show, held), e);
    obj.events.onPush = (e: hxd.Event) -> __anon_2(__ClosureCtx_1.Ctx(show, held), e);
    obj.events.onRelease = (e) -> held[0] = false;
}"""
        module = """    public static function __anon_1(env: __ClosureCtx_1, ev: hxd.Event): Void {
        (switch (env) { case __ClosureCtx_1.Ctx(__param, _): __param; })();
        var seen: Bool = (switch (env) { case __ClosureCtx_1.Ctx(_, __param): __param; })[0];
    }
    public static function __anon_2(env: __ClosureCtx_1, ev: hxd.Event): Void {
        (switch (env) { case __ClosureCtx_1.Ctx(__param, _): __param; })();
        var cache: Array<Dynamic> = (switch (env) { case __ClosureCtx_1.Ctx(_, __param): __param; });
        cache[0] = true;
    }"""
        ops = ["Int", "UShr", "Int", "And", "Int", "UShr", "Int", "And", "Int", "And"]
        calls = ["CallN. r4. Panel.widget. [0, 1]"] * 2
        old = record("a", *ops, *calls)
        new = record("b", "Int. r2. 255", *calls)
        prologue = ["JNotNull. r3. 2", "Bool. r4. False", "JAlways. 1", "Unref. r4. r3"]
        src = record("c", *prologue, "SetArray. r9. r1. r8")
        dst = record("d", *prologue, "Ref. r3. r7", "Call2. r5. hl.types.$ArrayDyn.alloc. r9. r3")
        args = [caller, helper, module, "Panel.widget", old, new, src, dst]
        self.assertIsNone(site_pair.propose(*args, setter=""))
        first, second = site_pair._pair(*args)
        self.assertIn("var red = rgb >>> 16", first)
        self.assertIn("held = true;", second)
        self.assertNotIn("__anon_", second)
        for i, bad in [
            (2, ""),
            (3, "Panel.draw"),
            (4, new),
            (6, dst),
            (7, dict(dst, ops=dst["ops"][4:])),
            (0, caller.replace("lo", "red")),
        ]:
            changed = args.copy()
            changed[i] = bad
            self.assertIsNone(site_pair._pair(*changed))

    def test_captured_float_rounding_and_aliases(self):
        from crashlink.pseudo.paired import site_pair

        example = """function adjust(start: Float) {
    var box: Array<Float> = [start];
    var v: Float;
    var link: Array<Float> = box;
    var a: Float = box[0];
    if (a < low) {
        v = low;
    } else {
        var b: Float = box[0];
        if (high < b) {
            v = high;
        } else {
            v = box[0];
        }
    }
    link[0] = v;
    var i: Int = Math.round(box[0] / delta);
    var unit: Float = delta;
    var x: Float = i * unit;
    var write: Array<Float> = box;
    write[0] = x;
    var dec: Array<Float> = box;
    var from: Float = dec[0];
    var step: Float = delta;
    dec[0] = from + -step;
    var inc: Array<Float> = box;
    var next: Float;
    next = inc[0];
    inc[0] = next + delta;
    var one: Array<Float> = box;
    one[0] = low;
    var two: Array<Float> = box;
    two[0] = high;
    var three: Array<Float> = box;
    three[0] = start;
    sink(box[0]);
}"""
        fn = site_pair._values
        candidate = fn(example)
        self.assertIn("var box: Float = start;", candidate)
        self.assertIn("box = box < low ? low : (box > high ? high : box);", candidate)
        self.assertIn("box = Math.round(box / delta) * delta;", candidate)
        self.assertIn("box += -delta;", candidate)
        self.assertIn("box += delta;", candidate)
        self.assertIn("sink(box);", candidate)
        self.assertNotIn("[0]", candidate)
        for bad in (
            example.replace("start: Float", "start: Int"),
            example.replace("high < b", "high <= b"),
            example.replace("next + delta", "next + other"),
            example.replace("sink(box[0])", "sink(box[1])"),
            example.replace("sink(box[0])", "var keep: Array<Float> = box;"),
        ):
            self.assertEqual(fn(bad), bad)

    def test_specialize_verified_setter(self):
        from crashlink.pseudo.paired import site_pair

        setter = """public inline function set(l: SpriteLib, g: String, frame: Int = 0, stopAllAnims: Bool = false): Void {
    if (stopAllAnims && this._animManager != null) {
        this.get_anim().stopWithoutStateAnims(null, null);
    }
    if (this.lib != null) {
        var p: SpritePivot;
        p = this.pivot;
        p.centerFactorX = this.lib.defaultCenterX;
        p.centerFactorY = this.lib.defaultCenterY;
    }
    var data: FrameData = (group == null ? null : group.frames[frame]);
    this.frameData = data;
}"""
        body = site_pair._sprite_body(setter, "cursor")
        self.assertNotIn("stopAllAnims", body)
        self.assertNotIn("this.", body)
        self.assertLess(body.index("var rtY"), body.index("p = cursor.pivot"))
        self.assertIn("p.centerFactorY = rtY", body)
        self.assertIn("cursor.frameData = group == null ? null : group.frames[frame];", body)
        for bad in (
            setter.replace("false", "true"),
            setter.replace("inline ", ""),
            setter.replace("this.pivot", "this.other"),
            setter.replace("frames[frame]", "frames[0]"),
            setter.replace("data", "rtY"),
        ):
            self.assertIsNone(site_pair._sprite_body(bad, "cursor"))

    def test_keep_temporary_when_it_escapes(self):
        from crashlink.pseudo.paired import site_pair

        example = """function setup() {
    var n: Int;
    var gain: Float = start;
    n = pane.paddingLeft;
    n += delta;
    n = pane.set_paddingLeft(n);
    n = this.panes.push(pane);
    n = Std.int(scale);
    n = pane.set_verticalSpacing(n);
    n = 1;
    var a: Null<Int> = n;
    n = 2;
    var b: Null<Int> = n;
    n = 3;
    var c: Null<Int> = n;
    n = Pkg_libs_Process.CUSTOM_STAGE_WIDTH;
    var cursor: Float = gain;
    if (cursor < max) {
        var x: Float = pane.x + (offset * scale);
        mark.posChanged = true;
        mark.x = x;
    }
}"""
        fn = site_pair._temps
        result = fn(example)
        self.assertIn("pane.set_paddingLeft(pane.paddingLeft + delta);", result)
        self.assertIn("var n = Pkg_libs_Process.CUSTOM_STAGE_WIDTH;", result)
        self.assertIn("if (gain < max)", result)
        for bad in (
            example.replace("n += delta;", "n += delta;\n    sink(n);"),
            example.replace("var b: Null<Int> = n;", "sink(n);\n    var b: Null<Int> = n;"),
            example.replace("n = Pkg", "sink(n);\n    n = Pkg"),
        ):
            self.assertEqual(fn(bad), bad)

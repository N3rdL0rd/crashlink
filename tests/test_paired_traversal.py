"""Self-contained fixtures for paired traversal proposals."""

import unittest

from crashlink.pseudo.paired import traversal as rule
from crashlink.pseudo.paired import traversal_inputs, traversal_values

GOOD = """function sample(enemy: Entity) {
    var answer: Bool;
    var pass: Bool = false;
    var bound: Null<Int> = null;
    var origin: Entity = this;
    var blocked: Bool;
    if (Std.is(enemy, en.inter.Door) || Std.is(enemy, en.active.EtheralDoorSocle)) {
        blocked = true;
    } else {
        blocked = false;
    }
    if (blocked) {
        answer = super.sightCheckCase(enemy.cx) || super.sightCheckCase(enemy.cy);
    } else {
        var step = origin.isPositionEmptyWithoutOneWay;
        if (bound != null) {
            answer = pass && step(enemy.cx, cast(bound, Int));
        } else {
            answer = false;
        }
    }
    return answer;
}"""

BAD = """function example(agent: Entity, obj: Entity) {
    var flag: Bool;
    var ok: Bool;
    if (!Std.is(obj, en.inter.Door) && !Std.is(obj, en.active.EtheralDoorSocle)) {
        flag = false;
    } else {
        flag = true;
    }
    if (flag) {
        ok = agent.sightCheckCase(obj.cx) || agent.sightCheckCase(obj.cy);
    } else {
        var test = agent.isPositionEmptyWithoutOneWay;
        if (null != null) {
            if (false) {
                ok = test(obj.cx, cast(null, Int));
            }
        } else {
            ok = false;
        }
    }
    return ok;
}"""


def image(span=975, reads=20):
    return {
        "ops": ["ToInt. r5. r3", f"JNull. r4. {span}"]
        + ["GetMem. r2. r3. r5"] * reads
        + ["Mov. r1. r2"] * (span - reads)
        + ["Ret. r1"],
        "children": {},
    }


SHORT = {"ops": ["Ret. r1"], "children": {}}


class Traversal(unittest.TestCase):
    def setUp(self):
        self.pattern = rule.learn(GOOD)
        self.assertIsNotNone(self.pattern)

    def test_local_roles(self):
        out, blocks = rule.restore(BAD, image(), SHORT, self.pattern)
        self.assertEqual(len(blocks), 1)
        self.assertIn("var tr0_origin: Entity = agent;", out)
        self.assertIn("ok = agent.sightCheckCase(obj.cx)", out)
        self.assertIn("cast(tr0_bound, Int)", out)
        self.assertIn("tr0_pass && tr0_step", out)
        self.assertEqual(rule.restore(out, image(), SHORT, self.pattern), (out, []))

    def test_direct_dispatch_and_specialized_mode(self):
        src = BAD.replace("agent.sightCheckCase", "super.sightCheckCase").replace("if (false)", "if (true)")
        out, blocks = rule.restore(src, image(964), SHORT, self.pattern)
        self.assertTrue(blocks)
        self.assertIn("super.sightCheckCase", out)
        self.assertIn("true && tr0_step", out)
        self.assertNotIn("tr0_pass", out)

    def test_closure_and_counts(self):
        nested = {**SHORT, "children": {"15": image(976)}}
        self.assertEqual(list(rule.guards(nested)), [976])
        self.assertTrue(rule.restore(BAD, nested, SHORT, self.pattern)[1])
        for source, ref, trial in [
            (BAD, image(), image()),
            (BAD, SHORT, SHORT),
            (BAD, image(977), SHORT),
            (BAD, image(reads=19), SHORT),
            (BAD, image(964), SHORT),
            (BAD + BAD, image(), SHORT),
            (BAD, nested, nested),
            (BAD, {"ops": ["ToInt. r0. r2", "JNull. r0. 975"]}, SHORT),
        ]:
            self.assertEqual(rule.restore(source, ref, trial, self.pattern), (source, []))

    def test_reject_unsafe_substitution(self):
        self.assertIsNone(rule.learn(BAD))
        self.assertIsNone(rule.learn(GOOD.replace("cast(bound, Int)", "4")))
        for change in ("trace(obj);", "notify();", "agent.cx = 3;", "return true;", "agent = this;"):
            source = BAD.replace("ok = false;", change + "\n            ok = false;")
            self.assertEqual(rule.restore(source, image(), SHORT, self.pattern), (source, []))
        collision = BAD.replace("var flag", "var tr0_step: Int;\n    var flag")
        self.assertEqual(rule.restore(collision, image(), SHORT, self.pattern), (collision, []))

    def test_checked_cast_requires_evidence(self):
        s = """    var found: Bool = Std.is(node, SomeType);
    if (found) {
        item = (cast node : SomeType);
    } else {
        item = null;
    }"""
        ops = ["Call2. r0. hl.BaseType.check. r1. r2"]
        self.assertEqual(traversal_inputs.local(s, []), s)
        self.assertIn("Std.downcast(node, SomeType)", traversal_inputs.local(s, ops))
        self.assertEqual(traversal_inputs.local(s + "\n    use(found);", ops), s + "\n    use(found);")

    def test_scoped_number(self):
        s = """    var late: Int;
    if (x < 0.0) {
        late = Std.int(x - 0.5);
        count = (late < x ? late + 1 : late);
    }"""
        self.assertIn("var late: Int = Std.int", traversal_inputs.scoped_numbers(s))
        longer = s + "\n    use(late);"
        self.assertEqual(traversal_inputs.scoped_numbers(longer), longer)

    def test_incomplete_conversions(self):
        self.assertIsNone(traversal_values.learn_conversion(GOOD))
        self.assertEqual(traversal_values.restore_conversion(BAD, None), BAD)
        self.assertEqual(traversal_values.contact(BAD, []), BAD)
        self.assertEqual(traversal_values.highlight(BAD, []), BAD)

    def test_repeated_predicate(self):
        from crashlink.pseudo.paired import traversal_filters as filters

        prefix = """    var limit: Int = scores.elementsCount;
    for (slot in 0...limit) {
        if (!scores.all[slot].out) {
            rec = scores.all[slot];
"""
        body = """            node = rec.item;
            valid = node.active;
            skip = !valid;
        } else {
            skip = false;
        }
        if (skip) {
            scores.all[slot].out = true;
        }"""
        match = filters._LOOP.fullmatch(prefix)
        self.assertIsNotNone(match)
        self.assertIn("scores.remove(function(node)", filters._replace(match, body, "Thing", {}))
        self.assertIsNone(
            filters._replace(match, body.replace("node.active", "super.check(node)"), "Thing", {})
        )
        self.assertIsNone(filters._replace(match, body.replace("node.active", "slot > 0"), "Thing", {}))

    def test_collision_or_nonlocal_use(self):
        random = """    var draw: Float = Math.random();
    obj.lightningBoltWhip(a, draw);"""
        self.assertIn("(a, Math.random())", traversal_inputs.local(random, []))
        used_again = random + "\n    obj.log(draw);"
        self.assertEqual(traversal_inputs.local(used_again, []), used_again)

    def test_no_numeric_conversion_on_typed_value(self):
        pattern = traversal_values.Conversion("var data = arg; out = data;", "arg", "out")
        snippet = """    var x: Null<Float> = input;
    if (x == null) {
        y = 0.0;
    } else {
        y = Cdb.NO_RANDOM ? 1.0 : x;
    }
"""
        self.assertEqual(traversal_values.restore_conversion(snippet, pattern), snippet)

    def test_reject_incomplete_score_chain(self):
        from crashlink.pseudo.paired import traversal_filters as filters

        snippet = """    var h = new tool.DecisionHelper(a);
    var bound: Int = h.elementsCount;
    var limit: Int = h.elementsCount;"""
        self.assertEqual(filters.scoring(snippet, {"ops": [], "regs": []}), snippet)
        self.assertEqual(filters.recover(snippet, {"ops": [], "regs": []}), snippet)

    def test_unsupported_receiver_and_shape(self):
        from crashlink.pseudo.paired import traversal_filters as filters

        for fixture in ("    owner.super.run();", "    var trDistanceSq = existing;"):
            self.assertEqual(filters._distance(fixture, "Sprite"), fixture)
            self.assertEqual(filters._split_filter(fixture, "Sprite"), fixture)


if __name__ == "__main__":
    unittest.main()

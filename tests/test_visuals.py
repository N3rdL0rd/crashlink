"""Synthetic tests for optional argument recovery."""

import unittest

from crashlink.pseudo.paired import folded, visuals

ARGS = """function build() {
    var sample: Sample = new Sample();
    if (null != null) {
        null.addChild(sample);
    }
    sample.enabled = true;
    if (null != null) {
        sample.smooth = null;
    }
}"""
ORIG = [
    "Null. r1",
    "Null. r2",
    "New. r3",
    "JNull. r1. 1",
    "CallMethod. r4. 2. [1, 3]",
    "JNull. r2. 1",
    "SetField. r3. 7. r2",
]
REBUILT = ["New. r1", "Ret. r2"]

TIMER = """function set(duration:Float) {
    var ticks: Float = Math.ffloor(duration * 1000.0) / 1000.0;
    var active: Timer = bucket._getCdObject(42);
    if (active == null) {
        bucket.install(ticks);
        if (null != null) {
            if (ticks <= 0.0) {
                (null : () -> Dynamic)();
            } else {
                var another: Timer = bucket._getCdObject(42);
                if (another == null) {
                    throw "missing";
                }
                another.cb = null;
            }
        }
    }
}"""
CALL = ["CallClosure. r1. r2. []"]


class TestVisuals(unittest.TestCase):
    def test_optional_parent_and_smoothing(self):
        src = visuals.recover(ARGS, ORIG, REBUILT, "")
        self.assertIn("var rtVisualSmooth6:Null<Bool> = null;", src)
        self.assertIn("var rtVisualParent2:h2d.Object<Dynamic> = null;", src)
        self.assertLess(src.index("rtVisualSmooth6"), src.index("rtVisualParent2"))
        self.assertIn("sample.smooth = rtVisualSmooth6;", src)
        self.assertIn("rtVisualParent2.addChild(sample);", src)
        self.assertEqual(visuals.recover(src, ORIG, REBUILT, ""), src)

    def test_refuses_ambiguity_and_unchanged_opcodes(self):
        self.assertEqual(visuals.recover(ARGS, ORIG, ORIG, ""), ARGS)
        other = ARGS.replace("var sample:", "var another:")
        self.assertEqual(visuals.recover(other, ORIG, REBUILT, ""), other)

    def test_library(self):
        src = """function refresh(draw:Sprite) {
    var old: SpriteLib = draw.lib;
    if (null != null) {
        if (null.pages == null || null.pages.length == 0) {
            throw "empty";
        }
        draw.lib = null;
        if (draw.ready) {
            draw.lib.addChild(draw);
        }
    }
    if (draw.groupName != "blue") {
        trace(draw.frames[0]);
        draw.setFrame(0);
    } else {
        draw.setEmptyTexture();
    }
}"""
        new = visuals.recover(src, ORIG + ["Throw. r3"], REBUILT, "")
        self.assertIn("draw.lib = rtVisualLibrary2;", new)
        self.assertIn("draw.frames[rtVisualFrame2]", new)
        self.assertIn("draw.setFrame(rtVisualFrame2);", new)
        self.assertNotIn("null.pages", new)

    def test_callback(self):
        new = folded.recover(TIMER, CALL, REBUILT, "")
        self.assertIn("var rtInlineCallback5:Void->Void = null;", new)
        self.assertIn("another.cb = rtInlineCallback5;", new)
        self.assertIn("rtInlineCallback5();", new)
        self.assertEqual(folded.recover(new, CALL, REBUILT, ""), new)
        self.assertEqual(folded.recover(TIMER, CALL, CALL, ""), TIMER)

    def test_mismatched_lookup(self):
        other = TIMER.replace("Object(42)", "Object(43)", 1)
        self.assertEqual(folded.recover(other, CALL, REBUILT, ""), other)


if __name__ == "__main__":
    unittest.main()

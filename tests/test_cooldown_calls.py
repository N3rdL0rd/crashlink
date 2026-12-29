"""Folding expanded cooldown setters back into calls."""

import textwrap

from crashlink.pseudo.paired.cooldown_calls import fold, recover


def _source(body):
    return "function f(): Void {\n" + textwrap.indent(textwrap.dedent(body).strip("\n"), "    ") + "\n}"


def _setter(receiver="cd2", lookup="fastCheck.get", guard="get2 == null || !(v < get2.frames) || !false"):
    return f"""
var v: Float = Math.ffloor(0.5 * this.cd.baseFps * 1000.0) / 1000.0;
var get2: CdInst = {receiver}.{lookup}(7);
if ({guard}) {{
    if (v <= 0.0 && get2 != null) {{
        if (get2 != null) {{
            {receiver}.cdList.remove(get2);
            get2.frames = 0.0;
            {receiver}.fastCheck.remove(get2.k);
        }}
    }} else {{
        if (get2 != null) {{
            get2.frames = v;
        }} else {{
            var cdInst: CdInst = new CdInst(7, v);
            {receiver}.fastCheck.set(7, cdInst);
            {receiver}.cdList.push(cdInst);
        }}
    }}
}}
""".strip("\n")


def _library(callback="null"):
    return f"""
var v: Float = Math.ffloor(var3 * 1000.0);
v /= 1000.0;
var inst: CdInst = this.cd._getCdObject(7);
if (inst == null || !(v < inst.frames) || !false) {{
    if (v <= 0.0) {{
        if (inst != null) {{
            this.cd.cdList.remove(inst);
            inst.frames = 0.0;
            inst.cb = null;
            this.cd.fastCheck.remove(inst.k);
        }}
    }} else {{
        this.cd.fastCheck.set(7, true);
        if (inst != null) {{
            inst.frames = v;
        }} else {{
            this.cd.cdList.push(new CdInst(7, v));
        }}
    }}
    var cb: (Void -> Dynamic) = {callback};
    if (cb != null) {{
        if (v <= 0.0) {{
            (cb : () -> Dynamic)();
        }} else {{
            var bound: CdInst = this.cd._getCdObject(7);
            if (bound == null) {{
                throw "cannot bind";
            }}
            bound.cb = null;
        }}
    }}
}}
""".strip("\n")


def test_expanded_setter_is_one_call():
    src = _source("var cd2: tool.Cooldown = this.cd;\n" + _setter())
    assert fold(src) == _source("this.cd._setF(7, 0.5 * this.cd.baseFps, false);")


def test_frames_read_off_the_receiver_are_seconds():
    src = _source("var cd2: tool.Cooldown = this.cd;\n" + _setter().replace("this.cd.baseFps", "cd2.baseFps"))
    assert fold(src) == _source("this.cd._setS(7, 0.5, false);")


def test_setter_with_another_update_is_kept():
    src = _source(_setter().replace("get2.frames = v;", "get2.frames = v + 1.0;"))
    assert fold(src) == src


def test_missing_longer_flag_keeps_only_longer_values():
    src = _source(_setter(receiver="this.cd", guard="get2 == null || v >= get2.frames"))
    assert fold(src) == _source("this.cd._setF(7, 0.5 * this.cd.baseFps, true);")


def test_null_callback_setter():
    assert fold(_source(_library())) == _source("this.cd._setCd(7, var3, false, null);")


def test_bound_callback_is_not_dropped():
    src = _source(_library(callback="this.done"))
    assert fold(src) == src


def test_existence_test_and_setter_are_one_call():
    body = textwrap.indent(_setter().strip("\n"), "    ")
    src = _source(
        f"""
var cd2: tool.Cooldown = this.cd;
var had: Bool;
if (cd2.fastCheck.exists(7)) {{
    had = true;
}} else {{
{body}
    had = false;
}}
use(had);
"""
    )
    assert fold(src) == _source(
        "var had: Bool = this.cd._hasSetF(7, 0.5 * this.cd.baseFps, false);\nuse(had);"
    )


def test_reloaded_receiver_keeps_the_written_test():
    src = _source(
        """
if (!this.cd.fastCheck.exists(7)) {
    this.cd._setF(7, 1.0, false);
}
"""
    )
    assert fold(src) == src


def test_computation_stays_ahead_of_a_later_receiver_load():
    src = _source(
        "var t: Float = 3.0 + Math.random();\nvar cd2: tool.Cooldown = this.cd;\n"
        + _setter().replace("0.5 * this.cd.baseFps", "t * this.cd.baseFps")
    )
    assert fold(src) == _source(
        "var t: Float = 3.0 + Math.random();\nthis.cd._setF(7, t * this.cd.baseFps, false);"
    )


def test_direct_removal_is_unset():
    src = _source(
        """
var get2: CdInst = this.cd.fastCheck.get(7);
if (get2 != null) {
    this.cd.cdList.remove(get2);
    get2.frames = 0.0;
    this.cd.fastCheck.remove(get2.k);
}
"""
    )
    assert fold(src) == _source("this.cd._unsetK(7);")


_SCAN = """
for (c in this.cd.cdList) {
    if (c.k == 7) {
        this.cd.cdList.remove(c);
        c.frames = 0.0;
        c.cb = null;
        this.cd.fastCheck.remove(c.k);
        break;
    }
}
"""


def test_scanning_removal_is_unset():
    assert fold(_source(_SCAN)) == _source("this.cd._unsetK(7);")


def test_scan_that_continues_is_kept():
    src = _source(_SCAN.replace("        break;\n", ""))
    assert fold(src) == src


def test_shared_register_gets_scoped_lifetimes():
    src = _source(
        "var v: Float;\n"
        + _setter(receiver="this.cd").replace("var v: Float = ", "v = ")
        + "\nv = 2.0;\nuse(v);"
    )
    assert fold(src) == _source(
        "this.cd._setF(7, 0.5 * this.cd.baseFps, false);\nvar v: Float = 2.0;\nuse(v);"
    )


def test_recover_needs_a_differing_build():
    src = _source(_setter())
    ops = ["Ret. r0"]
    assert recover(src, ops, ops, "") == src
    assert recover(src, ops, ["Ret. r1"], "") != src

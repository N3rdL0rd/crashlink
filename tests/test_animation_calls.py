"""Inlined spine animation state bodies fold back into calls."""

from textwrap import dedent, indent

from crashlink.pseudo.paired.animation_calls import fold, recover

IAE = "new spine.support.error.IllegalArgumentException"

DRAIN = dedent("""\
    var queue5: spine.AnimationState.EventQueue = state.queue;
    if (!queue5.drainDisabled) {
        queue5.drainDisabled = true;
        var objects: Array<Dynamic> = queue5.objects;
        var listeners: Array<spine.AnimationStateListener> = cast queue5.AnimationState_this.listeners;
        var i: Int = 0;
        while (i < objects.length) {
            var type: Int = cast(objects[i], Int);
            var entry: spine.AnimationState.TrackEntry = objects[i + 1];
            if (true) {
                switch (type) {
                    case 0:
                        if (entry.listener != null) {
                            entry.listener.start(entry);
                        }
                        var a: Int = 0;
                        while (a < listeners.length) {
                            listeners[a].start(entry);
                            a++;
                        }
                    case 1:
                        if (entry.listener != null) {
                            entry.listener.interrupt(entry);
                        }
                        var b: Int = 0;
                        while (b < listeners.length) {
                            listeners[b].interrupt(entry);
                            b++;
                        }
                    case 2:
                        if (entry.listener != null) {
                            entry.listener.end(entry);
                        }
                        var c: Int = 0;
                        while (c < listeners.length) {
                            listeners[c].end(entry);
                            c++;
                        }
                        if (entry.listener != null) {
                            entry.listener.dispose(entry);
                        }
                        var d: Int = 0;
                        while (d < listeners.length) {
                            listeners[d].dispose(entry);
                            d++;
                        }
                        queue5.AnimationState_this.trackEntryPool.free(entry);
                    case 3:
                        if (entry.listener != null) {
                            entry.listener.dispose(entry);
                        }
                        var e: Int = 0;
                        while (e < listeners.length) {
                            listeners[e].dispose(entry);
                            e++;
                        }
                        queue5.AnimationState_this.trackEntryPool.free(entry);
                    case 4:
                        if (entry.listener != null) {
                            entry.listener.complete(entry);
                        }
                        var f: Int = 0;
                        while (f < listeners.length) {
                            listeners[f].complete(entry);
                            f++;
                        }
                    case 5:
                        var at: Int = i;
                        i++;
                        var event: spine.Event = objects[at + 2];
                        if (entry.listener != null) {
                            entry.listener.event(entry, event);
                        }
                        var g: Int = 0;
                        while (g < listeners.length) {
                            listeners[g].event(entry, event);
                            g++;
                        }
                }
            }
            i += 2;
        }
        var spent: Array<Dynamic> = queue5.objects;
        spent.splice(0, spent.length);
        queue5.drainDisabled = false;
    }
""")


def expand(result):
    return dedent(f"""\
        if (state.tracks.length > 0) {{
            {result} = state.tracks[0];
        }} else {{
            var tracks: Array<spine.AnimationState.TrackEntry> = cast state.tracks;
            var length: Int = tracks.length;
            if (length > 1) {{
                tracks.splice(1, 1 - length);
            }} else {{
                if (length < 1) {{
                    tracks[1 - 1] = null;
                }}
            }}
            {result} = null;
        }}
    """)


def push(queue, kind, entry, changes=False):
    text = dedent(f"""\
        var {queue}: spine.AnimationState.EventQueue = state.queue;
        {queue}.objects.push({kind});
        {queue}.objects.push({entry});
    """)
    return text + (f"{queue}.AnimationState_this.animationsChanged = true;\n" if changes else "")


def dispose(entry, name):
    return (
        f"var {name}: spine.AnimationState.TrackEntry = {entry}.next;\n"
        f"while ({name} != null) {{\n"
        f"{indent(push(f'{name}Queue', 3, name), '    ')}"
        f"    {name} = {name}.next;\n"
        f"}}\n"
        f"{entry}.next = null;\n"
    )


def copy(name='"death"', loop="false"):
    inner = (
        "current.nextTrackLast == -1.0",
        "state.tracks[0] = current.mixingFrom;\n"
        + push("q1", 1, "current")
        + push("q2", 2, "current", True)
        + dispose("current", "first")
        + "current = current.mixingFrom;\ninterrupt = false;\n",
    )
    return (
        "var state: spine.AnimationState = this.spr.anim.state;\n"
        f"var animation: spine.Animation = state.data.skeletonData.findAnimation({name});\n"
        f'if (animation == null) {{\n    throw {IAE}("Animation not found: " + {name});\n}}\n'
        f'if (animation == null) {{\n    throw {IAE}("animation cannot be null.");\n}}\n'
        "var interrupt: Bool = true;\n"
        "var current: spine.AnimationState.TrackEntry;\n"
        + expand("current")
        + "if (current != null) {\n"
        + f"    if ({inner[0]}) {{\n"
        + indent(inner[1], "        ")
        + "    } else {\n"
        + indent(dispose("current", "second"), "        ")
        + "    }\n}\n"
        + "var entry: spine.AnimationState.TrackEntry = state.trackEntryPool.obtain();\n"
        + "entry.trackIndex = 0;\nentry.animation = animation;\n"
        + f"entry.loop = {loop};\n"
        + dedent("""\
            entry.eventThreshold = 0.0;
            entry.attachmentThreshold = 0.0;
            entry.drawOrderThreshold = 0.0;
            entry.animationStart = 0.0;
            entry.animationEnd = animation.getDuration();
            entry.animationLast = -1.0;
            entry.nextAnimationLast = -1.0;
            entry.delay = 0.0;
            entry.trackTime = 0.0;
            entry.trackLast = -1.0;
            entry.nextTrackLast = -1.0;
            entry.trackEnd = 999999999.0;
            entry.timeScale = 1.0;
            entry.alpha = 1.0;
            entry.interruptAlpha = 1.0;
            entry.mixTime = 0.0;
            var mix: Float;
            if (current == null) {
                mix = 0.0;
            } else {
                var data: spine.AnimationStateData = state.data;
                var last: spine.Animation = current.animation;
        """)
        + f'    if (last == null) {{\n        throw {IAE}("from cannot be null.");\n    }}\n'
        + f'    if (animation == null) {{\n        throw {IAE}("to cannot be null.");\n    }}\n'
        + indent(
            dedent("""\
                data.tempAnimationStateDataKey.a1 = last;
                data.tempAnimationStateDataKey.a2 = animation;
                var key: spine.AnimationStateData.AnimationStateDataKey = data.tempAnimationStateDataKey;
                var fallback: Float = data.defaultMix;
                var entries: Array<Dynamic> = data.animationToMixTime.get(key.getHashCode());
                var value: Float = fallback;
                if (entries != null) {
                    for (k in 0...entries.length) {
                        var pair: Dynamic = entries[k];
                        if (pair.key.equals(key)) {
                            value = cast(pair.value, Float);
                            break;
                        }
                    }
                }
                mix = value;
            """),
            "    ",
        )
        + "}\nentry.mixDuration = mix;\n"
        + "var replaced: spine.AnimationState.TrackEntry;\n"
        + expand("replaced")
        + dedent("""\
            state.tracks[0] = entry;
            if (replaced != null) {
                if (interrupt) {
        """)
        + indent(push("q3", 1, "replaced"), "        ")
        + dedent("""\
                }
                entry.mixingFrom = replaced;
                entry.mixTime = 0.0;
                if (replaced.mixingFrom != null && replaced.mixDuration > 0.0) {
                    entry.interruptAlpha *= Std.int(Math.min(1.0, Std.int(replaced.mixTime / replaced.mixDuration)));
                }
                var rotation: Array<Float> = replaced.timelinesRotation;
                (cast rotation.splice(0, rotation.length) : Array<Float>);
            }
        """)
        + push("q4", 0, "entry", True)
        + DRAIN
    )


def method(body):
    return "function f(): Void {\n" + indent(body, "    ") + "}\n"


def test_set_animation_folds_into_a_call():
    src = method(copy())
    assert fold(src) == method('this.spr.anim.state.setAnimationByName(0, "death", false);\n')


def test_set_animation_keeps_a_state_that_is_read_later():
    src = method(copy(loop="true") + "state.timeScale = 2.0;\n")
    assert fold(src) == method(
        "var state: spine.AnimationState = this.spr.anim.state;\n"
        'state.setAnimationByName(0, "death", true);\n'
        "state.timeScale = 2.0;\n"
    )


def test_set_animation_folds_neighbouring_copies_and_drops_shared_declarations():
    one = copy().replace("var current: spine.AnimationState.TrackEntry;\n", "")
    src = method(
        "var current: spine.AnimationState.TrackEntry;\nif (left) {\n" + indent(one, "    ") + "}\n"
        "if (right) {\n" + indent(one, "    ") + "}\n"
    )
    call = '    this.spr.anim.state.setAnimationByName(0, "death", false);\n'
    assert fold(src) == method(f"if (left) {{\n{call}}}\nif (right) {{\n{call}}}\n")


def test_set_animation_refuses_an_extra_effect():
    src = method(copy().replace("entry.timeScale = 1.0;", "entry.timeScale = 1.0;\nentry.listener = this;"))
    assert "setAnimationByName" not in fold(src)


def test_set_animation_refuses_a_different_constant():
    src = method(copy().replace("entry.alpha = 1.0;", "entry.alpha = 0.5;"))
    assert "setAnimationByName" not in fold(src)


def test_set_animation_refuses_when_the_new_entry_is_used():
    src = method(copy() + "entry.timeScale = 2.0;\n")
    assert "setAnimationByName" not in fold(src)


def test_drain_folds_into_a_call():
    assert fold(method(DRAIN)) == method("state.queue.drain();\n")


def test_drain_refuses_a_missing_listener_call():
    src = method(DRAIN.replace("listeners[d].dispose(entry);", "listeners[d].end(entry);"))
    assert fold(src) == src


def test_queue_pushes_fold_by_event_kind():
    src = method(push("q", 2, "old", True) + push("r", 3, "next"))
    assert fold(src) == method("state.queue.end(old);\nstate.queue.dispose(next);\n")


def test_queue_push_refuses_a_missing_change_flag():
    src = method(push("q", 2, "old"))
    assert fold(src) == src


def test_disposal_loop_folds_into_a_call():
    src = method(dispose("old", "next"))
    assert fold(src) == method("state.disposeNext(old);\n")


def test_disposal_loop_refuses_to_keep_the_link():
    src = method(dispose("old", "next").replace("old.next = null;", "old.mixingFrom = null;"))
    assert "disposeNext" not in fold(src)


def lookup(index):
    return dedent(f"""\
        var old: spine.AnimationState.TrackEntry;
        if ({index} < state.tracks.length) {{
            old = state.tracks[{index}];
        }} else {{
            var tracks: Array<spine.AnimationState.TrackEntry>;
            tracks = cast state.tracks;
            var size: Int;
            size = {index} + 1;
            var length: Int = tracks.length;
            if (size < length) {{
                tracks.splice(size, size - length);
            }} else {{
                if (length < size) {{
                    tracks[size - 1] = null;
                }}
            }}
            old = null;
        }}
    """)


def test_expansion_folds_into_a_call():
    src = method(lookup("i"))
    assert fold(src) == method("var old: spine.AnimationState.TrackEntry = state.expandToIndex(i);\n")


def test_expansion_refuses_another_size():
    src = method(lookup("i").replace("size = i + 1;", "size = i + 2;"))
    assert fold(src) == src


def replace_track(rotation):
    return dedent(f"""\
        var from: spine.AnimationState.TrackEntry = if (i < state.tracks.length) {{
            state.tracks[i];
        }} else {{
            var tracks: Array<spine.AnimationState.TrackEntry> = cast state.tracks;
            var size: Int = i + 1;
            var length: Int = tracks.length;
            if (size < length) {{
                tracks.splice(size, size - length);
            }} else {{
                if (length < size) {{
                    tracks[size - 1] = null;
                }}
            }}
            null;
        }};
        state.tracks[i] = next;
        if (from != null) {{
            state.queue.interrupt(from);
            next.mixingFrom = from;
            next.mixTime = 0.0;
            if (from.mixingFrom != null && from.mixDuration > 0.0) {{
                next.interruptAlpha *= Std.int(Math.min(1.0, Std.int(from.mixTime / from.mixDuration)));
            }}
            var rotation: Array<Float> = from.{rotation};
            (cast rotation.splice(0, rotation.length) : Array<Float>);
        }}
        state.queue.start(next);
    """)


def test_track_replacement_folds_into_a_call():
    src = method(replace_track("timelinesRotation"))
    assert fold(src) == method("state.setCurrent(i, next, true);\n")


def test_track_replacement_refuses_another_reset():
    src = method(replace_track("timelineData"))
    assert "setCurrent" not in fold(src)


def test_recover_leaves_matching_methods_alone():
    src = method(DRAIN)
    assert recover(src, ["a"], ["a"], None) == src
    assert recover(src, ["a"], ["b"], None) == method("state.queue.drain();\n")

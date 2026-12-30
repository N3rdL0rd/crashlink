"""Opt-in paired recovery of methods with differing anonymous callback trees.

Feed unmodified records from two compiles and the generated Haxe module.
Every proposal needs a fresh full compile, whole-project regression check
and strict recursive comparison. There is no signature substitution here.
"""

from . import callback_bindings as bindings
from . import callback_emitters as emitters
from . import callback_flows as flows
from . import callback_lifetimes as lifetimes
from . import callback_predicates as predicates
from . import callback_spawn as spawn
from . import callback_widgets as widgets


def children(record):
    return [v for _, v in sorted(record.get("children", {}).items(), key=lambda pair: int(pair[0]))]


def _tree(records):
    return [(child.get("type"), child.get("digest"), _tree(children(child))) for child in records]


def _valid(record):
    return (
        record.get("ops")
        and record.get("type")
        and record.get("digest")
        and not record.get("reason")
        and all(_valid(child) for child in children(record))
    )


RECIPES = (
    "adapter",
    "grid",
    "emitter",
    "emitter-loop",
    "bitmap",
    "bound-call",
    "captured-float",
    "sort-guard",
    "paired-sorts",
    "area-flag",
    "target-filter",
    "velocity",
    "angle",
    "distance",
    "ground-cases",
    "spawn",
    "flow",
    "layout",
    "widget",
    "tween-end",
)


def candidates(src, original, rebuilt, module="", *, setter=""):
    """Propose distinct edits for one parent. The optional setter is a verified inline donor."""
    if (
        not src
        or not _valid(original)
        or not _valid(rebuilt)
        or original["digest"] == rebuilt["digest"]
        or original["type"] != rebuilt["type"]
    ):
        return
    old, new = children(original), children(rebuilt)
    if not old or not new or _tree(old) == _tree(new):
        return
    seen = {src}
    for recipe, token, func in (
        ("adapter", "getScoredRandom(", lambda: bindings.helper_adapter(src, original, old, new)),
        ("grid", "holeGrid:", lambda: emitters.grid(src, old, new)),
        ("emitter", ".activeCond =", lambda: emitters.emitters(src, old)),
        ("emitter-loop", ".activeCond =", lambda: emitters.emitter_loop(src, original, old)),
        ("bitmap", "?Null<Int>) -> h2d.Bitmap", lambda: bindings.bitmap(src, old, module)),
        ("bound-call", ".Ctx(this.", lambda: bindings.bound_calls(src, old, new)),
        ("captured-float", "Array<Float>", lambda: bindings.scalar(src, original)),
        ("sort-guard", ".sort(", lambda: predicates.sort_guard(src, original)),
        ("paired-sorts", ".sort(", lambda: predicates.paired_sorts(src, original, old, new, module)),
        ("area-flag", "Array<Bool>", lambda: predicates.flag_area(src)),
        ("target-filter", ".keepIf(", lambda: predicates.targets(src, original, old)),
        ("velocity", "tool.OnionSkin.fromEntity(", lambda: lifetimes.kick(src)),
        ("distance", "Array<Float>", lambda: lifetimes.distance(src, module)),
        ("ground-cases", ".holdWhile(", lambda: lifetimes.ground_cases(src, old)),
        ("spawn", "ArrayStd.shuffle(", lambda: spawn.spawn(src, original, module)),
        ("angle", "Array<Float>", lambda: lifetimes.angle(src, module)),
        ("flow", ".onAfterReflow =", lambda: flows.flow(src, module)),
        ("layout", ".addSimpleWidget(", lambda: widgets.layout(src, old, new)),
        ("widget", ".onValidate =", lambda: widgets.widget(src, module, setter)),
        ("tween-end", ".onEnd =", lambda: flows.tween_end(src, old, new)),
    ):
        if token not in src:
            continue
        value = func()
        if value and value not in seen:
            seen.add(value)
            yield recipe, value

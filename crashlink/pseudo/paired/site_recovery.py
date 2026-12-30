"""Opt-in paired proposals for a single generated Haxe method.

Pass original and rebuilt records in the format of retry.anonymous.capture,
the paired construction index and the unchanged source module. A candidate
is never an acceptance verdict. Compile, compare against the reference, then
verify the selected subset in a clean build.
"""

from . import site_callbacks, site_inputs, site_walks

RECIPES = (*site_inputs.RULES, "cinematic", "capture", "coordinates", "disc", "skill-walk", "input-tween")


def candidates(src, original, rebuilt, signatures, module="", *, walk=None, disc=None):
    """Generate distinct alternatives, each starting from the unchanged method.

    walk and disc are optional expansions learned from independently verified
    methods in this project. Without them, the local recipes still run.
    """
    if (
        not original
        or not rebuilt
        or not original.get("ops")
        or not rebuilt.get("ops")
        or not original.get("type")
        or original.get("reason")
        or rebuilt.get("reason")
        or not original.get("digest")
        or not rebuilt.get("digest")
        or original["digest"] == rebuilt["digest"]
        or original["type"] != rebuilt.get("type")
    ):
        return
    left = "\n".join(original["ops"])
    right = "\n".join(rebuilt["ops"])
    seen = {src}
    for name in RECIPES:
        if name == "cinematic":
            q = site_callbacks.cinematic(src, original, rebuilt, signatures, module)
        elif name == "input-tween":
            q = site_callbacks.input_tween(src, original, rebuilt, signatures, module)
        elif name == "capture":
            q = site_callbacks.capture(src, original, rebuilt, signatures, module)
        elif name == "coordinates":
            q = site_walks.coordinates(src, original, rebuilt, module)
        elif name == "disc":
            q = site_walks.disc(src, original, rebuilt, disc)
        elif name == "skill-walk":
            q = site_walks.skill_walk(src, original, rebuilt, module, walk)
        else:
            q = site_inputs.RULES[name](src, left, right)
        if q not in seen:
            seen.add(q)
            yield name, q

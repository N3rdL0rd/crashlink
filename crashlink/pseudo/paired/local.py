"""Try a narrow alternative to the full paired rule sequence."""

from . import call_sites, construction, field_writes, map_reads, parameter_defaults


def propose_local(source, original, rebuilt, index, module=""):
    """Return a candidate and its rules. Rebuild and verify before accepting.

    Run on one unchanged source snapshot. Keep this separate from the broad
    proposal because rewriting surrounding loops can obscure a local fix.
    """
    if not original or not rebuilt or original == rebuilt:
        return source, []
    rules = []
    for rule, args in (
        (call_sites, (module,)),
        (field_writes, ()),
        (parameter_defaults, ()),
        (map_reads, ()),
    ):
        text = rule.recover(source, original, rebuilt, *args)
        if text != source:
            rules.append(rule.__name__.rsplit(".", 1)[1])
            source = text
    if index and ("field_writes" in rules or "call_sites" in rules):
        text = construction.recover(source, original, rebuilt, "", index)
        if text != source:
            rules.append("construction")
            source = text
    return source, rules

"""Try a narrow alternative to the full paired rule sequence."""

from functools import partial

from . import call_sites, construction, field_writes, map_reads, parameter_defaults


def propose_local(source, original, rebuilt, index, module=""):
    """Return a candidate and its rules. Rebuild and verify before accepting.

    Run on one unchanged source snapshot. Keep this separate from the broad
    proposal because rewriting surrounding loops can obscure a local fix.
    """
    if not original or not rebuilt or original == rebuilt:
        return source, []
    rules = []
    for name, recover in (
        ("call_sites", partial(call_sites.recover, module=module)),
        ("field_writes", field_writes.recover),
        ("parameter_defaults", parameter_defaults.recover),
        ("map_reads", map_reads.recover),
    ):
        text = recover(source, original, rebuilt)
        if text != source:
            rules.append(name)
            source = text
    if index and ("field_writes" in rules or "call_sites" in rules):
        text = construction.recover(source, original, rebuilt, "", index)
        if text != source:
            rules.append("construction")
            source = text
    return source, rules

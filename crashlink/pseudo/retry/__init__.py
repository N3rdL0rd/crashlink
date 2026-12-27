"""Opt-in second pass over emitted methods with disassembled HashLink evidence."""

from . import arrow_types, bounds, branch, literal_types, null_initializers, rows, void_adapters

__all__ = ["propose", "rows"]


def propose(
    source: str, original: list[str], rebuilt: list[str], original_types: list[str], rebuilt_types: list[str]
) -> tuple[str, list[str]]:
    """Return a candidate and its rule names. Verify by recompiling separately."""
    rules = []
    for fn in (branch.transform, bounds.transform, null_initializers.recover):
        candidate = fn(source, original, rebuilt)
        if candidate != source:
            rules.append(fn.__module__.split(".")[-1])
            source = candidate
    for typed in (literal_types.transform, void_adapters.transform, arrow_types.transform):
        candidate = typed(source, original, rebuilt, original_types, rebuilt_types)
        if candidate != source:
            rules.append(typed.__module__.split(".")[-1])
            source = candidate
    return source, rules

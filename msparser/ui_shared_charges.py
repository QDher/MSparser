"""Charges of a compound from the two charge choices of the interface."""


def expand_charges(positive: int, negative: int, mode: str) -> list[int]:
    """Charges of a component from the two choices of the interface. A molecule
    takes every charge up to the chosen one (+3 -> +1, +2, +3); an entered ion
    has exactly the chosen charge."""
    if mode == "intrinsic":
        return [c for c in (positive, negative) if c != 0]
    return list(range(1, positive + 1)) + list(range(-1, negative - 1, -1))

"""The explicit weak test demonstrates a survivor; it is never a product adequacy claim."""

from mutation_canary import within_limit


def test_boundary_control() -> None:
    assert within_limit(2, 2)
    assert not within_limit(3, 2)


def test_intentionally_weak_control() -> None:
    assert within_limit(0, 2)

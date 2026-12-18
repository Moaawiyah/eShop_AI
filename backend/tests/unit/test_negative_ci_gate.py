def test_negative_ci_gate_always_fails() -> None:
    """SHOP-080 negative test: proves that a failing unit test blocks the merge."""
    assert 1 == 2

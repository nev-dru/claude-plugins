def estimate(text: str) -> int:
    """Rough token count (4 characters per token); budgets only need to be consistent."""
    return (len(text) + 3) // 4

"""Inert boundary used solely to qualify the native mutation tool."""


def within_limit(value: int, limit: int) -> bool:
    return value <= limit

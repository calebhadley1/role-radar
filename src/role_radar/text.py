"""Handling text from outside."""


def printable(text: str) -> str:
    """Flatten text from outside so it cannot add lines or control the terminal."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())

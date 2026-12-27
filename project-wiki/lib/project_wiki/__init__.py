"""The program behind the project-wiki plugin. README.md says what it does for a person."""

VERSION = "0.1.0"


class Problem(Exception):
    """A request the program refuses, with words for the person who made it."""

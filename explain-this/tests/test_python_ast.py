"""What Python's own syntax tree says a file uses.

Intent: Python is read with "`ast` for precise imports, inheritance and
type use". The files are the shape of the `py_shop` fixture's checkout module: one class built on a base
class imported from the package's models."""

from explain_this.adapters import python_ast
from explain_this.adapters.links import Use

_MODELS = "class Base:\n    pass\n"
_CHECKOUT = "from shop.models import Base\nimport os\n\nclass Special(Base):\n    pass\n"


def test_imports_and_inheritance() -> None:
    """`os` is not in the repository, so the walker reports no use of it."""
    project = python_ast.Project(
        {"shop/__init__.py": "", "shop/models.py": _MODELS, "shop/checkout.py": _CHECKOUT}
    )
    assert python_ast.uses(project, "shop/checkout.py") == [
        Use(1, "imports", "shop.models", ("file:shop/models.py",), via="ast"),
        Use(1, "imports", "Base", ("shop/models.py::Base@L1",), via="ast"),
        Use(4, "inherits", "Base", ("shop/models.py::Base@L1",), via="ast"),
    ]


def test_a_file_that_does_not_parse_has_no_answer() -> None:
    """None, not an empty list: the caller then falls back to the file's tree-sitter tags."""
    project = python_ast.Project({"shop/broken.py": "def (:\n"})
    assert python_ast.uses(project, "shop/broken.py") is None

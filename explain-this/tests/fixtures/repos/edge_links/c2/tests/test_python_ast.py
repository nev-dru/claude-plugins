import sqlite3
from pathlib import Path

from explain_this.adapters import python_ast
from explain_this.store.db import open_store
from explain_this.store.queries import NodeIn, add_node, edges_of, node_by_key


def setup_store(tmp_path: Path) -> sqlite3.Connection:
    conn = open_store(tmp_path / "s.db")
    for path in ("shop/models.py", "shop/checkout.py", "shop/__init__.py"):
        add_node(conn, None, NodeIn(layer="structure", kind="file", key=f"file:{path}", path=path))
    add_node(
        conn,
        None,
        NodeIn(
            layer="structure",
            kind="class",
            key="shop/models.py::Base@L1",
            name="Base",
            path="shop/models.py",
            start_line=1,
            end_line=2,
        ),
    )
    add_node(
        conn,
        None,
        NodeIn(
            layer="structure",
            kind="class",
            key="shop/checkout.py::Special@L4",
            name="Special",
            path="shop/checkout.py",
            start_line=4,
            end_line=5,
        ),
    )
    return conn


def test_imports_and_inheritance(tmp_path: Path) -> None:
    conn = setup_store(tmp_path)
    python_ast.add_edges(
        conn,
        {
            "shop/models.py": "class Base:\n    pass\n",
            "shop/checkout.py": "from shop.models import Base\nimport os\n\nclass Special(Base):\n    pass\n",
            "shop/broken.py": "def (:\n",
        },
    )
    checkout = node_by_key(conn, "file:shop/checkout.py")
    models = node_by_key(conn, "file:shop/models.py")
    special = node_by_key(conn, "shop/checkout.py::Special@L4")
    base = node_by_key(conn, "shop/models.py::Base@L1")
    assert checkout and models and special and base
    assert edges_of(conn, [checkout["id"]], ["imports"], "out") == [(checkout["id"], models["id"], "imports")]
    assert edges_of(conn, [special["id"]], ["inherits"], "out") == [(special["id"], base["id"], "inherits")]

# vulture_allowlist.py
# Names used only through argparse dispatch or pytest discovery.
_no_network  # pytest autouse fixture
_explain_home  # pytest autouse fixture
source  # Adapter.load protocol parameter
store  # Adapter.load protocol parameter
cls  # pydantic field_validator classmethod parameter

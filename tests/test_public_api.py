"""Guard the public/private boundary between modules.

A leading underscore means "internal to this module". Ruff does not check that
for imports within a package, so it is checked here. Tests may still reach into
the internals of the module they test.
"""

import ast
import importlib
from pathlib import Path

import pytest

import cattypus

_PACKAGE_NAME = "cattypus"
_PACKAGE = Path(cattypus.__file__).parent
# Public by convention, despite the underscores.
_DUNDER_EXPORTS = {"__version__"}


def _module_name(path: Path) -> str:
    parts = path.relative_to(_PACKAGE).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join((_PACKAGE_NAME, *parts))


def _private_imports(source: str) -> list[str]:
    """The private names *source* imports from elsewhere in the package."""
    return [
        alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom)
        and (node.level > 0 or (node.module or "").split(".")[0] == _PACKAGE_NAME)
        for alias in node.names
        if alias.name.startswith("_") and alias.name not in _DUNDER_EXPORTS
    ]


every_module = pytest.mark.parametrize(
    "path", sorted(_PACKAGE.rglob("*.py")), ids=_module_name
)


@every_module
def test_no_private_name_crosses_a_module_boundary(path):
    assert _private_imports(path.read_text(encoding="utf-8")) == []


@every_module
def test_all_is_declared_sorted_and_public(path):
    module = importlib.import_module(_module_name(path))
    exported = getattr(module, "__all__", None)
    assert exported is not None, f"{path.name} has no __all__"
    assert exported == sorted(set(exported))
    for name in exported:
        assert hasattr(module, name), f"__all__ names missing {name}"
        assert not name.startswith("_") or name in _DUNDER_EXPORTS


@pytest.mark.parametrize(
    "source",
    ["from .client import _secret", "from cattypus.client import _secret"],
)
def test_the_check_sees_both_spellings_of_a_sibling_import(source):
    assert _private_imports(source) == ["_secret"]


def test_the_check_leaves_other_packages_alone():
    assert _private_imports("from elsewhere import _theirs") == []

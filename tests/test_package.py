"""What the installed package promises the apps that depend on it."""

import re
from importlib.metadata import requires, version
from importlib.resources import files

import cattypus

_REQUIREMENT_NAME = re.compile(r"^[A-Za-z0-9._-]+")


def test_the_version_comes_from_the_package_metadata():
    assert cattypus.__version__ == version("cattypus")


def test_requests_is_the_only_runtime_dependency():
    """Every app bundles these into one file, so each addition is a cost."""
    names = [_REQUIREMENT_NAME.match(line)[0] for line in requires("cattypus") or []]
    assert names == ["requests"]


def test_the_package_is_marked_as_typed():
    assert files("cattypus").joinpath("py.typed").is_file()

"""Finding a token in the environment, and keeping it out of sight."""

import subprocess
import sys

import pytest

from cattypus import AuthenticationError, Token, token_from_env

SECRET = "ghp_secret"


@pytest.fixture(autouse=True)
def _no_real_tokens(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)


def test_gh_token_wins_over_github_token(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "first")
    monkeypatch.setenv("GITHUB_TOKEN", "second")
    assert token_from_env() == Token("first", source="GH_TOKEN")


@pytest.mark.parametrize("empty", ["", "  "])
def test_an_empty_variable_is_skipped(monkeypatch, empty):
    monkeypatch.setenv("GH_TOKEN", empty)
    monkeypatch.setenv("GITHUB_TOKEN", "second")
    assert token_from_env() == Token("second", source="GITHUB_TOKEN")


def test_an_app_can_name_its_own_variables(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "ignored")
    monkeypatch.setenv("WORK_TOKEN", "work")
    assert token_from_env("WORK_TOKEN") == Token("work", source="WORK_TOKEN")


def test_a_missing_token_names_the_variables_to_set():
    with pytest.raises(AuthenticationError, match="GH_TOKEN or GITHUB_TOKEN"):
        token_from_env()


def test_a_token_hides_its_value():
    token = Token(SECRET, source="GH_TOKEN")
    assert SECRET not in repr(token)
    assert SECRET not in str(token)


def test_surrounding_whitespace_is_dropped():
    assert Token(f"{SECRET}\n").value == SECRET


@pytest.mark.parametrize("value", ["", " ", f"{SECRET}\nX-Evil: 1", f"{SECRET}é"])
def test_an_unusable_token_is_refused_without_repeating_it(value):
    with pytest.raises(ValueError) as caught:
        Token(value)
    assert SECRET not in str(caught.value)


def test_importing_cattypus_reads_no_token():
    """In a new process, because this one imported it long ago."""
    script = (
        "import os\n"
        "class Env(dict):\n"
        "    def _check(self, key):\n"
        "        assert 'TOKEN' not in str(key), key\n"
        "    def get(self, key, default=None):\n"
        "        self._check(key)\n"
        "        return super().get(key, default)\n"
        "    def __getitem__(self, key):\n"
        "        self._check(key)\n"
        "        return super().__getitem__(key)\n"
        "os.environ = Env(os.environ)\n"
        "import cattypus\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True)

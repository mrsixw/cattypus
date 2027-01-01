.PHONY: sync format lint shellcheck actionlint spell test integration bats build

# Pinned, and run through uvx, so CI and a laptop run the same version with
# nothing to install by hand.
SHELLCHECK_VERSION := 0.11.0.1
ACTIONLINT_VERSION := 1.7.12.25
TYPOS_VERSION := 1.48.0
BATS_VERSION := 1.13.0
TWINE_VERSION := 7.0.0
SHELL_SOURCES := $(wildcard utils/*.sh) tests/bats/stubs/gh
MKVER := .tools/bin/git-mkver

# The oldest Python the apps support. CI also tests the newest.
PYTHON ?= 3.11

sync:
	uv sync --python $(PYTHON)

format: sync
	uv run --python $(PYTHON) ruff check --fix .
	uv run --python $(PYTHON) black .

lint: sync shellcheck actionlint spell
	uv run --python $(PYTHON) ruff check .
	uv run --python $(PYTHON) black --check .

shellcheck:
	uvx --from shellcheck-py==$(SHELLCHECK_VERSION) shellcheck -x $(SHELL_SOURCES)

actionlint:
	uvx --from actionlint-py==$(ACTIONLINT_VERSION) actionlint

# typos skips hidden directories, so .github is named explicitly.
spell:
	uvx --from typos==$(TYPOS_VERSION) typos . .github

test: sync
	uv run --python $(PYTHON) pytest -v --cov

# The client against fake-github, a real server. Needs Docker, or a
# fake-backends checkout: see integration/conftest.py.
integration:
	uv run --python $(PYTHON) --group integration pytest -v integration

# The release scripts' tests, run with the same pinned git-mkver CI uses.
bats: $(MKVER)
	npx --yes bats@$(BATS_VERSION) tests/bats

$(MKVER):
	INSTALL_DIR=.tools/bin utils/install_git_mkver.sh

# Builds the wheel and sdist, then installs the wheel on its own to prove it
# works outside this checkout. The version comes from the tags, unless VERSION
# names one: a release is built before its tag exists. The build fails if the
# result doesn't carry that version, or if PyPI would refuse it.
VERSION ?=

build:
	rm -rf dist
	$(if $(VERSION),SETUPTOOLS_SCM_PRETEND_VERSION=$(VERSION)) uv build
	$(if $(VERSION),test -f dist/cattypus-$(VERSION)-py3-none-any.whl)
	uvx twine==$(TWINE_VERSION) check --strict dist/*
	uv run --isolated --no-project --python $(PYTHON) --with dist/*.whl \
		python -c "import cattypus; print('cattypus', cattypus.__version__)"

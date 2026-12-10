# Show available recipes
default:
    @just --list --unsorted

# Run all available recipes
all: lint typecheck unit-test ansible-lint changelog-lint docs-lint docs-build

# Python source paths ruff and mypy operate on (project-specific).
lint_paths := "plugins/ tests/"

# Sync development dependencies (may update uv.lock if pyproject.toml changed)
sync *ARGS:
    uv sync {{ARGS}} --group dev

# Format and auto-fix collection Python code and tests
fmt:
    uv run ruff check --fix {{lint_paths}}
    uv run ruff format {{lint_paths}}

# Lint and check formatting of collection Python code and tests (read-only)
lint:
    uv run ruff check {{lint_paths}}
    uv run ruff format --check {{lint_paths}}

# Run static type checks with mypy (the collection must be installed first)
typecheck: collections-install-local
    uv run mypy {{lint_paths}}

# Show the tox-ansible environment matrix
tox-list:
    uv run tox list --ansible

# Run one tox-ansible environment, e.g. `just tox sanity-py3.13-2.21`
tox env='sanity-py3.13-2.21':
    uv run tox -e {{env}} --ansible

# Run the unit tests in an isolated tox-ansible environment
unit-test:
    uv run tox -e unit-py3.13-2.21 --ansible

# Install the released collection and its Galaxy dependencies (consumer check)
collections-install:
    mkdir -p .ansible/collections
    uv run ansible-galaxy collection install --force --collections-path .ansible/collections \
        ak1ra_lab.network

# Install the working tree, test collections, and sibling general checkout
collections-install-local:
    mkdir -p .ansible/collections
    uv run ansible-galaxy collection install --force --collections-path .ansible/collections .
    uv run ansible-galaxy collection install -r tests/requirements.yml --collections-path .ansible/collections
    GENERAL="${GENERAL_COLLECTION:-../ansible-collection-general}"; \
        if [ -d "$GENERAL" ]; then \
            uv run ansible-galaxy collection install --force --collections-path .ansible/collections "$GENERAL"; \
        else \
            echo "local general checkout not found at $GENERAL; using the Galaxy release" >&2; \
        fi

# Lint all Ansible content with ansible-lint (production profile)
ansible-lint: collections-install-local
    ANSIBLE_HOME="$PWD/.ansible" uv run ansible-lint

# Lint the antsibull-changelog fragments
changelog-lint:
    uv run --group lint antsibull-changelog lint

# Add a release to changelogs/changelog.yml, consuming the fragments
changelog-release version:
    uv run --group lint antsibull-changelog release --version {{version}}

# Regenerate CHANGELOG.rst from changelogs/changelog.yml
changelog-generate:
    uv run --group lint antsibull-changelog generate

# Build the Galaxy artifact into dist/
build:
    uv run --group lint ansible-galaxy collection build --force --output-path dist

# Remove generated Sphinx output and antsibull-docs reference pages
docs-clean:
    rm -rf docs/docsite/_build
    rm -f docs/docsite/rst/collection_index.rst docs/docsite/rst/environment_variables.rst
    rm -f docs/docsite/rst/*_role.rst docs/docsite/rst/*_module.rst docs/docsite/rst/*_lookup.rst docs/docsite/rst/*_filter.rst

# Lint collection documentation with antsibull-docs
docs-lint: collections-install-local docs-clean
    ANSIBLE_HOME="$PWD/.ansible" uv run --group docs antsibull-docs --config-file docs/docsite/antsibull-docs.cfg lint-collection-docs --plugin-docs --validate-collection-refs self .

# Regenerate the role/filter reference pages and build the Sphinx site into
# docs/docsite/_build/html
docs-build: collections-install-local docs-clean
    ANSIBLE_HOME="$PWD/.ansible" ANSIBLE_COLLECTIONS_PATH="$PWD/.ansible/collections" uv run --group docs bash docs/docsite/build.sh

# Serve the last Sphinx build locally on http://127.0.0.1:8000
docs-serve: docs-build
    uv run --group docs python -m http.server 8000 -d docs/docsite/_build/html

# Run every Molecule scenario. Scenarios are flat and each one owns its
# containers; controller-only scenarios create none.
molecule-test: collections-install-local
    ANSIBLE_HOME="$PWD/.ansible" uv run molecule test --all

# Run one Molecule scenario by name
molecule-test-one scenario: collections-install-local
    ANSIBLE_HOME="$PWD/.ansible" uv run molecule test -s {{scenario}}

# Syntax-check every scenario's converge playbook
molecule-syntax: collections-install-local
    ANSIBLE_HOME="$PWD/.ansible" uv run molecule syntax --all

# List the Molecule scenarios
molecule-list:
    ANSIBLE_HOME="$PWD/.ansible" uv run molecule list

# Scan the full repository git history for leaked secrets with trufflehog
secret-scan *ARGS:
    @command -v trufflehog >/dev/null 2>&1 || { echo "trufflehog not found in PATH" >&2; exit 1; }
    trufflehog git --no-update --no-verification --fail {{ARGS}} file://.

# Remove build artifacts
clean:
    rm -rf .ansible/ .molecule/ .tox/ .cache/ .pytest_cache/ .ruff_cache/ dist/ site/ docs/docsite/_build/
    find . -type f -name "*.pyc" -not -path "./.venv/*" -delete
    find . -type d -name "__pycache__" -not -path "./.venv/*" -delete

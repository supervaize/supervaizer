set dotenv-load := true
set export
set shell := ["bash", "-uc"]
nowts:=`date +%Y%m%d_%H%M%S`
YYYYMMDD:= `date +%Y%m%d`


# Development
# Show all available commands (default)
default:
    @just --list

# Install dev dependencies
install-dev:
    uv sync --extra dev

# Run pre-commit hooks manually
precommit:
    uv run python -m pre_commit run --all-files --verbose

# Run pre-commit autoupdate (when pre-commit-config.yaml is updated)
precommit-autoupdate:
    uv run python -m pre_commit autoupdate

# Run tests with coverage.
# TEST_WORKERS overrides the pytest-xdist count (0 = in-process).
test-cov *args:
    pytest --cov=supervaizer --cov-report=term --cov-report=html -n "${TEST_WORKERS:-auto}" {{args}}


# Run tests without coverage.
# TEST_WORKERS overrides the pytest-xdist count (0 = in-process).
test *args:
    uv run pytest --no-cov -n "${TEST_WORKERS:-auto}" {{args}}

# Run tests without coverage
test-no-cov *args:
    uv run pytest --no-cov -n "${TEST_WORKERS:-auto}" {{args}}

# Run only previously failed tests
test-failed:
    uv run pytest --lf --no-cov -n "${TEST_WORKERS:-auto}"

# Run mutation tests with the existing cache
mutmut target="run" *args:
    uv run mutmut run {{if target == "run" { "" } else { target }}} {{args}}

# Save the existing cache and run mutation tests with a fresh cache
[positional-arguments]
mutmut-fresh *args:
    #!/usr/bin/env bash
    set -eu
    if [[ -e mutants || -L mutants ]]; then
        mkdir -p .cache
        backup_dir=$(mktemp -d .cache/mutmut-backup.XXXXXXXX)
        mv mutants "$backup_dir/"
        printf 'Saved the old mutmut cache to %s/mutants\n' "$backup_dir"
    fi
    exec uv run mutmut run "$@"

# Export mutation test stats for CI/CD
mutmut-stats:
    uv run mutmut export-cicd-stats;cat  mutants/mutmut-cicd-stats.json

# Run mypy type checking
mypy:
    uv run python -m pre_commit run mypy --all-files

# Sync dependencies (from pyproject.toml)
install:
    uv sync

upgrade:
    uv sync -U

# Sync all dependencies - including dev dependencies
install-all:
    uv sync --all-extras

# build
build:
    hatch build

# Toggle PEP 440 .dev0 on canonical version (syncs src/supervaizer/__version__.py + pyproject [tool.bumpversion]).
# Does not edit CHANGELOG or historical docs. `just tag-version` does not tag a .dev version (tags are release-only).
# Usage: just version-dev on | just version-dev off
version-dev cmd:
    uv run python tools/dev_version.py {{cmd}}

# Reusable recipe to bump version
_bump-version bump_type:
    @echo "VERSION BUMP IN CICD - not running: hatch version {{bump_type}} "
    hatch build

# Increase 0.0.1
release-patch:
    just _bump-version fix

# Increase 0.1.0
release-minor:
    just _bump-version minor

# Increase 1.0.0
release-major:
    just _bump-version major

# Push tags to remote
push_tags:
    git push origin --tags
    @echo "Tags pushed to remote"

# Install Git hooks: point git at the tracked hooks in .githooks
install-hooks:
    git config core.hooksPath .githooks

# Local test mode: no Studio credentials, built-in Hello World agent (for agent workbench)
local:
    uv run supervaizer start --local

# Kept for the RUNWAIZE root guide, which lists `just dev` for this repo
alias dev := local

# Create git tag vX.Y.Z for the current version (also run by the post-commit hook) - skips .dev versions and existing tags
tag-version:
    #!/usr/bin/env bash
    set -euo pipefail
    VERSION=$(grep '^VERSION = ' src/supervaizer/__version__.py | cut -d'"' -f2)
    TAG="v${VERSION}"
    if [[ ! "${VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "${VERSION} is not a release version (X.Y.Z) - no tag"
    elif git rev-parse -q --verify "refs/tags/${TAG}" >/dev/null; then
        echo "Tag ${TAG} already exists - skipping"
    else
        git tag -a "${TAG}" -m "Version ${VERSION}"
        echo "Created tag ${TAG}"
    fi

# Generate RSA private key (PEM) for SUPERVAIZER_PRIVATE_KEY (e.g. Vercel env)
generate-private-key:
    uv run python -c "from cryptography.hazmat.primitives.asymmetric import rsa; from cryptography.hazmat.primitives import serialization; from cryptography.hazmat.backends import default_backend; k = rsa.generate_private_key(65537, 2048, default_backend()); print(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())"

# Check git history for secret leaks
security-scan:
    trufflehog git file://. --results=verified,unknown --fail

# Generate model reference documentation
generate-docs:
    uv run python tools/gen_model_docs.py
    uv run python tools/export_openapi.py


# Deployment sequence
ready-to-go:
    just test-no-cov
    just precommit
    just version-dev off
    just generate-docs
    bash -euc 'branch_id="$(but status --json | uv run python tools/get_applied_but_branch_id.py)"; but commit "$branch_id" -m "chore: update documentation" --json --status-after'

# Merge develop to main
merge-to-main:
    @echo "Switching to main branch..."
    git checkout main
    @echo "Pulling latest main..."
    git pull origin main
    @echo "Merging develop into main..."
    git merge develop --no-ff -m "chore: merge develop to main"
    @echo "✅ Merged develop to main"

# Push main branch to remote
push-main:
    @echo "Pushing main branch to remote..."
    git push origin main
    @echo "✅ Main branch pushed to remote"

# Complete release: merge develop to main, push main and tags
release:
    just merge-to-main
    just push-main
    just push_tags
    just gh-release
    @echo "✅ Release complete! Main branch and tags pushed to remote"

# Ship to production: precommit, create a release PR merging develop→main (CI does the version bump).
# Embed bump type token ([MINOR]/[PATCH]/[MAJOR]) so CI picks up the right part after the PR merges.
# Run "ready-to-go" to ensure the documentation commit happens in the active stack only.
# Usage: just ship [patch|minor|major]
ship part="minor":
    #!/usr/bin/env bash
    set -euo pipefail
    just precommit
    case "{{part}}" in
      patch|minor|major) ;;
      *)
        echo "Invalid ship part '{{part}}'. Use patch, minor, or major."
        exit 1
        ;;
    esac
    BUMP_TOKEN=$(echo "{{part}}" | tr '[:lower:]' '[:upper:]')
    RELEASE_BRANCH="release/{{part}}-$(date +%Y%m%d-%H%M%S)"
    RELEASE_TITLE="[${BUMP_TOKEN}] chore: merge develop to main"
    git fetch origin main develop
    git switch -c "$RELEASE_BRANCH" origin/main
    # The bump token is not a gitmoji message, so skip the commit-msg hook.
    git merge origin/develop --no-ff --no-verify -m "$RELEASE_TITLE"
    git push -u origin "$RELEASE_BRANCH"
    if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
      gh pr create \
        --base main \
        --head "$RELEASE_BRANCH" \
        --title "$RELEASE_TITLE" \
        --body "Release PR created by \`just ship {{part}}\`. Merge this PR after required checks pass; the publish workflow will bump the {{part}} version from the merge commit token."
    else
      echo "Create a PR to main from $RELEASE_BRANCH after required checks pass."
    fi

# Create or update GitHub release for the latest tag on origin/main
gh-release:
    bash tools/gh-release-latest-tag.sh supervaize/supervaizer

# After `just ship`, wait for the PyPI publish to be available, then
# open a PR that merges main back into develop, and refresh release notes from CHANGELOG.md.
ship-reconcile:
    bash tools/reconcile-release-after-ship.sh

# --index-only: do not rewrite AGENTS.md, CLAUDE.md or skills.
# Refresh the local GitNexus code index (skips quietly when GitNexus is not installed)
gitnexus-refresh:
    @command -v gitnexus >/dev/null || { echo "gitnexus not installed, skipping"; exit 0; }; gitnexus analyze --index-only

.PHONY: dev lint format test test-oldest test-intel-mac extract compile mutate mutate-changed audit build

LOCALE = src/understander/locale

# Development environment with all groups from pyproject.toml
dev:
	uv sync --all-groups

lint:
	uv run ruff format --check
	uv run ruff check
	uv run ty check src

format:
	uv run ruff format
	uv run ruff check --fix

test:
	uv run pytest

# Tests with the oldest Python that requires-python in pyproject.toml allows, in
# their own environment .venv-oldest, so that .venv keeps the newest version
OLDEST = $(shell sed -n 's/^requires-python = ">=\([0-9.]*\)"/\1/p' pyproject.toml)

test-oldest:
	UV_PROJECT_ENVIRONMENT=.venv-oldest uv run --locked --python $(OLDEST) pytest

# Tests with the x86_64 builds of the oldest and of the newest Python under Rosetta, as on an
# Intel Mac, each in its own environment .venv-intel-mac-<version>.
# Before the tests, a check ends with exit code 1 unless the process runs as x86_64 with
# cryptography below 49. It uses sys.exit, because python -O removes assert.
# uv downloads the x86_64 builds into .python-intel-mac. In its shared folder, uv would prefer
# them in other targets such as test-oldest whenever their patch version is newer.
# UV_PYTHON_INSTALL_BIN=0 keeps uv from linking a downloaded build into ~/.local/bin, where it
# would replace python3.11 or python3.15 of the shell.
NEWEST = 3.15
INTEL_MAC_CHECK = import platform, sys, cryptography; v = cryptography.__version__; \
	print(platform.machine(), v); \
	sys.exit(platform.machine() != 'x86_64' or int(v.split('.')[0]) >= 49)

test-intel-mac:
	for version in $(OLDEST) $(NEWEST); do \
		export UV_PROJECT_ENVIRONMENT=.venv-intel-mac-$$version UV_PYTHON_INSTALL_BIN=0 \
			UV_PYTHON_INSTALL_DIR=.python-intel-mac; \
		uv run --locked --python cpython-$$version-macos-x86_64 python -c "$(INTEL_MAC_CHECK)" \
		&& uv run --locked --python cpython-$$version-macos-x86_64 pytest || exit 1; \
	done

# Texts for people from the code into the template understander.pot and into each catalog
# under locale/. A new language starts from the template with
# uv run pybabel init -i $(LOCALE)/understander.pot -d $(LOCALE) -D understander -l <code>
extract:
	uv run pybabel extract --omit-header --no-wrap --sort-output --add-location=file \
		--add-comments=Translators: -o $(LOCALE)/understander.pot src/understander
	uv run pybabel update --no-wrap --ignore-obsolete --ignore-pot-creation-date \
		-i $(LOCALE)/understander.pot -d $(LOCALE) -D understander

# Each catalog as understander.mo, which the package contains
compile:
	uv run pybabel compile --statistics -d $(LOCALE) -D understander

# Mutation tests with mutmut, results in mutants/. Lists each mutant
# that no test detects; these are reviewed before a release.
# Each run starts with an empty mutants/: mutmut copies files other than Python code,
# such as the catalogs, only once, and it ignores changes to Markdown files of the examples.
mutate:
	rm -rf mutants
	uv run --group mutation mutmut run
	uv run --group mutation mutmut results > mutants/results.txt
	cat mutants/results.txt

# Mutation tests only for the functions under src/ that changed since the version last
# uploaded to PyPI, the nearest tag v* in the history of HEAD. SINCE=<ref> names
# another commit, branch or tag. Starts with an empty mutants/ like mutate.
mutate-changed:
	rm -rf mutants
	uv run --group mutation tools/mutate_changed.py $(SINCE)

# Vulnerabilities in uv.lock and licenses in .venv with Trivy. Trivy loads an ignore
# file in YAML only with --ignorefile. A licence fails unless Trivy counts it as permissive,
# notice or unencumbered, which have the severity LOW; trivy.yaml adds MIT-0 and PSF-2.0.
audit:
	trivy fs --scanners vuln --include-dev-deps --ignorefile .trivyignore.yaml --exit-code 1 uv.lock
	trivy rootfs --scanners license --config trivy.yaml --severity UNKNOWN,MEDIUM,HIGH,CRITICAL --exit-code 1 .venv

build:
	uv build

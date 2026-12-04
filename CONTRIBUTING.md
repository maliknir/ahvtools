# Contributing to AHVTools

Thanks for helping! Bug reports from real Prism Central versions are the most valuable contribution of all, because every PC release shapes its API responses slightly differently.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Reporting bugs and ideas

* Use the [issue forms](https://github.com/maliknir/ahvtools/issues/new/choose). For empty or wrong columns, attach the **redacted diagnostics** file (`-Diagnostics` on the CLI, or *Export → Diagnostics for a bug report* in the GUI).
* **Never post real exports, credentials, IPs or customer names.**
* Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Development setup

You don't need a Nutanix lab: the built-in mock Prism Central emulates the v4, v3 and v2 APIs.

```bash
git clone https://github.com/maliknir/ahvtools && cd ahvtools
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --require-hashes --no-deps -r requirements/ci.lock
pip install --no-deps --no-build-isolation -e .

pytest -q                                            # end-to-end tests against the mock (v4, v3, v2)
pyflakes ahvtools tests                              # lint
reuse lint                                           # every file carries license information

ahvtools mock -api v4 &                              # manual testing: admin / nutanix/4u
ahvtools -s 127.0.0.1 -u admin -p nutanix/4u -NoVerifySSL -c ExportAll2xlsx -d /tmp
ahvtools gui
```

## Making a change

1. Open an issue first for anything larger than a small fix, so we can agree on the approach.
2. Keep RVTools compatibility: reuse RVTools' column names wherever a concept maps, and don't rename existing columns, since downstream tools depend on them.
3. **Reproduce real-world API shapes in the mock** (`ahvtools/mock.py`) and add a test in `tests/`. A fix without a test that fails before it tends to come back.
4. Keep collection read-only: no POST/PUT/DELETE except the read-only v3 `list` and `groups` queries.
5. New files need an SPDX header (copy one from an existing file).
6. Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
7. Open a pull request. CI runs the tests on Linux and Windows, the linters, and a REUSE check.

### Dependencies

Runtime dependencies are declared in `pyproject.toml`. Builds install from the hash-locked `requirements/ci.lock`, so regenerate it after changing dependencies:

```bash
uv pip compile pyproject.toml --extra build --extra test --extra dev --universal --generate-hashes \
   --python-version 3.12 -o requirements/ci.lock
# the runtime lock (source of the release SBOM) must use the same versions the build lock pins:
python -c "import re;print('\\n'.join(a+'=='+b for a,b in re.findall(r'^([a-z0-9_.-]+)==(\\S+)',open('requirements/ci.lock').read(),re.M)))" > pins.txt
uv pip compile pyproject.toml --universal --generate-hashes --python-version 3.12 -c pins.txt -o requirements/runtime.lock
```

CI fails if the two lockfiles disagree.

## Releases (maintainer)

Version numbers follow [Semantic Versioning](https://semver.org/). To release:
1. Bump the version in `ahvtools/__init__.py` and `pyproject.toml`, and move the **Unreleased** changelog entries under the new version.
2. Run the *build-executables* workflow with `release_tag = vX.Y.Z`. It tests, builds the Windows, Linux and macOS executables, attests them, adds `SHA256SUMS` and an SBOM, and publishes the GitHub Release.

## License

Contributions are accepted under the [Apache License 2.0](LICENSE). By submitting a pull request you confirm that you have the right to contribute the code under that license (Apache-2.0 section 5).

# Development

Setup, checks and dependency upkeep for contributors. For installing and using
the integration, see the [README](README.md).

## Setup

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/).
uv fetches the Python version named in `.python-version` itself.

On Windows, work inside WSL, with the clone on the WSL side. The test harness
imports `fcntl`, which native Windows does not have.

From a clone of the repository:

```bash
uv sync --locked
```

This creates `.venv` with the versions in `uv.lock`. `uv run` uses it, so you do
not need to activate it.

## Tests, lint and type checking

```bash
uv run --locked pytest                      # all tests
uv run --locked pytest tests/test_init.py::test_entry_unloads_and_stops_polling  # one test
uv run --locked ruff check custom_components/ tests/
uv run --locked mypy
```

The tests and the ruff check are required and must pass. They run against a fake
Blue Iris server, so you need no real one. Type checking is informational: mypy
currently reports errors in the integration and exits non-zero, and CI does not
fail on them.

## Commit hooks

```bash
uv run --locked pre-commit install           # once per clone
uv run --locked pre-commit run --all-files   # run them on demand
```

The hooks run the same ruff check as CI, on the whole tree, and check YAML, JSON
and TOML syntax, large added files and leftover merge markers. They change no
file. All worktrees of a clone share the installed hooks.

## Changing dependencies

Development dependencies are in `pyproject.toml`. After editing it, run:

```bash
uv lock
uv sync --locked
```

Commit `pyproject.toml` and `uv.lock` together. CI fails when they disagree.

## Home Assistant version and constraints

The tests cover one Home Assistant release, the one that
`pytest-homeassistant-custom-component` (the test harness) pins, and no other.

uv does not read Home Assistant's `package_constraints.txt`. The
`constraint-dependencies` block in `pyproject.toml` copies the relevant lines
from it, so that indirect packages cannot move past what the harness supports.

The block holds every line of that file for a package that is in `uv.lock`,
except packages that `homeassistant` or the harness already require with `==`.

### Updating the harness

Without this refresh, a newer harness can leave every test failing in setup.

1. Set the new harness version in `pyproject.toml`, then run `uv lock` and
   `uv sync --locked`. If `uv lock` reports a conflict with an entry in the
   block, delete that entry; step 3 brings it back.
2. The new release's constraints file is now installed at
   `.venv/lib/python3.*/site-packages/homeassistant/package_constraints.txt`.
3. List the lines the block should hold:

   ```bash
   uv run --locked python - <<'EOF'
   from importlib.metadata import requires, version
   from pathlib import Path
   import tomllib

   import homeassistant
   from packaging.requirements import Requirement
   from packaging.utils import canonicalize_name

   lock = tomllib.loads(Path("uv.lock").read_text())["package"]
   locked = {canonicalize_name(p["name"]) for p in lock}
   pinned = {
       canonicalize_name(r.name)
       for dist in ("homeassistant", "pytest-homeassistant-custom-component")
       for r in map(Requirement, requires(dist))
       if str(r.specifier).startswith("==") and "extra" not in str(r.marker)
   }
   print("Home Assistant", version("homeassistant"))
   source = Path(homeassistant.__file__).with_name("package_constraints.txt")
   for line in source.read_text().splitlines():
       entry = line.split("#")[0].strip()
       if entry and not entry.startswith("-"):
           name = canonicalize_name(Requirement(entry).name)
           if name in locked - pinned:
               print(entry)
   EOF
   ```

4. Replace the block's entries with that list, and update the release named in
   the comment above it. `PyTurboJPEG`, the camera library, is one of them.
5. Run `uv lock` and `uv sync --locked` again, then repeat step 3. If the list
   changed, go back to step 4.
6. Run the tests.

Dependabot's pull request for the harness normally needs this refresh pushed to
it before it passes: check out its branch, run `uv sync --locked`, and continue
from step 2. If Dependabot cannot resolve the new harness, it opens no pull
request; start at step 1 by hand.

## Continuous integration

- **Test** (pytest) and **Lint** (ruff, and mypy without failing on it) run on
  every push and pull request.
- **Validate** (HACS and hassfest) runs on every push and pull request, daily,
  and on demand.
- **CodeQL** scans the Python code on every pull request, on pushes to `main`,
  and weekly.

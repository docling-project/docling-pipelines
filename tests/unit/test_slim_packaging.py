# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Packaging guards for the ``docling-pipelines-slim`` distribution.

These are fast static-consistency checks (no wheel build, no Node.js):

- Every base dependency of the full distribution is also a slim base
  dependency, except an explicit allowlist whose members are heavyweight
  extract extras or belong to code the slim wheel does not ship
  (``docs_mcp``). This catches the #282 class of bug, where a new root
  base dependency (for example ``slack-sdk``) was never mirrored to slim.
- Every third-party module imported unguarded at module level under
  ``src/docpipe`` is provided by the slim base dependency closure in
  ``slim/uv.lock``. This catches the original #282 failure mode where
  importing ``docpipe`` in a slim install raised ``ModuleNotFoundError``.
- Both wheel configurations force-include the compiled frontend assets
  and run a build hook that fails loudly when they are missing, and the
  release workflow builds the slim wheel. This catches the #130 class
  of bug, where a wheel was silently published without the UI.
"""

import ast
import re
import sys
import tomllib
from collections import deque
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DOCPIPE = REPO_ROOT / "src" / "docpipe"

# Root base dependencies that are intentionally not slim base dependencies.
# Each must either be provided by a slim extra or belong to code that the
# slim wheel does not ship. Anything else appearing here is a bug: mirror
# the dependency into ``slim/pyproject.toml`` instead of extending this map.
ALLOWED_ROOT_ONLY_BASE_DEPS = {
    "accelerate": "slim ``extract`` extra (heavyweight ML stack)",
    "docling": "slim ``extract`` and OCR extras (heavyweight ML stack)",
    "mcp": "docs_mcp server only; the slim wheel does not ship docs_mcp",
    "sentence-transformers": "slim ``extract``/``huggingface`` extras (heavyweight ML stack)",
    "torch": "slim ``huggingface`` extra (heavyweight ML stack)",
    "transformers": "slim ``extract``/``huggingface`` extras (heavyweight ML stack)",
}

# Top-level import module -> distribution providing it. Only modules that
# are imported unguarded at module level under ``src/docpipe`` need an
# entry; a new unguarded top-level import fails this test until it is
# mapped here and its distribution is in the slim base closure.
MODULE_TO_DISTRIBUTION = {
    "alembic": "alembic",
    "bcrypt": "bcrypt",
    "boto3": "boto3",
    "botocore": "botocore",
    "box_sdk_gen": "box-sdk-gen",
    "cachetools": "cachetools",  # transitive via prefect (slim base)
    "charset_normalizer": "charset-normalizer",  # transitive via requests (slim base)
    "data_processing": "data-prep-toolkit-transforms",
    "dotenv": "python-dotenv",
    "dpk_doc_id": "data-prep-toolkit-transforms",
    "dpk_doc_quality": "data-prep-toolkit-transforms",
    "dpk_enrichment": "data-prep-toolkit-transforms",
    "dropbox": "dropbox",
    "duckdb": "duckdb",
    "fastapi": "fastapi",
    "google": "google-cloud-storage",
    "google_auth_oauthlib": "google-auth-oauthlib",
    "googleapiclient": "google-api-python-client",
    "grpc": "grpcio",  # transitive via weaviate-client/pymilvus (slim base)
    "httpx": "httpx",
    "jwt": "pyjwt",
    "langchain_core": "langchain-core",
    "langdetect": "langdetect",
    "ldap": "python-ldap",
    "networkx": "networkx",
    "numpy": "numpy",
    "ollama": "ollama",
    "opensearchpy": "opensearch-py",
    "portalocker": "portalocker",
    "prefect": "prefect",
    "psutil": "psutil",  # transitive via data-prep-toolkit (slim base)
    "psycopg2": "psycopg2-binary",
    "pyarrow": "pyarrow",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "pymilvus": "pymilvus",
    "pyphen": "pyphen",
    "re2": "google-re2",
    "requests": "requests",
    "sqlalchemy": "sqlalchemy",
    "sqlglot": "sqlglot",
    "sqlmodel": "sqlmodel",
    "starlette": "starlette",  # transitive via fastapi (slim base)
    "tenacity": "tenacity",
    "uvicorn": "uvicorn",
    "weaviate": "weaviate-client",
    "yaml": "pyyaml",
}


def _load_toml(*, path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _normalize_dep_name(*, spec: str) -> str:
    name = spec.split(";", 1)[0].strip()
    name = re.sub(r"\[.*?\]", "", name)
    name = re.split(r"[<>=!~ ]", name, maxsplit=1)[0].strip()
    return name.lower().replace("_", "-")


def _dep_names(*, specs: list[str]) -> set[str]:
    return {_normalize_dep_name(spec=spec) for spec in specs}


def _extra_dep_names(*, pyproject: dict) -> set[str]:
    names: set[str] = set()
    for specs in pyproject["project"].get("optional-dependencies", {}).values():
        names.update(_dep_names(specs=specs))
    return names


def _slim_base_distribution_names(*, lock_path: Path) -> set[str]:
    """Distribution names reachable from the slim base dependencies in ``slim/uv.lock``.

    Environment markers (platform, Python version) are ignored, so this is a
    slight over-approximation of a given install, which is acceptable for a
    regression guard. Optional extras of the slim project itself are not
    followed: only its base ``dependencies`` seed the traversal.
    """
    lock = _load_toml(path=lock_path)
    packages: dict[str, list[dict]] = {}
    for package in lock["package"]:
        packages.setdefault(package["name"], []).append(package)

    queue: deque[tuple[str, frozenset[str]]] = deque()
    for slim_entry in packages["docling-pipelines-slim"]:
        for dep in slim_entry.get("dependencies", []):
            queue.append((dep["name"], frozenset(dep.get("extra", []))))

    seen: set[tuple[str, frozenset[str]]] = set()
    names: set[str] = set()
    while queue:
        name, extras = queue.popleft()
        if (name, extras) in seen:
            continue
        seen.add((name, extras))
        names.add(name)
        for package in packages.get(name, []):
            deps = list(package.get("dependencies", []))
            for extra in extras:
                deps.extend(package.get("optional-dependencies", {}).get(extra, []))
            for dep in deps:
                queue.append((dep["name"], frozenset(dep.get("extra", []))))
    return names


def _is_import_error_handler(*, handler: ast.ExceptHandler) -> bool:
    error_names = {"ImportError", "ModuleNotFoundError"}
    if isinstance(handler.type, ast.Name):
        return handler.type.id in error_names
    if isinstance(handler.type, ast.Tuple):
        return any(isinstance(elt, ast.Name) and elt.id in error_names for elt in handler.type.elts)
    return False


def _collect_module_level_imports(*, body: list[ast.stmt], guarded: bool, out: dict[str, list[str]]) -> None:
    for node in body:
        if isinstance(node, ast.Import):
            if not guarded:
                for alias in node.names:
                    out.setdefault(alias.name.split(".")[0], [])
        elif isinstance(node, ast.ImportFrom):
            if not guarded and node.module and node.level == 0:
                out.setdefault(node.module.split(".")[0], [])
        elif isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            is_guarded = guarded or any(_is_import_error_handler(handler=handler) for handler in node.handlers)
            _collect_module_level_imports(body=node.body, guarded=is_guarded, out=out)
            _collect_module_level_imports(body=node.orelse, guarded=guarded, out=out)
            _collect_module_level_imports(body=node.finalbody, guarded=guarded, out=out)
        elif isinstance(node, ast.If):
            if "TYPE_CHECKING" not in ast.unparse(node.test):
                _collect_module_level_imports(body=node.body, guarded=guarded, out=out)
            _collect_module_level_imports(body=node.orelse, guarded=guarded, out=out)


def _unguarded_top_level_modules() -> set[str]:
    modules: set[str] = set()
    for path in sorted(SRC_DOCPIPE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found: dict[str, list[str]] = {}
        _collect_module_level_imports(body=tree.body, guarded=False, out=found)
        modules.update(found)
    return modules - sys.stdlib_module_names - {"docpipe", "__future__"}


def _wheel_force_include(*, pyproject: dict) -> dict[str, str]:
    return pyproject["tool"]["hatch"]["build"]["targets"]["wheel"].get("force-include", {})


class TestSlimDependencyParity:
    def test_every_root_base_dep_is_in_slim_base_or_allowlisted(self):
        root = _load_toml(path=REPO_ROOT / "pyproject.toml")
        slim = _load_toml(path=REPO_ROOT / "slim" / "pyproject.toml")
        root_base = _dep_names(specs=root["project"]["dependencies"])
        slim_base = _dep_names(specs=slim["project"]["dependencies"])

        missing = root_base - slim_base - set(ALLOWED_ROOT_ONLY_BASE_DEPS)
        assert not missing, (
            "root base dependencies missing from slim base dependencies: "
            f"{sorted(missing)}. Mirror them into slim/pyproject.toml (and run "
            "`cd slim && uv lock`), or document a reason in "
            "ALLOWED_ROOT_ONLY_BASE_DEPS in this test."
        )

    def test_allowlisted_root_only_deps_are_provided_by_slim_extras(self):
        slim = _load_toml(path=REPO_ROOT / "slim" / "pyproject.toml")
        slim_extras = _extra_dep_names(pyproject=slim)
        uncovered = {
            name
            for name in ALLOWED_ROOT_ONLY_BASE_DEPS
            if name != "mcp" and name not in slim_extras  # mcp is docs_mcp-only, see map above
        }
        assert not uncovered, f"allowlisted deps not provided by any slim extra: {sorted(uncovered)}"


class TestSlimTopLevelImportClosure:
    def test_unguarded_top_level_imports_are_in_slim_base_closure(self):
        modules = _unguarded_top_level_modules()
        unmapped = modules - set(MODULE_TO_DISTRIBUTION)
        assert not unmapped, (
            f"unguarded top-level imports without a MODULE_TO_DISTRIBUTION entry: {sorted(unmapped)}. "
            "Add the distribution to slim base dependencies (or guard/lazily import it) and map it here."
        )

        closure = _slim_base_distribution_names(lock_path=REPO_ROOT / "slim" / "uv.lock")
        missing = {
            module: dist
            for module, dist in ((module, MODULE_TO_DISTRIBUTION[module]) for module in modules)
            if dist not in closure
        }
        assert not missing, (
            f"unguarded top-level imports not provided by the slim base closure: {missing}. "
            "Declare the distribution in slim/pyproject.toml base dependencies and run `cd slim && uv lock`."
        )


class TestSlimFrontendWheelPackaging:
    """#130 guard: a slim wheel without ``docpipe/api/static``/``docpipe/api/bff`` must be impossible to build silently."""

    def test_both_wheels_force_include_frontend_assets(self):
        # Root: ``packages = ["src/docpipe"]`` only picks up tracked files,
        # so the gitignored build outputs need explicit force-include
        # entries (a missing entry source also makes hatchling fail loudly).
        root_force_include = _wheel_force_include(pyproject=_load_toml(path=REPO_ROOT / "pyproject.toml"))
        root_sources = set(root_force_include)
        assert any(source.endswith("api/static") for source in root_sources), (
            "root wheel must force-include docpipe/api/static (see pyproject.toml)"
        )
        assert any(source.endswith("api/bff") for source in root_sources), (
            "root wheel must force-include docpipe/api/bff (see pyproject.toml)"
        )

        # Slim: the whole ``../src/docpipe`` tree is force-included, which
        # covers api/static and api/bff once built. Overlapping
        # force-include entries for those subdirectories are not possible
        # (hatchling rejects the duplicates), so presence is instead
        # guaranteed by the slim hatch hook verified in the next test.
        slim_force_include = _wheel_force_include(pyproject=_load_toml(path=REPO_ROOT / "slim" / "pyproject.toml"))
        assert any(source.rstrip("/").endswith("src/docpipe") for source in slim_force_include), (
            "slim wheel must force-include the whole ../src/docpipe tree (see slim/pyproject.toml)"
        )

    def test_both_wheels_run_a_frontend_build_hook(self):
        for label, hook_path in (
            ("root", REPO_ROOT / "hatch_build.py"),
            ("slim", REPO_ROOT / "slim" / "hatch_build.py"),
        ):
            assert hook_path.is_file(), f"{label} hatch_build.py is missing"
            hook_text = hook_path.read_text(encoding="utf-8")
            assert "build_frontend" in hook_text, f"{label} hook must run scripts/build_frontend.py"
            assert "RuntimeError" in hook_text, f"{label} hook must fail loudly instead of building a UI-less wheel"

        slim_hook_text = (REPO_ROOT / "slim" / "hatch_build.py").read_text(encoding="utf-8")
        assert "index.html" in slim_hook_text and "server.cjs" in slim_hook_text, (
            "slim hook must verify that static/index.html and bff/server.cjs exist after the frontend build"
        )

        slim = _load_toml(path=REPO_ROOT / "slim" / "pyproject.toml")
        assert "custom" in slim["tool"]["hatch"]["build"]["hooks"], (
            "slim/pyproject.toml must enable [tool.hatch.build.hooks.custom]"
        )

    def test_release_workflow_builds_the_slim_wheel(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "pypi.yml").read_text(encoding="utf-8")
        assert "uv build" in workflow
        assert "--project slim" in workflow or "cd slim" in workflow, (
            "pypi.yml must build the slim wheel alongside the main wheel"
        )

"""Hatch build hook to build the frontend during slim wheel creation.

Mirrors the root ``hatch_build.py``: the frontend must be compiled and
bundled before the wheel is assembled, and the build must fail loudly
(rather than silently producing a UI-less wheel, #130) when the assets
cannot be produced.
"""

import subprocess
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface  # type: ignore[import-not-found]


class CustomBuildHook(BuildHookInterface):
    """Custom build hook to compile the React frontend for the slim wheel."""

    PLUGIN_NAME = "custom"

    def initialize(self, version, build_data):
        """Run the frontend build before creating the wheel, then verify its output."""
        if self.target_name != "wheel":
            return

        print("=" * 60)
        print("Running frontend build hook (slim)")
        print("=" * 60)

        slim_dir = Path(__file__).resolve().parent
        repo_root = slim_dir.parent

        # Candidate locations for the built assets, covering a repo
        # checkout (``src/docpipe/api/...``) and a pre-built sdist layout
        # (``docpipe/api/...`` at the project root).
        asset_roots = [
            repo_root / "src" / "docpipe" / "api",
            slim_dir / "src" / "docpipe" / "api",
            slim_dir / "docpipe" / "api",
        ]

        build_script = None
        for candidate in (
            repo_root / "scripts" / "build_frontend.py",
            slim_dir / "scripts" / "build_frontend.py",
        ):
            if candidate.is_file():
                build_script = candidate
                break

        if build_script is not None:
            try:
                subprocess.run([sys.executable, str(build_script)], text=True, check=True)
            except subprocess.CalledProcessError as e:
                raise RuntimeError("Frontend build failed — see output above for details") from e
        else:
            print(f"Frontend build script not found under {repo_root}; checking for pre-built assets.")

        # build_frontend.py exits successfully without producing assets
        # when the frontend sources are absent, so verify explicitly:
        # a wheel without static/index.html and bff/server.cjs has no UI.
        missing = [
            str(asset_root)
            for asset_root in asset_roots
            if not (asset_root / "static" / "index.html").is_file() or not (asset_root / "bff" / "server.cjs").is_file()
        ]
        if len(missing) == len(asset_roots):
            raise RuntimeError(
                "Frontend assets not found (static/index.html and bff/server.cjs) under "
                f"{[str(p) for p in asset_roots]}. Refusing to build a slim wheel without the frontend UI. "
                "Build from a repo checkout with Node.js installed so scripts/build_frontend.py can run."
            )

        print("Frontend assets verified for slim wheel")

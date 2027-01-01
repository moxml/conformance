#!/usr/bin/env python3
"""Build the external conformance kit artifacts into dist/kit/.

Artifacts:
  conformance-runner.pyz         standalone runner executable (Python zipapp,
                                 stdlib only, no canon dependency)
  conformance-report.schema.json report schema (published alongside the runner)
  compatibility-claim.schema.json claim schema
  README.md                      external-kit manual (docs/external-kit.md)
  adapters/canon_ruby.rb         reference adapter over the Ruby canon gem
  adapters/lxml_c14n_adapter.py  non-canon (lxml/libxml2) reference adapter
  adapters/preproduced_adapter.py pre-produced outputs adapter
  conformance-kit-<version>.tar.gz  the above, bundled

Usage:
    python3 tools/build_kit.py [--out DIR]
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tarfile
import tempfile
import zipapp
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import conformance_runner as runner  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT_VERSION = runner.RUNNER_VERSION

FILES = {
    "conformance-report.schema.json": "schema/conformance-report.schema.json",
    "compatibility-claim.schema.json": "schema/compatibility-claim.schema.json",
    "README.md": "docs/external-kit.md",
    "adapters/canon_ruby.rb": "tools/adapters/canon_ruby.rb",
    "adapters/lxml_c14n_adapter.py": "kit/adapters/lxml_c14n_adapter.py",
    "adapters/preproduced_adapter.py": "kit/adapters/preproduced_adapter.py",
}


def build(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.iterdir():
        if stale.is_file() and stale.name.startswith("conformance-kit-"):
            stale.unlink()
    built: list[Path] = []

    # 1. standalone runner zipapp
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        shutil.copyfile(
            REPO_ROOT / "tools" / "conformance_runner.py",
            staging / "__main__.py",
        )
        zipapp_path = out_dir / "conformance-runner.pyz"
        zipapp.create_archive(
            staging,
            target=zipapp_path,
            interpreter="/usr/bin/env python3",
            compressed=True,
        )
        zipapp_path.chmod(0o755)
    built.append(zipapp_path)

    # 2. schemas, docs and adapters
    for target_rel, source_rel in FILES.items():
        target = out_dir / target_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / source_rel, target)
        if target.suffix in (".py", ".rb"):
            target.chmod(0o755)
        elif target.name not in built:
            built.append(target)

    # 3. tarball bundle
    tarball = out_dir / f"conformance-kit-{KIT_VERSION}.tar.gz"
    with tarfile.open(tarball, "w:gz") as tar:
        for path in sorted(out_dir.rglob("*")):
            if path.is_file() and path != tarball:
                tar.add(path, arcname=f"conformance-kit-{KIT_VERSION}/{path.relative_to(out_dir)}")
    built.append(tarball)
    return built


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(REPO_ROOT / "dist" / "kit"))
    args = parser.parse_args(argv)
    out_dir = Path(args.out).resolve()
    built = build(out_dir)
    for path in built:
        print(f"built {path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

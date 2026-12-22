#!/usr/bin/env python3
"""Construit builds/<dossier>-<version>.zip pour chaque extension du dépôt.

Le ZIP contient le manifeste et le code à sa racine, format exigé
par Blender 4.2+ (Install from Disk).
"""

import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILDS = ROOT / "builds"
VERSION_RE = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
PACKED_SUFFIXES = {".py", ".toml"}


def main():
    BUILDS.mkdir(exist_ok=True)
    manifests = sorted(ROOT.glob("*/blender_manifest.toml"))
    if not manifests:
        raise SystemExit("Aucun blender_manifest.toml trouvé.")
    for manifest in manifests:
        addon_dir = manifest.parent
        version = VERSION_RE.search(manifest.read_text(encoding="utf-8")).group(1)
        archive_path = BUILDS / f"{addon_dir.name}-{version}.zip"
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(addon_dir.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                if path.suffix.lower() not in PACKED_SUFFIXES:
                    continue
                archive.write(path, path.relative_to(addon_dir).as_posix())
        with zipfile.ZipFile(archive_path) as archive:
            print(f"{archive_path.name}: {archive.namelist()}")


if __name__ == "__main__":
    main()

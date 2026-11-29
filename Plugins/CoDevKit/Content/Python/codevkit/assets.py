"""Shared safety helpers for fixes that change assets in place (textures, materials).

Asset fixes can't work on a copy the way map fixes do (every level shares the asset), so they:
* copy each ``.uasset`` to ``Saved/CoDevKit/<Area>/Backup/<label>_<time>/`` before saving it,
* write a **swap manifest** there (``swap.json``) so ``RunBenchmark.ps1 -AltSwap`` can benchmark original vs fixed
  files interleaved (alt runs put the original files in place, then restore the fixed ones),
* record what they changed in their report so they can be reverted exactly.
"""

import json
import os
import shutil

import unreal


def uasset_path(asset_path):
    """Disk path of a /Game asset's .uasset (or a level's .umap), or None for engine/plugin content."""
    pkg = asset_path.split(".", 1)[0]
    if not pkg.startswith("/Game/"):
        return None
    base = os.path.normpath(os.path.join(unreal.Paths.project_content_dir(), pkg[len("/Game/"):]))
    if not os.path.isfile(base + ".uasset") and os.path.isfile(base + ".umap"):
        return base + ".umap"
    return base + ".uasset"


class Backup(object):
    """Collects backups for one run; call :meth:`save` before saving each asset, :meth:`write_manifest` at the end."""

    def __init__(self, backup_dir):
        self.dir = backup_dir
        self.files = []

    def save(self, asset_path):
        src = uasset_path(asset_path)
        if not src or not os.path.isfile(src):
            return None
        dst = os.path.join(self.dir, os.path.relpath(src, unreal.Paths.project_content_dir()))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not os.path.exists(dst):  # keep the first (original) copy if saved twice in one run
            shutil.copy2(src, dst)
        self.files.append({"target": os.path.abspath(src), "alt": os.path.abspath(dst)})
        return dst

    def write_manifest(self, note="RunBenchmark.ps1 -AltSwap: B runs use 'alt' (original) files in place of 'target'"):
        if not self.files:
            return None
        path = os.path.join(self.dir, "swap.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"note": note, "files": self.files}, f, indent=2)
        return path

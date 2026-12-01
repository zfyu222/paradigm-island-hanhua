"""Install a verified local patch, retaining a checked copy of the originals."""

import argparse
import csv
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from build_patch import DATA, GAME, PROJECT, read_json, write_json
from workflow_resource_occurrences import sha


def require_game_closed():
    executable = "ParadigmIsland.exe"
    listing = subprocess.check_output(
        ["tasklist.exe", "/FI", f"IMAGENAME eq {executable}", "/FO", "CSV", "/NH"],
        encoding="mbcs",
    )
    if any(row and row[0].casefold() == executable.casefold() for row in csv.reader(io.StringIO(listing))):
        raise RuntimeError("Paradigm Island is running. Close it before installing.")


def replace_from(source, target, checksum):
    descriptor, name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        shutil.copy2(source, temporary)
        if sha(temporary) != checksum:
            raise ValueError(f"Staged copy differs for {target.name}")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def install(build):
    report = read_json(build / "build-manifest.json")
    if report.get("probe") is not False or not report.get("files"):
        raise ValueError("Expected a verified final build")
    require_game_closed()
    backup_root = PROJECT / "Repack/backups" / report["steam_build"]
    patch_files = {}
    game_root = GAME.resolve()
    for row in report["files"]:
        relative = Path(row["relative_path"])
        if relative.is_absolute() or relative.parts[:1] != (DATA.name,) or ".." in relative.parts:
            raise ValueError(f"Invalid game path: {relative}")
        target, payload = (GAME / relative).resolve(), (build / relative).resolve()
        if (not target.is_relative_to(game_root) or not payload.is_relative_to(build)
                or target in patch_files or sha(payload) != row["target_sha256"]):
            raise ValueError(f"Invalid or changed build entry: {relative}")
        live_hash = sha(target)
        if live_hash not in (row["source_sha256"], row["target_sha256"], row.get("previous_target_sha256")):
            raise ValueError(f"Game file differs from expected Steam build: {relative}")
        if live_hash != row["target_sha256"]:
            patch_files[target] = (payload, backup_root / relative, row, live_hash)

    for target, (_, backup, row, live_hash) in patch_files.items():
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            if live_hash != row["source_sha256"]:
                raise ValueError(f"Original backup missing for an earlier patch: {target}")
            replace_from(target, backup, row["source_sha256"])
        if sha(backup) != row["source_sha256"]:
            raise ValueError(f"Original backup failed verification: {backup}")

    require_game_closed()
    with tempfile.TemporaryDirectory(prefix="install-rollback-", dir=build) as recovery:
        installed = []
        try:
            for index, (target, (payload, backup, row, live_hash)) in enumerate(patch_files.items()):
                if sha(target) != live_hash:
                    raise ValueError(f"Game file changed during installation: {target}")
                rollback = backup
                if live_hash != row["source_sha256"]:
                    rollback = Path(recovery) / str(index)
                    replace_from(target, rollback, live_hash)
                replace_from(payload, target, row["target_sha256"])
                installed.append((target, rollback, live_hash))
            for row in report["files"]:
                if sha(GAME / row["relative_path"]) != row["target_sha256"]:
                    raise ValueError(f"Installed hash differs: {row['relative_path']}")
            write_json(build / "install-report.json", {
                "status": "installed",
                "steam_build": report["steam_build"],
                "game_root": str(game_root),
                "backup_root": str(backup_root),
                "verified_files": report["files"],
            })
        except BaseException:
            failures = []
            for target, rollback, live_hash in reversed(installed):
                try:
                    replace_from(rollback, target, live_hash)
                except (OSError, ValueError):
                    failures.append(str(target))
            if failures:
                raise RuntimeError("Failed to roll back these files: " + ", ".join(failures))
            raise
    print(f"Verified {len(report['files'])} installed files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    install(parser.parse_args().build.resolve())

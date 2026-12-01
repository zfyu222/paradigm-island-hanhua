"""Replay the actual Windows player commands against a disposable Steam fixture."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile


PROJECT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def replay(bundle, exe, report, previous_zip=None):
    with tempfile.TemporaryDirectory(prefix="范式岛 Windows ", dir=PROJECT / "Repack/build") as tmp:
        fixture = Path(tmp)
        with ZipFile(bundle) as archive:
            archive.extractall(fixture)
        manifest = json.loads((fixture / "PATCH_MANIFEST.json").read_text(encoding="utf-8"))
        source = PROJECT / "Repack/backups" / manifest["steam_build"]
        shutil.copy2(exe, fixture / manifest["exe"])
        for entry in manifest["files"]:
            path = fixture / entry["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / entry["path"], path)
        untouched = fixture / "player-settings.fixture"
        untouched.write_bytes(b"player settings")

        def check(expected):
            for entry in manifest["files"]:
                path = fixture / entry["path"]
                if digest(path) != entry[expected]:
                    raise AssertionError(f"Wrong {expected}: {entry['path']}")
            if untouched.read_bytes() != b"player settings":
                raise AssertionError("Unmanaged file changed")

        def execute(name, expect_success):
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "call", name + ".cmd"], cwd=fixture, input=b"\n",
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
            )
            if (result.returncode == 0) != expect_success:
                raise AssertionError(result.stdout.decode("mbcs", errors="replace"))

        test_entry = manifest["files"][-1]
        delta = fixture / test_entry["archive_path"]
        original_delta = delta.read_bytes()
        delta.write_bytes(b"broken")
        execute("安装汉化", False)
        check("source_sha256")
        delta.write_bytes(original_delta)

        wrong = fixture / test_entry["path"]
        wrong.write_bytes(b"unsupported version")
        execute("安装汉化", False)
        if wrong.read_bytes() != b"unsupported version":
            raise AssertionError("Installer wrote to an unsupported target")
        wrong.unlink()
        shutil.copy2(source / test_entry["path"], wrong)
        check("source_sha256")

        execute("安装汉化", True)
        check("target_sha256")
        modified = {entry["path"]: (fixture / entry["path"]).stat().st_mtime_ns
                    for entry in manifest["files"]}
        execute("安装汉化", True)
        check("target_sha256")
        if any((fixture / path).stat().st_mtime_ns != value for path, value in modified.items()):
            raise AssertionError("Repeated installation rewrote localized files")

        shutil.copy2(source / test_entry["path"], wrong)
        execute("安装汉化", True)
        check("target_sha256")
        execute("卸载汉化", True)
        check("source_sha256")
        execute("卸载汉化", True)
        check("source_sha256")

        if previous_zip:
            with ZipFile(previous_zip) as archive:
                archive.extractall(fixture)
                previous_manifest = json.loads(archive.read("PATCH_MANIFEST.json").decode("utf-8"))
            execute("安装汉化", True)
            for entry in previous_manifest["files"]:
                if digest(fixture / entry["path"]) != entry["target_sha256"]:
                    raise AssertionError(f"Previous candidate did not install: {entry['path']}")
            with ZipFile(bundle) as archive:
                archive.extractall(fixture)
            execute("安装汉化", True)
            check("target_sha256")
            execute("卸载汉化", True)
            check("source_sha256")

    checks = ["fresh install", "repeat install", "partial restore repair", "uninstall",
              "repeat uninstall", "reject corrupt delta", "reject unexpected game file",
              "preserve unmanaged file", "Unicode and spaces in path"]
    if previous_zip:
        checks.append("upgrade from the prior candidate and restore its original files")
    report.write_text(json.dumps({
        "status": "passed", "steam_build": manifest["steam_build"],
        "zip_sha256": digest(bundle), "files": len(manifest["files"]),
        "checks": checks,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--previous-zip", type=Path)
    args = parser.parse_args()
    replay(args.zip, args.exe, args.report, args.previous_zip)

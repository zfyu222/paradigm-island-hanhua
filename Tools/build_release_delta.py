"""Stage and zip a Paradigm Island release candidate from verified local files."""

import argparse
import ctypes as win
import hashlib
import json
import struct
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile


PROJECT = Path(__file__).resolve().parents[1]
EXE = "ParadigmIsland.exe"
CHUNK_SIZE = 16 * 1024 * 1024


class DeltaInput(win.Structure):
    _fields_ = [("data", win.c_void_p), ("size", win.c_size_t), ("editable", win.c_int)]


class DeltaOutput(win.Structure):
    _fields_ = [("data", win.c_void_p), ("size", win.c_size_t)]


def make_delta(source, target):
    library = win.WinDLL("msdelta.dll", use_last_error=True)
    create = library.CreateDeltaB
    create.argtypes = [win.c_int64] * 3 + [DeltaInput] * 5 + [
        win.c_void_p, win.c_uint32, win.POINTER(DeltaOutput),
    ]
    library.DeltaFree.argtypes = [win.c_void_p]
    source_buffer = win.create_string_buffer(source)
    target_buffer = win.create_string_buffer(target)
    empty = DeltaInput()
    result = DeltaOutput()
    if not create(
        1, 0, 0, DeltaInput(win.addressof(source_buffer), len(source)),
        DeltaInput(win.addressof(target_buffer), len(target)), empty, empty, empty,
        None, 0, win.byref(result),
    ):
        raise win.WinError(win.get_last_error())
    try:
        return win.string_at(result.data, result.size)
    finally:
        library.DeltaFree(result.data)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_candidate(build, exe, output, guide):
    manifest = json.loads((build / "build-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("probe") is not False or not manifest.get("files"):
        raise ValueError("Expected a completed localization build")
    original = PROJECT / "Repack/backups" / manifest["steam_build"]
    files = output / "Files"
    files.mkdir(parents=True)
    payload = files / "汉化文件"
    payload.mkdir()
    records = []
    seen = set()
    for entry in manifest["files"]:
        relative = PurePosixPath(entry["relative_path"])
        if relative.parts[:1] != ("ParadigmIsland_Data",) or ".." in relative.parts or relative in seen:
            raise ValueError(f"Invalid or duplicate path: {relative}")
        seen.add(relative)
        source = (original / relative).read_bytes()
        target = (build / relative).read_bytes()
        if (sha(source), sha(target)) != (entry["source_sha256"], entry["target_sha256"]):
            raise ValueError(f"Build hash mismatch: {relative}")
        archive = payload / f"{len(records) + 1:03}.delta"
        with archive.open("xb") as stream:
            stream.write(b"PID1")
            for target_offset in range(0, len(target), CHUNK_SIZE):
                source_offset = min(target_offset, max(0, len(source) - CHUNK_SIZE))
                source_chunk = source[source_offset : source_offset + CHUNK_SIZE]
                target_chunk = target[target_offset : target_offset + CHUNK_SIZE]
                try:
                    delta = make_delta(source_chunk, target_chunk)
                except OSError as exc:
                    raise ValueError(f"MSDelta failed: {relative}, {target_offset}") from exc
                if not delta.startswith(b"PA30"):
                    raise ValueError(f"Expected an MSDelta PA30 patch: {relative}")
                stream.write(struct.pack("<QII", source_offset, len(source_chunk), len(delta)))
                stream.write(delta)
        records.append({
            "path": relative.as_posix(), "archive_path": archive.relative_to(files).as_posix(),
            "sha256": sha(archive.read_bytes()), "bytes": archive.stat().st_size,
            "source_sha256": entry["source_sha256"],
            "target_sha256": entry["target_sha256"],
        })
        if entry.get("previous_target_sha256"):
            records[-1]["previous_target_sha256"] = entry["previous_target_sha256"]
    tool_dir = files / "PatchTools"
    tool_dir.mkdir()
    script = PROJECT / "Tools/player_delta_installer.ps1"
    (tool_dir / script.name).write_text(script.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
    for label, action in [("安装汉化", "install"), ("卸载汉化", "uninstall")]:
        (files / f"{label}.cmd").write_text(
            '@echo off\n'
            'setlocal\n'
            'pushd "%~dp0" || exit /b 1\n'
            'powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass '
            f'-File "PatchTools\\{script.name}" -Action {action}\n'
            'set "patch_result=%errorlevel%"\n'
            'popd\n'
            'pause\n'
            'exit /b %patch_result%\n',
            encoding="ascii", newline="\r\n",
        )
    (files / "补丁说明.txt").write_text(guide.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
    write_json(files / "PATCH_MANIFEST.json", {
        "status": "release_candidate", "version": "1.0",
        "steam_build": manifest["steam_build"], "platform": "Windows",
        "exe": EXE, "exe_sha256": sha(exe.read_bytes()), "payload_format": "PID1 / MSDelta PA30",
        "files": records,
    })
    bundle = output / "范式岛_子非鱼汉化1.0.zip"
    write_bundle(files, bundle)
    print(bundle, len(records), bundle.stat().st_size)


def write_bundle(files, bundle):
    checksum = files / "SHA256SUMS.txt"
    members = sorted(path for path in files.rglob("*") if path.is_file() and path != checksum)
    checksum.write_text(
        "".join(f"{sha(path.read_bytes())}  {path.relative_to(files).as_posix()}\n" for path in members),
        encoding="utf-8",
    )
    with ZipFile(bundle, "x", compression=ZIP_DEFLATED) as archive:
        for path in [*members, checksum]:
            archive.write(path, path.relative_to(files).as_posix())
    with ZipFile(bundle) as archive:
        if archive.testzip() is not None or any(
            sha(archive.read(path.relative_to(files).as_posix())) != sha(path.read_bytes())
            for path in [*members, checksum]
        ):
            raise RuntimeError("ZIP verification failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--guide", type=Path, required=True)
    args = parser.parse_args()
    build_candidate(args.build, args.exe, args.output, args.guide)

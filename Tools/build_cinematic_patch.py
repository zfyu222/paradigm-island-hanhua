"""Extend a verified Paradigm Island build with the opening movie's subtitle track."""

import argparse
import csv
import json
import re
import shutil
import subprocess
from pathlib import Path

from build_patch import DATA, PROJECT, read_json, sha, write_json


CINEMATIC = PROJECT / "Cinematic"
MANAGED = DATA / "Managed"
GAME_ASSEMBLY = "ParadigmIsland_Data/Managed/Assembly-CSharp.dll"


def read_track():
    timeline = read_json(CINEMATIC / "timeline.json")
    if (timeline["clip"], timeline["asset_path_id"], timeline["fps"], timeline["frame_count"]) != (
        "full_cinematic_08", 159, 24, 2168,
    ):
        raise ValueError("Unexpected video source or frame rate")
    source = CINEMATIC / "paradigm-island-cinematic_text.csv"
    translated = CINEMATIC / "paradigm-island-cinematic_text_translated.csv"
    review = read_json(CINEMATIC / "review.json")
    if source.exists() and sha(source) != review["source_sha256"]:
        raise ValueError("Subtitle source differs from the reviewed version")
    if sha(translated) != review["translation_sha256"]:
        raise ValueError("Subtitle translation differs from the reviewed version")
    with translated.open(encoding="utf-8-sig", newline="") as stream:
        translations = list(csv.reader(stream, strict=True))
    if len(translations) != len(timeline["cues"]):
        raise ValueError("The subtitle timeline and translations have different lengths")
    track = []
    end = 0
    for row, (cue, text) in enumerate(zip(timeline["cues"], translations, strict=True), 1):
        start = cue["start_frame"]
        stop = cue["end_frame_exclusive"]
        if cue["row"] != row or not end <= start < stop <= timeline["frame_count"]:
            raise ValueError(f"Invalid or overlapping cue {row}")
        if len(text) != 1 or not re.search(r"[\u4e00-\u9fff]", text[0]) or len(text[0]) > 35:
            raise ValueError(f"Missing or oversized Chinese subtitle {row}")
        if any(ord(symbol) < 32 for symbol in text[0]):
            raise ValueError(f"Subtitle {row} must fit on a single line")
        track.append((start, stop, text[0]))
        end = stop
    return track


def compile_helper(scratch, track):
    generated = scratch / "CinematicSubtitles.g.cs"
    lines = [
        "internal static partial class ParadigmCinematicSubtitles",
        "{",
        "    private static string FindSubtitle(long frame)",
        "    {",
    ]
    for start, end, text in track:
        literal = json.dumps(text, ensure_ascii=True)
        lines.extend([f"        if (frame >= {start} && frame < {end})", f"            return {literal};"])
    generated.write_text("\n".join([*lines, "        return null;", "    }", "}", ""]), encoding="utf-8")
    sdks = subprocess.check_output(["dotnet", "--list-sdks"], text=True)
    choices = re.findall(r"^(\d+(?:\.\d+)+) \[([^\n]+)\]", sdks, re.MULTILINE)
    if not choices:
        raise FileNotFoundError("A .NET SDK is required to compile the Unity subtitle helper")
    version, directory = max(choices, key=lambda sdk: tuple(map(int, sdk[0].split("."))))
    compiler = Path(directory) / version / "Roslyn/bincore/csc.dll"
    libraries = (
        "mscorlib.dll", "netstandard.dll", "UnityEngine.CoreModule.dll", "UnityEngine.IMGUIModule.dll",
        "UnityEngine.TextRenderingModule.dll", "UnityEngine.VideoModule.dll", "Unity.TextMeshPro.dll",
    )
    helper = scratch / "SubtitleHelper.dll"
    subprocess.run([
        "dotnet", str(compiler), "/nologo", "/noconfig", "/nostdlib+", "/target:library",
        "/deterministic+", "/optimize+", f"/out:{helper}",
        *(f"/reference:{MANAGED / library}" for library in libraries),
        str(PROJECT / "Tools/CinematicSubtitles.cs"), str(generated),
    ], check=True)
    return helper


def build(base, out):
    track = read_track()
    manifest = read_json(base / "build-manifest.json")
    if manifest.get("probe") is not False or manifest.get("steam_build") != "21259010":
        raise ValueError("The tested Windows Steam build 21259010 is required")
    files = manifest["files"]
    if sum(row["relative_path"] == GAME_ASSEMBLY for row in files) != 1:
        raise ValueError("The original patch must include exactly one game assembly")
    for row in files:
        path = (base / row["relative_path"]).resolve()
        if not path.is_relative_to(base) or sha(path) != row["target_sha256"]:
            raise ValueError(f"Original patch target hash mismatch: {path}")
    out.mkdir(parents=True)
    scratch = out / "cinematic-build"
    scratch.mkdir()
    helper = compile_helper(scratch, track)
    for row in files:
        relative = row["relative_path"]
        stage = out / relative
        stage.parent.mkdir(parents=True, exist_ok=True)
        if relative == GAME_ASSEMBLY:
            subprocess.run([
                "pwsh", "-NoProfile", "-File", str(PROJECT / "Tools/merge_cinematic_subtitles.ps1"),
                "-Assembly", str(base / relative), "-Helper", str(helper), "-Output", str(stage),
            ], check=True)
            row["previous_target_sha256"] = row["target_sha256"]
            row["target_sha256"] = sha(stage)
        else:
            shutil.copyfile(base / relative, stage)
    manifest["cinematic_subtitles"] = {"clip": "full_cinematic_08", "cues": len(track)}
    write_json(out / "build-manifest.json", manifest)
    print(f"Staged {len(files)} files, including {len(track)} timed opening subtitles")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    build(options.base.resolve(), options.out.resolve())

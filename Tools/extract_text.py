"""Extract displayed Unity strings into the project's occurrence-based CSV."""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import UnityPy
from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator


PROJECT = Path(__file__).resolve().parents[1]
GAME = PROJECT / "Game"
DATA = GAME / "ParadigmIsland_Data"
sys.path.insert(0, str(PROJECT.parents[1] / "Tools/localization"))
from workflow_resource_occurrences import export_occurrences


VISIBLE_FIELDS = {
    "Text": ("m_Text",),
    "TextMeshPro": ("m_text",),
    "TextMeshProUGUI": ("m_text",),
    "Item": ("itemName", "infoText", "edibleText", "uniqueButtonName"),
    "QuestItem": ("itemName", "infoText", "edibleText", "uniqueButtonName"),
    "BubbleSpawner": ("content",),
    "InventoryDropDownManager": ("displayName",),
    "PassiveSkillChecker": ("successText", "failureText"),
    "SkillHandler": ("skillDescription",),
    "SkillsIconScript": ("skillDescription",),
    "Usable": ("overrideName", "overrideUseMessage"),
}
DIALOGUE_TAG = (
    r"(?i)\[(?:a|f|auto|nosubtitle|/?em\d+|pic[ac]?=\w+|"
    r"(?:var|autocase)=[^\]\r\n]*|position[ =]\d+|panel=\d+|lua\([^\]\r\n]*\))\]"
)
DIRECTIVES = re.compile(DIALOGUE_TAG + r"|<[^<>\r\n]+>")
UI_TEMPLATES = {"New Text", "Option A", "NPC Name", "PC Name", "Subtitle Text"}


def resource_name(obj, bundles):
    asset = obj.assets_file
    if isinstance(asset.parent, UnityPy.Environment):
        return asset.name
    bundle_path = bundles[asset.parent.name]
    return f"{bundle_path}/{asset.name}"


def fields(entry):
    return {field["title"]: field["value"] for field in entry["fields"]}


def dialogue_rows(database):
    actors = {str(actor["id"]): fields(actor) for actor in database["actors"]}
    for actor in database["actors"]:
        values = fields(actor)
        name = values.get("Display Name") or values.get("Name", "")
        yield f"actor/{actor['id']}/Display Name", name, "Actor names", name, "", "speaker name"
        for index, field in enumerate(actor["fields"]):
            if field["title"] == "Info":
                yield f"actor/{actor['id']}/{index}/Info", field["value"], "Actor names", name, "", "actor bio"
    for quest in database["items"]:
        values = fields(quest)
        name = values.get("Display Name") or values.get("Name", "")
        for index, field in enumerate(quest["fields"]):
            title = field["title"]
            if title in ("Description", "Success Description", "Failure Description") or re.fullmatch(
                r"Entry \d+", title.strip()
            ):
                yield f"quest/{quest['id']}/{index}/{title}", field["value"], "Quest log", "", name, title
        yield f"quest/{quest['id']}/Display Name", name, "Quest log", "", name, "quest title"
    for conversation in database["conversations"]:
        scene = fields(conversation).get("Title", "")
        for entry in conversation["dialogueEntries"]:
            values = fields(entry)
            actor = actors.get(values.get("Actor"), {})
            speaker = actor.get("Display Name") or actor.get("Name", "")
            for title in ("Dialogue Text", "Menu Text"):
                key = f"conversation/{conversation['id']}/{entry['id']}/{title}"
                yield key, values.get(title, ""), "Dialogue", speaker, scene, title


def extraction_rows(env, bundles):
    scripts = {}
    for obj in env.objects:
        if obj.type.name == "TextAsset":
            asset = obj.read()
            if asset.m_Name == "LoadingTexts":
                base = f"{resource_name(obj, bundles)}#{obj.path_id}"
                for index, line in enumerate(asset.m_Script.splitlines()):
                    yield f"{base}/line/{index}", line, "Loading screens", "", "", "loading tip"
            continue
        if obj.type.name != "MonoBehaviour" or obj.byte_size <= 32:
            continue
        head = obj.parse_monobehaviour_head()
        pointer = head.m_Script
        if not pointer.m_PathID:
            continue
        cache_key = (obj.assets_file, pointer.m_FileID, pointer.m_PathID)
        if cache_key not in scripts:
            script = pointer.read()
            scripts[cache_key] = script.m_AssemblyName, script.m_ClassName
        assembly, class_name = scripts[cache_key]
        if assembly not in ("Assembly-CSharp", "Assembly-CSharp-firstpass", "UnityEngine.UI", "Unity.TextMeshPro"):
            continue
        if class_name != "DialogueDatabase" and class_name not in VISIBLE_FIELDS:
            continue
        value = obj.read_typetree()
        base = f"{resource_name(obj, bundles)}#{obj.path_id}"
        if class_name == "DialogueDatabase":
            for key, source, group, speaker, scene, text_type in dialogue_rows(value):
                yield f"{base}/{key}", source, group, speaker, scene, text_type
            continue
        group = "Inventory" if class_name in ("Item", "QuestItem") else "Interface"
        label = value.get("m_Name") or ""
        game_object = head.m_GameObject
        if not label and game_object.m_PathID:
            label = game_object.read().m_Name
        scene = f"{obj.assets_file.name} · {label}" if label else obj.assets_file.name
        for field in VISIBLE_FIELDS[class_name]:
            source = value.get(field, "")
            if obj.assets_file.name == "resources.assets" and class_name in ("Text", "TextMeshProUGUI"):
                # This build's Resources text components belong to the render debug panel.
                continue
            if isinstance(source, str) and source.strip() not in UI_TEMPLATES:
                yield f"{base}/{class_name}/{field}", source, group, "", scene, field


def main():
    env = UnityPy.Environment(path=str(DATA.resolve()))
    bundles = sorted(DATA.glob("StreamingAssets/**/*.bundle"))
    sources = [
        *sorted(DATA.glob("*.assets")),
        *sorted(path for path in DATA.glob("level*") if not path.suffix),
        *bundles,
    ]
    for source in sources:
        env.load_file(str(source.resolve()))
    generator = TypeTreeGenerator("2022.3.25f1")
    generator.load_local_game(str(GAME))
    env.typetree_generator = generator

    rows, context = [], {}
    bundle_paths = {path.name: path.relative_to(DATA).as_posix() for path in bundles}
    def add(resource, source, group, speaker, scene, text_type, note=""):
        if isinstance(source, str) and any(char.isalpha() for char in DIRECTIVES.sub("", source)):
            rows.append({"resource": resource, "source": source})
            context[str(len(rows))] = dict(group=group, speaker=speaker, scene=scene, text_type=text_type)
            if note:
                context[str(len(rows))]["note"] = note

    for row in extraction_rows(env, bundle_paths):
        add(*row)
    managed = subprocess.check_output(
        ["pwsh", "-NoProfile", "-File", str(PROJECT / "Tools/extract_managed.ps1")], encoding="utf-8"
    )
    for row in json.loads(managed):
        add(row["resource"], row["source"], "Managed interface", "", row["scene"], "runtime text", row["note"])
    output = PROJECT / "paradigm-island_text.csv"
    count = export_occurrences(rows, output, output.with_suffix(".mapping.json"))
    with output.with_suffix(".context.json").open("x", encoding="utf-8") as handle:
        json.dump(context, handle, ensure_ascii=False, indent=2)
    print(f"{count} occurrences", dict(Counter(row["group"] for row in context.values())))


if __name__ == "__main__":
    main()

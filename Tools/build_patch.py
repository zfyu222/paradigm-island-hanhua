"""Build and verify a staged patch for Steam build 21259010."""

import argparse
import base64
import hashlib
import io
import json
import re
import subprocess
import sys
import zlib
from collections import defaultdict
from pathlib import Path

import UnityPy
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image
from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator
from UnityPy.streams import EndianBinaryReader

from extract_text import DATA, GAME, PROJECT
from workflow_resource_occurrences import ResourceResolver, sha


sys.path.insert(0, str(PROJECT.parents[1] / "Tools/image_text"))
from core import pixel_hash


FONT_SOURCE = PROJECT.parents[1] / "Tools/Fonts/NotoSC/NotoSansSC-variable.ttf"
PREFIX = "paradigm-island"
CATALOG = "StreamingAssets/aa/catalog.json"
ASSEMBLY = "Managed/Assembly-CSharp.dll"
TMP_FALLBACK = {"m_FileID": 0, "m_PathID": 1230}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bundle_crc(bundle, path):
    reader = EndianBinaryReader(str(path))
    if reader.read_string_to_null() != "UnityFS":
        raise ValueError(f"Unsupported bundle format at {path}")
    reader.read_u_int()
    reader.read_string_to_null()
    reader.read_string_to_null()
    _, unpacked = bundle.read_fs(reader)
    return zlib.crc32(unpacked.bytes)


def patch_catalog(path, expected_crc, target_crc, patched_bundle):
    catalog = read_json(path)
    extra = base64.b64decode(catalog["m_ExtraDataString"], validate=True)
    if not extra or extra[0] != 7:
        raise ValueError("Unexpected Addressables metadata record")
    # The only serialized extra-data object begins at offset zero.
    cursor = 1
    for _ in range(2):
        cursor += 1 + extra[cursor]
    size = int.from_bytes(extra[cursor:cursor + 4], "little")
    if cursor + 4 + size != len(extra):
        raise ValueError("Expected a single bundle option record")
    options = json.loads(extra[cursor + 4:].decode("utf-16-le"))
    if options["m_Crc"] != expected_crc or not any(
        entry.endswith(patched_bundle.name) for entry in catalog["m_InternalIds"]
    ):
        raise ValueError("Catalog does not match the source bundle")
    options.update(m_Crc=target_crc, m_BundleSize=patched_bundle.stat().st_size)
    encoded = json.dumps(options, separators=(",", ":")).encode("utf-16-le")
    catalog["m_ExtraDataString"] = base64.b64encode(
        extra[:cursor] + len(encoded).to_bytes(4, "little") + encoded
    ).decode("ascii")
    return catalog


def open_assets(root, relative_files):
    env = UnityPy.Environment(path=str(root.resolve()))
    generator = TypeTreeGenerator("2022.3.25f1")
    generator.load_local_game(str(GAME))
    env.typetree_generator = generator
    containers = {}
    for relative in dict.fromkeys(["globalgamemanagers.assets", *relative_files]):
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError(f"Outside game data: {relative}")
        containers[relative] = env.load_file(str(path))
    return env, containers


def select_member(serialized, member):
    return serialized.files[member] if member else serialized


def resolve_asset(container_name):
    folder, separator, member = container_name.partition(".bundle/")
    if separator:
        return folder + ".bundle", member
    return container_name, ""


def entry_with_id(entries, entry_id):
    return next(entry for entry in entries if entry["id"] == int(entry_id))


def display_field(entry, title):
    matches = [field for field in entry["fields"] if field["title"] == title]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous field {entry['id']}/{title}")
    return matches[0] if matches else None


def update_tree(tree, key, translate):
    parts = key.split("/")
    group, entry_id, *field_path = parts
    if group == "conversation":
        conversation = entry_with_id(tree["conversations"], entry_id)
        entry = entry_with_id(conversation["dialogueEntries"], field_path[0])
        field = display_field(entry, field_path[1])
        field["value"] = translate(field["value"])
    elif group in ("actor", "quest"):
        entry = entry_with_id(tree["actors" if group == "actor" else "items"], entry_id)
        if field_path == ["Display Name"]:
            current = display_field(entry, "Display Name")
            source = (current and current["value"]) or display_field(entry, "Name")["value"]
            target = translate(source)
            if target != source:
                if current:
                    current["value"] = target
                else:
                    entry["fields"].append(dict(title="Display Name", value=target, type=0, typeString=""))
        else:
            index, title = field_path
            field = entry["fields"][int(index)]
            if field["title"] != title:
                raise ValueError(f"Dialogue field changed at {key}")
            field["value"] = translate(field["value"])
    else:
        if field_path:
            raise ValueError(f"Unrecognized resource field {key}")
        tree[entry_id] = translate(tree[entry_id])


def patch_loading(obj, rows, resolver):
    asset = obj.read()
    lines = re.split(r"(\r\n|\r|\n)", asset.m_Script)
    for resource, field in rows:
        term, ordinal = field.split("/")
        if term != "line":
            raise ValueError(f"Invalid loading text locator: {resource}")
        index = 2 * int(ordinal)
        target = resolver.resolve(resource, lines[index])
        if "\n" in target or "\r" in target:
            raise ValueError(f"Loading tip cannot span multiple lines: {resource}")
        lines[index] = target
    asset.m_Script = "".join(lines)
    asset.save()


def patch_font(resource, targets):
    font = resource.objects[160]
    tree = font.read_typetree()
    if tree["m_Name"] != "LiberationSans":
        raise ValueError("Unexpected source font")
    with TTFont(FONT_SOURCE) as source:
        with instantiateVariableFont(source, {"wght": 400}, inplace=False) as static:
            cmap = static.getBestCmap()
            missing = {
                c for target in targets for c in target
                if ord(c) >= 0x3000 and c.isalpha() and ord(c) not in cmap
            }
            if missing:
                raise ValueError("Chinese fallback has missing glyphs: " + "".join(sorted(missing)))
            buffer = io.BytesIO()
            static.save(buffer)
    tree["m_FontData"] = list(buffer.getvalue())
    tree["m_FontNames"] = ["Noto Sans SC"]
    font.save_typetree(tree)

    fallback = resource.objects[1230]
    tree = fallback.read_typetree()
    if tree["m_SourceFontFile"] != {"m_FileID": 0, "m_PathID": 160} or tree["m_AtlasPopulationMode"] != 1:
        raise ValueError("Unexpected TMP dynamic fallback")
    tree["m_IsMultiAtlasTexturesEnabled"] = 1
    fallback.save_typetree(tree)

    settings = resource.objects[1234]
    tree = settings.read_typetree()
    if tree["m_Name"] != "TMP Settings":
        raise ValueError("Unexpected TMP project settings")
    if TMP_FALLBACK not in tree["m_fallbackFontAssets"]:
        tree["m_fallbackFontAssets"].append(TMP_FALLBACK)
        settings.save_typetree(tree)


def legacy_fallback(asset):
    reference = next(
        number for number, external in enumerate(asset.externals, 1)
        if external.path == "resources.assets"
    )
    return {"m_FileID": reference, "m_PathID": 160}


def patch_legacy_fonts(asset):
    ids = {520: "Feijoada-Regular", 521: "Bazinga-Regular", 522: "OCRAEXT", 523: "Whiz Bang Roman"}
    fallback = legacy_fallback(asset)
    for path_id, name in ids.items():
        obj = asset.objects[path_id]
        tree = obj.read_typetree()
        if obj.type.name != "Font" or tree["m_Name"] != name:
            raise ValueError(f"Legacy font identity changed at {path_id}")
        if fallback not in tree["m_FallbackFonts"]:
            tree["m_FallbackFonts"].append(fallback)
        obj.save_typetree(tree)
    return ids.keys()


def verify_records(source, staged, changed_data):
    if source.keys() != staged.keys():
        raise ValueError("Serialized object table changed")
    for path_id, obj in staged.items():
        if path_id in changed_data:
            expected = changed_data[path_id]
        else:
            expected = digest(source[path_id].get_raw_data())
        if expected != digest(obj.get_raw_data()):
            raise ValueError(f"Serialized object {path_id} failed round-trip verification")


def approved_texture_files(image_manifest):
    data = read_json(image_manifest)
    if data.get("mode") != "texture" or data.get("visual_review", {}).get("status") != "static_pass":
        raise ValueError("A visually approved texture manifest is required")
    sources_by_image = {}
    for entry in data.get("entries", []):
        source_key = entry["image_id"]
        sources = entry["sources"]
        if not sources or sources_by_image.setdefault(source_key, sources) != sources:
            raise ValueError(f"Inconsistent source bindings for {source_key}")
    files = []
    seen = set()
    for row in data["files"]:
        key = row["image_id"]
        sources = row.get("sources", sources_by_image.get(key))
        if (key in seen or not sources or
                (key in sources_by_image and sources != sources_by_image[key])):
            raise ValueError(f"Missing or contradictory source bindings for {key}")
        files.append(dict(row, sources=sources))
        seen.add(key)
    if not files or set(sources_by_image) - seen:
        raise ValueError("Some approved texture entries have no corresponding file")
    return files


def write_texture_image(texture, image):
    from UnityPy.export.Texture2DConverter import image_to_texture2d

    target_format = texture.m_TextureFormat
    mip_count = texture.m_MipCount
    requested_levels = max(1, mip_count or 1)
    texture.set_image(image, target_format=target_format, mipmap_count=requested_levels)
    if texture.m_TextureFormat != target_format:
        raise ValueError(f"Cannot preserve texture format for {texture.m_Name}")

    # UnityPy 1.25.4 omits mip levels below 4 px. The platform encoder
    # pads those levels to a full block when the texture is compressed.
    levels_written = max(1, texture.m_MipCount or 1)
    if levels_written < requested_levels:
        data = bytearray(texture.image_data)
        for level in range(levels_written, requested_levels):
            size = (max(1, image.width >> level), max(1, image.height >> level))
            mip = image.resize(size, Image.Resampling.BICUBIC)
            encoded, actual_format = image_to_texture2d(mip, target_format)
            if actual_format != target_format:
                raise ValueError(f"Cannot preserve mip format for {texture.m_Name}")
            data.extend(encoded)
        texture.image_data = bytes(data)
        texture.m_CompleteImageSize = len(data)
        texture.m_MipCount = mip_count
        if texture.m_MipMap is not None:
            texture.m_MipMap = requested_levels > 1


def patch_images(image_manifest, files, containers, changed):
    texture_paths = {}
    for row in files:
        image_path = (image_manifest.parent / row["path"]).resolve()
        if not image_path.is_relative_to(image_manifest.parent.resolve()) or sha(image_path) != row["sha256"]:
            raise ValueError(f"Texture file changed: {row['path']}")
        with Image.open(image_path) as loaded:
            image = loaded.convert("RGBA")
        for item in row["sources"]:
            origin = item["provenance"]
            asset_name = origin["asset_file"]
            bundle = origin["container"]
            relative = f"StreamingAssets/aa/StandaloneWindows64/{bundle}" if bundle else asset_name
            member = asset_name if bundle else ""
            key = relative, member, origin["path_id"]
            if key in texture_paths:
                raise ValueError(f"Duplicate texture binding {key}")
            texture_paths[key] = image_path
            obj = select_member(containers[relative], member).objects[origin["path_id"]]
            texture = obj.read()
            if obj.type.name != "Texture2D" or texture.m_Name != origin["texture_name"] or (
                texture.m_Width, texture.m_Height
            ) != image.size:
                raise ValueError(f"Original texture identity changed: {key}")
            if pixel_hash(texture.image.convert("RGBA")) != row["image_id"]:
                raise ValueError(f"Original texture pixels changed: {key}")
            write_texture_image(texture, image)
            texture.save()
            changed[relative, member].add(obj.path_id)
    return len(texture_paths)


def build(out, translated, image_manifest=None, stage_probe=False):
    source = PROJECT / f"{PREFIX}_text.csv"
    resolver = ResourceResolver(source, translated, mapping_path=source.with_suffix(".mapping.json"))
    targets = defaultdict(list)
    managed = []
    for resource, index in resolver.mapping.items():
        name, locator = resource.split("#", 1)
        if name == ASSEMBLY:
            managed.append(dict(site=locator, source=resolver.sources[index],
                                target=resolver.resolve(resource, resolver.sources[index])))
        else:
            location, member = resolve_asset(name)
            path_id, field = locator.split("/", 1)
            targets[location, member, int(path_id)].append((resource, field))
    relative_files = {name for name, _, _ in targets}
    image_files = approved_texture_files(image_manifest) if image_manifest else []
    if image_manifest:
        for row in image_files:
            for item in row["sources"]:
                origin = item["provenance"]
                relative_files.add(
                    f"StreamingAssets/aa/StandaloneWindows64/{origin['container']}"
                    if origin["container"] else origin["asset_file"]
                )
    env, containers = open_assets(DATA, sorted(relative_files))
    if image_manifest:
        for stream in sorted(DATA.glob("*.resS")):
            env.register_cab(stream.name, EndianBinaryReader(str(stream)))
    changed = defaultdict(set)
    for (name, member, path_id), rows in targets.items():
        obj = select_member(containers[name], member).objects[path_id]
        if obj.type.name == "TextAsset":
            patch_loading(obj, rows, resolver)
        else:
            tree = obj.read_typetree()
            for resource, field in rows:
                update_tree(tree, field, lambda original: resolver.resolve(resource, original))
                if field == "Text/m_Text":
                    font_data = tree["m_FontData"]
                    font = font_data["m_Font"]
                    if font["m_PathID"] == 10102:
                        font_data["m_Font"] = legacy_fallback(obj.assets_file)
            obj.save_typetree(tree)
        changed[name, member].add(path_id)
    resolver.finish()

    patch_font(containers["resources.assets"], resolver.targets)
    changed["resources.assets", ""].update({160, 1230, 1234})
    changed["sharedassets1.assets", ""].update(patch_legacy_fonts(containers["sharedassets1.assets"]))
    texture_count = patch_images(image_manifest, image_files, containers, changed) if image_manifest else 0

    out.mkdir(parents=True, exist_ok=False)
    changed_files = set(name for name, _ in changed)
    expected = {}
    for name in sorted(changed_files):
        file = containers[name]
        target = out / DATA.name / name
        target.parent.mkdir(parents=True, exist_ok=True)
        for (relative, member), ids in changed.items():
            if relative == name:
                objects = select_member(file, member).objects
                expected[name, member] = {pid: digest(objects[pid].data) for pid in ids}
        is_bundle = name.endswith(".bundle")
        target.write_bytes(file.save(packer="original") if is_bundle else file.save())
        reopened = UnityPy.load(str(target)).file
        if is_bundle:
            catalog = patch_catalog(DATA / CATALOG, bundle_crc(file, DATA / name), bundle_crc(reopened, target), target)
            write_json(out / DATA.name / CATALOG, catalog)
            if file.files.keys() != reopened.files.keys():
                raise ValueError("Addressables bundle member table changed")
            for key, original in file.files.items():
                if hasattr(original, "objects"):
                    verify_records(original.objects, reopened.files[key].objects, expected.get((name, key), {}))
                elif original.bytes != reopened.files[key].bytes:
                    raise ValueError(f"Original bundle sidecar {key} changed")
        else:
            verify_records(file.objects, reopened.objects, expected[name, ""])

    managed_file = out / "managed-input.json"
    write_json(managed_file, managed)
    managed_output = out / DATA.name / ASSEMBLY
    managed_output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["pwsh", "-NoProfile", "-File", str(PROJECT / "Tools/extract_managed.ps1"),
                    "-Changes", str(managed_file), "-Output", str(managed_output)], check=True)
    managed_file.unlink()
    outputs = sorted(path for path in (out / DATA.name).rglob("*") if path.is_file())
    write_json(out / "build-manifest.json", {
        "steam_build": "21259010",
        "probe": stage_probe,
        "texts": len(resolver.mapping),
        "textures": texture_count,
        "files": [
            {"relative_path": path.relative_to(out).as_posix(),
             "source_sha256": sha(GAME / path.relative_to(out)), "target_sha256": sha(path)}
            for path in outputs
        ],
    })
    print(f"Verified {len(outputs)} staged game files, {len(resolver.mapping)} text positions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--image-manifest", required=True, type=Path)
    args = parser.parse_args()
    translation = PROJECT / f"{PREFIX}_text_translated.csv"
    report = read_json(PROJECT / "TranslateFiles/reports/final_validation.json")
    if report.get("status") != "passed" or report.get("translation_sha256") != sha(translation):
        raise SystemExit("A validated final translation is required")
    build(args.out.resolve(), translation, args.image_manifest.resolve())

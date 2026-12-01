"""Export Unity texture images with file and PathID provenance."""

import json
import re
from itertools import chain
from pathlib import Path

import UnityPy
from UnityPy.streams import EndianBinaryReader


PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "Game/ParadigmIsland_Data"
WORK = PROJECT / "ImageText"


def main():
    sources = [
        *sorted(DATA.glob("*.assets")),
        *sorted(path for path in DATA.glob("level*") if not path.suffix),
    ]
    env = UnityPy.Environment(path=str(DATA.resolve()))
    for source in sources:
        env.load_file(str(source.resolve()))
    for stream in sorted(DATA.glob("*.resS")):
        env.register_cab(stream.name, EndianBinaryReader(str(stream)))
    bundles = sorted(DATA.glob("StreamingAssets/**/*.bundle"))
    bundle_envs = [UnityPy.load(str(bundle.resolve())) for bundle in bundles]
    assets = WORK / "textures"
    assets.mkdir(parents=True, exist_ok=True)
    manifest = WORK / "provenance.json"
    existing = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    provenance, errors, empty_atlases = {}, [], []
    for obj in chain(env.objects, *(bundle_env.objects for bundle_env in bundle_envs)):
        if obj.type.name != "Texture2D":
            continue
        reader = obj.assets_file
        container = "" if isinstance(reader.parent, UnityPy.Environment) else reader.parent.name
        identity = dict(asset_file=reader.name, container=container, path_id=obj.path_id)
        try:
            texture = obj.read()
            if texture.m_Width == texture.m_Height == 0 and (
                texture.m_Name == "Font Texture" or texture.m_Name.endswith("SDF Atlas")
            ):
                empty_atlases.append(identity)
                continue
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", texture.m_Name).strip("._")[:96]
            filename = f"{reader.name}__{obj.path_id}__{name}.png"
            metadata = dict(identity, texture_name=texture.m_Name)
            target = assets / filename
            if not (existing.get(filename) == metadata and target.is_file()):
                temporary = target.with_suffix(".tmp")
                texture.image.save(temporary, format="PNG", compress_level=1)
                temporary.replace(target)
            provenance[filename] = metadata
        except Exception as exc:
            errors.append(dict(identity, error=str(exc)))
    for name, contents in (("provenance.json", provenance), ("export-report.json", {
        "exported": len(provenance),
        "empty_atlases": empty_atlases,
        "errors": errors,
    })):
        (WORK / name).write_text(json.dumps(contents, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Exported {len(provenance)} textures, {len(errors)} decode failures")


if __name__ == "__main__":
    main()

"""Prepare the second cleanup pass from the inspected source and observed defects."""
import copy
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
PATCH = PROJECT / "ImagePatch"
QA = PATCH / "cleanup-qa-v1"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def rect(box):
    return tuple(math.floor(v) if i < 2 else math.ceil(v) for i, v in enumerate(box))


def attach_mask(directory, number, image_id, rgba, entries, recipe, style):
    height, width = rgba.shape[:2]
    full = np.zeros((height, width), dtype=np.uint8)
    for entry in entries:
        x1, y1, x2, y2 = rect(entry["box"])
        crop = rgba[y1:y2, x1:x2].astype(np.int16)
        red, green, blue, alpha = np.moveaxis(crop, -1, 0)
        value = np.maximum.reduce([red, green, blue])
        yy, xx = np.indices(red.shape)
        u = xx / max(1, red.shape[1] - 1)
        v = yy / max(1, red.shape[0] - 1)
        luminance = (red * 3 + green * 6 + blue) / 10
        if recipe == "gold_logo":
            selected = (red > 65) & (red - green > 8) & (red - blue > 36)
        elif recipe == "doll":
            body = (green > 88) & (green > 1.15 * blue) & (green > 1.05 * red) & (red < 224)
            selected = body | nearby_dark(body, luminance, 85, 7)
        elif recipe == "baby":
            body = (red > 142) & (green > 108) & (blue < 131) & (red > 1.07 * blue)
            if number != 56:
                body &= (v > .37 - .44 * u) & (v < 1.23 - .43 * u) & (u > .055)
            selected = body | nearby_dark(body, luminance, 86, 8)
        elif recipe == "light_on_dark":
            selected = luminance > 68
        elif recipe == "dark_on_light":
            selected = luminance < 149
        elif recipe == "dark_on_yellow":
            selected = (luminance < 136) & (red < 169)
        elif recipe == "gray_on_white":
            selected = (luminance < 232) & (luminance > 85)
        elif recipe == "red_on_metal":
            selected = (red > 55) & (red - green > 25) & (red - blue > 18)
        elif recipe == "outlined_on_yellow":
            selected = ((value < 135) | ((blue > 121) & (red > 171) & (green > 157)))
        elif recipe == "outlined_on_red":
            selected = (value < 120) | ((green > 131) & (blue > 94))
        elif recipe == "gold_on_dark":
            selected = (red > 112) & (green > 73) & (red - blue > 30) & (green > 1.17 * blue)
        elif recipe == "gold_on_neutral":
            selected = (red > 126) & (green > 113) & (red - blue > 15)
        elif recipe == "side_label":
            selected = luminance > 130
        else:
            raise ValueError(recipe)
        selected &= alpha > 25
        local = selected.astype(np.uint8) * 255
        full[y1:y2, x1:x2] = np.maximum(full[y1:y2, x1:x2], local)
    path = directory / f"{number:02}-{image_id[:12]}.png"
    Image.fromarray(full).save(path)
    return dict(style, clear_transparent_bg=False, erase_mask=str(path),
                erase_mask_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def nearby_dark(body, luminance, threshold, radius):
    neighbourhood = cv2.dilate(body.astype(np.uint8), np.ones((radius * 2 + 1, radius * 2 + 1), np.uint8))
    return (neighbourhood > 0) & (luminance < threshold)


def main():
    snapshot = read_json(QA / "snapshot.json")
    original_seed = read_json(PATCH / "staged-input-v1/IMAGE_PATCH_MANIFEST.json")
    confirmed = read_json(QA / "visual-findings-v1.json")
    revised = copy.deepcopy(original_seed)
    entries = {}
    for entry in revised["entries"]:
        entries.setdefault(entry["image_id"], []).append(entry)
    out = PATCH / "staged-input-v2"
    out.mkdir()
    masks = out / "masks"
    masks.mkdir()
    scoped_styles = {}
    selected_ids = []
    geometry = []
    selected_boxes = {
        9: {141: [1010, 227, 1179, 315]},
        31: {68: [1311, 56, 1820, 115]},
        40: {34: [174, 101, 1471, 414]},
        48: {69: [1272, 178, 1525, 346]},
        65: {104: [145, 484, 1055, 700]},
        67: {34: [143, 147, 1454, 424]},
        70: {103: [201, 484, 1000, 700]},
    }
    crops = {
        2: ("dark_on_yellow", {"inpaint":"grain","erase_padding":3}),
        5: ("outlined_on_yellow", {"inpaint":"grain","erase_padding":2}),
        6: ("outlined_on_yellow", {"inpaint":"grain","erase_padding":2}),
        9: ("dark_on_yellow", {"inpaint":"grain","erase_padding":1}),
        10: ("side_label", {"inpaint":"grain","erase_padding":2}),
        11: ("doll", {"inpaint":"grain","erase_padding":2}),
        15: ("doll", {"inpaint":"grain","erase_padding":2}),
        24: ("red_on_metal", {"inpaint":"grain","erase_padding":2}),
        25: ("gold_logo", {"inpaint":"flat","flat_rgba":[10,8,6],"erase_padding":4}),
        26: ("doll", {"inpaint":"grain","erase_padding":2}),
        28: ("baby", {"inpaint":"grain","erase_padding":2}),
        30: ("gold_on_neutral", {"inpaint":"grain","erase_padding":3}),
        34: ("baby", {"inpaint":"grain","erase_padding":2}),
        37: ("gold_logo", {"inpaint":"flat","flat_rgba":[10,8,6],"erase_padding":4}),
        39: ("light_on_dark", {"inpaint":"grain","erase_padding":1}),
        40: ("light_on_dark", {"inpaint":"grain","erase_padding":1}),
        42: ("gray_on_white", {"inpaint":"flat","flat_rgba":[255,255,255],"erase_padding":1}),
        48: ("gold_on_neutral", {"inpaint":"grain","erase_padding":1}),
        51: ("baby", {"inpaint":"grain","erase_padding":2}),
        53: ("outlined_on_yellow", {"inpaint":"grain","erase_padding":1}),
        56: ("baby", {"inpaint":"grain","erase_padding":2}),
        58: ("baby", {"inpaint":"grain","erase_padding":2}),
        61: ("gold_on_dark", {"inpaint":"grain","erase_padding":2}),
        64: ("gold_on_neutral", {"inpaint":"grain","erase_padding":3}),
        66: ("gold_on_dark", {"inpaint":"grain","erase_padding":1,"inpaint_margin":8}),
        67: ("dark_on_light", {"inpaint":"grain","erase_padding":1}),
        74: ("outlined_on_yellow", {"inpaint":"grain","erase_padding":1}),
        79: ("outlined_on_red", {"inpaint":"grain","erase_padding":1}),
    }
    special = {
        4: {"ink":"dark","inpaint":"lama","erase_outline":False,"erase_padding":1},
        7: {"ink":"dark","erase_outline":False,"erase_padding":1},
        8: {"erase_inks":[[116,109,117],[76,55,123],[33,91,89]],"ink_tolerance":38,"inpaint":"grain","erase_outline":False,"erase_padding":2},
        12: {"ink":"light","ink_tolerance":22,"inpaint":"grain","erase_outline":False,"erase_padding":1,"inpaint_margin":6},
        14: {"clear_transparent_bg":True},
        16: {"ink":"light","ink_tolerance":28,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        17: {"ink":"dark","ink_tolerance":54,"inpaint":"grain","erase_outline":False,"erase_padding":2},
        18: {"ink":"light","ink_tolerance":46,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        20: {"ink":"dark","ink_tolerance":40,"inpaint":"grain","erase_outline":False,"erase_padding":1,
             "rows":{str(i):{"erase_inks":["dark","light"],"ink_tolerance":32,"erase_padding":1} for i in (21,25,28)}},
        21: {"ink":"dark","ink_tolerance":40,"inpaint":"lama","erase_outline":False,"erase_padding":2},
        27: {"ink":"dark","ink_tolerance":48,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        29: {"ink":"dark","ink_tolerance":49,"inpaint":"flat","erase_outline":False,"erase_padding":1,
             "rows":{"61":{"ink":"light","ink_tolerance":60,"flat_rgba":[31,25,7],"erase_padding":1}}},
        31: {"ink":"dark","ink_tolerance":55,"inpaint":"grain","erase_outline":False,"erase_padding":2},
        35: {"erase_inks":[[242,177,72],[141,38,15],[190,86,33]],"ink_tolerance":39,"inpaint":"lama","erase_outline":False,"erase_padding":1},
        36: {"ink":"dark","ink_tolerance":52,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        38: {"ink":"dark","ink_tolerance":24,"inpaint":"lama","clear_transparent_bg":False,"erase_outline":False,"erase_padding":1},
        43: {"ink":"dark","ink_tolerance":44,"inpaint":"grain","erase_outline":False,"erase_padding":1,
             "rows":{str(i):{"erase_inks":["dark","light"],"ink_tolerance":34,"erase_padding":1} for i in (21,25,28)} | {"35":{"ink":"light","ink_tolerance":44}}},
        44: {"ink":"light","ink_tolerance":32,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        49: {"ink":"dark","ink_tolerance":25,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        52: {"ink":"dark","ink_tolerance":24,"inpaint":"lama","clear_transparent_bg":False,"erase_outline":False,"erase_padding":1},
        54: {"erase_inks":[[116,109,117],[76,55,123],[33,91,89]],"ink_tolerance":38,"inpaint":"grain","erase_outline":False,"erase_padding":2},
        59: {"ink":"dark","ink_tolerance":44,"inpaint":"grain","erase_outline":False,"erase_padding":1,
             "rows":{str(i):{"erase_inks":["dark","light"],"ink_tolerance":34,"erase_padding":1} for i in (19,20,21,25,28)}},
        60: {"ink":[92,67,53],"ink_tolerance":38,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        63: {"ink":"dark","ink_tolerance":38,"inpaint":"grain","erase_outline":False,"erase_padding":1,
             "rows":{str(i):{"ink":"light","ink_tolerance":50,"erase_padding":1} for i in (39,40,50)}},
        65: {"clear_transparent_bg":True},
        69: {"clear_transparent_bg":True},
        70: {"clear_transparent_bg":True},
        71: {"ink":"light","ink_tolerance":29,"inpaint":"grain","erase_outline":False,"erase_padding":2},
        72: {"ink":"dark","ink_tolerance":60,"inpaint":"flat","erase_outline":False,"erase_padding":1},
        76: {"ink":"dark","ink_tolerance":52,"inpaint":"grain","erase_outline":False,"erase_padding":1},
        78: {"erase_inks":["dark","light"],"ink_tolerance":27,"inpaint":"grain","erase_outline":False,"erase_padding":1},
    }
    numbers = {int(n) for group in ("options","damage","detail") for n in confirmed[group]}
    # Neither a metal coin's central device nor its narrow outer rim is in the text mask.
    for number in (46, 77):
        original = snapshot["images"][number - 1]
        image_id = original["image_id"]
        with Image.open(original["source"]) as im:
            size = im.size
            raw = np.array(im.convert("RGBA"), dtype=np.int16)
        yy, xx = np.indices(raw.shape[:2])
        radius = np.hypot(xx - size[0]/2, yy - size[1]/2)
        # Gold highlights and the original outer circular keyline stay intact.
        selected = (radius > 328) & (radius < 423) & (raw[:,:,0] < 172) & (raw[:,:,1] < 131)
        path = masks / f"{number:02}-{image_id[:12]}.png"
        Image.fromarray(selected.astype(np.uint8) * 255).save(path)
        special[number] = {"erase_mask":str(path),"erase_mask_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                           "clear_transparent_bg":False,"inpaint":"grain","erase_padding":1}
    assert numbers == set(crops) | set(special), (numbers - set(crops) - set(special))
    for number in sorted(numbers):
        original = snapshot["images"][number - 1]
        image_id = original["image_id"]
        targets = entries[image_id]
        for target in targets:
            box = selected_boxes.get(number, {}).get(target["csv_row"])
            if box:
                assert len(targets) == 1 or sum(e["csv_row"] == target["csv_row"] for e in targets) == 1
                geometry.append({"id":image_id,"row":target["csv_row"],"original":target["box"],"revised":box,
                                 "reason":"Selected after comparing source, failed cleanup, and adjacent printed features."})
                target["box"] = box
        if number in crops:
            recipe, style = crops[number]
            with Image.open(original["source"]) as im:
                rgba = np.array(im.convert("RGBA"))
            scoped_styles[image_id] = attach_mask(masks, number, image_id, rgba, targets, recipe, style)
        else:
            scoped_styles[image_id] = special[number]
        selected_ids.append(image_id)
    revised["status"] = "staged_cleanup_revision_only"
    revised["geometry_review"] = geometry
    revised["entries"] = [entry for entry in revised["entries"] if entry["image_id"] in selected_ids]
    write_json(out / "IMAGE_PATCH_MANIFEST.json", revised)
    write_json(out / "styles.json", scoped_styles)
    print(json.dumps(selected_ids))


if __name__ == "__main__":
    main()

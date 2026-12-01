"""Prepare tighter masks for the remaining high-value Paradigm Island textures."""
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from prepare_texture_cleanup import PATCH, QA, rect, read_json, write_json


def dilate(mask, radius):
    width = radius * 2 + 1
    return cv2.dilate(mask.astype(np.uint8), np.ones((width, width), np.uint8)) > 0


def image_mask(src, entries, number):
    image = np.zeros(src.shape[:2], np.uint8)
    for entry in entries:
        x1, y1, x2, y2 = rect(entry["box"])
        red, green, blue, alpha = np.moveaxis(src[y1:y2,x1:x2].astype(np.int16), -1, 0)
        high = np.maximum.reduce([red,green,blue])
        low = np.minimum.reduce([red,green,blue])
        light = (red*3 + green*6 + blue)/10
        if number in (25,37):
            selected = (red > 4) & (red >= green) & (red-blue > 2)
        elif number in (14,40):
            selected = light > 68
        elif number in (9,67):
            selected = light < 95
        elif number in (17,31):
            selected = (green < 175) & (red < 202)
        elif number == 12:
            selected = (red > 124) & (green > 87) & (blue > 69)
        elif number in (16,44,66):
            if entry["csv_row"] in (7,148):
                selected = (red > 49) & (green > 43) & (red-blue > 19) & (green-blue > 16)
            elif entry["csv_row"] == 63:
                selected = (red > 97) & (red-green > 21) & (blue-green > 4)
            else:
                selected = light > 85
        elif number in (30,48,64):
            cream = (red > 146) & (green > 112) & (red-blue > 16)
            selected = cream | (dilate(cream, 6 if number != 48 else 2)
                                & (red > 72) & (red-green > 11) & (red-blue > 22))
        elif number in (59,63,74,78):
            if entry["csv_row"] in (19,20,39,40,50):
                selected = (light > 75) & (low > 34)
            elif number in (74,78) or entry["csv_row"] in (21,25,28):
                selected = (high < 99) | ((low > 120) & (high-low < 88))
            else:
                selected = light < 146
        elif number in (20,43):
            if entry["csv_row"] == 35:
                selected = (light > 82) & (blue > 59)
            elif entry["csv_row"] in (21,25,28):
                selected = (high < 113) | ((low > 120) & (high-low < 86))
            else:
                selected = (red < 173) & (green < 144)
        elif number in (49,72,76):
            selected = light < (132 if number == 49 else 152)
        elif number == 60:
            selected = (light < 140) & (red-blue > 10)
        else:
            raise ValueError(number)
        selected &= alpha > 60
        local=image[y1:y2,x1:x2]
        local[:] = np.maximum(local, selected.astype(np.uint8)*255)
    return image


def main():
    verified=read_json(QA/'snapshot.json')
    base=read_json(PATCH/'staged-input-v1/IMAGE_PATCH_MANIFEST.json')
    refs=read_json(PATCH/'staged-input-v2/IMAGE_PATCH_MANIFEST.json')
    bound={r['image_id']:[] for r in base['entries']}
    for entry in base['entries']:
        bound[entry['image_id']].append(entry)
    chosen=[
        9,12,14,16,17,20,25,30,31,37,40,43,44,48,49,59,60,63,64,66,67,72,74,76,78,
    ]
    crops={
        9:{141:[1062,262,1145,313]},
        12:{9:[650,563,734,607]},
        14:{140:[244,140,1468,389]},
        40:{34:[174,99,1458,446]},
        48:{69:[1351,244,1499,353]},
        66:{7:[311,152,522,252]},
        67:{34:[153,139,1429,443]},
    }
    style_overrides = {
        9:{"inpaint":"flat","flat_rgba":[222,201,147]},
        14:{"inpaint":"flat","flat_rgba":[1,1,1]},
        17:{"inpaint":"grain","inpaint_margin":6},
        25:{"inpaint":"flat","flat_rgba":[0,0,0],"erase_padding":5},
        31:{"inpaint":"grain","inpaint_margin":5,"erase_padding":2},
        37:{"inpaint":"flat","flat_rgba":[0,0,0],"erase_padding":5},
        44:{"inpaint":"grain","inpaint_margin":10},
        40:{"inpaint":"grain"},
        48:{"inpaint":"lama","inpaint_margin":12},
        59:{"rows":{"19":{"inpaint":"flat","flat_rgba":[20,15,14]},"20":{"inpaint":"flat","flat_rgba":[20,15,14]}}},
        63:{"inpaint_margin":2},
        67:{"inpaint":"grain"},
        72:{"inpaint":"flat","flat_rgba":[251,251,251],"erase_padding":0},
        74:{"inpaint":"flat","flat_rgba":[255,198,76],"erase_padding":3},
        78:{"rows":{
            "16":{"inpaint":"flat","flat_rgba":[55,126,123]},
            "17":{"inpaint":"flat","flat_rgba":[199,53,51]},
            "18":{"inpaint":"flat","flat_rgba":[112,55,123]},
        }},
    }
    out=PATCH/'staged-input-v3'
    out.mkdir()
    (out/'masks').mkdir()
    entries=[];styles={};revisions=[]
    for number in chosen:
        source=verified['images'][number-1]
        key=source['image_id']
        rows=bound[key]
        if number==31:
            rows=[e for e in refs['entries'] if e['image_id']==key]
        for entry in rows:
            old=entry['box']
            new=crops.get(number,{}).get(entry['csv_row'],old)
            if new!=old:
                revisions.append(dict(image_id=key,csv_row=entry['csv_row'],original_box=old,box=new,
                                      reason='Compared the labeled crop with the original character edges.'))
            entry['box']=new
        with Image.open(source['source']) as image:
            pixels=np.array(image.convert('RGBA'))
        mask=image_mask(pixels,rows,number)
        path=out/'masks'/f'{number:02}-{key[:12]}.png'
        Image.fromarray(mask).save(path)
        styles[key]=dict(clear_transparent_bg=False,inpaint='grain',erase_padding=1,
                         erase_mask=str(path),erase_mask_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        styles[key].update(style_overrides.get(number,{}))
        entries.extend(rows)
    base.update(status='staged_cleanup_revision_only',entries=entries,geometry_review=revisions)
    write_json(out/'IMAGE_PATCH_MANIFEST.json',base)
    write_json(out/'styles.json',styles)
    print(json.dumps(list(styles)))


if __name__=='__main__':
    main()

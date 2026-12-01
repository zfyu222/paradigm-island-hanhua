"""Isolate original glyph components and keep the surrounding illustrated rules."""
import hashlib
import json

import cv2
import numpy as np
from PIL import Image

from prepare_texture_cleanup import PATCH, QA, rect, read_json, write_json


def components(mask, minimum=550, maximum_width=700):
    count, indexed, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    accepted = np.zeros(count, dtype=bool)
    for i, (x, y, width, height, area) in enumerate(stats):
        if i and minimum <= area and width < maximum_width and height >= 18:
            accepted[i] = True
    return accepted[indexed]


def main():
    snapshot = read_json(QA/'snapshot.json')
    prior = read_json(PATCH/'staged-input-v3/IMAGE_PATCH_MANIFEST.json')
    scopes = {}
    for row in prior['entries']:
        scopes.setdefault(row['image_id'], []).append(row)
    out = PATCH/'staged-input-v4'
    out.mkdir()
    (out/'masks').mkdir()
    selected = (9,16,17,20,31,40,43,59,63,67,78)
    entries, styles, geometry = [], {}, []
    for number in selected:
        visual = snapshot['images'][number-1]
        key = visual['image_id']
        rows = scopes[key]
        with Image.open(visual['source']) as image:
            source = np.array(image.convert('RGBA'), dtype=np.int16)
        mask = np.zeros(source.shape[:2], dtype=np.uint8)
        if number in (40,67):
            full = source[:,:,:3].mean(axis=2)
            words = components(((full>140) if number==40 else (full<82)) & (source[:,:,3]>190))
            # These sprites have one large enclosing component, and eight detached letter shapes.
            letter_box = [174,137,1465,440]
            old = rows[0]['box']
            rows[0]['box'] = letter_box
            geometry.append(dict(image_id=key,source_row=34,box=letter_box,prior_box=old,
                                 evidence='Separate letter component bounds and intact surrounding outline.'))
            mask = words.astype(np.uint8)*255
        flat_by_row = {}
        for record in rows:
            if number in (40,67):
                continue
            rn = record['csv_row']
            x1,y1,x2,y2 = rect(record['box'])
            rgba=source[y1:y2,x1:x2]
            red,green,blue,alpha=np.moveaxis(rgba,-1,0)
            light=(3*red+6*green+blue)/10
            high=np.maximum.reduce([red,green,blue]);low=np.minimum.reduce([red,green,blue])
            if number==9:
                selected_pixels=(light<117)&(red<140)&(red-green<25)&(green-blue<28)
                flat_by_row[str(rn)]={"inpaint":"flat","flat_rgba":[223,202,150]}
            elif number==16:
                if rn==7:
                    selected_pixels=(red>49)&(green>43)&(red-blue>19)&(green-blue>16)
                else:
                    selected_pixels=light<112
            elif number in (17,31):
                selected_pixels=(red<211)&(green<171)&(light<177)
                yellow=np.median(rgba[(red>205)&(green>165)&(red-blue>90),:3],axis=0)
                flat_by_row[str(rn)]={"inpaint":"flat","flat_rgba":[int(v) for v in yellow]}
            elif number in (20,43,59):
                if rn in (19,20,35):
                    selected_pixels=(light>58)&(low>29)
                    flat_by_row[str(rn)]={"inpaint":"flat","flat_rgba":[2,2,2]}
                elif rn in (21,25,28):
                    selected_pixels=(high<118)|((low>123)&(high-low<84))
                    yellow=np.median(rgba[(red>208)&(green>152)&(red-blue>110),:3],axis=0)
                    flat_by_row[str(rn)]={"inpaint":"flat","flat_rgba":[int(v) for v in yellow]}
                else:
                    selected_pixels=(light<142)&(red<182)
            elif number==63:
                selected_pixels=(light>75)&(low>34) if rn in (39,40,47) else light<146
            elif number==78:
                selected_pixels=(high<102)|((low>116)&(high-low<78))
                # Restrict edge changes to glyph clusters, leaving the printed tab trim.
                selected_pixels[:2]=False;selected_pixels[-2:]=False
                selected_pixels[:,:2]=False;selected_pixels[:,-2:]=False
            else:
                raise ValueError(number)
            selected_pixels &= alpha>180
            region=mask[y1:y2,x1:x2]
            region[:] = np.maximum(region,selected_pixels.astype(np.uint8)*255)
        asset=out/'masks'/f'{number:02}-{key[:12]}.png'
        Image.fromarray(mask).save(asset)
        style=dict(clear_transparent_bg=False,erase_mask=str(asset),erase_mask_sha256=hashlib.sha256(asset.read_bytes()).hexdigest(),
                   inpaint='telea' if number==78 else 'grain',erase_padding=2)
        if number in (40,67):
            style["erase_padding"]=3
        if flat_by_row:
            style["rows"]=flat_by_row
        styles[key]=style
        entries.extend(rows)
    prior.update(status='staged_cleanup_revision_only',geometry_review=geometry,entries=entries)
    write_json(out/'IMAGE_PATCH_MANIFEST.json',prior)
    write_json(out/'styles.json',styles)
    print(json.dumps(list(styles)))


if __name__=='__main__':
    main()

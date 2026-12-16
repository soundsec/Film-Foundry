"""Expose individual factory marks into their registered horizontal slots."""
from functools import lru_cache
from importlib.resources import files

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from film_foundry.contracts.edge_marks import EdgeMarkPattern, factory_edge_pattern
from film_foundry.contracts.edge_barcode import code128c_modules
from film_foundry.contracts.edge_composition import barcode_digits, barcode_occurrences, field_text
from film_foundry.contracts.exposure_glyphs import ROWS
from film_foundry.core.edge_direction import advance_stencil


@lru_cache(maxsize=2)
def _typeface(resource):
    data = files("film_foundry").joinpath("assets", resource).read_text("ascii")
    glyphs = {}
    for row in data.splitlines():
        if row.startswith("#"):
            continue
        code, width, height, bits = row.split()
        image = np.frombuffer(bytes.fromhex(bits), np.uint8).reshape(int(height), -1)
        glyphs[chr(int(code))] = np.unpackbits(image, axis=1)[:, :int(width)]
    # The factory fonts contain only letters, digits and a hyphen. The f-stop
    # and exposure time also need a visible decimal point and fraction bar.
    height = glyphs["A"].shape[0]
    dot = np.zeros((height, max(3, height // 4)), np.uint8)
    cv2.circle(dot, (dot.shape[1] // 2, round(.88 * height)), max(1, height // 16), 1, -1)
    slash = np.zeros((height, height // 2), np.uint8)
    cv2.line(slash, (1, height-1), (slash.shape[1]-2, 1), 1, max(1, height // 13))
    glyphs.update({".": dot, "/": slash})
    return glyphs


@lru_cache(maxsize=8)
def _print_font(size):
    # Pillow's bundled outline face gives the desktop and headless worker the
    # same glyphs without a system font search or a UI dependency.
    return ImageFont.load_default(size=size)


def _print_mask(label, box):
    """Rasterize the actual curves with a common cap line and a small tracking gap."""
    width, height = box
    # Approximate 4x supersampling, bounded by the available type area.
    # Cap the working raster for unusually large, user-drawn boxes.
    em = min(1024, max(48, min(height*5, round(8*width/max(1,len(label))))))
    face = _print_font(em)
    _, top, _, bottom = face.getbbox("HOS028/", anchor="ls")
    gap = em*.045
    advances = [face.getlength(ch) + gap for ch in label]
    pad = max(1, round(em*.025))
    plate = Image.new("L", (max(1, round(sum(advances)-gap))+2*pad, bottom-top+2*pad))
    pen = ImageDraw.Draw(plate)
    x = pad
    for ch, step in zip(label, advances):
        pen.text((round(x), pad-top), ch, font=face, fill=255, anchor="ls")
        x += step
    return np.asarray(plate, dtype=np.float32) * np.float32(1/255)


def _lettering(label, font, box=(256, 40)):
    if font == "print_sans":
        return _print_mask(label, box)
    if font in ("sans", "rounded"):
        glyphs = _typeface("edge_rounded.txt" if font == "rounded" else "edge_sans.txt")
        tiles = [glyphs.get(char, glyphs[" "]) for char in label]
        if font == "sans":
            return np.concatenate(tiles, axis=1)
        space = 2
    else:
        tiles = [(np.array(ROWS.get(ord(char), (0,) * 7))[:, None] >> np.arange(4, -1, -1)) & 1
                 for char in label]
        space = 1
    return np.concatenate([np.pad(tile, ((0, 0), (0, space))) for tile in tiles], axis=1)[:, :-space]


def _grid(pattern):
    return np.unpackbits(np.frombuffer(pattern.bits, np.uint8))[:pattern.width * pattern.height].reshape(pattern.height, pattern.width)


def half_plate_fields(stock, side=None):
    """A half-frame pair shares a factory plate but each picture has a data back."""
    from dataclasses import replace
    plate = stock.factory_composition
    if plate and plate.get("version") == 2 and any(
            s[0] == "field" for side in ("top", "bottom") for s in plate[side]):
        data = {key:v for key,v in (stock.frame_data or {}).items() if key != "right"}
        frames = {**({} if side == 1 else data), "right": {} if side == 0 else data}
        return replace(stock, frame_data=frames)
    return stock


def _barcode_row(slot, batch, owner, width):
    """Fit a complete symbol before any gate crop. Spare pixels extend the margins."""
    modules = code128c_modules(barcode_digits(slot, batch, owner), slot[7]["quiet"])
    bits = np.frombuffer(modules, np.uint8)
    step, extra = divmod(width, len(bits))
    if not step:
        # An undersampled preview still integrates the actual ink area.
        return cv2.resize(bits[None].astype(np.float32), (width, 1), interpolation=cv2.INTER_AREA)[0]
    row = np.zeros(width, np.float32)
    start = extra // 2
    row[start:start+step*len(bits)].reshape(-1, step)[:] = bits[:, None]
    return row


def expose_slots(dose, config, spec, label, index, top, height, *, band=None):
    if config.factory_composition.get("version")==2:
        if band is None:
            split = dose.shape[0]//2
            band = slice(0, split) if spec.side=="top" else slice(split, None)
        belt = dose[band]
        rows = len(belt)
        width=belt.shape[1]
        for slot in config.factory_composition[spec.side]:
            kind,x,y,w,h,option=slot[:6]
            structured = kind == "barcode" and len(slot) == 8
            y0,y1=(round(v*rows/1000) for v in (y,y+h))
            pair = kind == "field" and "right" in (config.frame_data or {})
            if pair:
                placements = [(x/2, index), (500+x/2, index)]
                w = w/2
            else:
                placements=barcode_occurrences(slot,index) if kind=="barcode" else [(x,index)]
            for left,owner in placements:
                x0,x1=(round(v*width/1000) for v in (left,left+w))
                if structured:
                    x1 = x0 + round(w*width/1000)
                xa,xb=max(0,x0),min(width,x1)
                if xb<=xa or y1<=y0:
                    continue
                dw, dh = x1-x0, y1-y0
                if structured and "length_mm" in slot[7]:
                    from .barcode_layout import metric_tracks
                    tracks = metric_tracks(slot, config, owner, width, x0, x1)
                    if tracks is None:
                        continue
                    if spec.flip:
                        tracks = tracks[::-1, ::-1]
                    region = belt[y0:y1, xa:xb]
                    tracks = tracks[:, xa-x0:xb-x0]
                    if len(tracks) == 1:
                        np.maximum(region, tracks, out=region)
                    else:
                        mid = dh//2
                        np.maximum(region[:mid], tracks[0], out=region[:mid])
                        np.maximum(region[dh-mid:], tracks[1], out=region[dh-mid:])
                        if dh%2:
                            np.maximum(region[mid], .5*(tracks[0]+tracks[1]), out=region[mid])
                    continue
                if structured:
                    row = _barcode_row(slot, config.factory_batch, owner, dw)
                    if spec.flip:
                        row = row[::-1]
                    region = belt[y0:y1, xa:xb]
                    np.maximum(region, row[xa-x0:xb-x0], out=region)
                    continue
                mask=component_mask(kind,option,config,label,owner,right=pair and left>=500,box=(dw,dh))
                if mask is None:
                    continue
                if spec.flip:mask=mask[::-1,::-1]
                tx, ty = x0, y0
                if config.factory_composition["font"] == "print_sans" and kind in ("text", "number", "field"):
                    scale = min(dw/mask.shape[1], dh/mask.shape[0])
                    dw, dh = max(1,round(mask.shape[1]*scale)), max(1,round(mask.shape[0]*scale))
                    tx += (x1-x0-dw)//2
                    ty += (y1-y0-dh)//2
                stamp=cv2.resize(mask.astype(np.float32,copy=False),(dw,dh),interpolation=cv2.INTER_AREA)
                xa, xb = max(0,tx), min(width,tx+dw)
                if xa < xb:
                    region=belt[ty:ty+dh,xa:xb]
                    np.maximum(region,stamp[:,xa-tx:xb-tx],out=region)
        return
    if height <= 0:
        return
    width = dose.shape[1]
    for kind, start, end in config.factory_composition[spec.side]:
        left, right = round(start * width / 100), round(end * width / 100)
        span = right - left
        if span <= 0:
            continue
        if kind == "barcode":
            if config.factory_barcode == "none":
                continue
            mask = _grid(factory_edge_pattern("FF", config.factory_batch, index, "text_code",
                                               config.factory_barcode, "bottom", config.factory_barcode_seed))
        elif kind == "direction":
            if config.advance_marker_style == "none":
                continue
            style = "arrow" if config.advance_marker_style == "legacy" else config.advance_marker_style
            mask = advance_stencil(None, style, config.advance_direction, 64, 64)
        elif kind == "text" and spec.pattern_code:
            mask = _grid(EdgeMarkPattern.decode(spec.pattern_code))
        else:
            if kind == "number" and config.frame_number is None:
                continue
            mask = _lettering(label if kind == "text" else str(config.frame_number), config.factory_composition["font"])
        if spec.flip:
            mask = mask[::-1, ::-1]
        if kind == "barcode":
            w, h = span, height
        else:
            scale = min(span / mask.shape[1], height / mask.shape[0])
            w, h = max(1, round(mask.shape[1] * scale)), max(1, round(mask.shape[0] * scale))
        y = top + (height - h) // 2
        dose[y:y+h, left:left+w] = cv2.resize(mask.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)


def component_mask(kind,option,config,label,index,*,right=False,box=(256,40)):
    if kind=="barcode":
        return _grid(factory_edge_pattern("FF",config.factory_batch,index,"text_code",option,"bottom",config.factory_barcode_seed))
    if kind=="direction":
        return advance_stencil(None,option,config.advance_direction,64,64)
    if kind=="stencil":
        return _grid(EdgeMarkPattern.decode(option))
    font=config.factory_composition["font"]
    if kind=="field":
        value = field_text(config, option, right=right)
        return _lettering(value, font, box) if value else None
    if kind=="text":
        return _lettering(option or label,font,box)
    if config.frame_number is None:
        return None
    number=max(0,config.frame_number-1) if option=="previous_A_arrow" else config.frame_number
    digits=_lettering(str(number)+("A" if "A" in option else ""),font,box)
    if "arrow" not in option:
        return digits
    arrow=advance_stencil(None,"arrow",config.advance_direction,64,64)
    line=cv2.resize(arrow,(digits.shape[1],max(4,digits.shape[0]//2)),interpolation=cv2.INTER_AREA)
    return np.vstack((digits,np.zeros((1,digits.shape[1])),line))

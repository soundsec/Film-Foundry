"""Registered factory plate. Slot limits are percentages of one frame pitch."""
from math import isfinite

KINDS = ("text", "number", "direction", "barcode")
DEFAULT_PLATE = {
    "font": "grid",
    "top": [["text", 4, 76]],
    "bottom": [["barcode", 4, 68], ["number", 78, 89], ["direction", 92, 99]],
}


def normalize_composition(value):
    if value is None:
        return None
    if isinstance(value, dict) and value.get('version') == 2:
        return _normalize_free(value)
    if not isinstance(value, dict) or set(value) != {"font", "top", "bottom"}:
        raise ValueError("Expected font, top and bottom in factory_composition")
    if value["font"] not in ("grid", "sans", "rounded"):
        raise ValueError("Unknown factory lettering font")
    plate = {"font": value["font"]}
    for side in ("top", "bottom"):
        slots = value[side]
        if not isinstance(slots, (list, tuple)) or len(slots) > len(KINDS):
            raise ValueError("Invalid factory plate slots")
        row = []
        seen = set()
        for item in slots:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                raise ValueError("Expected [kind, start, end] on factory plate")
            kind, start, end = item
            if kind not in KINDS or kind in seen:
                raise ValueError("Unknown or duplicate factory mark")
            if any(type(v) not in (int, float) or not isfinite(v) for v in (start, end)) or not 0 <= start < end <= 100:
                raise ValueError("Factory mark must fit inside 0–100%")
            seen.add(kind)
            row.append([kind, start, end])
        row.sort(key=lambda slot: slot[1])
        if any(a[2] > b[1] for a, b in zip(row, row[1:])):
            raise ValueError("Factory mark slots overlap")
        plate[side] = row
    return plate

# Free plates use integer design coordinates: one pitch and one rebate are each 1000 units.
FREE_KINDS = (*KINDS, "stencil", "field")
EXIF_FIELDS = ("aperture", "shutter", "focal_length", "iso")
PRINT_FIELDS = (*EXIF_FIELDS, "film_size")
BAR_STYLES = ("blocks","staggered_blocks","paired_blocks","code128c","legacy")
BAR_SOURCES = ("batch_frame", "batch", "frame", "custom")
SYMBOLS = ("arrow","double_arrow","chevron","triangle","outline_triangle","outline_pentagon")
NUMBERS = ("plain","arrow","A","A_arrow","previous_A_arrow")


def normalize_film_size(value):
    """User-declared image dimensions for lettering, independent of the optical gate."""
    if value is None:
        return None
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(type(v) not in (float, int) or not .001 <= v <= 10000 for v in value)):
        raise ValueError("底片宽高需要 0.001–10000 mm / Invalid film dimensions in mm")
    return tuple(map(float, value))


def normalize_frame_data(value):
    """Only scalar exposure data is retained. A native diptych may have two sources."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Invalid frame exposure metadata")
    def exposure(values):
        if not isinstance(values, dict) or any(
                key not in EXIF_FIELDS or type(v) not in (float, int) or not 1e-10 <= v <= 1e9
                for key, v in values.items()):
            raise ValueError("Invalid frame exposure metadata")
        return {key: float(v) for key, v in values.items()}
    data = exposure({k: v for k, v in value.items() if k != "right"})
    if "right" in value:
        data["right"] = exposure(value["right"])
    return data or None


def field_text(border, key, *, right=False):
    """A missing capture field leaves an empty slot, with no adjacent text reflow."""
    if key == "film_size":
        if not border.film_size_mm:
            return ""
        width, height = border.film_size_mm
        return f"{width:g}X{height:g}MM"
    data = border.frame_data or {}
    value = (data.get("right", {}) if right else data).get(key)
    if not value:
        return ""
    if key == "shutter":
        reciprocal = 1. / value
        if value < 1 and abs(reciprocal-round(reciprocal)) < .0001:
            return f"1/{round(reciprocal)}S"
        return f"{value:.6g}S".upper()
    if key == "aperture":
        return f"F/{value:g}".upper()
    if key == "focal_length":
        return f"{value:g}MM".upper()
    return f"ISO {value:g}".upper()

def barcode_digits(slot, batch, owner):
    """Resolve only after locating the stamp on the roll, including split stamps."""
    options = slot[7] if len(slot) == 8 else {"source": "batch_frame"}
    source = options["source"]
    if source == "custom":
        return options["digits"]
    if source == "frame":
        return f"{owner or 0:04d}"
    if source == "batch":
        return f"{batch:04d}"
    return f"{batch:04d}{owner or 0:04d}"


def _barcode_options(value, style):
    from .edge_barcode import code128c_symbols, quiet_zone
    if not isinstance(value, dict):
        raise ValueError("Expected barcode settings")
    metric = {}
    if "length_mm" in value or "module_mm" in value:
        for key, low, high in (("length_mm", .1, 100.), ("module_mm", .01, 1.)):
            n = value.get(key)
            if type(n) not in (int, float) or not low <= n <= high:
                raise ValueError(f"Invalid barcode {key}")
            metric[key] = float(n)
    if style in ("blocks", "staggered_blocks", "paired_blocks") and metric and value.keys() == metric.keys():
        return metric
    if style != "code128c":
        raise ValueError("Only numeric codes and regular tracks support print settings")
    if value.get("source") not in BAR_SOURCES:
        raise ValueError("Unknown barcode source")
    options = {"source": value["source"], "quiet": quiet_zone(value.get("quiet")), **metric}
    if value["source"] == "custom":
        code128c_symbols(value.get("digits"))
        options["digits"] = value["digits"]
    if value.keys() - options.keys():
        raise ValueError("Unexpected barcode parameter")
    return options


def _normalize_free(value):
    from .edge_marks import EdgeMarkPattern
    if set(value) != {"version","font","top","bottom"} or value["font"] not in ("print_sans","sans","rounded","grid"):
        raise ValueError("Invalid plate header")
    plate = {"version":2, "font":value["font"]}
    for side in ("top","bottom"):
        slots = value[side]
        if not isinstance(slots,list) or len(slots)>40:
            raise ValueError("Each edge supports up to 40 components")
        plate[side]=[]
        for item in slots:
            if not isinstance(item,(list,tuple)) or len(item) not in (6,7,8):
                raise ValueError("Invalid component")
            kind,x,y,w,h,option=item[:6]
            repeat=list(item[6:])
            if repeat and (kind!="barcode" or type(repeat[0]) is not int or not 125<=repeat[0]<=16000):
                raise ValueError("Barcode pitch must be between 0.125 and 16 factory frames")
            if len(repeat)==2:
                repeat[1]=_barcode_options(repeat[1], option)
            if (kind not in FREE_KINDS or not isinstance(option,str) or
                any(type(v) is not int for v in (x,y,w,h)) or
                not (0<=x<x+w<=1000 and 0<=y<y+h<=1000)):
                raise ValueError("Invalid plate coordinates")
            if kind=="stencil":
                option=EdgeMarkPattern.decode(option).encode()
            elif kind=="text":
                if len(option)>32 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ " for c in option):
                    raise ValueError("Use up to 32 English letters or spaces")
            elif option not in {"number":NUMBERS,"barcode":BAR_STYLES,"direction":SYMBOLS,"field":PRINT_FIELDS}[kind]:
                raise ValueError("Unknown component style")
            plate[side].append([kind,x,y,w,h,option,*repeat])
    return plate


def barcode_occurrences(slot, frame, start=0, end=1000):
    """Local starts and payload owners of stamps intersecting this strip window."""
    period = slot[6] if len(slot)>=7 else 1000
    origin = ((1 if frame is None else frame)-1)*1000
    x, width = slot[1], slot[3]
    first = (origin+start-x-width)//period+1
    last = (origin+end-1-x)//period
    for repetition in range(first,last+1):
        absolute = x+repetition*period
        owner = None if frame is None else max(0,min(9999,1+absolute//1000))
        yield absolute-origin, owner


def reference_plates():
    from copy import deepcopy
    narrow={"version":2,"font":"print_sans",
            "top":[["number",65,50,90,235,"plain"],["text",340,45,510,240,""]],
            "bottom":[["number",30,680,100,285,"A_arrow"],["barcode",155,745,320,220,"blocks"],
                      ["number",525,720,75,230,"plain"],["barcode",625,745,340,220,"blocks"]]}
    tall=deepcopy(narrow)
    tall["bottom"][0][5]="previous_A_arrow"
    for slot in tall["bottom"]:
        if slot[0]=="barcode":slot[2],slot[4]=535,430
    sparse=deepcopy(narrow)
    sparse["top"].reverse()
    sparse["top"][0][1]=40
    sparse["top"][1][1]=775
    sparse["bottom"]=[["barcode",45,770,555,190,"code128c",1000,{"source":"batch_frame","quiet":10}],
                      ["number",765,680,125,285,"arrow"]]
    # The bottom reserve fits both one full gate and two half-gate dimension stamps.
    camera = {"version":2,"font":"print_sans",
              "top":[["field",30,42,135,242,"aperture"],["field",195,42,205,242,"shutter"],
                     ["field",435,42,180,242,"focal_length"],["field",655,42,301,242,"iso"]],
              "bottom":[["text",25,710,295,245,""],["number",545,710,75,245,"plain"],
                        ["field",665,710,300,245,"film_size"]]}
    numbered = {"version": 2, "font": "print_sans",
                "top": [["text", 148, 52, 704, 232, ""]],
                "bottom": [["barcode", 0, 682, 464, 266, "code128c", 1000, {"source":"batch","quiet":10}],
                           ["number", 465, 692, 70, 246, "plain"],
                           ["barcode", 536, 682, 464, 266, "code128c", 1000, {"source":"frame","quiet":10}]]}
    return [narrow,tall,sparse,camera,numbered]


def plate_code(plate):
    import json
    return "FFPL2:"+json.dumps(normalize_composition(plate),separators=(",",":"))


def read_plate(code):
    import json
    code=code.strip()
    if len(code)>120000 or not code.startswith("FFPL2:"):
        raise ValueError("Expected FFPL2 plate code")
    value=json.loads(code[6:])
    if not isinstance(value,dict) or value.get("version")!=2:
        raise ValueError("Expected a free plate")
    return normalize_composition(value)

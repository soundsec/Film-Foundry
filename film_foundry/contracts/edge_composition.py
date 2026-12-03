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
FREE_KINDS = (*KINDS, "stencil")
BAR_STYLES = ("blocks","staggered_blocks","paired_blocks","code128c","legacy")
SYMBOLS = ("arrow","double_arrow","chevron","triangle","outline_triangle","outline_pentagon")
NUMBERS = ("plain","arrow","A","A_arrow","previous_A_arrow")

def _normalize_free(value):
    from .edge_marks import EdgeMarkPattern
    if set(value) != {"version","font","top","bottom"} or value["font"] not in ("sans","rounded","grid"):
        raise ValueError("Invalid plate header")
    plate = {"version":2, "font":value["font"]}
    for side in ("top","bottom"):
        slots = value[side]
        if not isinstance(slots,list) or len(slots)>40:
            raise ValueError("Each edge supports up to 40 components")
        plate[side]=[]
        for item in slots:
            if not isinstance(item,(list,tuple)) or len(item) not in (6,7):
                raise ValueError("Invalid component")
            kind,x,y,w,h,option=item[:6]
            repeat=item[6:]
            if repeat and (kind!="barcode" or type(repeat[0]) is not int or not 125<=repeat[0]<=16000):
                raise ValueError("Barcode pitch must be between 0.125 and 16 factory frames")
            if (kind not in FREE_KINDS or not isinstance(option,str) or
                any(type(v) is not int for v in (x,y,w,h)) or
                not (0<=x<x+w<=1000 and 0<=y<y+h<=1000)):
                raise ValueError("Invalid plate coordinates")
            if kind=="stencil":
                option=EdgeMarkPattern.decode(option).encode()
            elif kind=="text":
                if len(option)>32 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ " for c in option):
                    raise ValueError("Use up to 32 English letters or spaces")
            elif option not in {"number":NUMBERS,"barcode":BAR_STYLES,"direction":SYMBOLS}[kind]:
                raise ValueError("Unknown component style")
            plate[side].append([kind,x,y,w,h,option,*repeat])
    return plate


def barcode_occurrences(slot, frame, start=0, end=1000):
    """Local starts and payload owners of stamps intersecting this strip window."""
    period = slot[6] if len(slot)==7 else 1000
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
    narrow={"version":2,"font":"sans",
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
    sparse["bottom"]=[["barcode",45,770,555,190,"code128c"],["number",765,680,125,285,"arrow"]]
    return [narrow,tall,sparse]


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

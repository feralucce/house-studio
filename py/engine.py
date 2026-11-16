"""The house generator's engine for the website: what studio/server.py does for the house page, run in the
browser (Pyodide). Built by studio/tools/export_house_site.py - the functions in the middle are copied
from studio/server.py, so edit them there."""
import json
import math
import os
import re
from pathlib import Path

import shapely
import shapely.ops
import shapely.set_operations


# The browser's GEOS can't recover from a topology error (it stops Python outright), where a desktop one
# raises it, or doesn't hit it at all. Overlays on a fixed grid (snap-rounding) never hit one: every
# union, difference and intersection here runs on a grid of 1/100000 mm - far finer than any laser.
GRID = 1e-5


def _on_grid(fn):
    def run(*args, grid_size=None, **kw):
        return fn(*args, grid_size=GRID if grid_size is None else grid_size, **kw)
    run.__wrapped__ = fn
    return run


for _name in ("union", "union_all", "difference", "intersection", "symmetric_difference", "unary_union"):
    _fn = getattr(shapely.set_operations, _name, None)
    if _fn is not None:
        _g = _on_grid(_fn)
        setattr(shapely.set_operations, _name, _g)
        setattr(shapely, _name, _g)
def _unary(geoms, grid_size=None):
    if hasattr(geoms, "geoms"):                       # a multi-part geometry: its parts
        geoms = list(geoms.geoms)
    elif not isinstance(geoms, shapely.Geometry):
        geoms = list(geoms)
    return shapely.union_all(geoms, grid_size=grid_size)


shapely.ops.unary_union = _unary
from shapely.ops import unary_union                   # noqa: E402

from boxes.generators import hingeband
from boxes.generators.fixable import Fix
from boxes.generators.houseprofile import HouseFromProfile

UPLOADS = Path("/uploads")                           # the visitor's drawings, in the browser's memory
UPLOADS.mkdir(parents=True, exist_ok=True)
CLASSES = {"house": HouseFromProfile}


def profile_path(name: str) -> str:
    """The SVG behind a drawing's name: one the visitor loaded."""
    if not name:
        raise ValueError("load the front of your house (an SVG drawing) to begin - see How to")
    if name == "sample":                              # the basic house the site opens with
        return str(Path(__file__).with_name("samples") / "basic-house.svg")
    file = UPLOADS / Path(name).name
    if not file.is_file():
        raise ValueError(f"can't find the drawing '{name}' - load it again")
    return str(file)


def stand_path(name: str) -> str:
    if not name:
        return ""
    if name.startswith("sample:"):
        raise ValueError("load a drawing for the stand's legs (there are no samples here)")
    return profile_path(name)


def stand_params(params: dict, style: str = "stand") -> dict:
    params = dict(params)
    on = params.get(style, "none") not in ("none", False, "")
    for k in ("stand_leg", "stand_leg_b", "stand_toes"):
        if params.get(k) and (on or not params[k].startswith("sample:")):
            params[k] = stand_path(params[k])
        elif params.get(k):
            params.pop(k)                             # no stand: its sample legs aren't needed
    if on and not params.get("stand_leg"):
        raise ValueError("load a drawing for the stand's legs (there are no samples here)")
    return params


def build(gen: str, params: dict, quick: bool = False):
    params = dict(params, profile=profile_path(params.get("profile", "")))
    if params.get("extra_parts"):
        specs = json.loads(params["extra_parts"])
        for sp in specs:
            sp["name"] = sp.get("name") or Path(sp["file"]).stem
            sp["file"] = profile_path(sp["file"])
        params["extra_parts"] = json.dumps(specs)
    params = stand_params(params)
    rack = CLASSES[gen]()
    args = []
    for name, value in params.items():
        if isinstance(value, bool):
            value = int(value)
        args.append(f"--{name}={value}")
    rack.parseArgs(args)
    rack.open()
    rack.render()
    return rack, rack.close().getvalue()


def summary(box, lite=False) -> dict:
    return house_summary(box)

FIELDS = {}
FIELDS["house"] = {"profile": str, "width": float, "depth": float, "back": str, "wall_thickness": float,
                   "finger": float, "hinge_spacing": float, "hinge_cut": float, "hinge_bridge": float,
                   "roof": str, "roof_overhang": float, "eave": float, "roof_pieces": str, "ridge": str, "roof_surface": str, "shingle_row": float, "shingle_width": float, "shingle_shape": str,
                   "stand": str, "stand_leg": str, "stand_leg_b": str, "stand_leg_b_where": str, "stand_count": int,
                   "stand_height": float, "stand_rotate": float, "stand_collars": int, "stand_toes": str,
                   "stand_toe_width": float, "stand_spacing": float, "stand_plate": float,
                   "floor": str, "yard_front": float, "yard_sides": float, "yard_back": float,
                   "light_hole": float, "max_piece": float, "test_fit": str, "extra_parts": str, "porches": str, "caps": str, "towers": str,
                   "flare": float, "flare_length": float,
                   "roof_tiers": int, "tier_lap": float, "tier_thickness": float, "gable_trim": float,
                   "thickness": float, "burn": float}


def rounded(o):
    """Numbers to a hundredth of a millimetre: the previews' shapes are a third the size to send."""
    if isinstance(o, float):
        return round(o, 2)
    if isinstance(o, (list, tuple)):
        if o and isinstance(o[0], (list, tuple)) and o[0] and all(isinstance(v, (int, float)) for v in o[0]):
            try:
                import numpy as np
                return np.round(np.asarray(o, dtype=float), 2).tolist()      # a list of points, at once
            except ValueError:
                pass
        return [rounded(v) for v in o]
    if isinstance(o, dict):
        if "pts" in o and "o" in o and o.get("_ready", True) and isinstance(o["pts"], list) and o["pts"] and                 isinstance(o["pts"][0], list):
            return o                                         # a 3D piece, rounded when it was made
        return {k: rounded(v) for k, v in o.items()}
    return o


def polys(g):
    if g is None or g.is_empty:
        return []
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and not p.is_empty]


def house_summary(b: HouseFromProfile) -> dict:
    d = b.drawing()
    t, tw, D = b.thickness, b.tw(), b.depth
    x0, y0, x1, y1 = d["area"].bounds
    if b.roof == "lips":
        rb = unary_union([g for g, _, _ in b.ring()] + [d["area"]]).bounds
        x0, y0, x1, y1 = min(x0, rb[0]), y0, max(x1, rb[2]), max(y1, rb[3])
    secs = b.sections()
    pieces = b.pieces()
    key = hingeband.key_dims(tw)[3]
    extras = []
    for p in b.house_parts():
        ppieces = p.pieces()
        extras.append({
            "name": p.name, "join": p.join,
            "outline": list(p.area.exterior.coords),
            "holes": [list(q.exterior.coords) for h in p.holes for q in polys(h)],
            "z_front": p.z_front() if p.has_front else None,
            "z_back": p.z_back() if p.has_back else None,
            "ring": [{"pts": list(q.exterior.coords), "z0": z0, "z1": z1} for g, z0, z1 in p.preview() for q in polys(g)],
            "pieces": len(ppieces),
        })
        px0, py0, px1, py1 = p.area.bounds
        x0, x1, y1 = min(x0, px0), max(x1, px1), max(y1, py1)
    parts = [{"t": t, "name": "front", "count": 1, "w": x1 - x0, "h": y1 - y0 + t},
             {"t": t, "name": "back", "count": 1, "w": x1 - x0, "h": y1 - y0 + t}]
    fl = b.floor_geometry()
    floor = None
    if fl is not None:
        fx0, fy0, fx1, fy1 = fl.bounds
        parts.append({"t": t, "name": "yard" if b.floor == "yard" else "floor", "count": 1,
                      "w": fx1 - fx0, "h": fy1 - fy0})
        bx0, bx1 = b.base()
        floor = {"x0": fx0, "x1": fx1, "z0": fy0, "z1": fy1, "hole": b.light_hole,
                 "cx": (bx0 + bx1) / 2, "cz": t + D / 2}
    st = b.stepped()
    for k in st:
        for j, shape in enumerate(b.stepped_pieces(k)):
            bx = shape.bounds
            parts.append({"t": b.tier_t(), "name": f"roof {k + 1} board {j + 1}", "count": 1,
                          "w": bx[2] - bx[0], "h": bx[3] - bx[1]})
    trim = b.gable_trim_shape()
    if trim is not None:
        bx = trim.bounds
        parts.append({"t": t, "name": "gable trim", "count": 2, "w": bx[2] - bx[0], "h": bx[3] - bx[1]})
    for i, (k, a, c, kl, kr) in enumerate(pieces):
        if k in st:
            continue
        kind = "flat" if secs[k]["straight"] else "hinge"
        what = "roof" if secs[k]["role"] == "out" else "wall"
        tabs = 0
        if fl is not None:
            tabs += t if (k == 0 and a == 0) else 0
            tabs += t if (k == len(secs) - 1 and c >= secs[k]["path"].length - 1e-6) else 0
        h = D + 2 * t + (2 * b.roof_overhang if secs[k]["role"] == "out" else 0)
        parts.append({"t": tw, "name": f"{what} {i + 1} ({kind})", "count": 1,
                      "w": c - a + (key if kr else 0) + tabs, "h": h})
    for pr in list(b.house_porches()) + list(b.house_caps()) + list(b.house_towers()):
        for piece in pr.build()["pieces"]:
            bx = piece.shape.bounds
            parts.append({"t": piece.t, "name": piece.name, "count": 1, "w": bx[2] - bx[0], "h": bx[3] - bx[1]})
    if b.house_stand() is not None:
        for piece in b.house_stand().pieces():
            bx = piece.shape.bounds
            parts.append({"t": piece.t, "name": piece.name, "count": 1, "w": bx[2] - bx[0], "h": bx[3] - bx[1]})
    for p in b.house_parts():
        px0, py0, px1, py1 = p.area.bounds
        if p.has_front:
            parts.append({"t": t, "name": p.name if p.join == "parapet" else f"{p.name} front", "count": 1,
                          "w": px1 - px0, "h": py1 - py0 + t})
        if p.has_back:
            parts.append({"t": t, "name": f"{p.name} back", "count": 1, "w": px1 - px0, "h": py1 - py0 + t})
        for k, a, c, kl, kr in p.pieces():
            sec = p.sections()[k]
            what = "roof" if sec["role"] == "out" else "wall"
            parts.append({"t": tw, "name": f"{p.name} {what} ({'flat' if sec['straight'] else 'hinge'})",
                          "count": 1, "w": c - a + (key if kr else 0),
                          "h": p.D + 2 * t + (2 * b.roof_overhang if sec["role"] == "out" else 0)})
    return {
        "width": x1 - x0, "height": y1 - y0, "depth": D + 2 * t, "inside": D, "thickness": t, "wall_t": tw,
        "outline": list(polys(b.front_shape())[0].exterior.coords),
        "holes": [list(p.exterior.coords) for h in d["holes"] for p in polys(h)],
        "engrave": d["engrave"], "cut_lines": d["cut_lines"],
        "ring": [{"pts": list(p.exterior.coords), "z0": z0, "z1": z1} for g, z0, z1 in b.ring() for p in polys(g)],
        "sections": [{"pts": list(sc["path"].coords), "flat": sc["straight"], "roof": sc["role"] == "out"} for sc in secs],
        "floor": floor, "back_same": b.back == "same", "pieces": len(pieces), "parts": parts,
        "extras": extras,
        "porches": [pr.preview() for pr in b.house_porches()] + [c.preview() for c in b.house_caps()]
                   + [tr.preview() for tr in b.house_towers()]
                   + ([b.house_stand().preview()] if b.house_stand() is not None else []),
        "part_names": [p.name for p in b.house_parts()] + [tr.name for tr in b.house_towers()],
        "x0": x0,
    }


def error_info(e) -> dict:
    out = {"ok": False, "error": str(e) or e.__class__.__name__}
    if not isinstance(e, (Fix, ValueError, SystemExit)):
        # a fault in the generator rather than a setting out of range: where it happened, for fixing it
        import traceback
        out["trace"] = "".join(traceback.format_exception(type(e), e, e.__traceback__)[-4:])[-1500:]
    if isinstance(e, Fix):
        out["fix"] = {"param": e.param, "way": e.way, "value": e.value}
    return out


def _same(a, b) -> bool:
    """The same complaint (numbers in it aside)?"""
    strip = lambda e: re.sub(r"[-+]?\d+(\.\d+)?", "#", str(e))
    return a is not None and b is not None and strip(a) == strip(b)


def default_of(gen: str, name: str):
    rack = CLASSES[gen]()
    for a in rack.argparser._actions:
        if a.dest == name:
            return a.default
    return None


def search(gen: str, params: dict, name: str, way: int, err, budget: int = 16, strict: bool = True):
    """The value of `name` nearest its current one, going `way`, that builds (strict) or at least gets past
    this error: (value, the error it then gives or None, builds used), or (None, None, used)."""
    kind = FIELDS[gen].get(name)
    if kind not in (int, float):
        return None, None, 0
    v0 = params.get(name)
    if v0 is None:
        v0 = default_of(gen, name)
    if v0 is None:
        return None, None, 0
    v0 = float(v0)
    unit = 1.0 if kind is int else 0.5
    used = 0

    def probe(v):
        nonlocal used
        used += 1
        e = attempt(gen, dict(params, **{name: int(round(v)) if kind is int else round(v, 2)}))
        good = e is None or (not strict and not _same(e, err))
        return good, e

    step = max(unit, abs(v0) * 0.05)
    bad, good, good_err = v0, None, None
    for k in range(12):
        v = v0 + way * step * (2 ** k)
        if way < 0 and v0 >= 0 and v < 0:
            v = 0.0
        ok, e = probe(v)
        if ok:
            good, good_err = v, e
            break
        bad = v
        if used >= budget or (way < 0 and v <= 0):
            return None, None, used
    if good is None:
        return None, None, used
    # narrow down between the last value that failed and the first that worked
    while abs(good - bad) > unit and used < budget:
        mid = (good + bad) / 2
        ok, e = probe(mid)
        if ok:
            good, good_err = mid, e
        else:
            bad = mid
    # a tidy number on the working side
    q = 1.0 if kind is int else 0.5
    tidy = (math.ceil(good / q) if way > 0 else math.floor(good / q)) * q
    if tidy != good and abs(tidy - v0) <= abs(good - v0) + q:
        ok, e = probe(tidy)
        if ok:
            good, good_err = tidy, e
    value = int(round(good)) if kind is int else round(good, 2)
    return value, (str(good_err) if good_err is not None else None), used


def nearest(gen: str, params: dict, name: str, ways, err, strict: bool = True):
    """The nearest working value of `name` over the given directions: (value, next error) or None."""
    best = None
    for w in ways:
        value, nxt, _ = search(gen, params, name, w, err, strict=strict)
        if value is None:
            continue
        v0 = float(params.get(name, default_of(gen, name)) or 0)
        d = abs(value - v0)
        if best is None or d < best[2]:
            best = (value, nxt, d)
    return best


def autocorrect(gen: str, params: dict, name=None, way=None) -> dict:
    """The smallest change to one setting that lets it build: the setting just changed (back the nearer
    way), else the one the error names, else whichever single number setting needs the least change."""
    err = attempt(gen, params)
    if err is None:
        return {"ok": True, "builds": True}
    tries = []
    if name and FIELDS[gen].get(name) in (int, float):
        tries.append((name, [way] if way else [1, -1]))
    if isinstance(err, Fix) and err.param != name:
        if err.value is not None:
            if attempt(gen, dict(params, **{err.param: err.value})) is None:
                return {"ok": True, "param": err.param, "value": err.value, "next": None}
        tries.append((err.param, [err.way]))
    for n, ways in tries:
        hit = nearest(gen, params, n, ways, err)
        if hit:
            return {"ok": True, "param": n, "value": hit[0], "next": None}
    # nothing named works alone: any single number setting, a little each way first
    numeric = [n for n, k in FIELDS[gen].items() if k in (int, float) and n in params
               and n not in ("max_piece", "burn", "thickness", "bed_w", "bed_h", "reference")
               and n not in [t[0] for t in tries]]
    found, used = [], 0
    for n in numeric:
        if used > 120:
            break
        v0 = float(params[n])
        for w, factors in ((1, (0.3, 1.0, 3.0)), (-1, (0.3, 0.7))):
            for fac in factors:
                trial = v0 + w * max(1.0, abs(v0) * fac)
                if w < 0 and v0 >= 0 and trial < 0:
                    trial = 0.0
                used += 1
                if attempt(gen, dict(params, **{n: int(round(trial)) if FIELDS[gen][n] is int else round(trial, 2)})) is None:
                    found.append((n, w))
                    break
    best = None
    for n, w in found[:4]:
        hit = nearest(gen, params, n, [w], err)
        if hit:
            change = hit[2] / max(abs(float(params[n])), 1.0)
            if best is None or change < best[2]:
                best = (n, hit[0], change)
    if best:
        return {"ok": True, "param": best[0], "value": best[1], "next": None}
    # last resort: get past this error at least, the way it names
    if isinstance(err, Fix):
        hit = nearest(gen, params, err.param, [err.way], err, strict=False)
        if hit:
            return {"ok": True, "param": err.param, "value": hit[0], "next": hit[1]}
    return {"ok": False, "error": "no single setting change fixes this - it needs a different choice"}


def attempt(gen: str, params: dict):
    """Build it: None when it builds, else the error."""
    try:
        rack, _ = build(gen, params)
        summary(rack)
        return None
    except (Exception, SystemExit) as e:
        return e


from urllib.parse import parse_qs


def read_params(qs: str) -> dict:
    # blanks kept: an empty text field means empty, not "use the default"
    query = parse_qs(qs, keep_blank_values=True)
    params = {}
    for name, kind in FIELDS["house"].items():
        if name not in query:
            continue
        raw = query[name][0]
        if raw == "" and kind is not str:
            continue
        if kind is bool:
            params[name] = raw in ("1", "true", "on")
        elif kind is str:
            params[name] = raw
        else:
            params[name] = kind(float(raw)) if kind is int else float(raw)
    return params


def _stem(rack, qs):
    q = parse_qs(qs)
    cfg = re.sub(r'[\\/:*?"<>|]+', "_", q.get("config_name", [""])[0].strip())[:80].strip(" .")
    if cfg and getattr(rack, "test_fit", None) != "only":
        return cfg
    return f"house-{Path(rack.profile).stem}-{rack.width:g}mm-{rack.thickness:g}mm"


def handle(path: str, qs: str, body: str = "") -> str:
    """One of the studio's /api/ calls, answered here: JSON text."""
    try:
        if path == "/api/upload":
            if not body or len(body) > 5_000_000:
                raise ValueError("the file must be an SVG under 5 MB")
            if "<svg" not in body[:20000]:
                raise ValueError("that doesn't look like an SVG file")
            raw = parse_qs(qs).get("name", ["drawing.svg"])[0]
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(raw).stem)[:60] or "drawing"
            (UPLOADS / f"{stem}.svg").write_text(body, encoding="utf-8")
            return json.dumps({"ok": True, "name": f"{stem}.svg"})
        if path == "/api/render":
            rack, svg = build("house", read_params(qs))
            return json.dumps({"ok": True, "svg": svg.decode("utf-8") if isinstance(svg, bytes) else svg,
                               "summary": rounded(summary(rack))})
        if path == "/api/fix":
            q = parse_qs(qs)
            name = q.get("fix_param", [None])[0]
            way = int(q.get("fix_way", ["0"])[0]) if name else None
            return json.dumps(autocorrect("house", read_params(qs), name, way))
        if path == "/api/save":
            q = parse_qs(qs)
            params = read_params(qs)
            if q.get("test_fit"):
                params["test_fit"] = q["test_fit"][0]
            rack, svg = build("house", params)
            text = svg.decode("utf-8") if isinstance(svg, bytes) else svg
            stem = _stem(rack, qs)
            sheets = None
            if getattr(rack, "test_fit", None) != "only" and q.get("bed_w") and q.get("bed_h"):
                from sheets import split
                sheets = split(text, rack.thickness, float(q["bed_w"][0]), float(q["bed_h"][0]))
            if not sheets:
                return json.dumps({"ok": True, "name": f"{stem}.svg", "files": [{"name": f"{stem}.svg", "text": text}]})
            many = {t: sum(1 for s in sheets if s[0] == t) for t, _, _, _ in sheets}
            main = f"-{rack.thickness:g}mm"
            base = stem[:-len(main)] if stem.endswith(main) else stem
            label = lambda k: (f"{k[0]}-" if k[0] else "") + f"{k[1]:g}mm"
            files = [{"name": f"{base}-{label(t)}" + (f"-sheet{n}" if many[t] > 1 else "") + ".svg", "text": s}
                     for t, n, s, _ in sheets]
            stocks = ", ".join((f"{t[0]} " if t[0] else "") + f"{t[1]:g} mm" + (f" ({many[t]} sheets)" if many[t] > 1 else "")
                               for t in many)
            return json.dumps({"ok": True, "name": files[0]["name"], "files": files,
                               "label": f"{len(files)} files - {stocks}" if len(files) > 1 else f"{files[0]['name']} (packed to fit your bed)"})
        return json.dumps({"ok": False, "error": f"unknown call {path}"})
    except (Exception, SystemExit) as e:
        return json.dumps(error_info(e))

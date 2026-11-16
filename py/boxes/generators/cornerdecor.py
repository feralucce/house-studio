#   This program is free software: you can redistribute it and/or modify
#   it under the terms of the GNU General Public License as published by
#   the Free Software Foundation, either version 3 of the License, or
#   (at your option) any later version.
#
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU General Public License for more details.
#
#   You should have received a copy of the GNU General Public License
#   along with this program.  If not, see <http://www.gnu.org/licenses/>.

"""Corner decorations from a drawing: for the inside of a doorway's corner, under a shelf, round
the outside of a corner (a bookcase's top), or over the corner of a door's trim. Three ways to build one:

- lips: held by flat mounting plates (lips) on the surfaces marked in magenta - the frame's, shelf's
  or bookcase's edges, traced from a photo. A mark along the outline's edge puts the lip between
  the decoration and that surface (the decoration trimmed back by the lip, its tabs through it); a
  mark across the inside of the outline - the decoration covering part of the corner, in front of
  it - makes the lip a flange behind the decoration, tabbed into it. Screw holes in each;
- flat: the drawing cut as it is (to lie flat on the wall, hooked over the trim's corner);
- box: a display box - the drawing is the front (its cut-outs are the windows), a plain back, a
  wall round the outline (living hinge on the curves) and dividers/shelves inside, drawn as lines.

Outline: from the drawing, or generated (triangle, curved spandrel, quarter-circle fan or square
panel) with its corner at the top left, lips on its top and left edges.

Pattern: a tile you draw (its page is the tile; its black or blue closed shapes are the openings),
laid over the outline in a grid, in offset rows, fanned out from the corner (the tile is a strip,
wrapped into wedges, ring after ring) or stretched over it once; cut into the decoration or as a
fretwork layer in front, kept clear of the border and of the drawing's own holes.

Layers: each Inkscape layer is a layer of wood, the bottom one the base (the decoration itself, or
the box's front) and each one above glued on in front of the one below. Each layer gets the outline
of the layer in front of it engraved, to line it up when gluing.

Drawing colours: the biggest closed shape is the outline; black or blue is cut; magenta marks the
surfaces that get a lip; orange lines are a box's dividers; any other colour is engraved."""

import json
import math
import os
from functools import lru_cache
from pathlib import Path as FilePath

from shapely import affinity
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box as rect
from shapely.ops import linemerge, substring, unary_union
from functools import reduce

from svgelements import SVG, Close, Group, Line, Move, Path, Shape

LAYER = "{http://www.inkscape.org/namespaces/inkscape}groupmode"
LABEL = "{http://www.inkscape.org/namespaces/inkscape}label"

from boxes.generators.fixable import Fix
from boxes import *
from boxes.generators import hingeband
from boxes.generators.hingeband import ShapeDrawing

SAMPLE = str(FilePath(__file__).resolve().parents[2] / "studio" / "samples" / "corners" / "spandrel.svg")


def _colour(el):
    c = el.stroke if el.stroke is not None and el.stroke.value is not None else el.fill
    if c is None or c.value is None:
        return (0, 0, 0)
    return (c.red, c.green, c.blue)


def _kind(rgb):
    """What a colour means: cut, lip (magenta), divider (orange) or engrave."""
    r, g, b = rgb
    if max(r, g, b) < 60 or (b > 150 and r < 100 and g < 100):
        return "cut"
    if r > 180 and b > 180 and g < 90:
        return "lip"
    if r > 200 and 80 <= g <= 190 and b < 80:
        return "divider"
    return "engrave"


@lru_cache(maxsize=64)
def _parse(path, mtime):
    """([(closed?, kind, segments, layer)] for every subpath in the drawing (user units, y down),
    [layer names]). Each top-level Inkscape layer is a layer, bottom first; shapes outside any
    layer belong to the bottom one. Hidden layers are left out."""
    svg = SVG.parse(path, reify=True)
    out, names = [], []

    def add(el, layer):
        p = Path(el)
        p.reify()
        kind = _kind(_colour(el))
        for sub in p.as_subpaths():
            segs = [s for s in sub]
            if len(segs) < 2:
                continue
            out.append((isinstance(segs[-1], Close), kind, segs, layer))

    loose = []
    for el in svg:
        if isinstance(el, Group) and el.values.get(LAYER) == "layer":
            names.append(el.values.get(LABEL) or f"layer {len(names) + 1}")
            for s in el.select():
                if isinstance(s, Shape):
                    add(s, len(names) - 1)
        elif isinstance(el, Shape):
            loose.append(el)
        elif isinstance(el, Group):
            loose += [s for s in el.select() if isinstance(s, Shape)]
    if not names:
        names = ["drawing"]
    for el in loose:
        add(el, 0)
    return out, names


@lru_cache(maxsize=16)
def _tile(path, mtime):
    """A pattern tile: (width, height, [opening polygons]) in the SVG's units, y down. The page is the
    tile; closed black or blue shapes are the openings (a shape inside one is wood again)."""
    svg = SVG.parse(path, reify=True)
    w, h = float(svg.width or 0), float(svg.height or 0)
    shapes = []
    for el in svg.elements():
        if not isinstance(el, Shape) or _kind(_colour(el)) != "cut":
            continue
        p = Path(el)
        p.reify()
        for sub in p.as_subpaths():
            segs = [q for q in sub]
            if len(segs) < 3 or not isinstance(segs[-1], Close):
                continue
            pts = _sample(segs, 1.0, 0.5 * max(w, h) / 100 if w and h else 0.5)
            if len(pts) >= 3:
                shapes.append(Polygon(pts).buffer(0))
    if not shapes:
        return w, h, []
    if w <= 0 or h <= 0:
        x0, y0, x1, y1 = unary_union(shapes).bounds
        w, h = x1, y1
    merged = reduce(lambda a, b: a.symmetric_difference(b), shapes).buffer(0)
    # fine points along straight sides too, so they follow the curve when wrapped into a fan
    merged = merged.segmentize(max(w, h) / 80)
    return w, h, [g for g in getattr(merged, "geoms", [merged]) if g.geom_type == "Polygon"]


def _sample(segs, scale, step):
    pts = []
    for s in segs:
        if isinstance(s, Move):
            pts.append((s.end.x, s.end.y))
        elif isinstance(s, Close):
            continue
        elif isinstance(s, Line):
            pts.append((s.end.x, s.end.y))
        else:
            n = max(2, math.ceil(s.length() * scale / step))
            for i in range(1, n + 1):
                q = s.point(i / n)
                pts.append((q.x, q.y))
    return pts


class Piece:
    """A flat part for the cut sheet and the 3D view: `shape` in its own (u, v) coordinates, lying in
    the plane through `origin` spanned by u and v, `t` thick along n."""

    def __init__(self, name, shape, origin, u, v, n, t, lines=(), engrave=()):
        self.name, self.shape, self.origin, self.u, self.v, self.n, self.t = name, shape, origin, u, v, n, t
        self.lines, self.engrave = list(lines), list(engrave)


class CornerDecor(ShapeDrawing, Boxes):
    """Corner decoration from a drawing: with mounting lips, flat, or as a display box"""

    ui_group = "Misc"

    def __init__(self) -> None:
        Boxes.__init__(self)
        self.addSettingsArgs(edges.FingerJointSettings, finger=2.0)
        self.argparser.add_argument(
            "--drawing", action="store", type=str, default="",
            help="SVG of the decoration (empty = the sample)")
        self.argparser.add_argument(
            "--mount", action="store", type=str, default="lips", choices=["lips", "flat", "box"],
            help="lips: stands out from the frame on mounting lips; flat: cut as drawn; box: a display box")
        self.argparser.add_argument(
            "--width", action="store", type=float, default=200.0,
            help="finished width of the drawing's outline")
        self.argparser.add_argument(
            "--lip_thickness", action="store", type=float, default=0.0,
            help="thickness of the lips (0 = same as the decoration)")
        self.argparser.add_argument(
            "--lip_width", action="store", type=float, default=24.0,
            help="how wide each lip is (across the frame or shelf it screws to)")
        self.argparser.add_argument(
            "--lip_style", action="store", type=str, default="centred", choices=["centred", "edge"],
            help="the decoration stands in the middle of the lip, or near one edge of it")
        self.argparser.add_argument(
            "--lips", action="store", type=str, default="",
            help="per magenta mark, as JSON: [{on, start, end, flip}] in mm along it (empty = every mark, full "
                 "length); flip: a flange's surface is on the other side")
        self.argparser.add_argument(
            "--tab", action="store", type=float, default=10.0,
            help="length of the tabs through the lips (and the box's fingers)")
        self.argparser.add_argument(
            "--screw_diameter", action="store", type=float, default=3.5,
            help="screw holes in the lips (0 = none)")
        self.argparser.add_argument(
            "--depth", action="store", type=float, default=40.0,
            help="box: inside depth, front to back")
        self.argparser.add_argument(
            "--wall_thickness", action="store", type=float, default=0.0,
            help="box: thickness of the wall round the outline (0 = same as the front)")
        self.argparser.add_argument(
            "--corner_radius", action="store", type=float, default=6.0,
            help="box: the outline's corners are rounded this much so the wall can bend round them")
        self.argparser.add_argument(
            "--hinge_spacing", action="store", type=float, default=0.0,
            help="box: spacing of the living hinge cuts (0 = half the wall thickness)")
        self.argparser.add_argument(
            "--hinge_cut", action="store", type=float, default=20.0,
            help="box: length of each hinge cut")
        self.argparser.add_argument(
            "--hinge_bridge", action="store", type=float, default=0.0,
            help="box: uncut wood between hinge cuts (0 = the wall thickness)")
        self.argparser.add_argument(
            "--box_hangers", action="store", type=str, default="keyholes", choices=["keyholes", "screws", "none"],
            help="box: how the back hangs on the wall")
        self.argparser.add_argument(
            "--shape", action="store", type=str, default="drawing",
            choices=["drawing", "triangle", "spandrel", "fan", "square"],
            help="the outline: from the drawing, or generated with its corner at the top left")
        self.argparser.add_argument(
            "--height", action="store", type=float, default=0.0,
            help="generated outline: height (0 = the same as the width)")
        self.argparser.add_argument(
            "--pattern", action="store", type=str, default="",
            help="SVG of a pattern tile to fill the outline with (empty = none)")
        self.argparser.add_argument(
            "--pattern_layout", action="store", type=str, default="grid",
            choices=["grid", "offset", "fan", "stretch"],
            help="how the tile is laid: in a grid, in rows offset by half a tile, fanned out from the corner, "
                 "or stretched over the outline once")
        self.argparser.add_argument(
            "--cell", action="store", type=float, default=30.0,
            help="pattern: width of one tile (for the fan, its length out from the corner)")
        self.argparser.add_argument(
            "--repeats", action="store", type=int, default=6,
            help="pattern fan: how many wedges across the corner")
        self.argparser.add_argument(
            "--border", action="store", type=float, default=8.0,
            help="pattern: solid wood kept round the edge")
        self.argparser.add_argument(
            "--whole_only", action="store", type=boolarg, default=False,
            help="pattern: only openings that fit whole (none cut off at the border)")
        self.argparser.add_argument(
            "--pattern_on", action="store", type=str, default="base", choices=["base", "layer"],
            help="cut the pattern into the decoration, or as a fretwork layer glued on in front of it")
        self.argparser.add_argument(
            "--layer_thickness", action="store", type=str, default="",
            help="thickness of each layer above the base, front last, comma separated (empty or 0 = the base's)")
        self.argparser.add_argument(
            "--max_piece", action="store", type=float, default=1180.0,
            help="longest piece that fits on the laser bed")
        self.argparser.add_argument(
            "--test_fit", action="store", type=str, default="none", choices=["none", "only"],
            help="cut only a small test: a bit of the decoration's edge with its lip, or of the box's wall")

    # ---- the drawing ----------------------------------------------------------------------------

    def art(self):
        if getattr(self, "_drawing", None) is None:
            d = self.generated_art() if self.shape != "drawing" else self.read_drawing(self.drawing_path())
            self._drawing = self.add_pattern(d)
        return self._drawing

    def generated_art(self):
        """A generated outline with its corner at the top left (0, H), its top and left edges marked for
        lips."""
        W = self.width
        H = self.height if self.height > 0 else W
        n = 64
        if self.shape == "triangle":
            pts = [(0, H), (W, H), (0, 0)]
        elif self.shape == "square":
            pts = [(0, 0), (W, 0), (W, H), (0, H)]
        elif self.shape == "fan":
            pts = [(0, H)] + [(W * math.cos(math.pi / 2 * i / n), H - H * math.sin(math.pi / 2 * i / n)) for i in range(n + 1)]
        else:
            # spandrel: the long side sweeps in towards the corner
            pts = [(0, H)] + [((1 - u) ** 2 * W + 2 * u * (1 - u) * 0.22 * W, (1 - u) ** 2 * H + 2 * u * (1 - u) * 0.78 * H)
                              for u in (i / n for i in range(n + 1))]
        area = Polygon(pts).buffer(0)
        return {"area": area, "holes": [], "cut_lines": [], "engrave": [],
                "lip_marks": [[(0, H), (W, H)], [(0, H), (0, 0)]], "divider_marks": [], "layers": [],
                "base_label": self.shape}

    # ---- patterns: your own tile, laid over the outline -----------------------------------------

    def tile(self):
        """The pattern tile: (width, height, [opening polygons]) in the tile's own units, y down."""
        if not os.path.isfile(self.pattern):
            raise ValueError("can't find the pattern - load it again")
        return _tile(self.pattern, os.path.getmtime(self.pattern))

    def laid_tiles(self, inner, corner):
        """Every opening of the tile, laid over the area `inner`, in mm."""
        tw_, th_, opens = self.tile()
        if not opens:
            raise ValueError("the pattern has no closed black or blue shapes to cut")
        x0, y0, x1, y1 = inner.bounds
        out = []
        if self.pattern_layout == "stretch":
            k = max((x1 - x0) / tw_, (y1 - y0) / th_)
            for g in opens:
                out.append(affinity.translate(affinity.scale(g, k, -k, origin=(0, 0)), x0, y1))
            return out
        cw = self.cell
        ch = cw * th_ / tw_
        k = cw / tw_
        if self.pattern_layout in ("grid", "offset"):
            j = 0
            y = y1
            while y > y0 - ch:
                shift = cw / 2 if self.pattern_layout == "offset" and j % 2 else 0.0
                x = x0 - shift
                while x < x1:
                    for g in opens:
                        out.append(affinity.translate(affinity.scale(g, k, -k, origin=(0, 0)), x, y))
                    x += cw
                y -= ch
                j += 1
            return out
        # fan: the tile is a strip - x out from the corner, y across a wedge - wrapped round the corner
        cx, cy = corner
        n = max(1, self.repeats)
        span = math.pi / 2 / n
        R = math.hypot(x1 - cx, y0 - cy) + cw
        rings = int(R / cw) + 1
        for ring in range(rings):
            for w in range(n):
                for g in opens:
                    pts = []
                    for u, v in g.exterior.coords:
                        r = (ring + u / tw_) * cw
                        a = -(w + v / th_) * span
                        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
                    holes = []
                    for ring_ in g.interiors:
                        hp = []
                        for u, v in ring_.coords:
                            r = (ring + u / tw_) * cw
                            a = -(w + v / th_) * span
                            hp.append((cx + r * math.cos(a), cy + r * math.sin(a)))
                        holes.append(hp)
                    poly = Polygon(pts, holes).buffer(0)
                    if not poly.is_empty:
                        out.append(poly)
        return out

    def corner_point(self, area):
        """Where a fan starts: the top left of the outline."""
        x0, y0, x1, y1 = area.bounds
        return x0, y1

    def pattern_openings(self, area, keep_clear=()):
        """The pattern's openings inside the outline, clear of the border and of the drawing's own
        holes (with the border's width of wood round them); slivers left out."""
        border = self.border
        if self.mount == "box":
            border = max(border, self.tw() + 3)
        if self.mount == "lips":
            border = max(border, self.lt() + 2)
        inner = area.buffer(-border, join_style=2)
        if keep_clear:
            inner = inner.difference(unary_union(keep_clear).buffer(max(border / 2, 2.0), join_style=2))
        if inner.is_empty:
            raise ValueError("the border leaves no room for the pattern - make it narrower")
        out = []
        for g in self.laid_tiles(inner, self.corner_point(area)):
            if self.whole_only:
                if inner.contains(g):
                    out.append(g)
                continue
            c = g.intersection(inner)
            for q in getattr(c, "geoms", [c]):
                if q.geom_type != "Polygon" or q.area < 6 or q.buffer(-0.6).is_empty:
                    continue                                    # too small or thin to cut
                out.append(q)
        return out

    def add_pattern(self, d):
        """Put the pattern into the decoration's holes, or in a fretwork layer in front of it."""
        if not self.pattern:
            return d
        clear = list(d["holes"])
        # keep wood where lips' and flanges' tabs and a box's dividers go
        clear += [LineString([m[0], m[-1]]).buffer(self.lt() + 4, cap_style=2) for m in d["lip_marks"]]
        if self.mount == "box":
            clear += [LineString([m[0], m[-1]]).buffer(self.thickness + 3, cap_style=2) for m in d["divider_marks"]]
        openings = self.pattern_openings(d["area"], clear)
        if not openings:
            raise ValueError("none of the pattern's openings fit - make the tiles smaller or the border narrower")
        d = dict(d)
        name = os.path.splitext(os.path.basename(self.pattern))[0]
        if self.pattern_on == "base":
            d["holes"] = list(d["holes"]) + [unary_union(openings)]
        else:
            fret = d["area"].difference(unary_union(openings))
            d["layers"] = [{"label": f"{name} fretwork", "shape": fret, "cut_lines": [], "engrave": []}] \
                + list(d["layers"])
        return d

    def drawing_path(self):
        return self.drawing if self.drawing else SAMPLE

    def read_drawing(self, path):
        """The outline (mm, y up, bottom-left at 0, 0), cut holes, cut lines, engraving, the edges marked
        for lips and the dividers."""
        if not os.path.isfile(path):
            raise ValueError("can't find the drawing - load an SVG")
        every, names = _parse(path, os.path.getmtime(path))
        # the base is the lowest layer with a closed shape in it
        used = sorted({ly for c, kind, segs, ly in every if c and kind in ("cut", "engrave")})
        if not used:
            raise ValueError(f"{os.path.basename(path)} has no closed shape to use as the outline")
        base = used[0]
        items = [(c, kind, segs) for c, kind, segs, ly in every if ly == base or kind in ("lip", "divider")]
        closed = [(kind, segs) for c, kind, segs in items if c and kind in ("cut", "engrave")]
        coarse = [(Polygon(_sample(segs, 1.0, 1e9)).buffer(0), segs) for kind, segs in closed
                  if len(_sample(segs, 1.0, 1e9)) >= 3]
        if not coarse:
            raise ValueError(f"{os.path.basename(path)} has no closed shape to use as the outline")
        outline_poly, outline_segs = max(coarse, key=lambda c: c[0].area)
        x0, y0, x1, y1 = outline_poly.bounds
        if x1 - x0 <= 0:
            raise ValueError("the outline has no width")
        scale = self.width / (x1 - x0)

        def tf(pts):
            return [((x - x0) * scale, (y1 - y) * scale) for x, y in pts]

        area = Polygon(tf(_sample(outline_segs, scale, 0.5))).buffer(0)
        if area.geom_type != "Polygon":
            area = max(area.geoms, key=lambda g: g.area)
        holes, cut_lines, engrave, lips, dividers = [], [], [], [], []
        for c, kind, segs in items:
            if segs is outline_segs:
                continue
            pts = tf(_sample(segs, scale, 0.5))
            if len(pts) < 2:
                continue
            if kind == "lip":
                lips.append(pts)
            elif kind == "divider":
                dividers.append(pts)
            elif c and len(pts) >= 3:
                shape = Polygon(pts).buffer(0)
                if not area.intersects(shape):
                    continue
                if kind == "cut":
                    holes.append(shape.intersection(area))
                else:
                    engrave.append(pts + [pts[0]])
            else:
                (cut_lines if kind == "cut" else engrave).append(pts)
        layers = []
        for ly in sorted({ly for c, kind, segs, ly in every if ly > base}):
            solids, l_lines, l_engrave = [], [], []
            for c, kind, segs, lyr in every:
                if lyr != ly or kind in ("lip", "divider"):
                    continue
                pts = tf(_sample(segs, scale, 0.5))
                if len(pts) < 2:
                    continue
                if c and len(pts) >= 3 and kind == "cut":
                    solids.append(Polygon(pts).buffer(0))
                elif c and len(pts) >= 3:
                    l_engrave.append(pts + [pts[0]])
                else:
                    (l_lines if kind == "cut" else l_engrave).append(pts)
            if not solids:
                continue
            # nested shapes alternate: a shape inside a shape is a hole, inside that a piece again
            shape = reduce(lambda a, b: a.symmetric_difference(b), solids).buffer(0)
            layers.append({"label": names[ly] if ly < len(names) else f"layer {ly + 1}", "shape": shape,
                           "cut_lines": l_lines, "engrave": l_engrave})
        return {"area": area, "holes": holes, "cut_lines": cut_lines, "engrave": engrave,
                "lip_marks": lips, "divider_marks": dividers, "layers": layers,
                "base_label": names[base] if base < len(names) else "drawing"}

    def lt(self):
        return self.lip_thickness if self.lip_thickness > 0 else self.thickness

    def tw(self):
        return self.wall_thickness if self.wall_thickness > 0 else self.thickness

    # ---- lips -----------------------------------------------------------------------------------

    def marked_edges(self):
        """Each magenta mark: the surface a lip sits on. kind 'edge': along the outline's edge, the lip
        between the decoration and the surface; kind 'flange': across the inside of the outline (the
        decoration in front of the corner), a flange behind it. out: unit normal towards the surface's
        side. Horizontal ones first, then left to right."""
        d = self.art()
        area = d["area"]
        ring = area.exterior
        inner = area.buffer(-0.5)
        marks = []
        for pts in d["lip_marks"]:
            line = LineString([pts[0], pts[-1]])
            mid = line.interpolate(0.5, normalized=True)
            if area.buffer(-1.0).contains(mid):
                seg = line.intersection(inner)
                if seg.geom_type != "LineString":
                    seg = max(getattr(seg, "geoms", []), key=lambda g: g.length, default=None)
                if seg is None or seg.is_empty:
                    continue
                p0, p1, kind = seg.coords[0], seg.coords[-1], "flange"
            else:
                a, b = Point(pts[0]), Point(pts[-1])
                pa, pb = ring.interpolate(ring.project(a)), ring.interpolate(ring.project(b))
                if a.distance(pa) > 3 or b.distance(pb) > 3:
                    raise ValueError("a magenta line runs partly along the outline and partly inside it - draw it "
                                     "either along the edge or across the inside")
                p0, p1, kind = (pa.x, pa.y), (pb.x, pb.y), "edge"
            L = math.dist(p0, p1)
            if L < 2 * self.tab:
                raise ValueError(f"a magenta line is too short ({L:.0f} mm) - it needs at least {2 * self.tab:.0f} mm")
            ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            # keep it left to right / top to bottom
            if abs(ux) >= abs(uy) and ux < 0 or abs(uy) > abs(ux) and uy > 0:
                p0, p1, ux, uy = p1, p0, -ux, -uy
            marks.append({"p0": p0, "p1": p1, "u": (ux, uy), "len": L, "kind": kind, "horiz": abs(ux) >= abs(uy)})
        cx, cy = area.centroid.x, area.centroid.y
        for e in marks:
            nx, ny = -e["u"][1], e["u"][0]
            mx, my = (e["p0"][0] + e["p1"][0]) / 2, (e["p0"][1] + e["p1"][1]) / 2
            if e["kind"] == "edge":
                # the surface is outside the decoration
                if area.contains(Point(mx + nx * 1.5, my + ny * 1.5)):
                    nx, ny = -nx, -ny
            else:
                # across the decoration: the furniture lies inside the L two marks make, on the side the
                # other mark runs off to; alone, below a level mark, away from the middle of an upright one
                side = None
                for f in marks:
                    if f is e or f["horiz"] == e["horiz"]:
                        continue
                    la, lb = LineString([e["p0"], e["p1"]]), LineString([f["p0"], f["p1"]])
                    if la.distance(lb) > 6:
                        continue
                    corner = min((Point(q) for q in (f["p0"], f["p1"])), key=lambda q: q.distance(la))
                    far = max((Point(q) for q in (f["p0"], f["p1"])), key=lambda q: q.distance(la))
                    side = (far.x - corner.x) * nx + (far.y - corner.y) * ny
                if side is None:
                    side = -ny if e["horiz"] else (mx - cx) * nx + (my - cy) * ny
                    side = -1.0 if (e["horiz"] and ny > 0) or (not e["horiz"] and side > 0) else 1.0
                if side < 0:
                    nx, ny = -nx, -ny
            e["out"] = (nx, ny)
            e["name"] = ("top" if e["horiz"] else "side") + (" flange" if e["kind"] == "flange" else " lip")
        marks.sort(key=lambda e: (not e["horiz"], e["p0"][0], -e["p0"][1]))
        names = [e["name"] for e in marks]
        seen = {}
        for e in marks:
            if names.count(e["name"]) > 1:
                seen[e["name"]] = seen.get(e["name"], 0) + 1
                e["name"] = f"{e['name']} {seen[e['name']]}"
        return marks

    def lip_settings(self):
        """Per mark: (on, start, end, flip) in mm along it."""
        edges_ = self.marked_edges()
        given = []
        if (self.lips or "").strip():
            try:
                given = json.loads(self.lips)
            except ValueError:
                raise ValueError("the lips list isn't readable")
        out = []
        for i, e in enumerate(edges_):
            g = given[i] if i < len(given) and isinstance(given[i], dict) else {}
            on = bool(g.get("on", True))
            s0 = max(0.0, float(g.get("start", 0.0)))
            s1 = min(e["len"], float(g.get("end", e["len"])) if g.get("end") not in (None, "") else e["len"])
            if on and s1 - s0 < 2 * self.tab:
                raise ValueError(f"the {e['name']} is too short - make it at least {2 * self.tab:.0f} mm")
            out.append((on, s0, s1, bool(g.get("flip", False))))
        return out

    def at(self, e, s, o):
        """The point s along a mark and o towards its surface."""
        (x0, y0), (ux, uy), (nx, ny) = e["p0"], e["u"], e["out"]
        return (x0 + ux * s + nx * o, y0 + uy * s + ny * o)

    def footprint(self, lip, o0=None, o1=0.0):
        """A lip seen from the front: between the decoration and the surface, lt thick."""
        e = lip["edge"]
        o0 = -self.lt() if o0 is None else o0
        return Polygon([self.at(e, lip["s0"], o0), self.at(e, lip["s1"], o0),
                        self.at(e, lip["s1"], o1), self.at(e, lip["s0"], o1)])

    def lips_built(self):
        """Every lip that is on: {edge, s0, s1 (along the mark), tabs [(a, b) along it]}. Where two would
        overlap at a corner, the upright one stops short of the level one."""
        if getattr(self, "_lips", None) is not None:
            return self._lips
        lt, f = self.lt(), self.tab
        lips = []
        for e, (on, s0, s1, flip) in zip(self.marked_edges(), self.lip_settings()):
            if not on:
                continue
            if flip:
                e = dict(e, out=(-e["out"][0], -e["out"][1]))
            lips.append({"edge": e, "s0": s0, "s1": s1})
        for a in lips:
            for b in lips:
                if a is b or not a["edge"]["horiz"] or b["edge"]["horiz"]:
                    continue
                meet = self.footprint(a).intersection(self.footprint(b))
                if meet.area > 0.01:
                    c = meet.centroid
                    eb = b["edge"]
                    if Point(self.at(eb, b["s0"], 0)).distance(c) < Point(self.at(eb, b["s1"], 0)).distance(c):
                        b["s0"] += lt
                    else:
                        b["s1"] -= lt
        solid = None
        d = self.art()
        for lip in lips:
            s0, s1 = lip["s0"], lip["s1"]
            n = max(1, round((s1 - s0) / (3 * f)))
            pitch = (s1 - s0) / n
            tabs = [(s0 + pitch * (i + 0.5) - f / 2, s0 + pitch * (i + 0.5) + f / 2) for i in range(n)]
            if lip["edge"]["kind"] == "edge":
                # a tab needs the decoration's wood behind it (not at a point thinner than the lip)
                e = lip["edge"]
                behind = d["area"].difference(unary_union(d["holes"])) if d["holes"] else d["area"]
                tabs = [(a, b) for a, b in tabs
                        if behind.buffer(0.01).contains(Polygon([self.at(e, a, -lt - 1.0), self.at(e, b, -lt - 1.0),
                                                                 self.at(e, b, -lt), self.at(e, a, -lt)]))]
                if not tabs:
                    raise ValueError(f"the {e['name']} has no room for a tab - the decoration is too thin along it")
            if lip["edge"]["kind"] == "flange":
                # a flange's tabs go into slots in the decoration: only where it has wood
                if solid is None:
                    solid = d["area"].difference(unary_union(d["holes"])).buffer(-1.0) if d["holes"] else d["area"].buffer(-1.0)
                tabs = [(a, b) for a, b in tabs
                        if solid.contains(Polygon([self.at(lip["edge"], a, -lt), self.at(lip["edge"], b, -lt),
                                                   self.at(lip["edge"], b, 0), self.at(lip["edge"], a, 0)]))]
                if not tabs:
                    raise ValueError(f"the {lip['edge']['name']} has nowhere to tab into the decoration - it runs "
                                     f"over cut-outs; move it or give it solid wood")
            lip["tabs"] = tabs
        self._lips = lips
        return lips

    def decoration_shape(self, features=True):
        """The decoration: trimmed back by the lips along the marked edges, with its tabs through them,
        and with slots for the flanges' tabs."""
        d = self.art()
        shape = d["area"]
        lt = self.lt()
        if self.mount == "lips":
            trims, tabs, slots = [], [], []
            for lip in self.lips_built():
                e = lip["edge"]
                if e["kind"] == "edge":
                    trims.append(self.footprint(lip, -lt, 5.0))
                    for a, b in lip["tabs"]:
                        tabs.append(Polygon([self.at(e, a, -lt - 0.3), self.at(e, b, -lt - 0.3),
                                             self.at(e, b, 0), self.at(e, a, 0)]))
                else:
                    for a, b in lip["tabs"]:
                        slots.append(Polygon([self.at(e, a, -lt), self.at(e, b, -lt), self.at(e, b, 0), self.at(e, a, 0)]))
            if trims:
                shape = shape.difference(unary_union(trims))
            shape = unary_union([shape] + tabs)
            if slots:
                shape = shape.difference(unary_union(slots))
            if shape.geom_type != "Polygon":
                shape = max(shape.geoms, key=lambda g: g.area)
        if features and d["holes"]:
            shape = shape.difference(unary_union(d["holes"]))
        return shape

    def lip_piece(self, lip):
        """A lip or flange, flat: x along the mark (0 at its start), y across its width. A lip has slots
        for the decoration's tabs; a flange has tabs along its front edge into the decoration."""
        t, W = self.thickness, self.lip_width
        e = lip["edge"]
        start, L = lip["s0"], lip["s1"] - lip["s0"]
        if e["kind"] == "flange":
            shape = unary_union([rect(0, 0, L, W)] + [rect(a - start, W - 0.01, b - start, W + t) for a, b in lip["tabs"]])
            y_h, slots, y_slot = W / 2, [], None
        else:
            y_slot = (W - t) / 2 if self.lip_style == "centred" else min(3.0, (W - t) / 2)
            shape = rect(0, 0, L, W)
            slots = [rect(a - start, y_slot, b - start, y_slot + t) for a, b in lip["tabs"]]
            free = W - y_slot - t if W - y_slot - t >= y_slot else y_slot
            y_h = y_slot + t + free / 2 if W - y_slot - t >= y_slot else free / 2
        holes = []
        if self.screw_diameter > 0:
            # between the tabs
            stops = [lip["s0"]] + [x for ab in lip["tabs"] for x in ab] + [lip["s1"]]
            gaps = [(stops[i], stops[i + 1]) for i in range(0, len(stops) - 1, 2)]
            r = self.screw_diameter / 2
            for a, b in gaps:
                if b - a >= 2 * r + 6:
                    holes.append(Point((a + b) / 2 - start, y_h).buffer(r, quad_segs=16))
            if len(holes) < 2:
                for x in (min(8.0, L / 4), L - min(8.0, L / 4)):
                    c = Point(x, y_h).buffer(r, quad_segs=16)
                    if not any(c.intersects(sl.buffer(1)) for sl in slots):
                        holes.append(c)
        if slots or holes:
            shape = shape.difference(unary_union(slots + holes))
        return shape, start, L, y_slot

    # ---- box --------------------------------------------------------------------------------------

    def box_area(self):
        """The box's outline, its corners rounded so the wall can bend round them."""
        a = self.art()["area"]
        return hingeband.round_corners(a, self.corner_radius) if self.corner_radius > 0 else a

    def box_path(self):
        """The wall's middle line, all the way round, starting at the bottom left."""
        ring = self.box_area().buffer(-self.tw() / 2, join_style=1).exterior
        coords = list(ring.coords)[:-1]
        i0 = min(range(len(coords)), key=lambda i: (coords[i][1], coords[i][0]))
        coords = coords[i0:] + coords[:i0]
        return LineString(coords + [coords[0]])

    def box_wall(self):
        """(path, fingers, hinge spans): fingers into the front and back; hinge cuts only where it bends."""
        path = self.box_path()
        L = path.length
        fingers = hingeband.finger_spans(L, self.tab, min_n=4)
        pts = list(path.coords)
        spans, s = [], 0.0
        for i in range(1, len(pts) - 1):
            seg = math.dist(pts[i - 1], pts[i])
            s += seg
            a1 = math.atan2(pts[i][1] - pts[i - 1][1], pts[i][0] - pts[i - 1][0])
            a2 = math.atan2(pts[i + 1][1] - pts[i][1], pts[i + 1][0] - pts[i][0])
            if abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi) > math.radians(1):
                spans.append((s - 2 * self.tw(), s + 2 * self.tw()))
        merged = []
        for a, b in sorted(spans):
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        # a finger can't bend and its slot is straight: keep them where the wall runs straight enough
        f = self.tab

        def bent(a, b):
            q = substring(path, max(0.0, a), min(L, b))
            ch = LineString([q.coords[0], q.coords[-1]])
            return max(Point(c).distance(ch) for c in q.coords) > 0.25

        if any(bent(a, b) for a, b in fingers):
            ok = [c for c in (i * 0.5 for i in range(int(L / 0.5) + 1)) if f / 2 <= c <= L - f / 2 and not bent(c - f / 2, c + f / 2)]
            runs = []
            for c in ok:
                if runs and c - runs[-1][1] <= 0.51:
                    runs[-1][1] = c
                else:
                    runs.append([c, c])
            fingers = []
            for c0, c1 in runs:
                n = max(1, round((c1 - c0 + f) / (2 * f)))
                fingers += [(x - f / 2, x + f / 2) for x in
                            ([(c0 + c1) / 2] if n == 1 else [c0 + (c1 - c0) * j / (n - 1) for j in range(n)])]
            if len(fingers) < 4:
                raise ValueError("the outline bends too much for the wall's fingers - round its corners more "
                                 "or make the tabs shorter")
        return path, fingers, merged

    def dividers(self):
        """Each divider line, trimmed to the inside of the wall: [(p0, p1)]."""
        inner = self.box_area().buffer(-self.tw(), join_style=1)
        out = []
        for pts in self.art()["divider_marks"]:
            line = LineString([pts[0], pts[-1]]).intersection(inner)
            for g in getattr(line, "geoms", [line]):
                if g.geom_type == "LineString" and g.length > 2 * self.tab:
                    out.append((g.coords[0], g.coords[-1]))
        return out

    def divider_tabs(self, p0, p1, front):
        """Tabs along a divider into the front (where the front has wood) and the back: [(a, b)]."""
        L = math.dist(p0, p1)
        f, t = self.tab, self.thickness
        n = max(1, round(L / (3 * f)))
        pitch = L / n
        tabs = [(pitch * (i + 0.5) - f / 2, pitch * (i + 0.5) + f / 2) for i in range(n)]
        ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
        nx, ny = -uy, ux
        if front is None:
            return tabs
        solid = front.buffer(-0.5)
        keep = []
        for a, b in tabs:
            slot = Polygon([(p0[0] + ux * a + nx * t / 2, p0[1] + uy * a + ny * t / 2),
                            (p0[0] + ux * b + nx * t / 2, p0[1] + uy * b + ny * t / 2),
                            (p0[0] + ux * b - nx * t / 2, p0[1] + uy * b - ny * t / 2),
                            (p0[0] + ux * a - nx * t / 2, p0[1] + uy * a - ny * t / 2)])
            if solid.contains(slot):
                keep.append((a, b))
        return keep

    def divider_slots(self, front):
        t = self.thickness
        out = []
        for p0, p1 in self.dividers():
            L = math.dist(p0, p1)
            ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            nx, ny = -uy, ux
            for a, b in self.divider_tabs(p0, p1, front):
                out.append(Polygon([(p0[0] + ux * a + nx * t / 2, p0[1] + uy * a + ny * t / 2),
                                    (p0[0] + ux * b + nx * t / 2, p0[1] + uy * b + ny * t / 2),
                                    (p0[0] + ux * b - nx * t / 2, p0[1] + uy * b - ny * t / 2),
                                    (p0[0] + ux * a - nx * t / 2, p0[1] + uy * a - ny * t / 2)]))
        return out

    def box_panels(self):
        """(front, back) panels of the box, front view."""
        area = self.box_area()
        path, fingers, _ = self.box_wall()
        wall_slots = hingeband.path_slots(path, fingers, self.tw(), area, open_out=True)
        d = self.art()
        front_wood = area.difference(unary_union(d["holes"])) if d["holes"] else area
        front = front_wood.difference(unary_union(wall_slots + self.divider_slots(front_wood)))
        back = area.difference(unary_union(wall_slots + self.divider_slots(None) + self.hangers()))
        return front, back

    def hangers(self):
        """Keyhole slots or screw holes near the top of the back."""
        if self.box_hangers == "none":
            return []
        area = self.box_area().buffer(-self.tw() - 8)
        if area.is_empty:
            return []
        x0, y0, x1, y1 = area.bounds
        out = []
        for fx in (0.25, 0.75):
            x = x0 + (x1 - x0) * fx
            ys = [y for y in (y1 - k * 2 for k in range(int((y1 - y0) / 2))) if area.contains(Point(x, y))]
            if not ys:
                continue
            y = ys[0] - 6
            if self.box_hangers == "screws":
                out.append(Point(x, y).buffer(2.0, quad_segs=16))
            else:
                # a keyhole: the screw head goes in the round part, then slides up into the slot
                out.append(unary_union([Point(x, y - 6).buffer(4.5, quad_segs=16), rect(x - 1.75, y - 6, x + 1.75, y + 2),
                                        Point(x, y + 2).buffer(1.75, quad_segs=12)]))
        return out

    # ---- the pieces -------------------------------------------------------------------------------

    def pieces(self):
        """Every part, in place for the 3D view: x across, y up (front view), z out of the front."""
        if getattr(self, "_pieces", None) is not None:
            return self._pieces
        d = self.art()
        t, lt = self.thickness, self.lt()
        out = []
        if self.mount in ("lips", "flat"):
            shape = self.decoration_shape()
            out.append(Piece("decoration", shape, (0.0, 0.0, -t / 2), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
                             (0.0, 0.0, 1.0), t, lines=d["cut_lines"], engrave=d["engrave"]))
            if self.mount == "lips":
                for lip in self.lips_built():
                    e = lip["edge"]
                    shape_l, start, L, y_slot = self.lip_piece(lip)
                    (ux, uy), (nx, ny) = e["u"], e["out"]
                    x0, y0 = self.at(e, start, -lt)
                    # a lip is centred on the decoration, or runs back from it when the decoration is at its
                    # front edge; a flange runs back from the decoration's back
                    if e["kind"] == "edge":
                        o, v = (x0, y0, y_slot + t / 2), (0.0, 0.0, -1.0)
                    else:
                        o, v = (x0, y0, -t / 2 - self.lip_width), (0.0, 0.0, 1.0)
                    out.append(Piece(e["name"], shape_l, o, (ux, uy, 0.0), v, (nx, ny, 0.0), lt))
        else:
            front, back = self.box_panels()
            D, tw = self.depth, self.tw()
            out.append(Piece("box front", front, (0.0, 0.0, D + t), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
                             (0.0, 0.0, 1.0), t, lines=d["cut_lines"], engrave=d["engrave"]))
            out.append(Piece("box back", back, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
                             (0.0, 0.0, 1.0), t))
            for i, (p0, p1) in enumerate(self.dividers()):
                L = math.dist(p0, p1)
                ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
                shape = rect(0, 0, L, D)
                tabs_f = self.divider_tabs(p0, p1, self.front_wood())
                tabs_b = self.divider_tabs(p0, p1, None)
                shape = unary_union([shape] + [rect(a, D - 0.01, b, D + t) for a, b in tabs_f]
                                    + [rect(a, -t, b, 0.01) for a, b in tabs_b])
                out.append(Piece(f"divider {i + 1}", shape, (p0[0] - uy * t / 2, p0[1] + ux * t / 2, t),
                                 (ux, uy, 0.0), (0.0, 0.0, 1.0), (uy, -ux, 0.0), t))
        out += self.layer_pieces(out[0])
        self._pieces = out
        return out

    def layer_ts(self):
        """Thickness of each layer above the base."""
        n = len(self.art()["layers"])
        given = [v.strip() for v in (self.layer_thickness or "").split(",") if v.strip()]
        out = []
        for i in range(n):
            try:
                v = float(given[i]) if i < len(given) else 0.0
            except ValueError:
                raise ValueError("layer thicknesses: give numbers separated by commas, e.g. 3, 1.5")
            out.append(v if v > 0 else self.thickness)
        return out

    def layer_pieces(self, base):
        """The layers above the base, stacked on its show face (+z), each with the outline of the one
        in front of it engraved - and the first one's outline engraved on the base."""
        layers = self.art()["layers"]
        if not layers:
            return []
        out = []
        z = base.origin[2] + base.t
        below = base
        # the lips stand out in front of the decoration along its edges: the layers stop short of them
        trims = [self.footprint(lip, -self.lt(), 5.0) for lip in self.lips_built() if lip["edge"]["kind"] == "edge"]             if self.mount == "lips" else []
        for i, (ly, t) in enumerate(zip(layers, self.layer_ts())):
            shape = ly["shape"].difference(unary_union(trims)) if trims else ly["shape"]
            p = Piece(f"layer {i + 2} - {ly['label']}", shape, (0.0, 0.0, z), (1.0, 0.0, 0.0),
                      (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), t, lines=ly["cut_lines"], engrave=ly["engrave"])
            below.engrave += self.outline_marks(ly["shape"], below.shape)
            out.append(p)
            below = p
            z += t
        return out

    @staticmethod
    def outline_marks(shape, on):
        """The outline of `shape` (outside and holes) where it lies on the piece `on`, as polylines."""
        marks = []
        for g in getattr(shape, "geoms", [shape]):
            for ring in [g.exterior] + list(g.interiors):
                part = LineString(ring.coords).intersection(on.buffer(-0.3))
                for q in getattr(part, "geoms", [part]):
                    if q.geom_type == "LineString" and q.length > 1:
                        marks.append(list(q.coords))
        return marks

    def front_wood(self):
        d = self.art()
        area = self.box_area()
        return area.difference(unary_union(d["holes"])) if d["holes"] else area

    def box_wall_pieces(self):
        """The wall round the box, in pieces short enough for the bed: [(outline, hinge lines)]."""
        path, fingers, spans = self.box_wall()
        tw, t = self.tw(), self.thickness
        L = path.length
        c = self.hinge_bridge if self.hinge_bridge > 0 else tw
        sp = self.hinge_spacing if self.hinge_spacing > 0 else tw / 2
        n = hingeband.piece_count(L, fingers, tw, self.max_piece)
        xs = [0.0] + (hingeband.split_points(L, fingers, n, tw) if n > 1 else []) + [L]
        out = []
        for i, (a0, a1) in enumerate(zip(xs, xs[1:])):
            out.append(hingeband.band_piece(a0, a1, self.depth, t, t, fingers, [], tw, c, sp, self.hinge_cut,
                                            key_left=True, key_right=True, hinge=True, hinge_spans=spans))
        return out

    # ---- checks and drawing -------------------------------------------------------------------

    def check(self):
        if self.width < 30:
            raise ValueError("make it at least 30 mm wide")
        d = self.art()
        if self.mount == "lips":
            if not d["lip_marks"]:
                raise ValueError("mark the edges that get a lip in magenta (#ff00ff) - or choose 'flat'")
            if not self.lips_built():
                raise ValueError("every lip is turned off - turn one on, or choose 'flat'")
            if self.lip_width < self.thickness + 2 * max(3.0, self.screw_diameter):
                raise Fix(f"the lips need to be at least {self.thickness + 2 * max(3.0, self.screw_diameter):.0f} mm wide", 'lip_width', 1, math.ceil(self.thickness + 2 * max(3.0, self.screw_diameter)))
        if self.mount == "box":
            if self.depth < 2 * self.tab:
                raise Fix(f"the box must be at least {2 * self.tab:.0f} mm deep", 'depth', 1, math.ceil(2 * self.tab))
            if self.box_area().buffer(-self.tw() - 2).is_empty:
                raise ValueError("the outline is too small for a box")
            if self.depth < 2 * (hingeband.key_dims(self.tw())[0] + self.tw()):
                raise ValueError("the box is too shallow for the keyhole joint that closes its wall")

    def mat(self, label, thickness=None):
        t = self.thickness if thickness is None else thickness
        return f"{label} - {round(t, 2):g} mm"

    def render(self):
        self.check()
        if self.test_fit == "only":
            self.render_test_fit()
            return
        t, lt = self.thickness, self.lt()
        for p in self.pieces():
            label = p.name
            if p.name in ("decoration", "box front") or p.name.startswith("layer "):
                self.render_geom(p.shape, self.mat(label, p.t), "right", before=self.extras(p))
            else:
                self.render_geom(p.shape, self.mat(label, p.t), "right")
        if self.mount == "box":
            parts = self.box_wall_pieces()
            for i, (outline, lines) in enumerate(parts):
                name = "box wall" if len(parts) == 1 else f"box wall {i + 1} of {len(parts)}"
                self.render_geom(outline, self.mat(name + " (bend round the outline)", self.tw()), "right", lines)

    def draw_polyline(self, pts, dx, dy, color):
        self.ctx.stroke()
        self.set_source_color(color)
        self.ctx.move_to(pts[0][0] + dx, pts[0][1] + dy)
        for x, y in pts[1:]:
            self.ctx.line_to(x + dx, y + dy)
        self.ctx.stroke()
        self.set_source_color(Color.OUTER_CUT)

    def extras(self, p):
        """Cut lines and engraving drawn on a piece."""
        def draw(dx, dy):
            for pts in p.lines:
                self.draw_polyline(pts, dx, dy, Color.INNER_CUT)
            for pts in p.engrave:
                self.draw_polyline(pts, dx, dy, Color.ETCHING)
        return draw

    def render_test_fit(self):
        """A bit of the decoration's edge with a short lip, or a bit of the box's wall with a patch of
        the front: to check the slots against the stock and kerf."""
        t, f, lt = self.thickness, self.tab, self.lt()
        if self.mount == "box":
            tw = self.tw()
            L = 4 * f
            fingers = [(f / 2, 3 * f / 2), (5 * f / 2, 7 * f / 2)]
            c = self.hinge_bridge if self.hinge_bridge > 0 else tw
            sp = self.hinge_spacing if self.hinge_spacing > 0 else tw / 2
            outline, lines = hingeband.band_piece(0, L, 2 * f, t, t, fingers, [], tw, c, sp, self.hinge_cut,
                                                  key_left=False, key_right=False)
            self.render_geom(outline, self.mat("test wall", tw), "right", lines)
            path = LineString([(0, tw / 2), (L, tw / 2)])
            panel = rect(-3, 0, L + 3, 3 * f)
            slots = hingeband.path_slots(path, fingers, tw, panel, open_out=True)
            self.render_geom(panel.difference(unary_union(slots)), self.mat("test front"), "right")
            return
        L = 4 * f
        tabs = [(f / 2, 3 * f / 2), (5 * f / 2, 7 * f / 2)]
        piece = unary_union([rect(0, 0, L, 3 * f)] + [rect(a, 3 * f - 0.01, b, 3 * f + lt) for a, b in tabs])
        self.render_geom(piece, self.mat("test decoration edge"), "right")
        W = self.lip_width
        y_slot = (W - t) / 2 if self.lip_style == "centred" else min(3.0, (W - t) / 2)
        lip = rect(0, 0, L, W).difference(unary_union([rect(a, y_slot, b, y_slot + t) for a, b in tabs]))
        self.render_geom(lip, self.mat("test lip", lt), "right")

    # ---- for the studio ---------------------------------------------------------------------------

    def preview(self):
        out = []
        for p in self.pieces():
            for g in getattr(p.shape, "geoms", [p.shape]):
                if g.is_empty:
                    continue
                out.append({"name": p.name, "pts": list(g.exterior.coords), "holes": [list(r.coords) for r in g.interiors],
                            "o": p.origin, "u": p.u, "v": p.v, "n": p.n, "t": p.t})
        if self.mount == "box":
            # the wall, as facets round the outline
            path = self.box_path()
            pts = list(path.coords)
            tw, t = self.tw(), self.thickness
            for a, b in zip(pts, pts[1:]):
                L = math.dist(a, b)
                if L < 1e-6:
                    continue
                u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L, 0.0)
                n = (u[1], -u[0], 0.0)
                o = (a[0] - n[0] * tw / 2, a[1] - n[1] * tw / 2, t)
                out.append({"name": "box wall", "pts": [(0, 0), (L, 0), (L, self.depth), (0, self.depth)],
                            "holes": [], "o": o, "u": u, "v": (0.0, 0.0, 1.0), "n": n, "t": tw})
        return out

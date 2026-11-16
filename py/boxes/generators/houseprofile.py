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

import json
import math

import numpy as np
import os
import shapely
from functools import lru_cache
from pathlib import Path as FilePath

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as rect
from shapely.ops import unary_union
from svgelements import SVG, Close, Line, Move, Path, Shape

from boxes import *
from boxes.generators import hingeband
from boxes.generators.hingeband import ShapeDrawing
from boxes.generators.houseparts import Part, taper_path_tabs
from boxes.generators.houseporch import Porch
from boxes.generators.housecap import Cap
from boxes.generators.housetower import Tower
from boxes.generators.stand import Stand, add_stand_args

SAMPLE = str(FilePath(__file__).resolve().parents[2] / "studio" / "samples" / "sample-house.svg")


def _colour(el):
    c = el.stroke if el.stroke is not None and el.stroke.value is not None else el.fill
    if c is None or c.value is None:
        return (0, 0, 0)
    return (c.red, c.green, c.blue)


def _is_cut(rgb):
    r, g, b = rgb
    return max(r, g, b) < 60 or (b > 150 and r < 100 and g < 100)


@lru_cache(maxsize=8)
def _parse(path, mtime):
    """[(closed?, cut?, segments)] for every subpath in the drawing (user units, y down)."""
    svg = SVG.parse(path, reify=True)
    out = []
    for el in svg.elements():
        if not isinstance(el, Shape):
            continue
        p = Path(el)
        p.reify()
        cut = _is_cut(_colour(el))
        for sub in p.as_subpaths():
            segs = [s for s in sub]
            if len(segs) < 2:
                continue
            closed = isinstance(segs[-1], Close)
            out.append((closed, cut, segs))
    return out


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



def _meet(p, d, q, e):
    """Where the line through p along d meets the line through q along e (None if parallel)."""
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-6:
        return None
    tt = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return (p[0] + d[0] * tt, p[1] + d[1] * tt)


def _along(info, P, off):
    """How far up the slope (from the eave) P is, on the line `off` out from the underside."""
    U, d, nrm = info["U"], info["d"], info["nrm"]
    return (P[0] - U[0] - nrm[0] * off) * d[0] + (P[1] - U[1] - nrm[1] * off) * d[1]


def _below(p, d, nrm, big=1e4):
    """The half-plane on the inside of the line through p along d."""
    return Polygon([(p[0] - d[0] * big, p[1] - d[1] * big), (p[0] + d[0] * big, p[1] + d[1] * big),
                    (p[0] + d[0] * big - nrm[0] * big, p[1] + d[1] * big - nrm[1] * big),
                    (p[0] - d[0] * big - nrm[0] * big, p[1] - d[1] * big - nrm[1] * big)])


class HouseFromProfile(ShapeDrawing, Boxes):
    """Miniature house from a drawn front profile: front, back, and the walls and roof between them"""

    description = """Load a drawing of the front of a house. The biggest closed shape is the outline
and its flat bottom is the ground. Inside it, black or blue shapes are cut out and any other colour is
engraved. The front and back are the outline; the side walls and roof follow it between them as
separate panels meeting at each corner, with living hinge where the outline curves."""

    ui_group = "Misc"

    def __init__(self) -> None:
        Boxes.__init__(self)
        self.buildArgParser()
        self.argparser.add_argument(
            "--profile", action="store", type=str, default=SAMPLE,
            help="SVG drawing of the house front")
        self.argparser.add_argument(
            "--width", action="store", type=float, default=150.0,
            help="finished width of the front (the drawing is scaled to this)")
        self.argparser.add_argument(
            "--depth", action="store", type=float, default=80.0,
            help="clear depth inside, between the front and the back")
        self.argparser.add_argument(
            "--back", action="store", type=str, default="plain", choices=["plain", "same"],
            help="back panel plain, or with the same cut-outs and engraving as the front")
        self.argparser.add_argument(
            "--wall_thickness", action="store", type=float, default=0.0,
            help="thickness of the walls and roof (0 = same as the front)")
        self.argparser.add_argument(
            "--finger", action="store", type=float, default=8.0,
            help="length of each finger along the walls' edges")
        self.argparser.add_argument(
            "--hinge_spacing", action="store", type=float, default=0.0,
            help="distance between hinge cuts on curved walls (0 = half the wall thickness)")
        self.argparser.add_argument(
            "--hinge_cut", action="store", type=float, default=20.0,
            help="length of each hinge cut")
        self.argparser.add_argument(
            "--hinge_bridge", action="store", type=float, default=0.0,
            help="uncut wood between hinge cuts (0 = the wall thickness)")
        self.argparser.add_argument(
            "--roof", action="store", type=str, default="lips", choices=["flush", "lips"],
            help="'lips': roof pieces sit on top of the front and back and overhang them, held by tabs "
                 "up through slots; 'flush': every piece fits between the front and back")
        self.argparser.add_argument(
            "--roof_overhang", action="store", type=float, default=6.0,
            help="how far the roof sticks out past the front and the back")
        self.argparser.add_argument(
            "--eave", action="store", type=float, default=6.0,
            help="how far the roof runs on past the wall below it")
        self.argparser.add_argument(
            "--ridge", action="store", type=str, default="left", choices=["left", "right"],
            help="at a ridge, which roof piece runs on and laps over the other")
        self.argparser.add_argument(
            "--roof_surface", action="store", type=str, default="plain", choices=["plain", "engraved", "tiers", "stepped"],
            help="roof finish: plain, engraved shingles, shingle tiers (strips glued on in overlapping rows), "
                 "or stepped: each straight slope built from thick boards, each resting on and lapping over the "
                 "one below")
        self.argparser.add_argument(
            "--roof_tiers", action="store", type=int, default=3,
            help="stepped roof: how many boards make up each slope")
        self.argparser.add_argument(
            "--tier_lap", action="store", type=float, default=4.0,
            help="stepped roof: how far each board laps over the one below")
        self.argparser.add_argument(
            "--tier_thickness", action="store", type=float, default=0.0,
            help="stepped roof: thickness of the boards (0 = the wall thickness)")
        self.argparser.add_argument(
            "--gable_trim", action="store", type=float, default=0.0,
            help="width of a trim board glued on the front and back along the roof's edge (0 = none)")
        self.argparser.add_argument(
            "--shingle_row", action="store", type=float, default=8.0,
            help="height of each row of shingles, up the roof")
        self.argparser.add_argument(
            "--shingle_width", action="store", type=float, default=8.0,
            help="width of each shingle, across the roof")
        self.argparser.add_argument(
            "--shingle_shape", action="store", type=str, default="square", choices=["square", "round", "straight"],
            help="lower edge of each shingle (straight: plain courses, no joints)")
        self.argparser.add_argument(
            "--flare", action="store", type=float, default=0.0,
            help="flared eaves: how far (degrees) the roof's overhang kicks up past the wall (0 = straight)")
        self.argparser.add_argument(
            "--flare_length", action="store", type=float, default=15.0,
            help="length of the flared part of the eave")
        self.argparser.add_argument(
            "--roof_pieces", action="store", type=str, default="",
            help="which pieces are roof, by number left to right, e.g. '2,3' (empty = decide from the shape)")
        self.argparser.add_argument(
            "--floor", action="store", type=str, default="floor", choices=["none", "floor", "yard"],
            help="no floor, a floor under the house, or a yard: a floor bigger than the house")
        self.argparser.add_argument(
            "--yard_front", action="store", type=float, default=40.0,
            help="yard in front of the house")
        self.argparser.add_argument(
            "--yard_sides", action="store", type=float, default=20.0,
            help="yard either side of the house")
        self.argparser.add_argument(
            "--yard_back", action="store", type=float, default=10.0,
            help="yard behind the house")
        add_stand_args(self.argparser, 50.0)
        self.argparser.add_argument(
            "--light_hole", action="store", type=float, default=0.0,
            help="diameter of a hole in the floor for a light (0 = none)")
        self.argparser.add_argument(
            "--extra_parts", action="store", type=str, default="",
            help="extra parts as JSON: [{file, join: roof|side|front|back|parapet, depth, z}], each drawn "
                 "in place on the same page as the house")
        self.argparser.add_argument(
            "--caps", action="store", type=str, default="",
            help="pointed caps as JSON: [{shape: 4|6|8|cone, on: part name|house|'' , x, y, z, width, depth, "
                 "height, overhang}]")
        self.argparser.add_argument(
            "--towers", action="store", type=str, default="",
            help="towers as JSON: [{shape: round|6|8, bottom: ground|cone|roof, x, z, width, base, height, "
                 "cone}]")
        self.argparser.add_argument(
            "--porches", action="store", type=str, default="",
            help="generated porches as JSON: [{style: shed|gable|hip|bay, face: front|back, x, width, depth, "
                 "height, rise, opening: arch|square|none, sides: open|solid, steps, base}]")
        self.argparser.add_argument(
            "--max_piece", action="store", type=float, default=1180.0,
            help="longest wall piece that fits on the laser bed")
        self.argparser.add_argument(
            "--test_fit", action="store", type=str, default="none", choices=["none", "only"],
            help="cut only small test pieces: a bit of wall with the matching bit of the front and floor")

    # ---- the drawing --------------------------------------------------------------------------

    def tw(self):
        return self.wall_thickness if self.wall_thickness > 0 else self.thickness

    def drawing(self):
        """dict with the outline area, cut holes, cut lines and engrave lines, in mm, y up, ground at 0."""
        if getattr(self, "_drawing", None) is None:
            self._drawing = self.read_drawing(self.profile or SAMPLE)
        return self._drawing

    def read_drawing(self, path, frame=None):
        """Read a drawing. frame = (x0, y1, scale) places it like the house drawing (for parts drawn
        in place on the same page); without it the outline is scaled to the finished width."""
        if not os.path.isfile(path):
            raise ValueError("can't find the drawing - load an SVG")
        items = _parse(path, os.path.getmtime(path))
        closed = [(cut, segs) for c, cut, segs in items if c]
        if not closed:
            raise ValueError(f"{os.path.basename(path)} has no closed shape to use as the outline")
        coarse = [(Polygon(_sample(segs, 1.0, 1e9)).buffer(0), cut, segs) for cut, segs in closed
                  if len(_sample(segs, 1.0, 1e9)) >= 3]
        outline_poly, _, outline_segs = max(coarse, key=lambda c: c[0].area)
        if frame is None:
            x0, y0, x1, y1 = outline_poly.bounds
            if x1 - x0 <= 0:
                raise ValueError("the outline has no width")
            scale = self.width / (x1 - x0)
        else:
            x0, y1, scale = frame

        def tf(pts):
            return [((x - x0) * scale, (y1 - y) * scale) for x, y in pts]

        area = Polygon(tf(_sample(outline_segs, scale, 0.5))).buffer(0)
        if area.geom_type != "Polygon":
            area = max(area.geoms, key=lambda g: g.area)
        cut_holes, cut_lines, engrave = [], [], []
        for c, cut, segs in items:
            if segs is outline_segs:
                continue
            pts = tf(_sample(segs, scale, 0.5))
            if len(pts) < 2:
                continue
            if c and len(pts) >= 3:
                shape = Polygon(pts).buffer(0)
                if not area.intersects(shape):
                    continue
                if cut:
                    cut_holes.append(shape.intersection(area))
                else:
                    engrave.append(pts + [pts[0]])
            else:
                (cut_lines if cut else engrave).append(pts)
        return {"area": area, "holes": cut_holes, "cut_lines": cut_lines, "engrave": engrave,
                "scale": scale, "frame": (x0, y1, scale)}

    def base(self):
        """(x0, x1) of the ground line."""
        a = self.drawing()["area"]
        foot = a.intersection(rect(-1, -1, a.bounds[2] + 1, 0.5))
        if foot.is_empty:
            raise ValueError("the outline needs a flat bottom for the ground")
        return foot.bounds[0], foot.bounds[2]

    def full(self):
        """The outline carried on down below the ground (so the wall ends square on the ground)."""
        bx0, bx1 = self.base()
        return self.drawing()["area"].union(rect(bx0, -50, bx1, 0.01))

    def roles(self, runs):
        """'in' (wall, between the front and back) or 'out' (roof, on top of them) for each run."""
        if self.roof == "flush":
            return ["in"] * len(runs)
        if self.roof_pieces.strip():
            try:
                picked = {int(v) for v in self.roof_pieces.replace(" ", "").split(",") if v}
            except ValueError:
                raise ValueError("roof pieces: give their numbers separated by commas, e.g. 2,3")
            return ["out" if i + 1 in picked else "in" for i in range(len(runs))]
        return self.auto_roles(runs)

    def auto_roles(self, runs, area=None, tilt=0.0):
        """Upright pieces are walls ('in'), the rest roof ('out'). For a part, `tilt` (degrees, + leans
        right) is undone first, so a tilted tower keeps its walls, and with its `area` any edge facing
        downwards (an underside) is a wall, never a roof."""
        roles = []
        for r in runs:
            if tilt:
                r = affinity.rotate(r, tilt, origin=(0, 0))
            if area is not None:
                mid = r.interpolate(0.5, normalized=True)
                a, b = r.interpolate(0.45, normalized=True), r.interpolate(0.55, normalized=True)
                tx, ty = b.x - a.x, b.y - a.y
                d = math.hypot(tx, ty) or 1.0
                nx, ny = -ty / d, tx / d
                probe = affinity.rotate(Point(mid.x + nx * 1.5, mid.y + ny * 1.5), -tilt, origin=(0, 0)) if tilt else                     Point(mid.x + nx * 1.5, mid.y + ny * 1.5)
                if area.contains(probe):
                    nx, ny = -nx, -ny                    # make it point outwards
                if ny < -0.3:
                    roles.append("in")                   # an underside
                    continue
            pts = list(r.coords)
            upright = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])
                          if abs(b[0] - a[0]) <= math.tan(math.radians(15)) * abs(b[1] - a[1]))
            roles.append("in" if upright > 0.5 * r.length else "out")
        return roles

    def sections(self):
        """One dict per piece of wall or roof, left to right (see hingeband.place_sections)."""
        if getattr(self, "_sections", None) is None:
            runs, convex = hingeband.outline_runs(self.full(), 0.0, self.tw(),
                                                  split_curves=self.roof == "lips")
            self._sections = hingeband.place_sections(self.full(), runs, convex, self.roles(runs),
                                                      self.tw(), self.finger, eave=self.eave,
                                                      cover=self.ridge, flare_len=self.flare_length,
                                                      flare_angle=self.flare if self.roof == "lips" else 0.0)
        return self._sections

    def silhouette(self, plain=False):
        """The house seen from the front: its outline plus the roof lying on top of it (plain: as if
        the roof had no stepped boards)."""
        key = "_silhouette_plain" if plain else "_silhouette"
        if getattr(self, key, None) is None:
            shapes = [self.drawing()["area"]]
            for k, sec in enumerate(self.sections()):
                if sec["role"] == "out":
                    shapes.append(sec["path"].buffer(self.tw() / 2, cap_style=2, join_style=2) if plain
                                  else self.section_shape(k))
            setattr(self, key, unary_union(shapes).buffer(0))
        return getattr(self, key)

    def piece_at(self, point):
        """Index of the house's wall or roof piece at (or next to) a point in the front view."""
        best, best_d = None, self.tw()
        for k, sec in enumerate(self.sections()):
            d = self.section_shape(k).distance(point)
            if d <= best_d:
                best, best_d = k, d
        return best

    def section_shape(self, k):
        """Piece k seen from the front: its strip, or a stepped roof's boards."""
        st = self.stepped()
        if k in st:
            return unary_union(st[k]["boards"])
        return self.sections()[k]["path"].buffer(self.tw() / 2, cap_style=2, join_style=2)

    def house_parts(self):
        if getattr(self, "_parts", None) is None:
            specs = []
            if self.parts_json().strip():
                try:
                    specs = json.loads(self.parts_json())
                except ValueError:
                    raise ValueError("the parts list isn't readable")
            self._parts = [Part(self, sp, i) for i, sp in enumerate(specs)]
        return self._parts

    def parts_json(self):
        return self.extra_parts or ""

    def house_porches(self):
        if getattr(self, "_porches", None) is None:
            specs = []
            if (self.porches or "").strip():
                try:
                    specs = json.loads(self.porches)
                except ValueError:
                    raise ValueError("the porches list isn't readable")
            self._porches = [Porch(self, sp, i) for i, sp in enumerate(specs)]
        return self._porches

    def house_caps(self):
        if getattr(self, "_caps", None) is None:
            specs = []
            if (self.caps or "").strip():
                try:
                    specs = json.loads(self.caps)
                except ValueError:
                    raise ValueError("the caps list isn't readable")
            # roofs chosen on a part or a tower are caps fitted to its top
            owners = []
            if self.parts_json().strip():
                owners += list(zip(json.loads(self.parts_json()), self.house_parts()))
            if (self.towers or "").strip():
                owners += list(zip(json.loads(self.towers), self.house_towers()))
            for sp, owner in owners:
                shape = str(sp.get("roof", "") or "")
                if shape == "match":
                    shape = "cone" if str(sp.get("shape", "round")) == "round" else str(sp.get("shape"))
                if shape:
                    specs.append({"shape": shape, "on": owner.name, "name": f"{owner.name} roof",
                                  "height": sp.get("roof_height", 40), "overhang": sp.get("roof_overhang", 4),
                                  "gores": sp.get("roof_gores", 8)})
            self._caps = [Cap(self, sp, i) for i, sp in enumerate(specs)]
            towers = {tr.name for tr in self.house_towers()}
            for cap in self._caps:
                if cap.on and cap.on not in towers:
                    self.trim_cap(cap)
        return self._caps

    def trim_cap(self, cap):
        """A cap's eave stops short of the house where it reaches over it (a part beside the house)."""
        t, D, ov = self.thickness, self.depth, self.roof_overhang
        plate = cap.build()["pieces"][0]
        sil = self.silhouette().intersection(rect(-1e5, cap.y0, 1e5, cap.y0 + t))
        if sil.is_empty:
            return
        z0, z1 = (-ov, 2 * t + D + ov) if self.roof == "lips" else (0.0, 2 * t + D)
        house = unary_union([rect(g.bounds[0], z0, g.bounds[2], z1) for g in getattr(sil, "geoms", [sil]) if g.area > 0.01])
        if not house.is_empty and plate.shape.intersects(house):
            g = plate.shape.difference(house.buffer(0.3, join_style=2))
            plate.shape = max(getattr(g, "geoms", [g]), key=lambda q: q.area)
        # the faces (or cone) stop short of the house's roof where they lean over it
        S = self.silhouette().buffer(0.3, join_style=2)
        for pc in cap.build()["pieces"][1:]:
            if pc.origin is None or "cone" in pc.name or "wedge" in pc.name:
                continue
            x0, y0, x1, y1 = pc.shape.bounds
            step = 0.4
            U, V = np.meshgrid(np.arange(x0, x1 + step, step), np.arange(y0, y1 + step, step))
            hit = np.zeros(U.shape, dtype=bool)
            for w in (0.0, pc.t / 2, pc.t):
                P = [pc.origin[i] + pc.u[i] * U + pc.v[i] * V + pc.n[i] * w for i in range(3)]
                hit |= (P[2] >= z0 - 0.3) & (P[2] <= z1 + 0.3) & shapely.contains_xy(S, P[0], P[1])
            if not hit.any():
                continue
            cells = [rect(u - step / 2, v - step / 2, u + step / 2, v + step / 2) for u, v in zip(U[hit], V[hit])]
            g = pc.shape.difference(unary_union(cells).buffer(0.2, join_style=2))
            if g.is_empty:
                raise ValueError(f"{cap.name}: it is all inside the house's roof - move the part away from the house")
            pc.shape = max(getattr(g, "geoms", [g]), key=lambda q: q.area)

    def house_towers(self):
        if getattr(self, "_towers", None) is None:
            specs = []
            if (self.towers or "").strip():
                try:
                    specs = json.loads(self.towers)
                except ValueError:
                    raise ValueError("the towers list isn't readable")
            self._towers = [Tower(self, sp, i) for i, sp in enumerate(specs)]
        return self._towers

    def part_slots(self, k):
        out = []
        for p in self.house_parts():
            out += p.house_slots().get(k, [])
        for tw in self.house_towers():
            out += tw.section_slots().get(k, [])
        return out

    def pieces(self):
        """Every wall piece: (section, start, end, keyhole left, keyhole right)."""
        out = []
        for k, sec in enumerate(self.sections()):
            path, fingers = sec["path"], sec["fingers"]
            L = path.length
            n = hingeband.piece_count(L, fingers, self.tw(), self.max_piece)
            xs = [0.0] + hingeband.split_points(L, fingers, n, self.tw()) + [L]
            out += [(k, a, b, a > 0, b < L) for a, b in zip(xs, xs[1:])]
        return out

    # ---- parts ----------------------------------------------------------------------------------

    def front_tabs(self):
        """(x0, x1) of the front's (and back's) tabs into the floor."""
        if self.floor == "none":
            return []
        bx0, bx1 = self.base()
        f = self.finger
        n = max(2, round((bx1 - bx0) / (2 * f)))
        q = (bx1 - bx0) / n
        return [(bx0 + (i + 0.25) * q, bx0 + (i + 0.75) * q) for i in range(n)]

    def end_tab_spans(self, D=None):
        return hingeband.finger_spans(self.depth if D is None else D, self.finger, min_n=1)

    def panel(self, features=True, face="front"):
        """The front (the back is its mirror image of panel(face='back'))."""
        d, t = self.drawing(), self.thickness
        slots, roof_tabs = [], []
        for sec in self.sections():
            if sec["role"] == "in":
                slots += hingeband.path_slots(sec["path"], sec["fingers"], self.tw(), self.full(), open_out=True)
            else:
                # tabs up through the roof: from the outline to the roof's top face, narrowing to the tip
                # as the roof is a bent piece (taper_path_tabs)
                roof_tabs += taper_path_tabs(sec["path"], sec["fingers"], self.tw(), self.full())
        st = self.stepped()
        if st:
            # (a stepped roof's boards are flat: their tabs stay square)
            roof_tabs = [g for k, sec in enumerate(self.sections()) if sec["role"] == "out" and k not in st
                         for g in taper_path_tabs(sec["path"], sec["fingers"], self.tw(), self.full())]
            roof_tabs += [g for info in st.values() for g in info["tabs"]]
        tabs = [rect(a, -t, b, 0.01) for a, b in self.front_tabs()] + roof_tabs
        shape = unary_union([self.front_shape()] + tabs).difference(unary_union(slots))
        if features and d["holes"]:
            shape = shape.difference(unary_union(d["holes"]))
        porch = [g for p in self.house_parts() if p.join == face for g in p.face_slots()]
        porch += [g for p in self.house_porches() if p.face == face for g in p.house_slots()]
        porch += [g for tw in self.house_towers() for g in tw.face_slots(face)]
        porch += self.tower_cuts_face(face)
        if porch:
            shape = shape.difference(unary_union(porch))
        return shape

    # ---- towers passing through the house ---------------------------------------------------------

    def tower_cuts_face(self, face):
        """Where towers pass through the front (or back): holes in its front view."""
        t, D = self.thickness, self.depth
        zs = (0.05, t / 2, t - 0.05) if face == "front" else (t + D + 0.05, t + D + t / 2, 2 * t + D - 0.05)
        out = []
        for tr in self.house_towers():
            _, (x0, y0, z0, x1, y1, z1) = tr.solid()
            if z1 < min(zs) or z0 > max(zs):
                continue
            g = tr.cut(lambda U, V: [(U, V, np.full(U.shape, z)) for z in zs], x0, x1, y0, y1)
            if g is not None:
                out.append(g)
        return out

    def tower_cuts_band(self, k, a0, a1, H, z_of, v0=0.0, v1=None):
        """Where towers pass through wall or roof piece k between a0 and a1 along it: holes in its
        flat coordinates (x along it, y across, v0..v1, default 0..H). z_of(y) is how far back y across it lies."""
        towers = self.house_towers()
        if not towers:
            return []
        sec = self.sections()[k]
        path, tw = sec["path"], self.tw()
        out = []
        for tr in towers:
            _, (x0, y0, z0, x1, y1, z1) = tr.solid()
            # where along the piece it comes near the tower
            ss = [a0 + (a1 - a0) * i / 200 for i in range(201)]
            near = [s for s in ss if x0 - tw <= path.interpolate(s).x <= x1 + tw and y0 - tw <= path.interpolate(s).y <= y1 + tw]
            if not near:
                continue
            s0, s1 = max(a0, min(near) - 1), min(a1, max(near) + 1)
            frames = {}

            def to3d(U, V):
                P = np.zeros(U.shape + (2,))
                N = np.zeros(U.shape + (2,))
                for i, s in enumerate(U[0]):
                    if s not in frames:
                        frames[s] = hingeband.path_frame(path, s, self.full())
                    (px, py), _, (nx, ny) = frames[s]
                    P[:, i] = (px, py)
                    N[:, i] = (nx, ny)
                Z = z_of(V)
                return [(P[..., 0] + N[..., 0] * o, P[..., 1] + N[..., 1] * o, Z) for o in (-tw / 2, 0.0, tw / 2)]
            g = tr.cut(to3d, s0, s1, v0, H if v1 is None else v1)
            if g is not None:
                out.append(g)
        return out

    def wall_geometry(self, k, a0, a1, kl, kr):
        outline, lines = self._wall_geometry(k, a0, a1, kl, kr)
        sec = self.sections()[k]
        t, D, ov = self.thickness, self.depth, self.roof_overhang
        if sec["role"] == "out":
            H, z_of, v0, v1 = D + 2 * t + 2 * ov, (lambda v: v - ov), 0.0, D + 2 * t + 2 * ov
        else:
            H, z_of, v0, v1 = D, (lambda v: v + t), -t, D + t          # the fingers too
        cuts = self.tower_cuts_band(k, a0, a1, H, z_of, v0, v1)
        if cuts:
            hole = unary_union(cuts)
            outline = outline.difference(hole)
            # bits left cut off from the piece (an end tab under the tower) aren't cut at all
            bits = [g for g in getattr(outline, "geoms", [outline]) if g.area >= 4 * self.finger * t]
            outline = unary_union(bits) if bits else outline
            kept = []
            for a, b in lines:
                g = LineString([a, b]).difference(hole.buffer(self.wall_settings()[0]))
                for q in getattr(g, "geoms", [g]):
                    if q.geom_type == "LineString" and q.length > 0.5:
                        kept.append((q.coords[0], q.coords[-1]))
            lines = kept
        return outline, lines

    def floor_geometry(self):
        """The floor in plan, with the stand's tenon slots."""
        fl = self._floor_geometry()
        st = self.house_stand()
        if fl is None or st is None:
            return fl
        return fl.difference(unary_union(st.slots()))

    def house_stand(self):
        """The stand under the floor, or None."""
        if self.stand == "none":
            return None
        if getattr(self, "_stand", None) is None:
            if self.floor == "none":
                raise ValueError("a stand needs the house to have a floor")
            t, D, tw = self.thickness, self.depth, self.tw()
            bx0, bx1 = self.base()
            solid = self._floor_geometry().intersection(rect(bx0 + tw + 1, t + 1, bx1 - tw - 1, t + D - 1))
            self._stand = Stand(self, ((bx0 + bx1) / 2, t + D / 2), -t, t, solid, (0.0, -1.0), "the floor",
                                footprint=self._floor_geometry().convex_hull)
        return self._stand

    def _floor_geometry(self):
        """The floor in plan: x across like the front, y from the front's outside face backwards."""
        if self.floor == "none":
            return None
        t, D, tw = self.thickness, self.depth, self.tw()
        bx0, bx1 = self.base()
        yf = self.yard_front if self.floor == "yard" else 0.0
        ys = self.yard_sides if self.floor == "yard" else 0.0
        yb = self.yard_back if self.floor == "yard" else 0.0
        foot = rect(bx0, 0, bx1, 2 * t + D)
        holes = []
        for p in list(self.house_parts()) + list(self.house_porches()) + list(self.house_towers()):
            fp = p.floor_parts()
            if fp is not None:
                foot = foot.union(fp[0])
                holes += fp[1]
        if self.floor == "yard":
            fx0, fz0, fx1, fz1 = foot.bounds
            plate = rect(fx0 - ys, fz0 - yf, fx1 + ys, fz1 + yb)
        else:
            plate = foot if foot.geom_type == "Polygon" else foot.convex_hull
        towers = self.house_towers()
        fronts = (self.panel(features=False), self.panel(features=False, face="back")) if towers else None
        for a, b in self.front_tabs():
            for i, (z0, z1) in enumerate(((0, t), (t + D, 2 * t + D))):     # front, back
                if fronts is None or fronts[i].contains(Point((a + b) / 2, -t / 2)):
                    holes.append(rect(a, z0, b, z1))
        secs = self.sections()
        # the end walls' tabs (any cut away inside a tower get no hole)
        for k, a0, a1, kl, kr in self.pieces():
            sec = secs[k]
            if sec["role"] != "in" or not ((k == 0 and a0 == 0) or (k == len(secs) - 1 and a1 >= sec["path"].length - 1e-6)):
                continue
            outline = self.wall_geometry(k, a0, a1, kl, kr)[0] if self.house_towers() else None
            for end, s, xy in ((0, -t / 2, sec["path"].coords[0]), (1, sec["path"].length + t / 2, sec["path"].coords[-1])):
                if (end == 0 and (k != 0 or a0 != 0)) or (end == 1 and (k != len(secs) - 1 or a1 < sec["path"].length - 1e-6)):
                    continue
                for a, b in self.end_tab_spans():
                    if outline is not None and not outline.contains(Point(s, (a + b) / 2)):
                        continue                                 # that tab is cut away inside a tower
                    holes.append(rect(xy[0] - tw / 2, t + a, xy[0] + tw / 2, t + b))
        if self.light_hole > 0:
            holes.append(Point((bx0 + bx1) / 2, t + D / 2).buffer(self.light_hole / 2, quad_segs=32))
        return plate.difference(unary_union(holes))

    def front_shape(self):
        """The front's outline, with the steps under a stepped roof's boards."""
        st = self.stepped()
        if not st:
            return self.drawing()["area"]
        fill = unary_union([self.drawing()["area"]] + [g for info in st.values() for g in info["fill"]])
        return fill.difference(unary_union([g for info in st.values() for g in info["boards"]])).buffer(0)

    def gable_trim_shape(self):
        """Trim along the roof's edge on the front (and back), in the front view."""
        if self.gable_trim <= 0 or self.roof != "lips":
            return None
        area, tw = self.drawing()["area"], self.tw()
        bands = []
        for sec in self.sections():
            if sec["role"] == "out":
                bands.append(sec["path"].buffer(tw / 2 + self.gable_trim, cap_style=2, join_style=2))
        if not bands:
            return None
        return unary_union(bands).intersection(area).buffer(0)

    # ---- stepped roof ---------------------------------------------------------------------------

    def stepped(self):
        """For each straight roof section built from stepped boards: {k: info}. Each board lies one
        board thickness further out than the one below, laps over it, and stands on the front and
        back, whose edge steps up under it. info: boards (front view), fill (the front's steps),
        tabs (the front's tabs up through the boards), tiers [(start, end, finger spans)] along the
        slope from the eave, and what's needed to place things on them."""
        if getattr(self, "_stepped", None) is not None:
            return self._stepped
        self._stepped = {}
        if self.roof_surface != "stepped" or self.roof != "lips":
            return self._stepped
        tw, tt, n = self.tw(), self.tier_t(), max(1, self.roof_tiers)
        area = self.drawing()["area"]
        secs = self.sections()
        lines = {}
        for k, sec in enumerate(secs):
            if sec["role"] != "out" or not sec["straight"]:
                continue
            c = list(sec["path"].coords)
            flip = c[0][1] > c[-1][1]                       # the eave is the lower end
            E, R = (c[-1], c[0]) if flip else (c[0], c[-1])
            L = math.dist(E, R)
            d = ((R[0] - E[0]) / L, (R[1] - E[1]) / L)
            nrm = (-d[1], d[0])
            M = ((E[0] + R[0]) / 2, (E[1] + R[1]) / 2)
            if not area.contains(Point(M[0] - nrm[0] * (tw / 2 + 1), M[1] - nrm[1] * (tw / 2 + 1))):
                nrm = (-nrm[0], -nrm[1])
            U = (E[0] - nrm[0] * tw / 2, E[1] - nrm[1] * tw / 2)  # the underside at the eave
            core = sec["core"]
            if flip:
                core = (L - core[1], L - core[0])
            b = [L * i / n for i in range(n + 1)]
            S = [0.0] + [b[i] - self.tier_lap for i in range(1, n)]
            T = b[1:]
            lines[k] = {"U": U, "d": d, "nrm": nrm, "L": L, "S": S, "T": T, "b": b, "core": core, "flip": flip,
                        "lap_end": None}
        # ridges: the covering side's top board runs on until its underside meets the other's top face
        for k in list(lines):
            j = k + 1
            if j not in lines:
                continue
            A, B = (lines[k], lines[j]) if self.ridge == "left" else (lines[j], lines[k])
            nA, nB = len(A["T"]) - 1, len(B["T"]) - 1
            pA = self._at(A, 0.0, nA * tt)
            pB = self._at(B, 0.0, (nB + 1) * tt)
            P = _meet(pA, A["d"], pB, B["d"])
            if P is None:
                continue
            A["T"][-1] = max(A["S"][-1] + 1, _along(A, P, nA * tt))
            B["T"][-1] = max(B["S"][-1] + 1, _along(B, P, (nB + 1) * tt))
            A["lap_end"] = ("over", B, nB)
            B["lap_end"] = ("under", A, nA)
        for k, info in lines.items():
            boards, fill, tabs, tiers = [], [], [], []
            for i, (s0, s1) in enumerate(zip(info["S"], info["T"])):
                boards.append(self._quad(info, s0, s1, i * tt, (i + 1) * tt))
                # where the front stands under this board
                f0 = max(info["b"][i], info["core"][0])
                f1 = min(s1, info["core"][1])
                spans = []
                if i > 0 and f1 > f0:
                    fill.append(self._quad(info, f0, f1, 0.0, i * tt))
                g0, g1 = f0 + 1.5, f1 - (tt + 1.5 if i == len(info["T"]) - 1 else 1.5)
                if g1 - g0 >= 6:
                    spans = [(g0 + a, g0 + c) for a, c in hingeband.finger_spans(g1 - g0, self.finger, min_n=1)]
                for a, c in spans:
                    tabs.append(self._quad(info, a, c, i * tt - 0.01, (i + 1) * tt))
                tiers.append((s0, s1, spans))
            info.update({"boards": boards, "fill": fill, "tabs": tabs, "tiers": tiers})
        # fill the front under the ridge, between the two top boards
        for k, info in lines.items():
            if not info["lap_end"] or info["lap_end"][0] != "over":
                continue
            B, nB = info["lap_end"][1], info["lap_end"][2]
            nA = len(info["T"]) - 1
            hull = unary_union([info["boards"][-1], B["boards"][-1],
                                self._quad(info, info["S"][-1], info["T"][-1], 0.0, nA * tt + 0.01),
                                self._quad(B, B["S"][-1], B["T"][-1], 0.0, nB * tt + 0.01)]).convex_hull
            hull = hull.intersection(_below(self._at(info, 0, nA * tt), info["d"], info["nrm"]))
            hull = hull.intersection(_below(self._at(B, 0, (nB + 1) * tt), B["d"], B["nrm"]))
            info["fill"].append(hull)
        self._stepped = lines
        return self._stepped

    def tier_t(self):
        return self.tier_thickness if self.tier_thickness > 0 else self.tw()

    @staticmethod
    def _at(info, s, off):
        U, d, nrm = info["U"], info["d"], info["nrm"]
        return (U[0] + d[0] * s + nrm[0] * off, U[1] + d[1] * s + nrm[1] * off)

    def _quad(self, info, s0, s1, o0, o1):
        return Polygon([self._at(info, s0, o0), self._at(info, s1, o0), self._at(info, s1, o1),
                        self._at(info, s0, o1)])

    def stepped_pieces(self, k):
        """The boards of a stepped section, flat: [(outline, slots-free length, label bits)], x up the
        slope from the board's lower edge, y across the roof."""
        info = self.stepped()[k]
        t, D, ov = self.thickness, self.depth, self.roof_overhang
        H = D + 2 * t + 2 * ov
        L = info["L"]
        extra = self.part_slots(k)
        out = []
        for i, (s0, s1, spans) in enumerate(info["tiers"]):
            slots = []
            for a, c in spans:
                slots += [rect(a - s0, ov, c - s0, ov + t), rect(a - s0, ov + t + D, c - s0, ov + 2 * t + D)]
            for r in extra:
                x0, y0, x1, y1 = r.bounds
                if info["flip"]:
                    x0, x1 = L - x1, L - x0
                if s0 + 1 <= x0 and x1 <= s1 - 1 and (i == len(info["tiers"]) - 1 or x1 <= info["b"][i + 1]):
                    slots.append(rect(x0 - s0, y0, x1 - s0, y1))
            shape = rect(0, 0, s1 - s0, H)
            if slots:
                shape = shape.difference(unary_union(slots))
            # cut round towers passing through it
            tt, U, d, nrm = self.tier_t(), info["U"], info["d"], info["nrm"]

            def to3d(X, Y, i=i, s0=s0):
                return [(U[0] + d[0] * (s0 + X) + nrm[0] * (i * tt + w), U[1] + d[1] * (s0 + X) + nrm[1] * (i * tt + w),
                         Y - ov) for w in (0.0, tt / 2, tt)]
            cuts = [g for tr in self.house_towers() for g in [tr.cut(to3d, 0.0, s1 - s0, 0.0, H)] if g is not None]
            if cuts:
                shape = shape.difference(unary_union(cuts))
                bits = [g for g in getattr(shape, "geoms", [shape]) if g.area >= 4 * self.finger * t]
                shape = unary_union(bits) if bits else shape
            out.append(shape)
        return out

    def ring(self):
        """Each wall and roof piece seen from the front, with how far back it reaches (for the
        preview): [(shape, z from, z to)] with z = 0 at the front's outside face, going back."""
        t, D, ov = self.thickness, self.depth, self.roof_overhang
        out = []
        st = self.stepped()
        for k, sec in enumerate(self.sections()):
            if k in st:
                out += [(g, -ov, 2 * t + D + ov) for g in st[k]["boards"]]
                continue
            g = sec["path"].buffer(self.tw() / 2, cap_style=2, join_style=2)
            if sec["role"] == "in":
                out.append((g, t, t + D))
            else:
                out.append((g, -ov, 2 * t + D + ov))
        trim = self.gable_trim_shape()
        if trim is not None:
            out += [(trim, -t, 0.0), (trim, 2 * t + D, 3 * t + D)]
        return out

    # ---- checks ---------------------------------------------------------------------------------

    def check(self):
        t, tw = self.thickness, self.tw()
        if self.width < 30:
            raise ValueError("the house must be at least 30 mm wide")
        if self.depth < 10:
            raise ValueError("the house must be at least 10 mm deep")
        bx0, bx1 = self.base()
        if bx1 - bx0 < 4 * self.finger:
            raise ValueError("the ground line is too short: the outline needs a wider flat bottom")
        self.sections()
        for p in self.house_parts():
            p.sections()
            p.house_slots()
        for pr in self.house_porches():
            pr.build()
        for tower in self.house_towers():
            tower.build()
            tower.section_slots()
        for cap in self.house_caps():
            cap.build()
        if self.house_stand() is not None:
            self.house_stand().build()
        if self.floor != "none" and self.light_hole > 0:
            if self.light_hole > min(bx1 - bx0 - 2 * tw, self.depth) - 6:
                raise ValueError("the light hole is bigger than the inside of the house")
        pieces = self.pieces()
        if any(kl or kr for _, _, _, kl, kr in pieces):
            c = self.hinge_bridge if self.hinge_bridge > 0 else tw
            if self.depth < 2 * (hingeband.key_dims(tw)[0] + c):
                raise ValueError("the house is too shallow for the keyhole joints between long wall pieces")

    # ---- drawing --------------------------------------------------------------------------------

    def mat(self, label, thickness=None):
        t = self.thickness if thickness is None else thickness
        return f"{label} - {round(t, 2):g} mm"

    def draw_extras(self, mirror):
        """Engraving and cut lines on the front or (mirrored) back."""
        d = self.drawing()
        W = d["area"].bounds[2]

        def place(pts):
            return [((W - x) if mirror else x, y) for x, y in pts]

        def draw(dx, dy):
            for pts in d["engrave"]:
                self.draw_polyline(place(pts), dx, dy, Color.ETCHING)
            for pts in d["cut_lines"]:
                self.draw_polyline(place(pts), dx, dy, Color.INNER_CUT)
        return draw

    def draw_polyline(self, pts, dx, dy, color):
        self.ctx.stroke()
        self.set_source_color(color)
        self.ctx.move_to(pts[0][0] + dx, pts[0][1] + dy)
        for x, y in pts[1:]:
            self.ctx.line_to(x + dx, y + dy)
        self.ctx.stroke()
        self.set_source_color(Color.OUTER_CUT)

    def wall_settings(self):
        tw = self.tw()
        c = self.hinge_bridge if self.hinge_bridge > 0 else tw
        sp = self.hinge_spacing if self.hinge_spacing > 0 else tw / 2
        return c, sp

    def _wall_geometry(self, k, a0, a1, kl, kr):
        t, tw = self.thickness, self.tw()
        c, sp = self.wall_settings()
        secs = self.sections()
        sec = secs[k]
        path, fingers, straight = sec["path"], sec["fingers"], sec["straight"]
        if sec["role"] == "out":
            # roof: wider than the house by the overhang, with slots for the front's and back's tabs
            ov, D = self.roof_overhang, self.depth
            slots = []
            for a, b in fingers:
                if a >= a0 - 0.01 and b <= a1 + 0.01:
                    slots += [rect(a, ov, b, ov + t), rect(a, ov + t + D, b, ov + 2 * t + D)]
            slots += [r for r in self.part_slots(k) if a0 - 0.01 <= r.bounds[0] and r.bounds[2] <= a1 + 0.01]
            return hingeband.band_piece(a0, a1, D + 2 * t + 2 * ov, 0, 0, [], slots, tw, c, sp, self.hinge_cut,
                                        key_left=kl, key_right=kr, hinge=not straight,
                                        hinge_spans=sec.get("hinge_spans"))
        ends = {}
        if self.floor != "none":
            if k == 0 and a0 == 0:
                ends["left"] = self.end_tab_spans()
            if k == len(secs) - 1 and a1 >= path.length - 1e-6:
                ends["right"] = self.end_tab_spans()
        extra = [r for r in self.part_slots(k) if a0 - 0.01 <= r.bounds[0] and r.bounds[2] <= a1 + 0.01]
        return hingeband.band_piece(a0, a1, self.depth, t, t, fingers, extra, tw, c, sp, self.hinge_cut,
                                    key_left=kl, key_right=kr, hinge=not straight,
                                    end_tabs=ends, end_tab_len=t)

    def render(self):
        self.check()
        if self.test_fit == "only":
            self.render_test_fit()
            return
        tw = self.tw()
        front = self.panel()
        self.render_geom(front, self.mat("front"), "right", before=self.draw_extras(False))
        W = self.drawing()["area"].bounds[2]
        back = affinity.scale(self.panel(features=self.back == "same", face="back"), xfact=-1, origin=(W / 2, 0))
        self.render_geom(back, self.mat("back (outside face up)"), "right",
                         before=self.draw_extras(True) if self.back == "same" else None)
        fl = self.floor_geometry()
        if fl is not None:
            self.render_geom(fl, self.mat("yard" if self.floor == "yard" else "floor"), "right")
        trim = self.gable_trim_shape()
        if trim is not None:
            self.render_geom(trim, self.mat("gable trim, front", self.thickness), "right")
            self.render_geom(affinity.scale(trim, xfact=-1, origin=(W / 2, 0)),
                             self.mat("gable trim, back", self.thickness), "right")
        pieces = self.pieces()
        n = len(pieces)
        secs = self.sections()
        st = self.stepped()
        for k in st:
            boards = self.stepped_pieces(k)
            for j, shape in enumerate(boards):
                L = shape.bounds[2]
                etch = self.shingle_lines({"path": LineString([(0, 0), (L, 0)])}, 0, L, shape.bounds[3])

                def before(dx, dy, etch=etch):
                    for pts in etch:
                        if len(pts) > 1:
                            self.draw_polyline(pts, dx, dy, Color.ETCHING)
                self.render_geom(shape, self.mat(f"roof {k + 1} board {j + 1} of {len(boards)} from the eave, "
                                                 f"engraved side up", self.tier_t()), "up", before=before)
        for i, (k, a0, a1, kl, kr) in enumerate(pieces):
            if k in st:
                continue
            outline, lines = self.wall_geometry(k, a0, a1, kl, kr)
            kind = "flat" if secs[k]["straight"] else "hinge"
            what = "roof" if secs[k]["role"] == "out" else "wall"
            label = f"{what} {i + 1} of {n} ({kind})"
            self.render_roof_piece(secs[k], outline, lines, a0, a1, label)
        for p in self.house_parts():
            self.render_part(p)
        for pr in self.house_porches():
            for piece in pr.build()["pieces"]:
                self.render_geom(piece.shape, self.mat(piece.name, piece.t), "right")
        for tower in self.house_towers():
            for piece in tower.build()["pieces"]:
                self.render_geom(piece.shape, self.mat(piece.name, piece.t), "right", getattr(piece, "lines", []))
        for cap in self.house_caps():
            for piece in cap.build()["pieces"]:
                self.render_geom(piece.shape, self.mat(piece.name, piece.t), "right", getattr(piece, "lines", []))
        if self.house_stand() is not None:
            for piece in self.house_stand().pieces():
                def etch(dx, dy, piece=piece):
                    for pts in piece.engrave:
                        if len(pts) > 1:
                            self.draw_polyline(pts, dx, dy, Color.ETCHING)
                self.render_geom(piece.shape, self.mat(piece.name, piece.t), "right", piece.lines, before=etch)

    def render_part(self, p):
        tw, W = self.tw(), self.drawing()["area"].bounds[2]

        def extras(mirror):
            def draw(dx, dy):
                for pts in p.engrave:
                    self.draw_polyline([((W - x) if mirror else x, y) for x, y in pts], dx, dy, Color.ETCHING)
                for pts in p.cut_lines:
                    self.draw_polyline([((W - x) if mirror else x, y) for x, y in pts], dx, dy, Color.INNER_CUT)
            return draw

        if p.has_front:
            label = p.name if p.join == "parapet" else f"{p.name} front"
            self.render_geom(p.panel(), self.mat(label), "right", before=extras(False))
        if p.has_back:
            back = affinity.scale(p.panel(features=self.back == "same"), xfact=-1, origin=(W / 2, 0))
            self.render_geom(back, self.mat(f"{p.name} back (outside face up)"), "right",
                             before=extras(True) if self.back == "same" else None)
        pieces = p.pieces()
        secs = p.sections()
        for i, (k, a0, a1, kl, kr) in enumerate(pieces):
            outline, lines = p.wall_geometry(k, a0, a1, kl, kr)
            kind = "flat" if secs[k]["straight"] else "hinge"
            what = "roof" if secs[k]["role"] == "out" else "wall"
            self.render_roof_piece(secs[k], outline, lines, a0, a1, f"{p.name} {what} {i + 1} of {len(pieces)} ({kind})")

    # ---- roof finishes ----------------------------------------------------------------------------

    def eave_end(self, sec):
        """Which end of a roof piece's path is lower (its eave): 0 for the start, 1 for the end."""
        c = sec["path"].coords
        return 0 if c[0][1] <= c[-1][1] else 1

    def shingle_lines(self, sec, a0, a1, H):
        """Engraved shingle courses for a roof piece from a0 to a1 along it, H wide: polylines in the
        piece's flat coordinates (x along the roof, y across), counted up from the eave."""
        L = sec["path"].length
        row, sw = self.shingle_row, self.shingle_width
        up_from_start = self.eave_end(sec) == 0
        out = []
        n = int(L // row)
        for k in range(1, n + 1):
            x = k * row if up_from_start else L - k * row          # lower edge of the next row up
            toward_eave = -1 if up_from_start else 1
            if not (a0 < x < a1):
                continue
            if self.shingle_shape == "round":
                y = (k % 2) * sw / 2 - sw
                while y < H:
                    pts = []
                    for j in range(13):
                        u = j / 12
                        yy = min(max(y + u * sw, 0.0), H)
                        pts.append((x + toward_eave * 0.4 * row * math.sin(math.pi * u), yy))
                    out.append(pts)
                    y += sw
            else:
                out.append([(x, 0.0), (x, H)])
                if self.shingle_shape == "square":
                    # joints in the row below this edge, staggered row to row
                    xb = x + toward_eave * row
                    y = (k % 2) * sw / 2 + sw
                    while y < H:
                        out.append([(min(x, xb), y), (max(x, xb), y)])
                        y += sw
        # keep them on the piece
        return [[(px, py) for px, py in pts if a0 <= px <= a1] for pts in out]

    def tier_strips(self, sec, H):
        """Shingle tiers for a roof piece: strips the full width of the roof (H), each 2 rows tall,
        stacked from the eave up, with their lower edge cut to the shingle shape. In the strip's own
        coordinates: x across the roof, y up from its lower edge."""
        L = sec["path"].length
        row, sw = self.shingle_row, self.shingle_width
        n = max(1, math.ceil(L / row))
        strips = []
        for k in range(n):
            h = min(2 * row, L - k * row)
            if h < row * 0.5:
                break
            edge = [(0.0, 0.0)]
            if self.shingle_shape == "round":
                x = 0.0
                while x < H - 1e-6:
                    w = min(sw, H - x)
                    edge += [(x + w * j / 12, -0.4 * row * math.sin(math.pi * j / 12) * (w / sw)) for j in range(1, 13)]
                    x += w
            elif self.shingle_shape == "square":
                x, i = 0.0, 0
                while x < H - 1e-6:
                    w = min(sw, H - x)
                    if i % 2:
                        edge += [(x, -0.3 * row), (x + w, -0.3 * row)]
                    edge.append((x + w, 0.0))
                    x += w
                    i += 1
            edge += [(H, 0.0), (H, h), (0.0, h)]
            strips.append(Polygon(edge).buffer(0))
        return strips

    def render_roof_piece(self, sec, outline, lines, a0, a1, label):
        tw = self.tw()
        if sec["role"] != "out" or self.roof_surface == "plain":
            self.render_geom(outline, self.mat(label, tw), "up", lines)
            return
        H = outline.bounds[3] - outline.bounds[1]
        if self.roof_surface in ("engraved", "stepped"):
            etch = self.shingle_lines(sec, a0, a1, H)
            y0 = outline.bounds[1]

            def before(dx, dy):
                for pts in etch:
                    if len(pts) > 1:
                        self.draw_polyline([(x, y + y0) for x, y in pts], dx, dy, Color.ETCHING)
            self.render_geom(outline, self.mat(label + ", engraved side up", tw), "up", lines, before=before)
            return
        self.render_geom(outline, self.mat(label, tw), "up", lines)
        if a0 == 0:      # the strips for the whole roof piece, once, stacked together
            strips = self.tier_strips(sec, H)
            placed, y = [], 0.0
            for strip in strips:
                placed.append(affinity.translate(strip, 0, y - strip.bounds[1]))
                y += strip.bounds[3] - strip.bounds[1] + 3
            name = label.split(" (")[0].replace(" of ", "/")
            self.render_geom(unary_union(placed), self.mat(f"{name}: {len(strips)} shingle rows, eave row at the bottom"), "up")

    def render_test_fit(self):
        """A bit of wall (a curved one when there is one) with the matching bit of the front, and a
        floor corner when there is a floor."""
        secs = self.sections()
        k = next((i for i, s in enumerate(secs) if not s["straight"]), 0)
        path, fingers = secs[k]["path"], secs[k]["fingers"]
        p = (secs[k]["core"][1] - secs[k]["core"][0]) / len(fingers)
        a0 = secs[k]["core"][0]
        a1 = min(path.length, a0 + 3 * p)
        outline, lines = self.wall_geometry(k, a0, a1, False, False)
        self.render_geom(outline, self.mat("test " + ("roof" if secs[k]["role"] == "out" else "wall"), self.tw()),
                         "up", lines)
        near = path.interpolate((a0 + a1) / 2).buffer((a1 - a0) / 2 + 15)
        self.render_geom(self.panel(features=False).intersection(near), self.mat("test front"), "right")
        fl = self.floor_geometry()
        if fl is not None:
            bx0, _ = self.base()
            corner = rect(bx0 - 5, -5, bx0 + 4 * self.finger, self.thickness + 4 * self.finger)
            self.render_geom(fl.intersection(corner), self.mat("test floor corner"), "right")

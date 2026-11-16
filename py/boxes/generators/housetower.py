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

"""Towers for HouseFromProfile: a round (living hinge) or 6-/8-sided (hinged at the corners) wall
wrapped round between a top and a bottom plate, like the house's walls stood on end. It can stand on
the ground, sit on a straight roof slope, or hang part way up with a cone or point under it (a
turret). The tower is always whole, all the way round; where it passes into the house, the house's
pieces are cut away round it (see Tower.cut) and the tower is glued on there. A cap (dome, cone,
pyramid) sits on its top plate."""

import math

import numpy as np
import shapely

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as rect
from shapely.ops import linemerge, unary_union

from boxes.generators import hingeband
from boxes.generators.houseporch import Piece, _add, _cross, _dot, _unit, _v

SHAPES = ("round", "6", "8")
BOTTOMS = ("ground", "cone", "roof")


class Tower:
    def __init__(self, house, spec, index):
        self.h = house
        self.index = index
        self.name = f"tower {index + 1}"
        self.shape = str(spec.get("shape", "round"))
        if self.shape not in SHAPES:
            raise ValueError(f"{self.name}: unknown shape '{self.shape}'")
        self.bottom = str(spec.get("bottom", "ground"))
        if self.bottom not in BOTTOMS:
            raise ValueError(f"{self.name}: unknown bottom '{self.bottom}'")
        x0 = house.drawing()["area"].bounds[0]
        self.xc = x0 + float(spec.get("x", 0))
        self.zc = float(spec.get("z", 0))
        self.w = float(spec.get("width", 40))
        self.y0 = 0.0 if self.bottom == "ground" else float(spec.get("base", 50))
        self.Ht = float(spec.get("height", 60))
        self.cone_h = float(spec.get("cone", 40))
        # under a 6-/8-sided turret: a point with the same flat sides, or a round cone
        self.point = str(spec.get("point", "faceted"))
        self.n_windows = max(0, int(spec.get("windows", 0)))
        self.window_shape = str(spec.get("window_shape", "arch"))
        self.window_w = float(spec.get("window_width", 8))
        self.window_h = float(spec.get("window_height", 14))
        self.window_sill = float(spec.get("window_sill", 15))
        self.window_rows = max(1, int(spec.get("window_rows", 1)))
        self.window_gap = float(spec.get("window_gap", 8))
        t, tw = house.thickness, house.tw()
        if self.w < 8 * tw:
            raise ValueError(f"{self.name}: too narrow for its wall - make it at least {8 * tw:.0f} mm across")
        if self.Ht < 2 * t + 3 * tw:
            raise ValueError(f"{self.name}: too short")
        if self.bottom == "cone" and self.cone_h < 3 * tw:
            raise ValueError(f"{self.name}: the cone under it is too short")
        self._built = None
        self._roof = None

    # ---- shape ----------------------------------------------------------------------------------

    def outline(self):
        """The tower in plan (x, z), before it is cut against the house."""
        r = self.w / 2
        if self.shape == "round":
            return Point(self.xc, self.zc).buffer(r, quad_segs=48)
        n = int(self.shape)
        R = r / math.cos(math.pi / n)
        return Polygon([(self.xc + R * math.cos(2 * math.pi * (i + 0.5) / n),
                         self.zc + R * math.sin(2 * math.pi * (i + 0.5) / n)) for i in range(n)])

    def y_top(self):
        if self.bottom == "roof":
            return self.roof()["y_max"] + self.Ht
        return self.y0 + self.Ht

    def house_box(self):
        """The tower is whole, never cut flat against the house: the house is cut round it instead."""
        return None

    def _house_box_unused(self):
        if self.bottom == "roof":
            return None
        h, t = self.h, self.h.thickness
        lo = self.y0 - (self.cone_h if self.bottom == "cone" else 0.0)
        sl = h.drawing()["area"].intersection(rect(-1e5, lo, 1e5, self.y_top()))
        if sl.is_empty:
            return None
        bx = sl.bounds
        R = rect(bx[0], 0.0, bx[2], 2 * t + h.depth)
        if self.outline().intersection(R).area < 0.01:
            return None
        return R

    def footprint(self):
        """The tower in plan, cut flat against the house."""
        F = self.outline()
        if self.shape != "round":
            rr = 1.5 * self.h.tw()       # the corners are bent, so round them off a little
            F = F.buffer(-rr, join_style=1).buffer(rr, join_style=1)
        R = self.house_box()
        if R is not None:
            F = F.difference(R)
            if F.geom_type != "Polygon":
                F = max(F.geoms, key=lambda g: g.area)
            if F.area < 0.3 * self.outline().area:
                raise ValueError(f"{self.name}: it is mostly inside the house - move it out")
        return F

    def path(self):
        """The wall's middle line in plan, and whether it closes on itself."""
        tw = self.h.tw()
        F = self.footprint()
        inner = F.buffer(-tw / 2, join_style=1)
        coords = list(inner.exterior.coords)[:-1]
        R = self.house_box()
        if R is None:
            return LineString(coords + [coords[0]]), True
        cut = R.buffer(tw / 2 + 0.05, join_style=2)
        for bp in self.back_panels():
            cut = cut.union(bp["mid"].buffer(tw + 0.05, cap_style=2, join_style=2))
        start = next((i for i, c in enumerate(coords) if cut.contains(Point(c))), None)
        if start is None:
            return LineString(coords + [coords[0]]), True
        coords = coords[start:] + coords[:start] + [coords[start]]
        rest = LineString(coords).difference(cut)
        if rest.geom_type != "LineString":
            rest = linemerge(rest)
            if rest.geom_type != "LineString":
                rest = max(rest.geoms, key=lambda g: g.length)
        return rest, False

    def corners(self, path):
        """Distances along the path of its corners (6-/8-sided towers)."""
        if self.shape == "round":
            return []
        pts = list(path.coords)
        out, s = [], 0.0
        for i in range(1, len(pts) - 1):
            s += math.dist(pts[i - 1], pts[i])
            a = math.atan2(pts[i][1] - pts[i - 1][1], pts[i][0] - pts[i - 1][0])
            b = math.atan2(pts[i + 1][1] - pts[i][1], pts[i + 1][0] - pts[i][0])
            turn = abs((b - a + math.pi) % (2 * math.pi) - math.pi)
            if turn > math.radians(3):
                out.append((i, s))
        # rounded corners come out as runs of small turns, one after the other: keep each run's middle
        merged = []
        for i, s in out:
            if merged and i - merged[-1][-1][0] == 1:
                merged[-1].append((i, s))
            else:
                merged.append([(i, s)])
        if len(merged) > 1 and path.is_ring and merged[0][0][0] == 1 and merged[-1][-1][0] == len(pts) - 2:
            # a run that goes round past the start of a closed path
            merged[0] = [(i, s - path.length) for i, s in merged.pop()] + merged[0]
        return [((m[0][1] + m[-1][1]) / 2) % path.length for m in merged]

    def fingers(self, path, closed):
        f, tw = self.h.finger, self.h.tw()
        L = path.length
        if self.shape == "round":
            return hingeband.finger_spans(L, f, min_n=4 if closed else 1)
        # one finger in the middle of each flat side
        cs = self.corners(path)
        bounds = ([] if closed else [0.0]) + cs + ([] if closed else [L])
        if closed:
            bounds = cs + [cs[0] + L] if cs else [0.0, L]
        out = []
        for a, b in zip(bounds, bounds[1:]):
            m, ln = (a + b) / 2, min(f, (b - a) / 3)
            if ln > 2:
                out.append(((m - ln / 2) % L, (m - ln / 2) % L + ln))
        return sorted(out)

    # ---- the roof under a tower that sits on one ---------------------------------------------

    def roof(self):
        """The straight roof slope the tower stands on: section index, its top face as y(x), and how
        to find a point on it in that roof piece's flat coordinates."""
        if self._roof is not None:
            return self._roof
        h, tw = self.h, self.h.tw()
        fx0, _, fx1, _ = self.outline().bounds
        for k, sec in enumerate(h.sections()):
            if sec["role"] != "out" or not sec["straight"]:
                continue
            c = list(sec["path"].coords)
            (ax, ay), (bx, by) = c[0], c[-1]
            if abs(bx - ax) < 1e-6 or not (min(ax, bx) + 1 <= fx0 and fx1 <= max(ax, bx) - 1):
                continue
            L = math.dist(c[0], c[-1])
            d = ((bx - ax) / L, (by - ay) / L)
            nrm = (-d[1], d[0])
            if nrm[1] < 0:
                nrm = (-nrm[0], -nrm[1])
            slope = (by - ay) / (bx - ax)
            y_mid = lambda x, ax=ax, ay=ay, slope=slope: ay + (x - ax) * slope
            lift = tw / 2 / abs(nrm[1])
            y_top = lambda x, y_mid=y_mid, lift=lift: y_mid(x) + lift
            along = lambda x, ax=ax, d=d: (x - ax) / d[0] if abs(d[0]) > 1e-9 else 0.0
            self._roof = {"k": k, "y_top": y_top, "along": along, "slope": slope, "t": tw, "steps": None}
            st = h.stepped().get(k)
            if st:
                # a stepped roof: it stands on the boards, its top following their steps
                self._roof.update({"steps": st, "t": h.tier_t()})
                xs = np.arange(fx0 - 2, fx1 + 2.25, 0.25)
                ys = [self.board_at(x)[2] for x in xs]
                ys = [y if y is not None else y_top(x) for x, y in zip(xs, ys)]
                self._roof["y_top"] = lambda x, xs=xs, ys=ys: np.interp(x, xs, ys)
            yt = self._roof["y_top"]
            ends = [float(yt(x)) for x in np.linspace(fx0, fx1, 41)]
            self._roof.update({"y_max": max(ends), "y_min": min(ends)})
            return self._roof
        raise ValueError(f"{self.name}: it has to stand on one straight roof slope - move it so all of it "
                         f"is over one")

    def board_at(self, x, off=1):
        """The top board of a stepped roof at plan x: (index, distance up it, y of its top face, or with
        off=0 of its underside), or Nones."""
        st, tt = self._roof["steps"], self.h.tier_t()
        U, d, nrm = st["U"], st["d"], st["nrm"]
        for i in reversed(range(len(st["tiers"]))):
            S, T, _ = st["tiers"][i]
            s_ = (x - U[0] - nrm[0] * (i + off) * tt) / d[0]
            if S <= s_ <= T:
                return i, s_, U[1] + d[1] * s_ + nrm[1] * (i + off) * tt
        return None, None, None

    def roof_tabs(self, path, fingers):
        """The fingers that go down into the roof, each with its slot in that roof piece's flat
        coordinates. On a stepped roof only those landing whole on one board, clear of its steps."""
        rf, tw, ov = self.roof(), self.h.tw(), self.h.roof_overhang
        F = self.footprint()
        out = []
        for a, c in fingers:
            corners = []
            for s in (a, c):
                (px, pz), _, (nx, nz) = hingeband.path_frame(path, s, F)
                corners += [(px + nx * o, pz + nz * o) for o in (-tw / 2, tw / 2)]
            st = rf["steps"]
            if st is None:
                pad = tw / 2 * abs(rf["slope"])
                pts = [(rf["along"](x) + q, z + ov) for x, z in corners for q in (-pad, pad)]
                out.append(((a, c), Polygon(pts).convex_hull))
                continue
            tt, U, d, nrm, tiers = self.h.tier_t(), st["U"], st["d"], st["nrm"], st["tiers"]
            i = self.board_at(sum(x for x, _ in corners) / 4)[0]
            if i is None:
                continue
            lo = tiers[i][0] if i == 0 else st["b"][i]
            hi = tiers[i + 1][0] if i + 1 < len(tiers) else tiers[i][1]
            ss = [(x - U[0] - nrm[0] * o * tt) / d[0] for x, _ in corners for o in (i, i + 1)]
            if min(ss) < lo + 1 or max(ss) > hi - 1:
                continue
            L = st["L"]
            al = [L - v for v in ss] if st["flip"] else ss
            pts = [(v, z + ov) for v, (_, z) in zip(al, [q for q in corners for _ in (0, 1)])]
            out.append(((a, c), Polygon(pts).convex_hull))
        return out

    # ---- the pieces -----------------------------------------------------------------------------

    def heights(self):
        """(bottom of the wall, top of the wall, finger length at the bottom)."""
        h, t = self.h, self.h.thickness
        top = self.y_top() - t
        if self.bottom == "ground":
            return (0.0, top, t) if h.floor != "none" else (t, top, t)
        if self.bottom == "cone":
            return self.y0 + t, top, t
        return self.roof()["y_min"], top, 0.0

    def build(self):
        if self._built is not None:
            return self._built
        h = self.h
        t, tw, f = h.thickness, h.tw(), h.finger
        bridge, sp = h.wall_settings()
        F = self.footprint()
        path, closed = self.path()
        L = path.length
        fingers = self.fingers(path, closed)
        yb, yt, fb = self.heights()
        H = yt - yb
        pieces, preview = [], []

        # the wall
        spans = None
        if self.shape != "round":
            cs = self.corners(path)
            half = max(1.25 * tw, 2.5)
            spans = [(c - half, c + half) for c in cs]
        windows = self.windows(path, closed, H, yb)
        outline, lines = hingeband.band_piece(0.0, L, H, fb, t, fingers, windows, tw, bridge, sp, h.hinge_cut,
                                              key_left=closed, key_right=closed, hinge=True,
                                              hinge_spans=spans)
        if self.bottom == "roof":
            outline, lines = self.roof_edge(path, fingers, outline, lines, yb, H, bridge)
        wall = Piece(f"{self.name} wall (bend round, bottom edge down)", outline, (0.0, 0.0, 0.0),
                     (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), tw)
        wall.lines = lines
        pieces.append(wall)
        self.wall_preview(path, F, preview, windows)

        # the plates
        slots = hingeband.path_slots(path, fingers, tw, F, open_out=True)
        for i, bp in enumerate(self.back_panels()):
            Lp = bp["mid"].length
            pf = hingeband.finger_spans(Lp, f, min_n=1)
            shape, _ = hingeband.band_piece(0.0, Lp, H, fb, t, pf, [], tw, bridge, sp, h.hinge_cut,
                                            key_left=False, key_right=False, hinge=False)
            pieces.append(Piece(f"{self.name} back panel {i + 1} (flat, glued against the house)", shape,
                                (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), tw))
            slots += hingeband.path_slots(bp["mid"], pf, tw, F, open_out=True)
            (ax, az), (bx, bz) = bp["mid"].coords[0], bp["mid"].coords[-1]
            u = ((bx - ax) / Lp, 0.0, (bz - az) / Lp)
            n = _cross(u, (0.0, 1.0, 0.0))
            preview.append(Piece("", rect(0, 0, Lp, H), (ax - n[0] * tw / 2, yb, az - n[2] * tw / 2), u,
                                 (0.0, 1.0, 0.0), n, tw))
        top = F.difference(unary_union(slots)).union(self.plate_tabs(F, yt))
        tp = Piece(f"{self.name} top plate (the cap sits on it)", top.buffer(0), (0.0, yt, 0.0), (1.0, 0.0, 0.0),
                   (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), t)
        pieces.append(tp)
        preview.append(tp)
        if self.bottom == "cone" or (self.bottom == "ground" and h.floor == "none"):
            y_plate = yb - t
            cone_slots = []
            if self.bottom == "cone":
                if self.shape != "round" and self.point == "faceted":
                    cone_slots = self.pyramid(y_plate, pieces, preview)
                else:
                    cone_slots = self.cone(y_plate, pieces, preview)
            bot = F.difference(unary_union(slots + cone_slots)).union(self.plate_tabs(F, y_plate))
            bp = Piece(f"{self.name} bottom plate", bot.buffer(0), (0.0, y_plate, 0.0), (1.0, 0.0, 0.0),
                       (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), t)
            pieces.append(bp)
            preview.append(bp)
        self._built = {"pieces": pieces, "preview": preview, "path": path, "fingers": fingers}
        return self._built

    def roof_edge(self, path, fingers, outline, lines, yb, H, bridge):
        """Cut the wall's bottom edge to the roof it stands on, with tabs down into the roof."""
        rf, tw = self.roof(), self.h.tw()
        L = path.length
        g = lambda s: rf["y_top"](path.interpolate(min(max(s, 0.0), L)).x) - yb
        n = max(8, int(L / 1.0))
        edge = [(L * i / n, g(L * i / n)) for i in range(n + 1)]
        above = Polygon([(-60.0, edge[0][1])] + edge + [(L + 60.0, edge[-1][1]), (L + 60.0, H + 60), (-60.0, H + 60)])
        outline = outline.intersection(above)
        dt = rf["t"] * math.sqrt(1 + rf["slope"] ** 2)  # straight down through the sloping roof
        # narrowing to the tip below the roof's top face, as the wall's other fingers do (hingeband.taper_tab)
        tp = lambda a, b: min(1.2, 0.1 * (b - a), 0.3 * dt)
        tabs = [Polygon([(a, g(a) + 0.5), (b, g(b) + 0.5), (b, g(b)), (b - tp(a, b), g(b) - dt),
                         (a + tp(a, b), g(a) - dt), (a, g(a))])
                for (a, b), _ in self.roof_tabs(path, fingers)]
        outline = unary_union([outline] + tabs)
        keep = []
        for (x0, y0), (x1, y1) in lines:
            lo = g(x0) + bridge
            if y1 > lo + 0.5:
                keep.append(((x0, max(y0, lo)), (x1, y1)))
        return outline, keep

    def plate_tabs(self, F, y):
        """Tabs off a plate's flat edges into the house's walls."""
        R = self.house_box()
        tabs = [tab for tab, _ in self.house_tabs(F, R, y)] if R is not None else []
        return unary_union(tabs) if tabs else Polygon()

    def back_panels(self):
        """Flat panels along the tower's flat sides wherever the house doesn't cover them all the way
        up (a turret rising past the eave): [{mid: middle line in plan}]."""
        if getattr(self, "_panels", None) is not None:
            return self._panels
        self._panels = []
        R = self.house_box()
        if R is None:
            return self._panels
        h, t, tw = self.h, self.h.thickness, self.h.tw()
        area = h.drawing()["area"]
        F = self.footprint()
        yb, yt, _ = self.heights()
        rx0, _, rx1, rz1 = R.bounds
        faces = [("front", ((rx0, 0), (rx1, 0)), (0, 1)), ("back", ((rx0, rz1), (rx1, rz1)), (0, -1)),
                 ("left", ((rx0, 0), (rx0, rz1)), (1, 0)), ("right", ((rx1, 0), (rx1, rz1)), (-1, 0))]
        panels = []
        for face, (a, b), (inx, inz) in faces:
            edge = F.exterior.intersection(LineString([a, b]).buffer(0.02, cap_style=2))
            for g in getattr(edge, "geoms", [edge]):
                if g.geom_type != "LineString" or g.length < 2 * tw:
                    continue
                (x0, z0), (x1, z1) = g.coords[0], g.coords[-1]
                if face in ("front", "back"):
                    covered = area.contains(rect(min(x0, x1) + 0.3, yb + 0.3, max(x0, x1) - 0.3, yt - 0.3))
                else:
                    xw = rx0 + 0.2 if face == "left" else rx1 - 0.2
                    covered = area.contains(LineString([(xw, yb + 0.3), (xw, yt - 0.3)]))
                if covered:
                    continue
                # into the tower (away from the house) by half a wall
                ox, oz = -inx * tw / 2, -inz * tw / 2
                panels.append([[x0 + ox, z0 + oz], [x1 + ox, z1 + oz], (inx, inz)])
        # where two meet (round the house's corner), the second stops against the first
        for i, p in enumerate(panels):
            for q in panels[:i]:
                for end in (0, 1):
                    for qe in (0, 1):
                        qx, qz = q[qe][0] - q[2][0] * tw / 2, q[qe][1] - q[2][1] * tw / 2
                        px, pz = p[end][0], p[end][1]
                        if math.dist((px + p[2][0] * tw / 2, pz + p[2][1] * tw / 2), (qx + q[2][0] * tw / 2, qz + q[2][1] * tw / 2)) < tw + 0.5:
                            other = p[1 - end]
                            d = math.dist(p[end], other)
                            if d > tw:
                                k = tw / d
                                p[end] = [p[end][0] + (other[0] - p[end][0]) * k, p[end][1] + (other[1] - p[end][1]) * k]
        self._panels = [{"mid": LineString([tuple(p[0]), tuple(p[1])])} for p in panels
                        if math.dist(p[0], p[1]) > 2 * tw]
        return self._panels

    def house_tabs(self, F, R, y):
        """[(tab in plan, slot in the house)] for a plate at height y (its underside): the slot is
        ('front'|'back', front-view rect) or ('wall', section index, rect in that piece)."""
        h, t, tw, f = self.h, self.h.thickness, self.h.tw(), self.h.finger
        area, D = h.drawing()["area"], h.depth
        Z = 2 * t + D
        rx0, _, rx1, _ = R.bounds
        out = []
        rz1 = R.bounds[3]
        segs = []
        for a, b in (((rx0, 0), (rx1, 0)), ((rx0, rz1), (rx1, rz1)), ((rx0, 0), (rx0, rz1)), ((rx1, 0), (rx1, rz1))):
            edge = F.exterior.intersection(LineString([a, b]).buffer(0.02, cap_style=2))
            for g in getattr(edge, "geoms", [edge]):
                if g.geom_type == "LineString" and g.length > 0:
                    segs.append(LineString([g.coords[0], g.coords[-1]]))
        for seg in segs:
            if seg.is_empty or seg.length < 2 * f:
                continue
            (ax, az), (bx, bz) = seg.coords[0], seg.coords[-1]
            if abs(az - bz) < 0.05 and abs(az) < 0.05:
                face, dd = "front", t
            elif abs(az - bz) < 0.05 and abs(az - Z) < 0.05:
                face, dd = "back", t
            elif abs(ax - bx) < 0.05 and abs(ax - rx0) < 0.05:
                face, dd = "left", tw
            elif abs(ax - bx) < 0.05 and abs(ax - rx1) < 0.05:
                face, dd = "right", tw
            else:
                continue
            ln = seg.length
            ux, uz = (bx - ax) / ln, (bz - az) / ln
            inx, inz = {"front": (0, 1), "back": (0, -1), "left": (1, 0), "right": (-1, 0)}[face]
            m = tw + 2
            if ln - 2 * m < f:
                continue
            for a, b in hingeband.finger_spans(ln - 2 * m, f, min_n=1)[::2]:
                a, b = a + m, b + m
                pa, pb = (ax + ux * a, az + uz * a), (ax + ux * b, az + uz * b)
                tab = Polygon([pa, pb, (pb[0] + inx * dd, pb[1] + inz * dd), (pa[0] + inx * dd, pa[1] + inz * dd)])
                if face in ("front", "back"):
                    x0, x1 = sorted((pa[0], pb[0]))
                    slot = rect(x0, y, x1, y + t)
                    if not area.buffer(-0.5).contains(slot):
                        continue
                    out.append((tab, (face, slot)))
                else:
                    xw = rx0 + tw / 2 if face == "left" else rx1 - tw / 2
                    hit = None
                    for k, sec in enumerate(h.sections()):
                        if sec["role"] == "in" and sec["path"].distance(Point(xw, y + t / 2)) < 0.6:
                            hit = (k, sec)
                            break
                    z0, z1 = sorted((pa[1], pb[1]))
                    if hit is None or z0 < t + 0.5 or z1 > t + D - 0.5:
                        continue
                    k, sec = hit
                    s0, s1 = sorted((sec["path"].project(Point(xw, y)), sec["path"].project(Point(xw, y + t))))
                    # into the house's bent side wall: the tab narrows to its tip (see hingeband.taper_tab)
                    tp = min(1.2, 0.1 * (b - a), 0.3 * dd)
                    tab = Polygon([pa, pb, (pb[0] + inx * dd - ux * tp, pb[1] + inz * dd - uz * tp),
                                   (pa[0] + inx * dd + ux * tp, pa[1] + inz * dd + uz * tp)])
                    out.append((tab, ("wall", k, rect(s0, z0 - t, s1, z1 - t))))
        return out

    def cone(self, y_plate, pieces, preview):
        """The cone under a turret, point down, cut where it meets the house: a flat fan with kerf
        cuts, bent round, with tabs up through the bottom plate. Returns the plate's slots."""
        h = self.h
        t, tw, f = h.thickness, h.tw(), h.finger
        bridge = h.wall_settings()[0]
        Hc = self.cone_h
        r = self.w / 2
        # leave room round the rim for the wall's fingers through the same plate
        rc = r - tw - 0.6
        for _ in range(4):
            Ls = math.hypot(rc, Hc)
            sa, ca = Hc / Ls, rc / Ls
            rc = r - tw - 0.6 - t * ca / max(sa, 0.2) - tw * sa
        if rc < 3 * tw:
            raise ValueError(f"{self.name}: too narrow for a cone under it")
        Ls = math.hypot(rc, Hc)
        sa, ca = Hc / Ls, rc / Ls
        # the fan is laid out on the middle of the shell (it bends like the walls), its inside on rc
        Lf = Ls * (1 + tw / (2 * sa * rc))
        ext = t / max(sa, 0.2)
        R = self.house_box()
        c = (self.xc, self.zc)
        inside = R is not None and R.contains(Point(c))
        N = 360
        lo, hi = [], []
        for i in range(N + 1):
            phi = 2 * math.pi * i / N
            dx, dz = math.cos(phi), math.sin(phi)
            a, b = 0.0, 1.0
            if R is not None:
                seg = LineString([c, (c[0] + dx * rc, c[1] + dz * rc)]).intersection(R)
                if not seg.is_empty:
                    geoms = seg.geoms if hasattr(seg, "geoms") else [seg]
                    # only a stretch along the ray counts, not just touching (e.g. at a corner)
                    ds = sorted(math.dist(c, q) / rc for g in geoms if g.length > 1e-6 for q in g.coords)
                if not seg.is_empty and ds:
                    if inside:
                        a = ds[-1] if ds[-1] < 0.999 else None
                    else:
                        b = ds[0]
            if a is None:
                lo.append(None)
                hi.append(None)
            else:
                lo.append(a)
                hi.append(b)
        th = lambda phi: phi * rc / Ls        # angle round the fan
        if not inside:
            # a whole cone (perhaps cut short against the house); the seam goes where it is shortest
            i0 = min(range(N), key=lambda i: hi[i])
            order = [(i0 + j) % N for j in range(N + 1)]
            phis = [2 * math.pi * j / N for j in range(N + 1)]
            fan = [(0.0, 0.0)] + [(hi[i] * Lf * math.cos(th(p)), hi[i] * Lf * math.sin(th(p))) for i, p in zip(order, phis)]
            shape = Polygon(fan).buffer(0)
            seam = hi[i0] * Lf
            if seam > 8:
                fw = max(5.0, 2 * tw)
                shape = shape.union(Polygon([(0, 0), (seam, 0), (seam * 0.9, -fw), (fw, -fw * 0.6)]))
            idx = order
            span_phi = 2 * math.pi
        else:
            ok = [i for i in range(N) if hi[i] is not None]
            if not ok:
                raise ValueError(f"{self.name}: the cone is all inside the house")
            # the longest run of directions that come out of the house
            runs, cur = [], []
            for i in range(2 * N):
                if hi[i % N] is not None:
                    cur.append(i)
                else:
                    if cur:
                        runs.append(cur)
                    cur = []
            if cur:
                runs.append(cur)
            run = max(runs, key=len)[:N]
            idx = [i % N for i in run]
            phis = [2 * math.pi * (i - run[0]) / N for i in run]
            outer = [(hi[i] * Lf * math.cos(th(p)), hi[i] * Lf * math.sin(th(p))) for i, p in zip(idx, phis)]
            inner = [(lo[i] * Lf * math.cos(th(p)), lo[i] * Lf * math.sin(th(p))) for i, p in zip(idx, phis)]
            shape = Polygon(outer + inner[::-1]).buffer(0)
            span_phi = phis[-1]
        # rim tabs and their slots, where the rim is whole
        tabs, plate_slots = [], []
        rim_runs, cur = [], []
        for jj, i in enumerate(idx):
            if hi[i] is not None and hi[i] > 0.999 and (lo[i] or 0.0) < 0.999:
                cur.append(jj)
            else:
                if len(cur) > 1:
                    rim_runs.append(cur)
                cur = []
        if len(cur) > 1:
            rim_runs.append(cur)
        step = 2 * math.pi / N
        for rr in rim_runs:
            arc = (len(rr) - 1) * step * rc
            if arc < 2 * f:
                continue
            for a, b in hingeband.finger_spans(arc - 2, f, min_n=1)[::2]:
                ja, jb = rr[0] + (a + 1) / (rc * step), rr[0] + (b + 1) / (rc * step)
                fa, fb = ja * step * rc / Ls, jb * step * rc / Ls      # round the fan
                tabs.append(Polygon([(Lf * math.cos(fa), Lf * math.sin(fa)), (Lf * math.cos(fb), Lf * math.sin(fb)),
                                     ((Lf + ext) * math.cos(fb), (Lf + ext) * math.sin(fb)),
                                     ((Lf + ext) * math.cos(fa), (Lf + ext) * math.sin(fa))]))
                # in plan: the same stretch of the rim
                p0 = 2 * math.pi * idx[int(ja)] / N + (ja - int(ja)) * step
                p1 = p0 + (jb - ja) * step
                rin, rout = rc - 0.3, rc + ext * ca + tw * sa + 0.3
                plate_slots.append(Polygon(
                    [(c[0] + q * math.cos(p0 + (p1 - p0) * m / 6), c[1] + q * math.sin(p0 + (p1 - p0) * m / 6))
                     for q, ms in ((rin, range(7)), (rout, range(6, -1, -1))) for m in ms]))
        shape = unary_union([shape] + tabs)
        # kerf cuts from the point out to the rim, alternating, with bridges
        lines = []
        cc = max(tw, 2.0)
        k = int((Lf * span_phi * rc / Ls) / max(tw * 0.75, 1.2))
        body = shape.buffer(-cc / 2)
        for i in range(1, k):
            a = span_phi * rc / Ls * i / k
            s0 = 0.25 * Lf if i % 2 else 0.25 * Lf + 6
            segs, q = [], s0
            while q < Lf - cc:
                segs.append((q, min(q + 12, Lf - cc)))
                q += 12 + cc
            for u0, u1 in segs:
                seg = LineString([(u0 * math.cos(a), u0 * math.sin(a)), (u1 * math.cos(a), u1 * math.sin(a))]).intersection(body)
                for g in getattr(seg, "geoms", [seg]):
                    if g.geom_type == "LineString" and g.length > 1:
                        lines.append((g.coords[0], g.coords[-1]))
        pc = Piece(f"{self.name} cone (bend round, point down; glue the flap under the other edge)", shape,
                   (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), tw)
        pc.lines = lines
        pieces.append(pc)
        # preview: facets
        M = 72
        for i in range(M):
            i0, i1 = i * N // M, (i + 1) * N // M
            if hi[i0] is None or hi[i1 % N] is None:
                continue
            ph0, ph1 = 2 * math.pi * i0 / N, 2 * math.pi * i1 / N
            P = lambda lam, ph: (c[0] + lam * rc * math.cos(ph), y_plate - Hc * (1 - lam), c[1] + lam * rc * math.sin(ph))
            l0, l1 = lo[i0] or 0.0, lo[i1 % N] or 0.0
            h0, h1 = hi[i0], hi[i1 % N]
            if h0 - l0 < 0.01 and h1 - l1 < 0.01:
                continue
            A, B, C, Dp = P(l0, ph0), P(l1, ph1), P(h1, ph1), P(h0, ph0)
            o = Dp
            u = _unit(_v(C, Dp)) if math.dist(C, Dp) > 1e-6 else _unit(_v(B, A))
            nn = _cross(u, _v(A, o))
            if math.hypot(*nn) < 1e-9:
                continue
            nn = _unit(nn)
            mid = P((h0 + l0) / 2, (ph0 + ph1) / 2)
            if _dot(nn, (mid[0] - c[0], 0.0, mid[2] - c[1])) < 0:
                nn = (-nn[0], -nn[1], -nn[2])
            v = _cross(nn, u)
            to2 = lambda Q: (_dot(_v(Q, o), u), _dot(_v(Q, o), v))
            g = Polygon([to2(A), to2(B), to2(C), to2(Dp)]).buffer(0)
            if not g.is_empty and g.area > 0.01:
                if g.geom_type != "Polygon":
                    g = max(g.geoms, key=lambda q: q.area)
                preview.append(Piece("", g, o, u, v, nn, tw))
        return plate_slots

    def window_shape_at(self, x, y):
        """One window with its middle at x along the wall and its bottom at y."""
        w, hh = self.window_w, self.window_h
        if self.window_shape == "round":
            return Point(x, y + w / 2).buffer(w / 2, quad_segs=24)
        if self.window_shape == "square":
            return rect(x - w / 2, y, x + w / 2, y + hh)
        if self.window_shape == "slit":
            # an arrow slit: a tall narrow slot crossed by a short bar
            bar = max(w * 2.5, w + 4)
            return unary_union([rect(x - w / 2, y, x + w / 2, y + hh),
                                rect(x - bar / 2, y + hh / 2 - w / 2, x + bar / 2, y + hh / 2 + w / 2)])
        top = Point(x, y + hh - w / 2).buffer(w / 2, quad_segs=24)
        return unary_union([rect(x - w / 2, y, x + w / 2, y + hh - w / 2), top])

    def window_size(self):
        """(width, height) a window takes up."""
        if self.window_shape == "round":
            return self.window_w, self.window_w
        if self.window_shape == "slit":
            return max(self.window_w * 2.5, self.window_w + 4), self.window_h
        return self.window_w, self.window_h

    def windows(self, path, closed, H, yb):
        """The windows cut in the wall, in its flat coordinates (x along it, y up from its bottom
        edge). Spread evenly round the outside; on a 6-/8-sided tower, in the middle of the sides."""
        if self.n_windows == 0:
            return []
        h, tw = self.h, self.h.tw()
        c = h.wall_settings()[0]
        L = path.length
        ww, wh = self.window_size()
        if ww < 2 or wh < 2:
            raise ValueError(f"{self.name}: the windows are too small")
        if self.shape == "round":
            margin = hingeband.key_dims(tw)[3] + c if closed else tw + 2
            usable = L - 2 * margin
            xs = [margin + usable * (k + 0.5) / self.n_windows for k in range(self.n_windows)]
            if usable / self.n_windows < ww + 2 * c:
                raise ValueError(f"{self.name}: no room for {self.n_windows} windows that wide - fewer or narrower")
        else:
            cs = self.corners(path)
            bounds = (cs + [cs[0] + L]) if closed and cs else ([0.0] + cs + [L])
            half = max(1.25 * tw, 2.5)                      # the hinge round each corner
            sides = []
            for a, b in zip(bounds, bounds[1:]):
                lo = a + (half if (a in cs or a - L in cs) else tw + 2)
                hi = b - (half if (b in cs or b - L in cs) else tw + 2)
                if hi - lo >= ww:
                    sides.append(((lo + hi) / 2) % L)
            if closed:
                # keep clear of the keyhole joint at the ends
                key = hingeband.key_dims(tw)[3] + c
                sides = [x for x in sides if key - c + ww / 2 < x < L - 1.5 * hingeband.key_dims(tw)[0] - c - ww / 2]
            if not sides:
                raise ValueError(f"{self.name}: the sides are too narrow for windows that wide")
            n = min(self.n_windows, len(sides))
            xs = [sides[int(k * len(sides) / n)] for k in range(n)]
        rf = self.roof() if self.bottom == "roof" else None
        out = []
        for row in range(self.window_rows):
            y = self.window_sill + row * (wh + self.window_gap)
            if y + wh > H - 2 * c:
                raise ValueError(f"{self.name}: the windows don't fit - the top row runs into the top of the tower")
            for x in xs:
                if rf is not None:
                    for xx in (x - ww / 2, x + ww / 2):
                        if rf["y_top"](path.interpolate(xx).x) - yb > y - 2 * c:
                            raise ValueError(f"{self.name}: a window runs into the roof - raise the sill")
                elif y < 2 * c:
                    raise ValueError(f"{self.name}: the windows start too low - raise the sill")
                out.append(self.window_shape_at(x, y))
        return out

    def pyramid(self, y_plate, pieces, preview):
        """The point under a 6-/8-sided turret, with the same flat sides as the tower: a face under
        each side, hanging from the bottom plate with tabs up through it, cut where it meets the
        house. Returns the plate's slots."""
        h = self.h
        t, tw, f = h.thickness, h.tw(), h.finger
        n, Hc, r = int(self.shape), self.cone_h, self.w / 2
        # set in from the tower's sides, leaving room for the wall's fingers through the same plate
        ri = r - tw - 0.6
        for _ in range(4):
            Ls = math.hypot(ri, Hc)
            sa, ca = Hc / Ls, ri / Ls
            ri = r - tw - 0.6 - t * ca / max(sa, 0.2) - tw * sa
        if ri < 3 * tw:
            raise ValueError(f"{self.name}: too narrow for a point under it")
        Rc = ri / math.cos(math.pi / n)
        corners = [(self.xc + Rc * math.cos(2 * math.pi * (i + 0.5) / n), self.zc + Rc * math.sin(2 * math.pi * (i + 0.5) / n))
                   for i in range(n)]
        apex = (self.xc, y_plate - Hc, self.zc)
        R = self.house_box()
        slots = []
        for i in range(n):
            (x0, z0), (x1, z1) = corners[i], corners[(i + 1) % n]
            B0, B1 = (x0, y_plate, z0), (x1, y_plate, z1)
            u = _unit(_v(B1, B0))
            nn = _unit(_cross(_v(B1, B0), _v(apex, B0)))
            mid = ((x0 + x1) / 2, (z0 + z1) / 2)
            if nn[0] * (mid[0] - self.xc) + nn[2] * (mid[1] - self.zc) < 0:
                nn = (-nn[0], -nn[1], -nn[2])
            v = _cross(nn, u)
            if _dot(v, _v(apex, B0)) < 0:
                u = (-u[0], -u[1], -u[2])
                B0, B1 = B1, B0
                v = _cross(nn, u)
            to2 = lambda P: (_dot(_v(P, B0), u), _dot(_v(P, B0), v))
            tri = Polygon([to2(B0), to2(B1), to2(apex)])
            L = math.dist(to2(B0), to2(B1))
            sin_a = max(abs(v[1]), 0.2)
            ext = t / sin_a
            tabs, tab_slots = [], []
            for a, b in hingeband.finger_spans(L, f, min_n=1):
                if a < 3 or b > L - 3:
                    continue
                tabs.append(rect(a, -ext, b, 0.01))
                pts = []
                for uu in (a, b):
                    for vv in (0.0, -ext):
                        P3 = _add(_add(B0, u, uu), v, vv)
                        pts.append((P3[0], P3[2]))
                        Q3 = _add(P3, nn, tw)
                        pts.append((Q3[0], Q3[2]))
                tab_slots.append(Polygon(pts).convex_hull)
            shape = unary_union([tri] + tabs)
            if R is not None:
                # the house, in this face's own coordinates (plan -> face is a plain affine map)
                det = u[0] * v[2] - v[0] * u[2]
                if abs(det) > 1e-9:
                    def plan_to_face(x, z):
                        dx, dz = x - B0[0], z - B0[2]
                        return ((dx * v[2] - v[0] * dz) / det, (u[0] * dz - dx * u[2]) / det)
                    Rf = Polygon([plan_to_face(x, z) for x, z in R.exterior.coords])
                    shape = shape.difference(Rf)
                tab_slots = [s for s in tab_slots if s.difference(R).area > 0.5 * s.area]
            if shape.is_empty or shape.area < 1:
                continue
            if shape.geom_type != "Polygon":
                shape = max(shape.geoms, key=lambda g: g.area)
            slots += tab_slots
            pc = Piece(f"{self.name} point face {i + 1} of {n}", shape, B0, u, v, nn, tw)
            pieces.append(pc)
            preview.append(pc)
        return slots

    def wall_preview(self, path, F, preview, windows=()):
        tw = self.h.tw()
        yb, yt, _ = self.heights()
        pts = list(path.coords)
        rf = self.roof() if self.bottom == "roof" else None
        holes = unary_union(list(windows)) if windows else None
        s = 0.0
        for p, q in zip(pts, pts[1:]):
            L = math.dist(p, q)
            s0, s = s, s + L
            if L < 1e-6:
                continue
            flip = False
            u = ((q[0] - p[0]) / L, 0.0, (q[1] - p[1]) / L)
            v = (0.0, 1.0, 0.0)
            n = _cross(u, v)
            mx, mz = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
            if F.contains(Point(mx + n[0] * 1.0, mz + n[2] * 1.0)):
                u = (-u[0], 0.0, -u[2])
                p, q = q, p
                n = _cross(u, v)
                flip = True
            y0 = rf["y_top"](mx) if rf else yb
            o = (p[0] - n[0] * tw / 2, y0, p[1] - n[2] * tw / 2)
            shape = rect(0, 0, L, yt - y0)
            if holes is not None and holes.bounds[0] < s and holes.bounds[2] > s0:
                # the windows, moved into this facet's own coordinates
                g = affinity.translate(holes, -s0, yb - y0)
                if flip:
                    g = affinity.scale(g, xfact=-1, origin=(L / 2, 0))
                shape = shape.difference(g)
            for g in getattr(shape, "geoms", [shape]):
                if not g.is_empty and g.area > 0.001:
                    preview.append(Piece("", g, o, u, v, n, tw))

    # ---- what the house needs -------------------------------------------------------------------

    def face_slots(self, face):
        """Slots in the house's front or back (front view) for the plates' tabs."""
        out = []
        R = self.house_box()
        if R is None:
            return out
        for y in self.plate_ys():
            out += [s[1] for _, s in self.house_tabs(self.footprint(), R, y) if s[0] == face]
        return out

    def section_slots(self):
        """{section index: [slots]} in the house's wall and roof pieces."""
        out = {}
        R = self.house_box()
        if R is not None:
            for y in self.plate_ys():
                for _, s in self.house_tabs(self.footprint(), R, y):
                    if s[0] == "wall":
                        out.setdefault(s[1], []).append(s[2])
        if self.bottom == "roof":
            b = self.build()
            for _, slot in self.roof_tabs(b["path"], b["fingers"]):
                out.setdefault(self.roof()["k"], []).append(slot)
        return out

    def plate_ys(self):
        yb, yt, _ = self.heights()
        ys = [yt]
        if self.bottom == "cone" or (self.bottom == "ground" and self.h.floor == "none"):
            ys.append(yb - self.h.thickness)
        return ys

    def floor_parts(self):
        """(footprint, [slots]) on the floor, in plan, or None."""
        if self.bottom != "ground" or self.h.floor == "none":
            return None
        b = self.build()
        F = self.footprint()
        slots = hingeband.path_slots(b["path"], b["fingers"], self.h.tw(), F, open_out=False)
        for bp in self.back_panels():
            pf = hingeband.finger_spans(bp["mid"].length, self.h.finger, min_n=1)
            slots += hingeband.path_slots(bp["mid"], pf, self.h.tw(), F, open_out=False)
        return F, slots

    # ---- cutting the house round the tower -------------------------------------------------------

    def solid(self):
        """What the tower (with its point and its cap) takes up, as a test for points: a function of
        x, y, z arrays giving a boolean array, and the box it all lies in."""
        h, t, tw = self.h, self.h.thickness, self.h.tw()
        yb, yt, _ = self.heights()
        F = self.footprint()
        tests = []
        x0, z0, x1, z1 = F.bounds
        lo, hi = yb - t, yt + t

        if self.bottom == "roof":
            # it stands on the roof: nothing of it below the roof's top
            yr = self.roof()["y_top"]

            def body(x, y, z, F=F, b=yt + t):
                return (y >= yr(x) + 0.05) & (y <= b) & shapely.contains_xy(F, x, z)
        else:
            def body(x, y, z, F=F, a=yb - t, b=yt + t):
                return (y >= a) & (y <= b) & shapely.contains_xy(F, x, z)
        tests.append(body)
        if self.bottom == "cone":
            yp = yb - t
            Hc = self.cone_h
            apex = yp - Hc
            r = self.w / 2
            lo = apex
            if self.shape != "round" and self.point == "faceted":
                n = int(self.shape)
                norms = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]

                def point(x, y, z, apex=apex, Hc=Hc, yp=yp, norms=norms, r=r):
                    lam = np.clip((y - apex) / Hc, 0, 1)
                    ok = (y >= apex) & (y <= yp)
                    for cx, cz in norms:
                        ok &= (x - self.xc) * cx + (z - self.zc) * cz <= lam * (r - tw) + tw
                    return ok
            else:
                def point(x, y, z, apex=apex, Hc=Hc, yp=yp, r=r):
                    lam = np.clip((y - apex) / Hc, 0, 1)
                    return (y >= apex) & (y <= yp) & (np.hypot(x - self.xc, z - self.zc) <= lam * (r - tw) + tw)
            tests.append(point)
        for cap in h.house_caps():
            if getattr(cap, "on", "") != self.name:
                continue
            plate = Polygon(cap.build()["pieces"][0].shape.exterior)       # its eave, as cut
            cy, ct = cap.y0, cap.y0 + t
            px0, pz0, px1, pz1 = plate.bounds
            x0, z0, x1, z1 = min(x0, px0), min(z0, pz0), max(x1, px1), max(z1, pz1)
            hi = max(hi, ct + cap.Hc)

            def cap_plate(x, y, z, plate=plate, cy=cy, ct=ct):
                return (y >= cy) & (y <= ct) & shapely.contains_xy(plate, x, z)

            def cap_roof(x, y, z, cap=cap, ct=ct):
                q = (y - ct) / cap.Hc
                ok = (q >= 0) & (q <= 1)
                dx, dz = x - cap.xc, z - cap.zc
                if cap.shape == "dome":
                    return ok & (np.hypot(dx, dz) <= cap.w / 2 * np.sqrt(np.clip(1 - q * q, 0, 1)) + tw)
                lam = 1 - q
                if cap.shape == "cone":
                    return ok & (np.hypot(dx, dz) <= lam * cap.w / 2 + tw)
                if cap.shape == "4":
                    return ok & (np.abs(dx) <= lam * cap.w / 2 + tw) & (np.abs(dz) <= lam * cap.d / 2 + tw)
                n = int(cap.shape)
                for i in range(n):
                    ok &= dx * math.cos(2 * math.pi * i / n) + dz * math.sin(2 * math.pi * i / n) <= lam * cap.w / 2 + tw
                return ok
            tests += [cap_plate, cap_roof]

        def inside(x, y, z):
            out = np.zeros(np.shape(x), dtype=bool)
            for f in tests:
                out |= f(x, y, z)
            return out
        return inside, (x0 - tw, lo - tw, z0 - tw, x1 + tw, hi + tw, z1 + tw)

    def cut(self, to3d, u0, u1, v0, v1, step=0.5):
        """Where the tower goes through a house piece: the piece's own (u, v) region inside the
        tower, a little oversize so it slips round it. to3d(U, V) gives the points to test (x, y, z
        arrays, several per (u, v) for the piece's two faces)."""
        if u1 - u0 < step or v1 - v0 < step:
            return None
        inside, _ = self.solid()
        us = np.arange(u0, u1 + step, step)
        vs = np.arange(v0, v1 + step, step)
        U, V = np.meshgrid(us, vs)
        hit = np.zeros(U.shape, dtype=bool)
        for X, Y, Z in to3d(U, V):
            hit |= inside(X, Y, Z)
        if not hit.any():
            return None
        boxes = []
        for j in range(len(vs)):
            row = hit[j]
            i = 0
            while i < len(us):
                if row[i]:
                    k = i
                    while k + 1 < len(us) and row[k + 1]:
                        k += 1
                    boxes.append(rect(us[i] - step / 2, vs[j] - step / 2, us[k] + step / 2, vs[j] + step / 2))
                    i = k + 1
                else:
                    i += 1
        # the cells step along any sloping edge: straighten them out
        return unary_union(boxes).simplify(0.6).buffer(0.3, join_style=2).simplify(0.1)

    def preview(self):
        out = []
        for p in self.build()["preview"]:
            polys = list(p.shape.geoms) if hasattr(p.shape, "geoms") else [p.shape]
            for g in polys:
                if g.is_empty:
                    continue
                out.append({"pts": list(g.exterior.coords), "holes": [list(r.coords) for r in g.interiors],
                            "o": p.origin, "u": p.u, "v": p.v, "n": p.n, "t": p.t})
        return out

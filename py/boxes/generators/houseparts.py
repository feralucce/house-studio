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

"""Extra parts for HouseFromProfile: a chimney, tower, porch or parapet drawn in place on the same
page as the house and joined to it.

Coordinates: x across and y up as in the house's front view (ground at y = 0); z from the outside
face of the house's front, going back. A part is a small house of its own (front, back, walls and
roof) between z0 and z0 + 2t + D, cut away where the house is in front of it in the front view,
with tabs into slots in the piece of the house it meets."""

import math
import os

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as rect
from shapely.ops import linemerge, nearest_points, substring, unary_union

from boxes.generators import hingeband

JOINS = ("roof", "side", "front", "back", "parapet")


def _largest(g):
    if g.is_empty:
        return g
    if g.geom_type == "Polygon":
        return g
    polys = [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]
    return max(polys, key=lambda p: p.area) if polys else g


def taper_path_tabs(path, fingers, tw, inside):
    """hingeband.path_slots' tabs (from the `inside` side out across the path, tw deep) for a flat part
    whose tabs go into a bent piece, each narrowing to its tip as hingeband.taper_tab does: the bent
    piece's slot is a straight chord the curving wood never quite matches, so a square tab binds. The
    root, where the tab meets the piece's face, keeps its full width to fill the slot."""
    out = []
    for (a, b), g in zip(fingers, hingeband.path_slots(path, fingers, tw, inside)):
        (px, py), (tx, ty), (nx, ny) = hingeband.path_frame(path, (a + b) / 2, inside, tw)
        h = (b - a) / 2
        s = min(1.2, 0.1 * (b - a), 0.3 * tw)
        if s > 0.01:
            far = 20.0
            # past a line from each root corner to the tip, s in: cut away
            cuts = [[(sg * h, -tw / 2), (sg * (h + far), -tw / 2), (sg * (h + far), tw / 2 + far),
                     (sg * (h - s * (tw + far) / tw), tw / 2 + far)] for sg in (1, -1)]
            g = g.difference(unary_union([Polygon([(px + tx * u + nx * v, py + ty * u + ny * v) for u, v in q])
                                          for q in cuts]))
            g = _largest(g)
        out.append(g)
    return out


class Part:
    def __init__(self, house, spec, index):
        self.h = house
        self.index = index
        self.file = spec["file"]
        self.join = spec.get("join", "auto")
        if self.join not in JOINS + ("auto",):
            raise ValueError(f"part {index + 1}: unknown join '{self.join}'")
        self.name = spec.get("name") or os.path.splitext(os.path.basename(self.file))[0]
        self.auto = self.join == "auto"
        if self.auto:
            d0 = house.read_drawing(self.file, frame=house.drawing()["frame"])
            d0 = self.placed(d0, float(spec.get("dx", 0)), float(spec.get("dy", 0)), float(spec.get("tilt", 0)))
            self.join = self.guess(house, d0["area"])
        t, Dh = house.thickness, house.depth
        size = float(spec.get("depth", 30))
        if self.join == "front":
            out = max(size, 2 * t + 5)                   # how far it sticks out in front
            self.D, self.z0 = out - t, -out
        elif self.join == "back":
            out = max(size, 2 * t + 5)
            # the house's back stands in for this part's front
            self.D, self.z0 = out - t, t + Dh
        elif self.join == "parapet":
            self.D, self.z0 = 0.0, float(spec.get("z", 0))
        else:
            self.D, self.z0 = max(size, 10.0), float(spec.get("z", 0))
        self.has_front = self.join != "back"
        self.has_back = self.join not in ("front", "parapet")
        d = house.read_drawing(self.file, frame=house.drawing()["frame"])
        self.tilt = float(spec.get("tilt", 0))
        d = self.placed(d, float(spec.get("dx", 0)), float(spec.get("dy", 0)), self.tilt)
        area = d["area"]
        x0_, y0_, x1_, y1_ = area.bounds
        if y0_ < 0:
            # nothing goes below the ground (a tilted foot is trimmed flat)
            area = _largest(area.intersection(rect(x0_ - 1, 0, x1_ + 1, y1_ + 1)))
        if self.join in ("roof", "side", "parapet"):
            # (opened and closed a hair: no zero-width slivers left along the house's edge)
            area = _largest(area.difference(house.silhouette()).buffer(-0.05, join_style=2).buffer(0.05, join_style=2))
        if area.is_empty or area.area < 20:
            raise ValueError(f"{self.name}: nothing of it shows outside the house - if it stands in front "
                             f"of the house (a porch), choose 'On the front'; otherwise check where it is drawn")
        self.area = area
        self.holes = [h.intersection(area) for h in d["holes"] if h.intersects(area)]
        self.engrave = [p for p in d["engrave"] if area.buffer(0.5).intersects(LineString(p))]
        self.cut_lines = [p for p in d["cut_lines"] if area.buffer(0.5).intersects(LineString(p))]
        self._sections = None
        self._contacts = None

    @staticmethod
    def guess(house, area):
        """Pick a join from where the part is drawn: mostly over the house and down to the ground (or
        floating over it) is a porch on the front; beside the house a part against the side; up
        against the roof a part on the roof."""
        S = house.silhouette(plain=True)                 # the join doesn't depend on the roof's finish
        x0, y0, x1, y1 = area.bounds
        if y0 < 0:
            area = _largest(area.intersection(rect(x0 - 1, 0, x1 + 1, y1 + 1)))
        inside = area.intersection(S).area / max(area.area, 1e-9)
        grounded = area.bounds[1] < 2 * house.tw()
        if inside > 0.6:
            return "front"
        if grounded or not area.intersects(S):
            return "side"
        outside = _largest(area.difference(S))
        k = None
        if not outside.is_empty:
            # the house's edge where the visible part of it meets the house
            P = nearest_points(S.boundary, outside.centroid)[0]
            k = house.piece_at(P)
        if k is not None and house.sections()[k]["role"] == "out":
            return "roof"
        return "side"

    @staticmethod
    def placed(d, dx, dy, tilt):
        """Move the drawing dx right and dy up, and tilt it by `tilt` degrees (positive leans right)
        about the middle of its base."""
        if not (dx or dy or tilt):
            return d
        x0, y0, x1, _ = d["area"].bounds
        pivot = ((x0 + x1) / 2, y0)

        def move(g):
            if tilt:
                g = affinity.rotate(g, -tilt, origin=pivot)
            return affinity.translate(g, dx, dy)

        def move_pts(pts):
            return list(move(LineString(pts)).coords)

        return dict(d, area=move(d["area"]), holes=[move(h) for h in d["holes"]],
                    engrave=[move_pts(p) for p in d["engrave"]], cut_lines=[move_pts(p) for p in d["cut_lines"]])

    # ---- where it meets the house and the ground ----------------------------------------------

    def z_front(self):
        return self.z0

    def z_back(self):
        return self.z0 + self.h.thickness + self.D

    def stretches(self):
        """The part's outline in stretches: [(kind, LineString)] with kind 'free', 'house' or 'ground'."""
        if self._contacts is not None:
            return self._contacts
        S = self.h.silhouette() if self.join in ("roof", "side", "parapet") else None
        edge = S.boundary if S is not None else None
        pts = list(self.area.exterior.coords)[:-1]
        n = len(pts)
        kinds = []
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if a[1] < 2 * self.h.tw() and b[1] < 2 * self.h.tw() and abs(b[1] - a[1]) < 0.3 * abs(b[0] - a[0]) + 0.05:
                kinds.append("ground")
            elif edge is not None and edge.distance(Point(m)) < 0.05:
                kinds.append("house")
            else:
                kinds.append("free")
        if len(set(kinds)) == 1:
            if kinds[0] != "free":
                raise ValueError(f"{self.name}: it is all inside the house")
            # a part touching nothing: open the loop at its lowest corner
            k = min(range(n), key=lambda i: (pts[i][1], pts[i][0]))
            loop = pts[k:] + pts[:k] + [pts[k]]
            self._contacts = [("free", LineString(loop))]
            return self._contacts
        start = next(i for i in range(n) if kinds[i] != kinds[i - 1])
        out = []
        cur, cpts = kinds[start], [pts[start]]
        for j in range(n):
            i = (start + j) % n
            if kinds[i] != cur:
                out.append((cur, LineString(cpts)))
                cur, cpts = kinds[i], [pts[i]]
            cpts.append(pts[(i + 1) % n])
        out.append((cur, LineString(cpts)))
        out = [(k, ln) for k, ln in out if ln.length > 0.5]
        # a sliver of free edge between two places it touches is too short to be a wall: count it
        # as touching (it is glued), and join it to its neighbours
        short = 2 * self.h.tw() + 4
        for i, (k, ln) in enumerate(out):
            if k == "free" and ln.length < short and len(out) > 2:
                prev, nxt = out[i - 1][0], out[(i + 1) % len(out)][0]
                if prev != "free" and nxt != "free":
                    out[i] = ("house" if "house" in (prev, nxt) else prev, ln)
        merged = []
        for k, ln in out:
            if merged and merged[-1][0] == k:
                joined = linemerge([merged[-1][1], ln])
                if joined.geom_type == "LineString":
                    merged[-1] = (k, joined)
                    continue
            merged.append((k, ln))
        self._contacts = merged
        return self._contacts

    # ---- walls and roof ---------------------------------------------------------------------------

    def sections(self):
        if self._sections is not None:
            return self._sections
        h, tw = self.h, self.h.tw()
        self._sections = []
        if self.join == "parapet":
            return self._sections
        S = h.silhouette() if self.join in ("roof", "side") else None
        for kind, line in self.stretches():
            if kind != "free":
                continue
            try:
                runs, convex = hingeband.path_runs(line, self.area, tw, split_curves=h.roof == "lips")
                # a sliver of wall left at an end, against the house, is too short to cut: leave it to the glue
                short = 2 * tw + 4
                while len(runs) > 1 and runs[0].length < short:
                    runs, convex = runs[1:], convex[1:]
                while len(runs) > 1 and runs[-1].length < short:
                    runs, convex = runs[:-1], convex[:-1]
                if h.roof != "lips":
                    roles = ["in"] * len(runs)
                else:
                    roles = h.auto_roles(runs, area=self.area, tilt=self.tilt)
                secs = hingeband.place_sections(self.area, runs, convex, roles, tw, h.finger, eave=h.eave,
                                                cover=h.ridge, flare_len=h.flare_length,
                                                flare_angle=h.flare if h.roof == "lips" else 0.0)
            except ValueError as e:
                raise ValueError(f"{self.name}: {e}")
            # walls ending on the house: trim them back until they clear it
            if S is not None:
                for end in (0, -1):
                    sec = secs[end]
                    if sec["role"] != "in":
                        continue
                    p = sec["path"]
                    for step in range(0, int(6 * tw / 0.1)):
                        d = step * 0.1
                        q = substring(p, d, p.length) if end == 0 else substring(p, 0, p.length - d)
                        if q.buffer(tw / 2, cap_style=2).intersection(S).area < 0.01:
                            break
                    if q.length < 2 * tw + 2:
                        raise ValueError(f"{self.name}: a wall is too short where it meets the house")
                    sec["path"] = q
                    sec["fingers"] = hingeband.finger_spans(q.length, h.finger, min_n=1)
                    sec["core"] = (0.0, q.length)
            self._sections += secs
        return self._sections

    def pieces(self):
        out = []
        for k, sec in enumerate(self.sections()):
            L = sec["path"].length
            n = hingeband.piece_count(L, sec["fingers"], self.h.tw(), self.h.max_piece)
            xs = [0.0] + hingeband.split_points(L, sec["fingers"], n, self.h.tw()) + [L]
            out += [(k, a, b, a > 0, b < L) for a, b in zip(xs, xs[1:])]
        return out

    def ground_ends(self):
        """(section index, which end) of walls that stand on the ground."""
        out = []
        secs = self.sections()
        for k, sec in enumerate(secs):
            if sec["role"] != "in":
                continue
            p = sec["path"].coords
            if k == 0 and p[0][1] < self.h.tw():
                out.append((k, "left"))
            if k == len(secs) - 1 and p[-1][1] < self.h.tw():
                out.append((k, "right"))
        return out

    # ---- tabs into the house ----------------------------------------------------------------------

    def contact_tabs(self):
        """[(tab shape in the front view, target)] for each tab of the part's front (and back) into
        what it stands on: target ('house', section index, along, length) or ('ground', x0, x1)."""
        h, tw, t = self.h, self.h.tw(), self.h.thickness
        out = []
        S = h.silhouette() if self.join in ("roof", "side", "parapet") else None
        for kind, line in self.stretches():
            if kind == "ground":
                if self.join in ("roof", "parapet") or h.floor == "none":
                    continue
                x0, x1 = sorted((line.coords[0][0], line.coords[-1][0]))
                n = max(1, round((x1 - x0) / (2 * h.finger)))
                q = (x1 - x0) / n
                for i in range(n):
                    a, b = x0 + (i + 0.25) * q, x0 + (i + 0.75) * q
                    out.append((rect(a, -t, b, 0.01), ("ground", a, b)))
            elif kind == "house" and S is not None:
                # the tab's middle line runs half its depth inside the house's surface
                mid = None
                for sgn in (1, -1):
                    o = line.offset_curve(sgn * tw / 2, join_style=2, mitre_limit=10)
                    if o.geom_type == "MultiLineString":
                        o = linemerge(o)
                        if o.geom_type == "MultiLineString":
                            o = max(o.geoms, key=lambda g: g.length)
                    if not o.is_empty and S.contains(o.interpolate(0.5, normalized=True)):
                        mid = o
                        break
                if mid is None or mid.length < 4:
                    continue
                spans = hingeband.finger_spans(mid.length, h.finger, min_n=1)
                outside = S.buffer(50).difference(S)
                shapes = hingeband.path_slots(mid, spans, tw, outside)
                # into a bent house piece: narrowing to the tip (a stepped roof's flat boards keep them square)
                tapered = taper_path_tabs(mid, spans, tw, outside)
                st = h.stepped()
                for (a, b), shape, tip in zip(spans, shapes, tapered):
                    probe = mid.interpolate((a + b) / 2)
                    k = h.piece_at(probe)
                    if k is None:
                        continue
                    path = h.sections()[k]["path"]
                    along, ln = path.project(probe), b - a
                    if k in st:
                        # on a stepped roof: into one board, clear of its steps
                        info = st[k]
                        i = max(range(len(info["boards"])), key=lambda j: info["boards"][j].intersection(shape).area)
                        whole = shape.area
                        shape = shape.intersection(info["boards"][i])
                        if shape.is_empty or shape.geom_type != "Polygon" or shape.area < 0.8 * whole:
                            continue
                        U, d = info["U"], info["d"]                 # (a top board can run on past the ridge)
                        ss = [(x - U[0]) * d[0] + (y - U[1]) * d[1] for x, y in shape.exterior.coords]
                        al = [info["L"] - v for v in ss] if info["flip"] else ss
                        tiers = info["tiers"]
                        lo = tiers[i][0] if i == 0 else info["b"][i]
                        hi = tiers[i + 1][0] if i + 1 < len(tiers) else tiers[i][1]
                        if min(ss) < lo + 1 or max(ss) > hi - 1:
                            continue
                        along, ln = (min(al) + max(al)) / 2, max(al) - min(al)
                    elif shape.intersection(h.section_shape(k)).area < 0.8 * shape.area \
                            or along - ln / 2 < 0.5 or along + ln / 2 > path.length - 0.5:
                        continue                                    # it isn't (all) in that piece
                    else:
                        shape = tip
                    out.append((shape, ("house", k, along, ln)))
        return out

    def house_slots(self):
        """{section index: [slot rects in that piece's band]} for the house pieces this part is tabbed into."""
        h, t = self.h, self.h.thickness
        out = {}
        zs = []
        if self.has_front:
            zs.append(self.z_front())
        if self.has_back:
            zs.append(self.z_back())
        for _, target in self.contact_tabs():
            if target[0] != "house":
                continue
            _, k, along, L = target
            sec = h.sections()[k]
            y_of = (lambda z: z - t) if sec["role"] == "in" else (lambda z: z + h.roof_overhang)
            H = h.depth if sec["role"] == "in" else h.depth + 2 * t + 2 * h.roof_overhang
            for z in zs:
                y0 = y_of(z)
                if y0 < -0.01 or y0 + t > H + 0.01:
                    raise ValueError(f"{self.name}: it reaches past the front or back of the house piece "
                                     f"it stands on - move it back or make it shallower")
                out.setdefault(k, []).append(rect(along - L / 2, y0, along + L / 2, y0 + t))
        return out

    def face_slots(self):
        """Slots in the house's front (or back) for a porch's (or back part's) wall fingers, in the
        front view."""
        if self.join not in ("front", "back"):
            return []
        out = []
        for sec in self.sections():
            if sec["role"] == "in":
                out += hingeband.path_slots(sec["path"], sec["fingers"], self.h.tw(), self.area,
                                            open_out=False, follow_curve=False)
        return out

    def floor_parts(self):
        """(footprint, [slots]) of this part on the floor, in plan (x, z), or None."""
        h, t, tw = self.h, self.h.thickness, self.h.tw()
        if h.floor == "none" or self.join in ("roof", "parapet"):
            return None
        ground = [ln for k, ln in self.stretches() if k == "ground"]
        if not ground:
            return None
        xs = [c[0] for ln in ground for c in ln.coords]
        z0, z1 = self.z0, self.z_back() + (t if self.has_back else 0)
        if self.join == "front":
            z1 = 0.0
        foot = rect(min(xs), z0, max(xs), z1)
        slots = []
        for _, target in self.contact_tabs():
            if target[0] == "ground":
                _, a, b = target
                if self.has_front:
                    slots.append(rect(a, self.z_front(), b, self.z_front() + t))
                if self.has_back:
                    slots.append(rect(a, self.z_back(), b, self.z_back() + t))
        for k, end in self.ground_ends():
            p = self.sections()[k]["path"].coords
            x = p[0][0] if end == "left" else p[-1][0]
            for a, b in h.end_tab_spans(self.D):
                slots.append(rect(x - tw / 2, self.z0 + t + a, x + tw / 2, self.z0 + t + b))
        return foot, slots

    # ---- the parts to cut -------------------------------------------------------------------------

    def panel(self, features=True):
        h, tw = self.h, self.h.tw()
        notches, tabs = [], []
        for sec in self.sections():
            if sec["role"] == "in":
                notches += hingeband.path_slots(sec["path"], sec["fingers"], tw, self.area, open_out=True)
            else:
                # up through its own (bent) roof: narrowing to the tip
                tabs += taper_path_tabs(sec["path"], sec["fingers"], tw, self.area)
        tabs += [shape for shape, _ in self.contact_tabs()]
        shape = unary_union([self.area] + tabs)
        if notches:
            shape = shape.difference(unary_union(notches))
        if features and self.holes:
            shape = shape.difference(unary_union(self.holes))
        return shape

    def wall_geometry(self, k, a0, a1, kl, kr):
        h, t, tw = self.h, self.h.thickness, self.h.tw()
        c, sp = h.wall_settings()
        sec = self.sections()[k]
        if sec["role"] == "out":
            z_start, z_end = self.roof_span()
            slots = []
            for a, b in sec["fingers"]:
                if a >= a0 - 0.01 and b <= a1 + 0.01:
                    for z in self.panel_zs():
                        slots.append(rect(a, z - z_start, b, z - z_start + t))
            return hingeband.band_piece(a0, a1, z_end - z_start, 0, 0, [], slots, tw, c, sp, h.hinge_cut,
                                        key_left=kl, key_right=kr, hinge=not sec["straight"],
                                        hinge_spans=sec.get("hinge_spans"))
        ends = {}
        if h.floor != "none":
            for kk, end in self.ground_ends():
                if kk == k and ((end == "left" and a0 == 0) or (end == "right" and a1 >= sec["path"].length - 1e-6)):
                    ends[end] = h.end_tab_spans(self.D)
        return hingeband.band_piece(a0, a1, self.D, t, t, sec["fingers"], [], tw, c, sp, h.hinge_cut,
                                    key_left=kl, key_right=kr, hinge=not sec["straight"],
                                    end_tabs=ends, end_tab_len=t)

    def panel_zs(self):
        """z of the outside face... the near face of each of this part's own front/back panels."""
        zs = []
        if self.has_front:
            zs.append(self.z_front())
        if self.has_back:
            zs.append(self.z_back())
        return zs

    def roof_span(self):
        """(z from, z to) of this part's roof pieces: overhanging its own front and back, but stopping
        at the house's face on a porch (or a part on the back)."""
        t, ov = self.h.thickness, self.h.roof_overhang
        start, end = self.z0 - ov, self.z0 + 2 * t + self.D + ov
        if self.join == "front":
            end = self.z0 + t + self.D                  # against the house's front
        elif self.join == "back":
            start = self.z0 + t                         # against the house's back
        return start, end

    def preview(self):
        """Front-view shapes with how far back they reach, for the 3D view."""
        t, ov = self.h.thickness, self.h.roof_overhang
        pieces = []
        for sec in self.sections():
            g = sec["path"].buffer(self.h.tw() / 2, cap_style=2, join_style=2)
            if sec["role"] == "in":
                pieces.append((g, self.z0 + t, self.z0 + t + self.D))
            else:
                pieces.append((g,) + self.roof_span())
        return pieces

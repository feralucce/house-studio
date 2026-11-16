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

"""Generated porches for HouseFromProfile: shed, gabled, hipped canopy and bay window.

A porch is built on a floor plan against the house (x across, z out from the house: z = 0 at the
house's face, negative outwards). Its roof is the lower envelope of sloping planes, one rising
inwards from each eave edge of the plan, so faces meet at true ridges and hips. Every flat piece
is returned with the plane it lies in, for cutting and for the 3D preview."""

import math

from shapely.geometry import LineString, MultiPoint, Point, Polygon, box as rect
from shapely.ops import substring, unary_union

from boxes.generators import hingeband

STYLES = ("shed", "gable", "hip", "bay")


def _v(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    d = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / d, a[1] / d, a[2] / d)


def _add(a, b, k=1.0):
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


class Piece:
    """A flat piece: `shape` in its own (u, v) coordinates, lying in the plane through `origin`
    spanned by unit vectors u and v, `t` thick along n (house coordinates, z out = negative)."""

    def __init__(self, name, shape, origin, u, v, n, t, etch=()):
        self.name, self.shape, self.origin, self.u, self.v, self.n, self.t = name, shape, origin, u, v, n, t
        self.etch = list(etch)

    def to3d(self, p):
        return _add(_add(self.origin, self.u, p[0]), self.v, p[1])

    def to2d(self, P):
        d = _v(P, self.origin)
        return (_dot(d, self.u), _dot(d, self.v))


class Porch:
    def __init__(self, house, spec, index):
        self.h = house
        self.index = index
        self.style = spec.get("style", "shed")
        if self.style not in STYLES:
            raise ValueError(f"porch {index + 1}: unknown style '{self.style}'")
        self.face = spec.get("face", "front")
        self.name = f"porch {index + 1}"
        t, tw = house.thickness, house.tw()
        bx0, bx1 = house.base()
        self.xc = float(spec.get("x", (bx0 + bx1) / 2))
        self.W = float(spec.get("width", 50))
        self.P = float(spec.get("depth", 25))
        self.Hp = float(spec.get("height", 45))
        self.R = float(spec.get("rise", 15))
        self.opening = spec.get("opening", "arch")
        self.sides = spec.get("sides", "open")
        self.steps = int(spec.get("steps", 0))
        self.base = float(spec.get("base", 20)) if self.style == "bay" else 0.0
        self.post = max(3 * t, 6.0)
        self.ov = house.roof_overhang
        if self.W < 4 * self.post or self.P < 3 * tw + 4 or self.Hp < self.base + 4 * t + 10:
            raise ValueError(f"{self.name}: too small - make it wider, deeper or taller")
        if self.style in ("hip", "bay") and self.W <= 2 * self.P + 2 * tw:
            raise ValueError(f"{self.name}: a {self.style} porch needs to be more than twice as wide as it is "
                             f"deep - make it wider or shallower")
        self._built = None

    # ---- the plan --------------------------------------------------------------------------------

    def xa(self):
        return self.xc - self.W / 2

    def xb(self):
        return self.xc + self.W / 2

    def plan(self):
        """Floor plan in (x, z), z negative out from the house."""
        xa, xb, P = self.xa(), self.xb(), self.P
        if self.style == "bay":
            return Polygon([(xa, 0), (xa + P, -P), (xb - P, -P), (xb, 0)])
        return Polygon([(xa, 0), (xa, -P), (xb, -P), (xb, 0)])

    def edges(self):
        """The plan's outside edges, house wall excluded: {name: (p0, p1)}."""
        xa, xb, P = self.xa(), self.xb(), self.P
        if self.style == "bay":
            return {"left": ((xa, 0), (xa + P, -P)), "front": ((xa + P, -P), (xb - P, -P)),
                    "right": ((xb - P, -P), (xb, 0))}
        return {"left": ((xa, 0), (xa, -P)), "front": ((xa, -P), (xb, -P)), "right": ((xb, -P), (xb, 0))}

    def eaves(self):
        return {"shed": ["front"], "gable": ["left", "right"], "hip": ["left", "front", "right"],
                "bay": ["left", "front", "right"]}[self.style]

    def slope(self):
        run = self.W / 2 if self.style == "gable" else self.P
        return self.R / run

    def eave_planes(self):
        """{edge: (point on the edge, inward unit normal)} - the roof underside over edge e rises
        from height Hp at the edge, at the porch's slope, towards the inside."""
        out = {}
        inside = self.plan().centroid
        for e in self.eaves():
            (x0, z0), (x1, z1) = self.edges()[e]
            dx, dz = x1 - x0, z1 - z0
            d = math.hypot(dx, dz)
            m = (-dz / d, dx / d)
            if (inside.x - x0) * m[0] + (inside.y - z0) * m[1] < 0:
                m = (-m[0], -m[1])
            out[e] = ((x0, z0), m)
        return out

    def height(self, x, z, e=None):
        """Underside of the roof over a plan point (the lowest of the faces, or face e)."""
        s = self.slope()
        planes = self.eave_planes()
        keys = [e] if e else list(planes)
        return min(self.Hp + s * ((x - planes[k][0][0]) * planes[k][1][0] + (z - planes[k][0][1]) * planes[k][1][1])
                   for k in keys)

    def roof_regions(self):
        """{edge: region of the (overhanging) plan that face covers}."""
        planes = self.eave_planes()
        big = 1e4
        cover = self.plan().buffer(self.ov, join_style=2).intersection(rect(-big, -big, big, 0.0))
        out = {}
        for e, (q, m) in planes.items():
            reg = cover
            for j, (q2, m2) in planes.items():
                if j == e:
                    continue
                # h_e <= h_j  <=>  p . (m_e - m_j) <= q_e . m_e - q_j . m_j
                a = (m[0] - m2[0], m[1] - m2[1])
                c = q[0] * m[0] + q[1] * m[1] - (q2[0] * m2[0] + q2[1] * m2[1])
                if math.hypot(*a) < 1e-9:
                    continue
                # half plane a . p <= c, as a big polygon
                n = (a[0] / math.hypot(*a), a[1] / math.hypot(*a))
                c /= math.hypot(*a)
                base = (n[0] * c, n[1] * c)
                tdir = (-n[1], n[0])
                hp = Polygon([(base[0] + tdir[0] * big, base[1] + tdir[1] * big),
                              (base[0] - tdir[0] * big, base[1] - tdir[1] * big),
                              (base[0] - tdir[0] * big - n[0] * big, base[1] - tdir[1] * big - n[1] * big),
                              (base[0] + tdir[0] * big - n[0] * big, base[1] + tdir[1] * big - n[1] * big)])
                reg = reg.intersection(hp)
            if not reg.is_empty and reg.area > 1:
                out[e] = reg if reg.geom_type == "Polygon" else max(reg.geoms, key=lambda g: g.area)
        return out

    # ---- house coordinates -----------------------------------------------------------------------

    def zmap(self, z):
        """Plan z (negative out) to the house's z (0 at the front's outside face, increasing back)."""
        if self.face == "front":
            return z
        h = self.h
        return 2 * h.thickness + h.depth - z

    def vmap(self, vec):
        return vec if self.face == "front" else (vec[0], vec[1], -vec[2])

    def pmap(self, P):
        return (P[0], P[1], self.zmap(P[2]))

    # ---- building it ------------------------------------------------------------------------------

    def build(self):
        if self._built is not None:
            return self._built
        h = self.h
        t, tw, f = h.thickness, h.tw(), h.finger
        pieces, house_slots, floor_slots, roof_slots = [], [], [], {}

        # roof faces
        faces = {}
        for e, reg in self.roof_regions().items():
            q, m = self.eave_planes()[e]
            s = self.slope()
            n = _unit((-s * m[0], 1.0, -s * m[1]))
            u = _unit((m[1], 0.0, -m[0]))
            v = _cross(n, u)
            if _dot(v, (m[0], 0, m[1])) < 0:
                u = (-u[0], -u[1], -u[2])
                v = _cross(n, u)
            pts3 = [(x, self.height(x, z, e), z) for x, z in reg.exterior.coords[:-1]]
            origin = pts3[0]
            faces[e] = {"region": reg, "u": u, "v": v, "n": n, "origin": origin, "pts3": pts3,
                        "tabs": [], "slots": []}

        def face_at(x, z):
            for e, F in faces.items():
                if F["region"].buffer(0.01).contains(Point(x, z)):
                    return e
            return min(faces, key=lambda k: faces[k]["region"].distance(Point(x, z))) if faces else None

        def to2(F, P):
            d = _v(P, F["origin"])
            return (_dot(d, F["u"]), _dot(d, F["v"]))

        # walls
        walls = {"shed": ["front"] + (["left", "right"] if self.sides == "solid" else []),
                 "gable": ["front"] + (["left", "right"] if self.sides == "solid" else []),
                 "hip": ["front"] + (["left", "right"] if self.sides == "solid" else []),
                 "bay": ["left", "front", "right"]}[self.style]
        order = [e for e in ("left", "front", "right") if e in walls]
        pts = []
        for e in order:
            p0, p1 = self.edges()[e]
            if not pts:
                pts.append(p0)
            pts.append(p1)
        line = LineString(pts)
        plan = self.plan()
        runs, convex = hingeband.path_runs(line, plan, tw)
        secs = hingeband.place_sections(plan, runs, convex, ["in"] * len(runs), tw, f)
        y0 = self.base
        for k, sec in enumerate(secs):
            path = sec["path"]
            (ax, az), (bx_, bz) = path.coords[0], path.coords[-1]
            L = path.length
            u = _unit((bx_ - ax, 0.0, bz - az))
            n = _unit((-(bz - az), 0.0, bx_ - ax))
            # a slanted end at the house (a bay's side) stops where its deeper corner meets the house's face
            dz = abs(n[2]) * tw / 2
            cut0 = (az + dz) / abs(u[2]) if abs(az) < tw and az + dz > 0.01 and abs(u[2]) > 1e-6 else 0.0
            cut1 = (bz + dz) / abs(u[2]) if abs(bz) < tw and bz + dz > 0.01 and abs(u[2]) > 1e-6 else 0.0
            if cut0 or cut1:
                path = substring(path, cut0, L - cut1)
                (ax, az), (bx_, bz) = path.coords[0], path.coords[-1]
                L = path.length
            mid = path.interpolate(0.5, normalized=True)
            if not plan.contains(Point(mid.x + n[0] * tw, mid.y + n[2] * tw)):
                n = (-n[0], -n[1], -n[2])
            origin = (ax - n[0] * tw / 2, y0, az - n[2] * tw / 2)      # outer face, at the bottom
            # top edge follows the roof's underside on the outer face
            samples = [i / 40 * L for i in range(41)]
            top = [(s_, self.height(ax + u[0] * s_ - n[0] * tw / 2, az + u[2] * s_ - n[2] * tw / 2) - y0)
                   for s_ in samples]
            shape = Polygon([(0, 0), (L, 0)] + top[::-1]).buffer(0)
            on_house_l = abs(az + dz) < 0.5
            on_house_r = abs(bz + dz) < 0.5
            # tabs up through the roof
            spans = hingeband.finger_spans(L, f, min_n=1)
            tabs = []

            def faces_under(s_):
                return {face_at(ax + u[0] * s_ + n[0] * w, az + u[2] * s_ + n[2] * w) for w in (-tw / 2, tw / 2)}

            roof_tabs = []
            for a, b in spans:
                if a < 2 or b > L - 2:
                    continue
                if len(faces_under(a) | faces_under(b)) > 1:
                    # across a ridge or hip: split it where the face changes, a slot in each face
                    lo, hi = a, b
                    for _ in range(40):
                        m = (lo + hi) / 2
                        lo, hi = (m, hi) if faces_under(m) == faces_under(a) else (lo, m)
                    m = (lo + hi) / 2
                    roof_tabs += [(p, q) for p, q in ((a, m - tw / 2), (m + tw / 2, b)) if q - p >= 2]
                else:
                    roof_tabs.append((a, b))
            for a, b in roof_tabs:
                if len(faces_under(a) | faces_under(b)) > 1:
                    continue
                cx, cz = ax + u[0] * (a + b) / 2, az + u[2] * (a + b) / 2
                e = face_at(cx, cz)
                if e is None:
                    continue
                F = faces[e]
                rise = tw / max(F["n"][1], 0.2)                      # the roof slab, measured upright
                seg = [(s_, self.height(ax + u[0] * s_ - n[0] * tw / 2, az + u[2] * s_ - n[2] * tw / 2) - y0)
                       for s_ in (a, (a + b) / 2, b)]
                tab = Polygon([(a, seg[0][1] - 0.01), (b, seg[2][1] - 0.01), (b, seg[2][1] + rise),
                               (a, seg[0][1] + rise)])
                tabs.append(tab)
                # the slot in the roof: the tab's footprint dropped onto the underside and the top face
                foot = []
                for s_ in (a, b):
                    for w in (0.0, tw):
                        foot.append((ax + u[0] * s_ + n[0] * (w - tw / 2), az + u[2] * s_ + n[2] * (w - tw / 2)))
                corners = []
                for x, z in foot:
                    under = (x, self.height(x, z, e), z)
                    corners.append(to2(F, under))
                    topP = (x, self.height(x, z, e) + rise, z)
                    corners.append(to2(F, _add(topP, F["n"], -tw)))
                F["slots"].append(MultiPoint(corners).convex_hull)
            # tabs into the floor (or the bay's floor plate) - none across a doorway
            is_front_wall = abs(az + self.P) < tw and abs(bz + self.P) < tw
            door = (self.post, L - self.post) if (is_front_wall and self.style != "bay" and self.opening != "none") else None
            floor_spans = [(a, b) for a, b in spans if not (door and b > door[0] and a < door[1])]
            if door:
                # one tab under each post
                w_ = min(f, self.post - 2)
                floor_spans += [(self.post / 2 - w_ / 2, self.post / 2 + w_ / 2),
                                (L - self.post / 2 - w_ / 2, L - self.post / 2 + w_ / 2)]
            for a, b in floor_spans:
                tabs.append(rect(a, -t, b, 0.01))
                quad = Polygon([(ax + u[0] * s_ + n[0] * w, az + u[2] * s_ + n[2] * w)
                                for s_, w in ((a, -tw / 2), (b, -tw / 2), (b, tw / 2), (a, tw / 2))])
                floor_slots.append(quad)
            # ends against the house: tabs into slots in its face
            for at_end, here in ((False, on_house_l), (True, on_house_r)):
                if not here:
                    continue
                ez = abs(u[2]) or 1.0
                ext = t / ez                            # its deeper corner flush with the face's back
                hgt = min(p[1] for p in top)
                s_end, sg = (L, 1.0) if at_end else (0.0, -1.0)
                # the slot: where the tab passes through the face (x across it, in plan)
                foot = Polygon([(ax + u[0] * s_ + n[0] * w, az + u[2] * s_ + n[2] * w)
                                for s_, w in ((s_end, -tw / 2), (s_end + sg * ext, -tw / 2),
                                              (s_end + sg * ext, tw / 2), (s_end, tw / 2))])
                fx0, _, fx1, _ = foot.intersection(rect(-1e5, 0.0, 1e5, t)).bounds
                for a_, b_ in hingeband.finger_spans(max(hgt - 2, 4), f, min_n=1):
                    if at_end:
                        tabs.append(rect(L - 0.01, a_, L + ext, b_))
                    else:
                        tabs.append(rect(-ext, a_, 0.01, b_))
                    house_slots.append(rect(fx0 - 0.01, y0 + a_, fx1 + 0.01, y0 + b_))
            if tabs:
                shape = unary_union([shape] + tabs)
            # openings
            is_front = (abs(az + self.P) < tw and abs(bz + self.P) < tw)
            hole = None
            if self.style == "bay":
                m_ = max(2 * tw + 3, 5)
                hgt = min(p[1] for p in top)
                if L - 2 * m_ > 6 and hgt - 2 * m_ > 6:
                    hole = rect(m_, m_, L - m_, hgt - m_)
                    if self.opening == "arch":
                        r = (L - 2 * m_) / 2
                        hole = unary_union([rect(m_, m_, L - m_, max(m_ + 1, hgt - m_ - r)),
                                            Point(L / 2, max(m_ + 1, hgt - m_ - r)).buffer(r)]).intersection(
                            rect(m_, m_, L - m_, hgt - m_))
            elif is_front and self.opening != "none":
                pw = self.post
                hgt = min(p[1] for p in top) - pw
                if L - 2 * pw > 6 and hgt > 8:
                    hole = rect(pw, -t - 1, L - pw, hgt)
                    if self.opening == "arch":
                        r = (L - 2 * pw) / 2
                        spring = max(4, hgt - r)
                        hole = unary_union([rect(pw, -t - 1, L - pw, spring), Point(L / 2, spring).buffer(r)]).intersection(
                            rect(pw, -t - 1, L - pw, hgt))
                    # no floor tabs across the doorway
            if hole is not None and not hole.is_empty:
                shape = shape.difference(hole)
            pieces.append(Piece(f"{self.name} wall {k + 1}", shape, origin, u, (0.0, 1.0, 0.0), n, tw))

        # bay: a floor plate under the walls, tabbed into the house
        if self.style == "bay":
            plate = plan
            F = {"u": (1.0, 0.0, 0.0), "v": (0.0, 0.0, 1.0), "n": (0.0, 1.0, 0.0)}
            origin = (0.0, y0 - t, 0.0)
            shape = Polygon([(x, z) for x, z in plate.exterior.coords])
            slots = [q for q in floor_slots]
            tabs = []
            xa, xb = self.xa(), self.xb()
            for a, b in hingeband.finger_spans(xb - xa - 2 * tw, f, min_n=1):
                tabs.append(rect(xa + tw + a, -0.01, xa + tw + b, t))
                house_slots.append(rect(xa + tw + a, y0 - t, xa + tw + b, y0))
            shape = unary_union([shape] + tabs).difference(unary_union(slots))
            pieces.append(Piece(f"{self.name} floor", shape, origin, F["u"], F["v"], F["n"], t))
            floor_slots = []

        # roof pieces
        for e, F in faces.items():
            shape = Polygon([to2(F, P) for P in F["pts3"]]).buffer(0)
            # edges along the house: tabs into its face
            tabs = []
            for P, Q in zip(F["pts3"], F["pts3"][1:] + F["pts3"][:1]):
                if abs(P[2]) < 0.05 and abs(Q[2]) < 0.05:
                    p2, q2 = to2(F, P), to2(F, Q)
                    edge_len = math.dist(p2, q2)
                    if edge_len < 6:
                        continue
                    dx, dy = (q2[0] - p2[0]) / edge_len, (q2[1] - p2[1]) / edge_len
                    w2 = (-dy, dx)
                    c2 = shape.centroid
                    if (c2.x - p2[0]) * w2[0] + (c2.y - p2[1]) * w2[1] > 0:
                        w2 = (dy, -dx)
                    w3 = _add(_add((0, 0, 0), F["u"], w2[0]), F["v"], w2[1])
                    ext = t / max(abs(w3[2]), 0.2)
                    for a, b in hingeband.finger_spans(edge_len, f, min_n=1):
                        A = (p2[0] + dx * a, p2[1] + dy * a)
                        B = (p2[0] + dx * b, p2[1] + dy * b)
                        tab = Polygon([A, B, (B[0] + w2[0] * ext, B[1] + w2[1] * ext),
                                       (A[0] + w2[0] * ext, A[1] + w2[1] * ext)])
                        tabs.append(tab)
                        corners = []
                        for X in (A, B, (B[0] + w2[0] * ext, B[1] + w2[1] * ext), (A[0] + w2[0] * ext, A[1] + w2[1] * ext)):
                            P3 = _add(_add(F["origin"], F["u"], X[0]), F["v"], X[1])
                            corners.append((P3[0], P3[1]))
                            P3b = _add(P3, F["n"], tw)               # the roof is tw thick
                            corners.append((P3b[0], P3b[1]))
                        house_slots.append(MultiPoint(corners).convex_hull)
            if tabs:
                shape = unary_union([shape] + tabs)
            if F["slots"]:
                shape = shape.difference(unary_union(F["slots"]))
            pieces.append(Piece(f"{self.name} roof {e}", shape, F["origin"], F["u"], F["v"], F["n"], tw))

        # steps in front of the door
        if self.steps > 0 and self.style != "bay":
            sd = max(6.0, 2 * t)
            w = self.W - 2 * self.post
            for k in range(self.steps):
                depth = (self.steps - k) * sd
                shape = rect(self.xc - w / 2, -self.P - depth, self.xc + w / 2, -self.P)
                pieces.append(Piece(f"{self.name} step {k + 1} (bottom up)", shape, (0.0, k * t, 0.0),
                                    (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), t))

        self._built = {"pieces": pieces, "house_slots": house_slots, "floor_slots": floor_slots}
        return self._built

    # ---- for the house ----------------------------------------------------------------------------

    def house_slots(self):
        return self.build()["house_slots"]

    def floor_parts(self):
        """(footprint, slots) in the house's plan (x, z) for the floor, or None for a bay."""
        if self.h.floor == "none" or self.style == "bay":
            return None
        foot = self.plan()
        if self.steps:
            sd = max(6.0, 2 * self.h.thickness)
            foot = foot.union(rect(self.xa(), -self.P - self.steps * sd - 2, self.xb(), 0))
        zs = lambda g: Polygon([(x, self.zmap(z)) for x, z in g.exterior.coords])
        return zs(foot), [zs(q) for q in self.build()["floor_slots"]]

    def preview(self):
        out = []
        for p in self.build()["pieces"]:
            polys = list(p.shape.geoms) if hasattr(p.shape, "geoms") else [p.shape]
            for g in polys:
                out.append({"pts": list(g.exterior.coords), "holes": [list(r.coords) for r in g.interiors],
                            "o": self.pmap(p.origin), "u": self.vmap(p.u), "v": self.vmap(p.v),
                            "n": self.vmap(p.n), "t": p.t})
        return out

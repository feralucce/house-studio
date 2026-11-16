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

"""Caps for HouseFromProfile: a 4-, 6- or 8-sided pyramid, a cone or a dome, on a base plate that
sits on a flat top (a tower). The faces stand on the plate set in from its edge (the plate is the
eave) with tabs down through it; the cone is a flat fan with kerf cuts, bent round and glued; the
dome is wedges (gores) with living hinge cuts across them, bent over fins standing on the plate."""

import bisect

import math

from shapely import affinity
from shapely.geometry import MultiPoint, Point, Polygon, box as rect
from shapely.ops import unary_union

from boxes.generators import hingeband
from boxes.generators.houseporch import Piece, _add, _cross, _dot, _unit, _v

SHAPES = ("4", "6", "8", "cone", "dome")


class Cap:
    def __init__(self, house, spec, index):
        self.h = house
        self.index = index
        self.name = spec.get("name") or f"cap {index + 1}"
        self.shape = str(spec.get("shape", "4"))
        if self.shape not in SHAPES:
            raise ValueError(f"{self.name}: unknown shape '{self.shape}'")
        t, tw = house.thickness, house.tw()
        on = spec.get("on", "")
        self.on = on
        if on:
            self.xc, self.y0, self.zc, self.w, self.d = self.fit(on)
        else:
            self.xc, self.y0, self.zc = float(spec.get("x", 50)), float(spec.get("y", 80)), float(spec.get("z", 40))
            self.w, self.d = float(spec.get("width", 30)), float(spec.get("depth", 30))
        if self.shape != "4":
            self.d = self.w
        self.Hc = float(spec.get("height", 40))
        self.ov = float(spec.get("overhang", 4))
        self.gores = max(3, int(spec.get("gores", 8)))
        self.rot = float(spec.get("rotate", 0.0))
        if min(self.w, self.d) < 4 * tw or self.Hc < 3 * tw:
            raise ValueError(f"{self.name}: too small")
        self._built = None

    def fit(self, on):
        """(x centre, base height, z centre, width, depth) from the flat top of a part (or the house)."""
        h, t, tw = self.h, self.h.thickness, self.h.tw()
        towers = [tr for tr in h.house_towers() if tr.name == on]
        if towers:
            tr = towers[0]
            return tr.xc, tr.y_top(), tr.zc, tr.w, tr.w
        if on == "house":
            area, z0, D = h.drawing()["area"], 0.0, h.depth
        else:
            parts = [p for p in h.house_parts() if p.name == on]
            if not parts:
                raise ValueError(f"{self.name}: there is no part called '{on}'")
            p = parts[0]
            area, z0, D = p.area, p.z0, p.D
        top = area.bounds[3]
        xs = [x for x, y in area.exterior.coords if y > top - 0.6]
        if max(xs) - min(xs) < 4 * tw:
            raise ValueError(f"{self.name}: '{on}' has no flat top to sit on - draw it with a flat top")
        lift = tw if h.roof == "lips" else 0.0          # it stands on the roof lying on that top
        return (min(xs) + max(xs)) / 2, top + lift, z0 + (2 * t + D) / 2, max(xs) - min(xs), D + 2 * t

    def base(self):
        """The cap's foot in plan (x, z)."""
        if self.shape == "4":
            return rect(self.xc - self.w / 2, self.zc - self.d / 2, self.xc + self.w / 2, self.zc + self.d / 2)
        if self.shape in ("cone", "dome"):
            return Point(self.xc, self.zc).buffer(self.w / 2, quad_segs=32)
        n = int(self.shape)
        r = self.w / 2 / math.cos(math.pi / n)
        a0 = math.radians(self.rot)
        return Polygon([(self.xc + r * math.cos(a0 + 2 * math.pi * (i + 0.5) / n), self.zc + r * math.sin(a0 + 2 * math.pi * (i + 0.5) / n))
                        for i in range(n)])

    def build(self):
        if self._built is not None:
            return self._built
        h = self.h
        t, tw, f = h.thickness, h.tw(), h.finger
        y_top = self.y0 + t                                  # top of the base plate
        apex = (self.xc, y_top + self.Hc, self.zc)
        pieces, preview = [], []
        plate_slots = []
        foot = self.base()
        if self.shape == "dome":
            self.dome(y_top, plate_slots, pieces, preview)
            ov = max(self.ov, 2.0)
        elif self.shape != "cone":
            corners = list(foot.exterior.coords)[:-1]
            if foot.exterior.is_ccw is False:
                corners = corners[::-1]
            need = 0.0
            for i in range(len(corners)):
                (x0, z0), (x1, z1) = corners[i], corners[(i + 1) % len(corners)]
                B0, B1 = (x0, y_top, z0), (x1, y_top, z1)
                u = _unit(_v(B1, B0))
                n = _unit(_cross(_v(B1, B0), _v(apex, B0)))
                mid = ((x0 + x1) / 2, (z0 + z1) / 2)
                if n[0] * (mid[0] - self.xc) + n[2] * (mid[1] - self.zc) < 0:
                    n = (-n[0], -n[1], -n[2])
                v = _cross(n, u)
                if _dot(v, _v(apex, B0)) < 0:
                    u = (-u[0], -u[1], -u[2])
                    B0, B1 = B1, B0
                    v = _cross(n, u)
                to2 = lambda P: (_dot(_v(P, B0), u), _dot(_v(P, B0), v))
                tri = Polygon([to2(B0), to2(B1), to2(apex)])
                L = math.dist(to2(B0), to2(B1))
                sin_a = max(abs(v[1]), 0.2)                       # how steep the face is
                ext = t / sin_a
                need = max(need, ext * math.sqrt(max(0.0, 1 - sin_a * sin_a)) + tw * sin_a + 1.5)
                tabs = []
                for a, b in hingeband.finger_spans(L, f, min_n=1):
                    if a < 3 or b > L - 3:
                        continue
                    tabs.append(rect(a, -ext, b, 0.01))
                    pts = []
                    for uu in (a, b):
                        for vv in (0.0, -ext):
                            P3 = _add(_add(B0, u, uu), v, vv)
                            pts.append((P3[0], P3[2]))
                            Q3 = _add(P3, n, tw)             # the face is tw thick
                            pts.append((Q3[0], Q3[2]))
                    plate_slots.append(MultiPoint(pts).convex_hull)
                shape = unary_union([tri] + tabs) if tabs else tri
                pc = Piece(f"{self.name} face {i + 1}", shape, B0, u, v, n, tw)
                pieces.append(pc)
                preview.append(pc)
            ov = max(self.ov, need)
        else:
            r = self.w / 2
            Lr = math.hypot(r, self.Hc)
            phi = 2 * math.pi * r / Lr
            sin_a = self.Hc / Lr
            ext = t / max(sin_a, 0.2)
            arc = r * 2 * math.pi
            # the fan, laid out on the middle of the shell (it bends like the walls), its inside on r
            Lf = Lr * (1 + tw / (2 * sin_a * r))
            # the fan: centre at the origin, rim at radius Lf, plus a flap to glue the seam
            m = max(16, int(phi / (2 * math.pi) * 96))
            fan = [(0.0, 0.0)] + [(Lf * math.cos(phi * k / m), Lf * math.sin(phi * k / m)) for k in range(m + 1)]
            shape = Polygon(fan).buffer(0)
            flap_w = max(5.0, 2 * tw)
            flap = Polygon([(0, 0), (Lf, 0), (Lf * 0.9, -flap_w), (flap_w, -flap_w * 0.6)])
            tabs = []
            for a, b in hingeband.finger_spans(arc, f, min_n=3):
                th0, th1 = a / Lr, b / Lr                      # along the rim of the fan
                # narrowing to its tip, as the fan is bent (see hingeband.taper_tab)
                dt = min(1.2, 0.1 * (b - a), 0.3 * ext) / (Lf + ext)
                ring = Polygon([(Lf * math.cos(th0), Lf * math.sin(th0)), (Lf * math.cos(th1), Lf * math.sin(th1)),
                                ((Lf + ext) * math.cos(th1 - dt), (Lf + ext) * math.sin(th1 - dt)),
                                ((Lf + ext) * math.cos(th0 + dt), (Lf + ext) * math.sin(th0 + dt))])
                tabs.append(ring)
                # the matching slot round the base: an arc of the circle
                p0, p1 = a / r, b / r
                rin, rout = r - 0.3, r + ext * math.cos(math.asin(min(1, sin_a))) + tw * sin_a + 0.3
                plate_slots.append(Polygon([(self.xc + rr * math.cos(p0 + (p1 - p0) * j / 6), self.zc + rr * math.sin(p0 + (p1 - p0) * j / 6))
                                            for rr, js in ((rin, range(7)), (rout, range(6, -1, -1))) for j in js]))
            shape = unary_union([shape, flap] + tabs)
            # kerf cuts across the fan so it bends round: radial lines, alternating, with bridges
            lines = []
            c = max(tw, 2.0)
            spacing = max(tw * 0.75, 1.2)
            k = int((Lf * phi) / spacing)
            for i in range(1, k):
                th = phi * i / k
                lo = 0.25 * Lf if i % 2 else 0.25 * Lf + 6
                segs, rr = [], lo
                while rr < Lf - c:
                    segs.append((rr, min(rr + 12, Lf - c)))
                    rr += 12 + c
                if i % 2 == 0 and segs:
                    segs[-1] = (segs[-1][0], Lf - 0.01)          # every other one runs out to the rim
                for s0, s1 in segs:
                    lines.append(((s0 * math.cos(th), s0 * math.sin(th)), (s1 * math.cos(th), s1 * math.sin(th))))
            cone = Piece(f"{self.name} cone (bend round, glue the flap under the other edge)", shape,
                         (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), tw)
            cone.lines = lines
            pieces.append(cone)
            # preview: facets
            N = 32
            for i in range(N):
                a0, a1 = 2 * math.pi * i / N, 2 * math.pi * (i + 1) / N
                B0 = (self.xc + r * math.cos(a0), y_top, self.zc + r * math.sin(a0))
                B1 = (self.xc + r * math.cos(a1), y_top, self.zc + r * math.sin(a1))
                u = _unit(_v(B1, B0))
                n = _unit(_cross(_v(B1, B0), _v(apex, B0)))
                if n[1] < 0:
                    n = (-n[0], -n[1], -n[2])
                v = _cross(n, u)
                to2 = lambda P, B0=B0, u=u, v=v: (_dot(_v(P, B0), u), _dot(_v(P, B0), v))
                preview.append(Piece("", Polygon([to2(B0), to2(B1), to2(apex)]), B0, u, v, n, tw))
            ov = max(self.ov, ext + t + 2)
        plate = foot.buffer(ov, join_style=2)
        plate_shape = Polygon([(x, z) for x, z in plate.exterior.coords]).difference(unary_union(plate_slots)) \
            if plate_slots else plate
        bp = Piece(f"{self.name} base plate (eave)", plate_shape, (0.0, self.y0, 0.0), (1.0, 0.0, 0.0),
                   (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), t)
        pieces.insert(0, bp)
        preview.insert(0, bp)
        self._built = {"pieces": pieces, "preview": preview}
        return self._built

    def dome(self, y_top, plate_slots, pieces, preview):
        """A dome (half an ellipsoid, `w` across and `Hc` tall) of n wedges. Each wedge is cut flat to
        the shape of the dome's surface between two seams, with living hinge cuts across it so it bends
        from the rim to the top; it stands on the plate with a tab down through it. Under each seam a
        fin stands on the plate (tabs down through it); tabs along the fin's curved edge come up
        between the two wedges, which have half a notch each to take them."""
        h = self.h
        t, tw, f = h.thickness, h.tw(), h.finger
        bridge, sp = h.wall_settings()
        cut = h.hinge_cut
        n = self.gores
        r, Hd = self.w / 2, self.Hc
        rm, hm = r - tw / 2, Hd - tw / 2              # the middle of the shell
        ri, hi = r - tw, Hd - tw                      # its inside, where the fins are
        M = 240
        us = [math.pi / 2 * i / M for i in range(M + 1)]
        ell = lambda a, b, u: (a * math.cos(u), b * math.sin(u))
        s_at = [0.0]
        for i in range(M):
            s_at.append(s_at[-1] + math.dist(ell(rm, hm, us[i]), ell(rm, hm, us[i + 1])))
        S = s_at[-1]

        def u_of(s):
            j = min(max(bisect.bisect_left(s_at, s), 1), M)
            a, b = s_at[j - 1], s_at[j]
            return us[j - 1] + (us[j] - us[j - 1]) * ((s - a) / (b - a) if b > a else 0.0)

        half = lambda s: math.pi * rm * math.cos(u_of(s)) / n      # half the wedge's width there

        # tabs from the fins up between the wedges: where the wedge is wide enough for a notch
        top = next((s for s in s_at if half(s) < 1.5 * t), S)
        spans = []
        if top - 6 > 2 * f:
            spans = [(4 + a, 4 + b) for a, b in hingeband.finger_spans(top - 6, f, min_n=1)][::2]

        # the wedge, flat: x up from the rim, y across
        side = [(s, half(s)) for s in s_at]
        gore = Polygon(side + [(x, -y) for x, y in side[::-1]]).buffer(0)
        tab_w = min(f, half(0) * 1.2)
        # its tab down into the plate, narrowing to the tip as the wedge is bent (see hingeband.taper_tab)
        gore = gore.union(affinity.affine_transform(hingeband.taper_tab(-tab_w / 2, tab_w / 2, 0.01, -t), [0, 1, 1, 0, 0, 0]))
        notches = []
        for a, b in spans:
            for sg in (1, -1):
                notches.append(Polygon([(a, sg * (half(a) + 1)), (b, sg * (half(b) + 1)),
                                        (b, sg * (half(b) - t / 2)), (a, sg * (half(a) - t / 2))]))
        if notches:
            gore = gore.difference(unary_union(notches))
        lines, x, row = [], sp, 0
        while x < S:
            W = half(x)
            if W < bridge + 1:
                break
            # alternate rows: cuts with a bridge at each edge, then cuts running in from both edges
            w = W - bridge if row % 2 == 0 else W
            y = -w if row % 2 == 0 else -W - (cut + bridge) / 2
            if row % 2 and W - bridge < cut / 2:
                y = -W - cut + (W - bridge / 2)
            while y < w:
                y0, y1 = max(y, -w), min(y + cut, w)
                if y1 - y0 > 1:
                    lines.append(((x, y0), (x, y1)))
                y += cut + bridge
            x += sp
            row += 1
        for k in range(n):
            pc = Piece(f"{self.name} dome wedge {k + 1} of {n} (bend over the fins)", gore,
                       (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), tw)
            pc.lines = lines
            pieces.append(pc)

        # the fins: in (out from the axis, up), standing on the plate under each seam
        r0 = (t / 2) / math.tan(math.pi / n) + t / 2 + 0.5
        inner = [ell(ri, hi, u) for u in us if ri * math.cos(u) >= r0]
        y_end = hi * math.sqrt(max(0.0, 1 - (r0 / ri) ** 2))
        fin = Polygon([(r0, 0.0)] + inner + [(r0, y_end)]).buffer(0)
        parts = [fin]
        foot_spans = [(r0 + 1 + a, r0 + 1 + b) for a, b in hingeband.finger_spans(ri - r0 - 2, f, min_n=1)] \
            if ri - r0 - 2 > f else []
        for a, b in foot_spans:
            parts.append(rect(a, -t, b, 0.01))
        for a, b in spans:
            ua, ub = u_of(a), u_of(b)
            uu = [ua + (ub - ua) * j / 6 for j in range(7)]
            # into the bent wedges' notches: narrowing to the tip (see hingeband.taper_tab)
            du = min(1.2, 0.1 * (b - a), 0.3 * tw) / max(r, 1.0)
            uo = [ua + du + (ub - ua - 2 * du) * j / 6 for j in range(7)]
            parts.append(Polygon([ell(ri - 0.01, hi - 0.01, u) for u in uu] + [ell(r, Hd, u) for u in uo[::-1]]))
        fin = unary_union(parts)
        for k in range(n):
            phi = 2 * math.pi * k / n
            cu, su = math.cos(phi), math.sin(phi)
            u3, v3 = (cu, 0.0, su), (0.0, 1.0, 0.0)
            n3 = _cross(u3, v3)
            o = (self.xc - n3[0] * t / 2, y_top, self.zc - n3[2] * t / 2)
            pc = Piece(f"{self.name} dome fin {k + 1} of {n}", fin, o, u3, v3, n3, t)
            pieces.append(pc)
            preview.append(pc)
            for a, b in foot_spans:
                px, pz = -su * t / 2, cu * t / 2
                plate_slots.append(Polygon([(self.xc + cu * a - px, self.zc + su * a - pz),
                                            (self.xc + cu * b - px, self.zc + su * b - pz),
                                            (self.xc + cu * b + px, self.zc + su * b + pz),
                                            (self.xc + cu * a + px, self.zc + su * a + pz)]))
            # the wedge's tab through the plate, half way between this seam and the next
            mid, da = phi + math.pi / n, tab_w / 2 / rm
            plate_slots.append(Polygon(
                [(self.xc + rr * math.cos(mid - da + 2 * da * j / 6), self.zc + rr * math.sin(mid - da + 2 * da * j / 6))
                 for rr, js in ((ri, range(7)), (r, range(6, -1, -1))) for j in js]))

        # preview: the wedges as flat facets on the middle of the shell
        bands = 12
        for k in range(n):
            a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
            for j in range(bands):
                ul, uh = math.pi / 2 * j / bands, math.pi / 2 * (j + 1) / bands
                P = lambda u, a: (self.xc + rm * math.cos(u) * math.cos(a), y_top + hm * math.sin(u),
                                  self.zc + rm * math.cos(u) * math.sin(a))
                B0, B1, C1, C0 = P(ul, a0), P(ul, a1), P(uh, a1), P(uh, a0)
                u = _unit(_v(B1, B0))
                nn = _unit(_cross(u, _v(C0, B0)))
                mid = P((ul + uh) / 2, (a0 + a1) / 2)
                if _dot(nn, _v(mid, (self.xc, y_top, self.zc))) < 0:
                    nn = (-nn[0], -nn[1], -nn[2])
                v = _cross(nn, u)
                o = _add(B0, nn, -tw / 2)
                to2 = lambda Q, o=o, u=u, v=v: (_dot(_v(Q, o), u), _dot(_v(Q, o), v))
                quad = Polygon([to2(B0), to2(B1), to2(C1), to2(C0)]).buffer(0)
                if not quad.is_empty and quad.area > 0.01:
                    preview.append(Piece("", quad, o, u, v, nn, tw))

    def preview(self):
        out = []
        for p in self.build()["preview"]:
            polys = list(p.shape.geoms) if hasattr(p.shape, "geoms") else [p.shape]
            for g in polys:
                out.append({"pts": list(g.exterior.coords), "holes": [list(r.coords) for r in g.interiors],
                            "o": p.origin, "u": p.u, "v": p.v, "n": p.n, "t": p.t})
        return out

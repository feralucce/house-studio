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

"""A stand under a house or a lantern, from your leg drawings.

Radial: 3 to 8 upright legs (fingers, spider legs, roots) round a centre, each cut from your drawing of
one leg seen from the side - the centre on the left, its flat top edge against the underside, its foot
on the ground. A second drawing can go on every other leg, or on just one (a thumb). Flat collars hold
them: each leg has a notch from its inner edge, each collar a slot from its rim, so all the legs slide
in together. Magenta lines across the leg drawing say where the collars go.

Two legs (chicken legs): each a flat leg from your side-view drawing (the front on the left), with a
toe piece from your front-view drawing slotted across its foot, both tabbed into a flat bottom plate.

Every leg goes up through the floor (or the bottom plates) on a tenon, held by a pin on top."""

import math
import os

from shapely import affinity
from shapely.geometry import Point, Polygon, box as rect
from shapely.ops import unary_union

from boxes.generators.cornerdecor import _parse, _sample


class Piece:
    """A flat part: `shape` in its own (x, y), in the plane through `origin` spanned by u and v, `t`
    thick along n (from the origin)."""

    def __init__(self, name, shape, origin, u, v, n, t, lines=(), engrave=()):
        self.name, self.shape, self.origin, self.u, self.v, self.n, self.t = name, shape, origin, u, v, n, t
        self.lines, self.engrave, self.etch, self.count = list(lines), list(engrave), [], 1


def _add(*vs):
    out = [0.0, 0.0, 0.0]
    for k, v in vs:
        for i in range(3):
            out[i] += k * v[i]
    return tuple(out)


def add_stand_args(ap, height=60.0, style_name="stand"):
    ap.add_argument(f"--{style_name}", action="store", type=str, default="none", choices=["none", "radial", "legs"],
                    help="a stand underneath: none, radial legs (a hand, a spider, a stump), or two legs "
                         "(chicken legs) on a bottom plate")
    ap.add_argument("--stand_leg", action="store", type=str, default="",
                    help="stand: SVG of one leg, side view (radial: the centre on the left; two legs: the "
                         "front on the left); its flat top edge goes against the underside")
    ap.add_argument("--stand_leg_b", action="store", type=str, default="",
                    help="radial stand: SVG of a second leg (a thumb), empty = none")
    ap.add_argument("--stand_leg_b_where", action="store", type=str, default="one", choices=["one", "alternate"],
                    help="radial stand: the second leg on one leg only (at the front), or every other")
    ap.add_argument("--stand_count", action="store", type=int, default=5,
                    help="radial stand: how many legs (3 to 8)")
    ap.add_argument("--stand_height", action="store", type=float, default=height,
                    help="stand: from the ground to the underside")
    ap.add_argument("--stand_rotate", action="store", type=float, default=0.0,
                    help="radial stand: turn the legs round (degrees; 0 = the first leg to the front)")
    ap.add_argument("--stand_collars", action="store", type=int, default=2,
                    help="radial stand: how many collars, when the drawing has no magenta lines to place them")
    ap.add_argument("--stand_toes", action="store", type=str, default="",
                    help="two legs: SVG of the toes, front view, flat bottom")
    ap.add_argument("--stand_toe_width", action="store", type=float, default=0.0,
                    help="two legs: width of the toes (0 = from the leg's height)")
    ap.add_argument("--stand_spacing", action="store", type=float, default=0.0,
                    help="two legs: between the legs' middles (0 = half the width underneath)")
    ap.add_argument("--stand_plate", action="store", type=float, default=20.0,
                    help="two legs: how far the bottom plate reaches past the feet (it is always at least as "
                         "big as what stands on the legs)")


def drawing(path, height=None, width=None, what="the stand's drawing"):
    """A drawing at its size: outline, holes, cut lines, engraving, magenta marks (their heights); x from
    its left edge, y up from its bottom."""
    if not path or not os.path.isfile(path):
        raise ValueError(f"can't find {what} - load it again")
    items, _ = _parse(path, os.path.getmtime(path))
    closed = [segs for c, kind, segs, ly in items if c and kind in ("cut", "engrave")]
    coarse = [(Polygon(_sample(segs, 1.0, 1e9)).buffer(0), segs) for segs in closed
              if len(_sample(segs, 1.0, 1e9)) >= 3]
    if not coarse:
        raise ValueError(f"{os.path.basename(path)} has no closed shape to use as the outline")
    outline_poly, outline_segs = max(coarse, key=lambda c: c[0].area)
    x0, y0, x1, y1 = outline_poly.bounds
    k = width / (x1 - x0) if width else height / (y1 - y0)
    tf = lambda pts: [((x - x0) * k, (y1 - y) * k) for x, y in pts]
    step = max(x1 - x0, y1 - y0) / 500
    outline = Polygon(tf(_sample(outline_segs, 1.0, step))).buffer(0)
    if outline.geom_type != "Polygon":
        outline = max(outline.geoms, key=lambda g: g.area)
    holes, lines, engrave, marks = [], [], [], []
    for c, kind, segs, ly in items:
        if segs is outline_segs:
            continue
        pts = tf(_sample(segs, 1.0, step))
        if len(pts) < 2:
            continue
        if kind == "lip":
            marks.append(sum(y for _, y in pts) / len(pts))
        elif c and len(pts) >= 3 and kind == "cut":
            holes.append(Polygon(pts).buffer(0))
        elif kind == "cut":
            lines.append(pts)
        else:
            engrave.append(pts + ([pts[0]] if c else []))
    solid = outline.difference(unary_union(holes)) if holes else outline
    return {"outline": outline, "holes": holes, "lines": lines, "engrave": engrave, "marks": sorted(marks),
            "solid": solid, "w": (x1 - x0) * k, "h": (y1 - y0) * k}


def _reach(solid, x0, ya, yb, xmax, dx=1):
    """How far a band (ya..yb) is solid from x0 going in direction dx (bisection)."""
    s = solid.buffer(0.02)
    if not s.contains(rect(min(x0, x0 + dx * 0.5), ya, max(x0, x0 + dx * 0.5), yb)):
        return 0.0
    lo, hi = 0.5, xmax
    for _ in range(30):
        m = (lo + hi) / 2
        if s.contains(rect(min(x0, x0 + dx * m), ya, max(x0, x0 + dx * m), yb)):
            lo = m
        else:
            hi = m
    return lo


def _up(solid, xa, xb, ymax):
    """How high a column (xa..xb) is solid from the ground."""
    s = solid.buffer(0.02)
    if not s.contains(rect(xa, 0, xb, 0.5)):
        return 0.0
    lo, hi = 0.5, ymax
    for _ in range(30):
        m = (lo + hi) / 2
        if s.contains(rect(xa, 0, xb, m)):
            lo = m
        else:
            hi = m
    return lo


def _contacts(outline, y, keep_out=()):
    """Spans along a flat edge at height y, minus the keep-out spans."""
    edge = outline.exterior.intersection(rect(-1e4, y - 0.3, 1e4, y + 0.3))
    spans = []
    for g in getattr(edge, "geoms", [edge]):
        if g.is_empty or g.geom_type not in ("LineString", "Polygon"):
            continue
        a, b = g.bounds[0], g.bounds[2]
        if b - a >= 1:
            spans.append((a, b))
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 0.5:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    for ka, kb in keep_out:
        out = []
        for a, b in merged:
            if b <= ka or a >= kb:
                out.append((a, b))
            else:
                if a < ka:
                    out.append((a, ka))
                if b > kb:
                    out.append((kb, b))
        merged = out
    return merged


def _tabs(spans, f):
    out = []
    for a, b in spans:
        if b - a >= 6:
            w = min(f, (b - a) / 2)
            n = max(1, int((b - a) // (3 * w)))
            p = (b - a) / n
            out += [(a + p * (i + 0.5) - w / 2, a + p * (i + 0.5) + w / 2) for i in range(n)]
    return out


class Stand:
    """A stand under a host. host: has thickness, finger and the stand_* arguments. centre (x, z) in
    plan; y_top: the underside the stand meets; depth: how thick the floor (or bottom stack) the tenons
    go through is; solid: plan area the tenons may go through; front: plan unit vector (x, z) to the
    front; what: what the tenons go through, for messages."""

    def __init__(self, host, centre, y_top, depth, solid, front, what, keep_clear=0.0, style=None,
                 spacing=None, centre_cut=None, pin=True, footprint=None):
        self.h, self.c, self.y_top, self.depth, self.solid = host, centre, y_top, depth, solid
        self.front, self.what, self.keep_clear = front, what, keep_clear
        # style: radial or legs (default: the host's --stand); spacing: the two legs' spacing, fixed;
        # centre_cut: what the collars leave open in the middle (plan, about the centre)
        self.style = style or host.stand
        self.spacing, self.centre_cut = spacing, centre_cut
        # pin: a pin on top through each tenon; else the tenons end flush, held by what clamps the plates
        self.pinned = pin
        # footprint: the plan of what stands on the legs; the chicken legs' bottom plate covers at least that
        self.footprint = footprint if footprint is not None else solid.convex_hull
        self._built = None

    # plan point (x, z) for a 3D point
    def plan(self, p):
        return (p[0], p[2])

    def build(self):
        if self._built is None:
            self._built = self.radial() if self.style == "radial" else self.legs()
        return self._built

    def pieces(self):
        return self.build()["pieces"]

    def slots(self):
        return self.build()["slots"]

    def preview(self):
        out = []
        for p in self.pieces():
            for g in (list(p.shape.geoms) if hasattr(p.shape, "geoms") else [p.shape]):
                out.append({"pts": list(g.exterior.coords), "holes": [list(r.coords) for r in g.interiors],
                            "o": p.origin, "u": p.u, "v": p.v, "n": p.n, "t": p.t})
        return out

    # ---- the tenon and its pin -------------------------------------------------------------------

    def tenon(self, contact, H, place):
        """Choose where a leg's tenon goes along its top edge. contact: [(a, b)] spans of the top edge in
        the leg's x; place(x, w, across=None) -> plan rectangle centred at x, w along the leg and `across`
        either side of its middle (default: the tenon's slot). With pins, the pin lying across the tenon
        on top of the floor has to land on it too, clear of whatever stands there. Returns (x, w)."""
        t = self.h.thickness
        if not contact:
            raise ValueError("stand: a leg's drawing needs a flat top edge to go against the underside")
        a, b = max(contact, key=lambda s: s[1] - s[0])
        if b - a < 8:
            raise ValueError("stand: a leg's flat top edge must be at least 8 mm long for its tenon")
        # as wide as it can be (up to 12 mm), as far out as it fits
        for w in (12.0, 10.0, 8.0, 6.0):
            if w > b - a - 2:
                continue
            x = b - w / 2 - 1
            while x >= a + w / 2 + 1 - 1e-6:
                slot = place(x, w)
                if self.solid.contains(slot.buffer(1.5, join_style=2)) and                         (not self.pinned or self.solid.contains(self.pin_plan(place, x))):
                    return x, w
                x -= 1.0
        raise ValueError(f"stand: a leg's tenon can't go up through {self.what} - it lands on a wall, slot or "
                         f"hole, or misses it; move the legs (spacing, turn) or change their tops")

    def pin_plan(self, place, x):
        """Where the pin through a tenon at x lies on the floor, in plan (as `pin` makes it: a thickness
        along the leg, t/2 + 7 across either side)."""
        t = self.h.thickness
        return place(x, t, t / 2 + 7)

    def pin(self, name, origin, across, along, ph):
        """A pin lying on top of the floor, through the tenon: its shaft `across` the leg, its thickness
        `along` it (from origin)."""
        t = self.h.thickness
        shape = unary_union([rect(-t / 2 - 3, 0, t / 2 + 7, ph), rect(-t / 2 - 7, 0, -t / 2 - 3, ph + 4)])
        return Piece(name, shape, origin, across, (0.0, 1.0, 0.0), along, t)

    # ---- radial legs ------------------------------------------------------------------------------

    def radial(self):
        h = self.h
        t, H = h.thickness, h.stand_height
        n = int(h.stand_count)
        if not 3 <= n <= 8:
            raise ValueError("stand: 3 to 8 legs")
        A = drawing(h.stand_leg, H, what="the leg's drawing")
        B = drawing(h.stand_leg_b, H, what="the second leg's drawing") if h.stand_leg_b else None
        arts = [B if B is not None and ((h.stand_leg_b_where == "alternate" and k % 2 == 1) or
                                        (h.stand_leg_b_where == "one" and k == 0)) else A for k in range(n)]
        # the legs' inner edges: clear of each other in the middle, and of anything hanging there
        r_in = max(t / (2 * math.sin(math.pi / n)) + 0.3, self.keep_clear)
        cx, cz = self.c
        th0 = math.atan2(self.front[0], self.front[1]) + math.radians(h.stand_rotate)
        y0 = self.y_top - H
        ph = 4.0
        D = self.depth
        used = [A] + ([B] if B is not None and B in arts else [])

        # the collars: at the magenta marks, or spread down the legs where they are solid
        reach = lambda art, yc: _reach(art["solid"], 0.0, yc, yc + t, art["w"])
        if A["marks"]:
            heights = []
            for m in A["marks"]:
                for d in [i * 0.5 for i in range(0, 41)]:
                    found = None
                    for yc in (m - t / 2 + d, m - t / 2 - d):
                        if t <= yc <= H - 2 * t and not any(abs(yc - o) < 3 * t for o in heights) \
                                and min(reach(art, yc) for art in used) >= 12:
                            found = yc
                            break
                    if found is not None:
                        heights.append(found)
                        break
        else:
            heights = []
            c = max(0, int(h.stand_collars))
            for i in range(c):
                target = H * (i + 1) / (c + 1)
                best = None
                for d in range(0, int(H * 0.2)):
                    for yc in (target + d, target - d):
                        if yc < t or yc > H - 2 * t or any(abs(yc - o) < 3 * t for o in heights):
                            continue
                        if min(reach(art, yc) for art in used) >= 14:
                            best = yc
                            break
                    if best is not None:
                        break
                if best is not None:
                    heights.append(best)
        C3 = (cx, 0.0, cz)

        def dirs(k):
            th = th0 + 2 * math.pi * k / n
            return (math.sin(th), 0.0, math.cos(th)), (math.cos(th), 0.0, -math.sin(th))

        def layout(r_in):
            spots, slots, pins = [], [], []
            for k in range(n):
                rh, tg = dirs(k)

                def place(x, w, across=None, rh=rh, tg=tg):
                    a = t / 2 + 0.05 if across is None else across
                    pts = [_add((1, C3), (r_in + x + s * w / 2, rh), (q * a, tg))
                           for s in (-1, 1) for q in (-1, 1)]
                    return Polygon([self.plan(p) for p in pts]).convex_hull

                x, w = self.tenon(_contacts(arts[k]["outline"], arts[k]["h"]), H, place)
                if any(place(x, w).intersects(sl.buffer(1.0)) for sl in slots):
                    raise ValueError("stand: the legs' tenons crowd each other in the middle - use fewer legs "
                                     "or longer flat tops")
                if self.pinned:
                    pp = self.pin_plan(place, x)
                    if any(pp.intersects(q.buffer(0.5)) for q in pins):
                        raise ValueError("stand: the legs' pins crowd each other in the middle - use fewer legs "
                                         "or longer flat tops")
                    pins.append(pp)
                spots.append((x, w))
                slots.append(place(x, w).buffer(0.05, join_style=2))
            return spots, slots

        # as far out as the plate reaches
        bx0, bz0, bx1, bz1 = self.solid.bounds
        r_max = max(math.hypot(px - cx, pz - cz) for px in (bx0, bx1) for pz in (bz0, bz1))
        r0 = r_in
        while True:
            try:
                spots, slots = layout(r_in)
                break
            except ValueError as e:
                if r_in > r_max:
                    raise ValueError(str(e).replace("move the legs (spacing, turn) or change their tops",
                                                    "even moved out as far as the plate goes - change the legs' "
                                                    "tops or the plate")) from None
                r_in += 1.0
        self.moved_out = r_in - r0

        collars = []
        for yc in sorted(heights):
            S = min(reach(art, yc) for art in used) - 2
            collars.append((yc, r_in + S, r_in + S / 2))

        pieces = []
        for k in range(n):
            rh, tg = dirs(k)
            art = arts[k]
            x, w = spots[k]
            top = H + D + ph + 3 if self.pinned else H + D
            shape = unary_union([art["outline"], rect(x - w / 2, H - 0.01, x + w / 2, top)])
            cuts = list(art["holes"])
            if self.pinned:
                cuts.append(rect(x - t / 2 - 0.05, H + D, x + t / 2 + 0.05, H + D + ph))
            for yc, R, rm in collars:
                cuts.append(rect(-1, yc - 0.05, rm - r_in, yc + t + 0.05))
            shape = shape.difference(unary_union(cuts))
            label = "stand leg" if B is None else ("stand leg (second drawing)" if art is B else "stand leg")
            pieces.append(Piece(f"{label} {k + 1}", shape, _add((1, C3), (r_in, rh), (-t / 2, tg), (y0, (0, 1, 0))),
                                rh, (0.0, 1.0, 0.0), tg, t, lines=art["lines"], engrave=art["engrave"]))
            if self.pinned:
                pieces.append(self.pin(f"stand pin {k + 1} (through the leg's tenon, on top of {self.what})",
                                       _add((1, C3), (r_in + x - t / 2, rh), (self.y_top + D, (0, 1, 0))), tg, rh, ph))
        for i, (yc, R, rm) in enumerate(collars):
            disc = Point(0, 0).buffer(R, quad_segs=32)
            if self.centre_cut is not None:
                cut = [self.centre_cut]
            else:
                cut = [Point(0, 0).buffer(r_in - 3, quad_segs=32)] if self.keep_clear > 0 else []
            for k in range(n):
                th = th0 + 2 * math.pi * k / n
                s, c = math.sin(th), math.cos(th)
                pts = [(r * s + q * c, r * c - q * s) for r in (rm, R + 1) for q in (-(t / 2 + 0.05), t / 2 + 0.05)]
                cut.append(Polygon(pts).convex_hull)
            disc = disc.difference(unary_union(cut))
            pieces.append(Piece(f"stand collar {i + 1} (the legs slide into it)", disc, (cx, y0 + yc, cz),
                                (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), t))
        return {"pieces": pieces, "slots": slots, "ground": y0}

    # ---- two legs ---------------------------------------------------------------------------------

    def legs(self):
        h = self.h
        t, H, f = h.thickness, h.stand_height, h.finger
        L = drawing(h.stand_leg, H, what="the leg's drawing")
        tw = h.stand_toe_width if h.stand_toe_width > 0 else 0.6 * H
        T = drawing(h.stand_toes, width=tw, what="the toes' drawing") if h.stand_toes else None
        cx, cz = self.c
        fx, fz = self.front
        back = (-fx, 0.0, -fz)                       # the leg drawing's x: the front on the left
        side = (fz, 0.0, -fx)
        y0 = self.y_top - H
        ph, D = 4.0, self.depth
        C3 = (cx, 0.0, cz)
        if self.spacing:
            return self._legs(self.spacing)
        if h.stand_spacing > 0:
            return self._legs(h.stand_spacing)
        # no spacing given: half the width underneath, or wider until both tenons find wood
        sx0, sz0, sx1, sz1 = self.solid.bounds
        across = abs(side[0]) * (sx1 - sx0) + abs(side[2]) * (sz1 - sz0)
        sp = max(4 * t + 12, across / 2, 2 * self.keep_clear + 2 * t)
        while True:
            try:
                return self._legs(sp)
            except ValueError as e:
                if "tenon can't go" not in str(e) or sp + 2 > across - 2 * t:
                    raise
            sp += 2.0

    def _legs(self, sp):
        h = self.h
        t, H, f = h.thickness, h.stand_height, h.finger
        L = drawing(h.stand_leg, H, what="the leg's drawing")
        tw = h.stand_toe_width if h.stand_toe_width > 0 else 0.6 * H
        T = drawing(h.stand_toes, width=tw, what="the toes' drawing") if h.stand_toes else None
        cx, cz = self.c
        fx, fz = self.front
        back = (-fx, 0.0, -fz)
        side = (fz, 0.0, -fx)
        y0 = self.y_top - H
        ph, D = 4.0, self.depth
        C3 = (cx, 0.0, cz)
        if sp / 2 - t / 2 < self.keep_clear:
            raise ValueError(f"stand: the legs are too close together - they'd hit what hangs in the middle; "
                             f"space them at least {2 * self.keep_clear + t:.0f} mm apart")
        top = _contacts(L["outline"], L["h"])
        if not top:
            raise ValueError("stand: the leg's drawing needs a flat top edge to go against the underside")
        a, b = max(top, key=lambda s: s[1] - s[0])
        xc = (a + b) / 2                              # the leg's top sits centred under the middle
        bottom = _contacts(L["outline"], 0.0)
        if not bottom:
            raise ValueError("stand: the leg's drawing needs a flat bottom edge (its foot) to stand on")
        fa, fb = max(bottom, key=lambda s: s[1] - s[0])
        xb = (fa + fb) / 2
        pieces, slots, foot = [], [], []
        for j, sd in enumerate((-1, 1)):
            base = _add((1, C3), (sd * sp / 2, side))

            def place(x, w, across=None, base=base):
                a = t / 2 + 0.05 if across is None else across
                pts = [_add((1, base), (x - xc + s * w / 2, back), (q * a, side))
                       for s in (-1, 1) for q in (-1, 1)]
                return Polygon([self.plan(p) for p in pts]).convex_hull

            x, w = self.tenon(top, H, place)
            slots.append(place(x, w).buffer(0.05, join_style=2))
            top_y = H + D + ph + 3 if self.pinned else H + D
            shape = unary_union([L["outline"], rect(x - w / 2, H - 0.01, x + w / 2, top_y)]
                                + [rect(p, -t, q, 0.01) for p, q in self._leg_tabs(bottom, xb, T)])
            cuts = list(L["holes"])
            if self.pinned:
                cuts.append(rect(x - t / 2 - 0.05, H + D, x + t / 2 + 0.05, H + D + ph))
            hl = None
            if T is not None:
                up_leg = _up(L["solid"], xb - t / 2, xb + t / 2, L["h"])
                up_toe = _up(T["solid"], T["w"] / 2 - t / 2, T["w"] / 2 + t / 2, T["h"])
                hl = min(up_leg, up_toe) / 2
                if hl < 3:
                    raise ValueError("stand: the foot or the toes are too thin where they cross - make them taller there")
                cuts.append(rect(xb - t / 2 - 0.05, -t - 1, xb + t / 2 + 0.05, hl))
            shape = shape.difference(unary_union(cuts))
            # the leg's plane: along `back`, thickness across (`side`), centred on its line
            origin = _add((1, base), (-xc, back), (-t / 2, side), (y0, (0, 1, 0)))
            pieces.append(Piece(f"stand leg {j + 1}", shape, origin, back, (0.0, 1.0, 0.0), side, t,
                                lines=L["lines"], engrave=L["engrave"]))
            if self.pinned:
                pieces.append(self.pin(f"stand pin {j + 1} (through the leg's tenon, on top of {self.what})",
                                       _add((1, base), (x - xc - t / 2, back), (self.y_top + D, (0, 1, 0))), side, back, ph))
            # its footprint on the bottom plate
            for p, q in self._leg_tabs(bottom, xb, T):
                pts = [_add((1, base), (xx - xc, back), (qq, side)) for xx in (p, q) for qq in (-t / 2 - 0.05, t / 2 + 0.05)]
                foot.append(("slot", Polygon([self.plan(pt) for pt in pts]).convex_hull))
            pts = [_add((1, base), (xx - xc, back), (qq, side)) for xx in (fa, fb) for qq in (-t / 2, t / 2)]
            foot.append(("area", Polygon([self.plan(pt) for pt in pts]).convex_hull))
            if T is not None:
                mid = T["w"] / 2
                toe = T["outline"]
                tbot = _contacts(toe, 0.0, [(mid - t / 2 - 2, mid + t / 2 + 2)])
                ttabs = _tabs(tbot, f)
                tshape = unary_union([toe] + [rect(p, -t, q, 0.01) for p, q in ttabs])
                tshape = tshape.difference(unary_union(list(T["holes"]) + [rect(mid - t / 2 - 0.05, hl, mid + t / 2 + 0.05, T["h"] + 1)]))
                torigin = _add((1, base), (-mid, side), (xb - xc - t / 2, back), (y0, (0, 1, 0)))
                pieces.append(Piece(f"stand toes {j + 1} (slot across the foot)", tshape, torigin, side,
                                    (0.0, 1.0, 0.0), back, t, lines=T["lines"], engrave=T["engrave"]))
                for p, q in ttabs:
                    pts = [_add((1, base), (xx - mid, side), (xb - xc + qq, back)) for xx in (p, q)
                           for qq in (-t / 2 - 0.05, t / 2 + 0.05)]
                    foot.append(("slot", Polygon([self.plan(pt) for pt in pts]).convex_hull))
                pts = [_add((1, base), (xx - mid, side), (xb - xc + qq, back)) for xx in (0, T["w"]) for qq in (-t / 2, t / 2)]
                foot.append(("area", Polygon([self.plan(pt) for pt in pts]).convex_hull))
        # the bottom plate: round the feet, with slots for their tabs
        area = unary_union([g for k, g in foot if k == "area"]).convex_hull
        plate = unary_union([area.buffer(max(h.stand_plate, 3.0), quad_segs=12), self.footprint]).convex_hull
        plate = plate.buffer(-8, join_style=2).buffer(8, quad_segs=12)          # rounded corners
        plate = plate.difference(unary_union([g for k, g in foot if k == "slot"]))
        plate = affinity.translate(plate, -cx, -cz)
        pieces.append(Piece("stand bottom plate", plate, (cx, y0 - t, cz), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                            (0.0, 1.0, 0.0), t))
        return {"pieces": pieces, "slots": slots, "ground": y0 - t}

    def _leg_tabs(self, bottom, xb, T):
        t = self.h.thickness
        keep = [(xb - t / 2 - 2, xb + t / 2 + 2)] if T is not None else []
        return _tabs(_contacts_from(list(bottom), keep), self.h.finger)


def _contacts_from(spans, keep_out):
    for ka, kb in keep_out:
        out = []
        for a, b in spans:
            if b <= ka or a >= kb:
                out.append((a, b))
            else:
                if a < ka:
                    out.append((a, ka))
                if b > kb:
                    out.append((kb, b))
        spans = out
    return spans

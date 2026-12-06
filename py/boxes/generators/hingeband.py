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

"""Living hinge walls shared by the round shadow box and the wall shelf's light box: a strip with
fingers along both edges, hinge cuts that keep solid wood round anything cut into it, and keyhole
tabs where pieces join. Drawn as shapely geometry with the kerf applied by buffering."""

import math

from shapely.geometry import LineString, Point, Polygon, box as rect
from shapely.affinity import affine_transform
from shapely.ops import linemerge, substring, unary_union

from boxes import Color


# Holes are cut this much bigger in total than drawn (half of it each side): the laser's kerf is set in
# LightBurn (a 0.25 mm offset), which cuts parts and holes at their true size, and a test of slots in the
# 5 mm plywood fitted at 5.1 (snug) to 5.2 mm (easier). The user found the old fits (no play) far too tight,
# then 0.2 slightly too loose, so 0.1.
SLOT_PLAY = 0.1                                  # between the two: none was too tight (mallet, broken parts), 0.2 too loose


def key_dims(tw):
    """Keyhole tab for a wall tw thick: (head radius, neck width, neck length, total length)."""
    hr = max(1.5 * tw, 3.0)
    nw, nl = hr, hr * 0.6
    return hr, nw, nl, nl + 2 * hr


def key_shape(x0, y, tw):
    """Keyhole tab whose neck starts at x0 and points in +x."""
    hr, nw, nl, _ = key_dims(tw)
    neck = rect(x0 - 0.01, y - nw / 2, x0 + nl + hr * 0.2, y + nw / 2)
    head = Point(x0 + nl + hr, y).buffer(hr, quad_segs=32)
    return unary_union([neck, head])


def key_heights(H):
    """Heights across the wall of the keyhole tabs at a joint: one per ~40 mm."""
    k = max(1, round(H / 40))
    return [H * (j + 0.5) / k for j in range(k)]


def finger_spans(L, finger, min_n=4):
    """(start, end) of each finger along a strip L long; fingers sit in the middle of equal pitches."""
    n = max(min_n, round(L / (2 * finger)))
    p = L / n
    return [(i * p + p / 4, i * p + 3 * p / 4) for i in range(n)]


def taper_tab(a, b, root, tip):
    """A finger from a to b along a bent strip, from its root edge (y = root) out to its tip (y = tip),
    narrowing towards the tip. On a bent strip the finger curves with the wood while its slot is a
    straight chord, and the wood never bends perfectly true, so a square finger binds; the taper leads
    it in, and the full width at the root still fills the slot where it meets the face."""
    w, L = b - a, abs(tip - root)
    s = min(1.2, 0.1 * w, 0.3 * L)
    if s <= 0.01:
        return rect(a, min(root, tip), b, max(root, tip))
    return Polygon([(a, root), (b, root), (b - s, tip), (a + s, tip)])


def band_piece(a0, a1, H, t_front, t_back, fingers, slots, tw, bridge, spacing, cut_len,
               key_left=True, key_right=True, hinge=True, end_tabs=None, end_tab_len=0.0, hinge_spans=None):
    """One piece of hinge wall from a0 to a1 along the strip: x along it, y across (0 = the front
    edge's shoulder, H = the back's). Fingers t_front / t_back long go into the front and back.
    slots: shapely rectangles cut through it. Keyhole tabs on the right end and keyholes in the left
    end when asked. hinge=False: a flat panel, no hinge cuts. end_tabs: {"left"/"right": [(y0, y1)]},
    tabs end_tab_len long off the ends (into a floor). Returns (outline with holes, hinge cut lines)."""
    c, s = bridge, spacing
    hr, nw, nl, key_len = key_dims(tw)
    ys = key_heights(H)

    parts = [rect(a0, 0, a1, H)]
    mine = [(a, b) for a, b in fingers if a >= a0 - 0.01 and b <= a1 + 0.01]
    for a, b in mine:
        if t_front > 0:
            parts.append(taper_tab(a, b, 0.01, -t_front))
        if t_back > 0:
            parts.append(taper_tab(a, b, H - 0.01, H + t_back))
    if key_right:
        parts += [key_shape(a1, y, tw) for y in ys]
    end_tabs = end_tabs or {}
    swap = [0, 1, 1, 0, 0, 0]                                   # (x, y) -> (y, x): tabs off the ends
    for y0, y1 in end_tabs.get("left", []):
        parts.append(affine_transform(taper_tab(y0, y1, a0 + 0.01, a0 - end_tab_len), swap))
    for y0, y1 in end_tabs.get("right", []):
        parts.append(affine_transform(taper_tab(y0, y1, a1 - 0.01, a1 + end_tab_len), swap))
    outline = unary_union(parts)
    cut_out = list(slots)
    if key_left:
        cut_out += [key_shape(a0, y, tw) for y in ys]
    if cut_out:
        outline = outline.difference(unary_union(cut_out))

    # areas the hinge cuts keep away from (with a bridge's width of wood round them)
    keep = []
    if key_left:
        keep += [(a0, a0 + key_len + c, y - hr - c, y + hr + c) for y in ys]
    if key_right:
        keep += [(a1 - 1.5 * hr, a1, y - hr - c, y + hr + c) for y in ys]
    for sl in slots:
        x0, y0, x1, y1 = sl.bounds
        keep.append((x0 - c, x1 + c, y0 - c, y1 + c))
    if end_tabs.get("left"):
        keep.append((a0, a0 + 2 * c, -1, H + 1))
    if end_tabs.get("right"):
        keep.append((a1 - 2 * c, a1, -1, H + 1))
    if not hinge:
        return outline, []

    # alternating columns of cuts: even columns stop short of both edges, odd ones run off them
    k = max(1, round(H / (cut_len + c)))
    P = H / k
    lines = []
    ci = 0
    x = a0 + s
    while x <= a1 - s:
        if hinge_spans is not None and not any(h0 <= x <= h1 for h0, h1 in hinge_spans):
            ci += 1
            x = a0 + s + ci * s
            continue
        if ci % 2 == 0:
            cuts = [(j * P + c / 2, (j + 1) * P - c / 2) for j in range(k)]
        else:
            cuts = [(max(0.0, j * P - P / 2 + c / 2), min(H, j * P + P / 2 - c / 2)) for j in range(k + 1)]
            # under a finger the edge stays whole, so the finger has solid wood behind it
            if any(a - s <= x <= b + s for a, b in fingers):
                cuts = [(max(y0, c / 2), min(y1, H - c / 2)) for y0, y1 in cuts]
        for x0, x1, y0, y1 in keep:
            if x0 <= x <= x1:
                nxt = []
                for a, b in cuts:
                    if b <= y0 or a >= y1:
                        nxt.append((a, b))
                    else:
                        if a < y0:
                            nxt.append((a, y0))
                        if b > y1:
                            nxt.append((y1, b))
                cuts = nxt
        lines += [((x, a), (x, b)) for a, b in cuts if b - a > 0.5]
        ci += 1
        x = a0 + s + ci * s
    return outline, lines


def piece_count(L, fingers, tw, max_piece, wanted=0):
    if wanted > 0:
        return wanted
    pitch = L / len(fingers)
    n = 1
    while L / n + key_dims(tw)[3] + pitch > max_piece and n < 50:
        n += 1
    return n


def split_points(L, fingers, n, tw, clear=lambda x: True):
    """Where to cut a strip L long into n pieces: the gap between fingers nearest each even split
    that `clear` accepts."""
    nf = len(fingers)
    key_len = key_dims(tw)[3]
    # the middles of the gaps between the fingers as they really lie - they don't always spread evenly
    # from 0 over the whole length (a roof's eave lap), and a joint through a finger loses it on both pieces
    gaps = [(fingers[i][1] + fingers[i + 1][0]) / 2 for i in range(nf - 1)]
    xs = []
    last = 0.0
    for k in range(1, n):
        target = k * L / n
        for x in sorted(gaps, key=lambda v: abs(v - target)):
            if x > last + 2 * key_len and x < L - 2 * key_len and clear(x):
                xs.append(x)
                last = x
                break
        else:
            raise ValueError("can't find room for the wall joints: try fewer pieces")
    return xs


def path_frame(path, s, inside, tw=0.0):
    """Point, unit tangent and unit outward normal at distance s along a path; `inside` is a shapely
    area the normal must point away from (tested past a wall tw thick, whose middle line `path` is)."""
    s = min(max(s, 0.0), path.length)
    p = path.interpolate(s)
    a = path.interpolate(max(0.0, s - 0.5))
    b = path.interpolate(min(path.length, s + 0.5))
    tx, ty = b.x - a.x, b.y - a.y
    d = math.hypot(tx, ty) or 1.0
    tx, ty = tx / d, ty / d
    nx, ny = -ty, tx
    probe = max(2.0, tw / 2 + 0.5)
    if inside.contains(Point(p.x + nx * probe, p.y + ny * probe)):
        nx, ny = -nx, -ny
    return (p.x, p.y), (tx, ty), (nx, ny)


def path_slots(path, fingers, tw, inside, open_out=False, follow_curve=None):
    """Slots in a panel for a hinge wall whose middle line is `path`: one per finger, tw wide across
    the path. open_out: extend each through the outside edge (wall flush with the panel's edge)."""
    out = []
    for a, b in fingers:
        (px, py), (tx, ty), (nx, ny) = path_frame(path, (a + b) / 2, inside, tw)
        h = (b - a) / 2
        o = tw / 2 + (1.0 if open_out else 0.0)
        seg = substring(path, max(0.0, a), min(path.length, b))
        curve_ok = (not open_out) if follow_curve is None else follow_curve
        if curve_ok and len(seg.coords) > 2 and not is_straight(seg):
            # a tab up through a curved roof: it follows the curve, its sides square to it, so it
            # narrows towards the inside of the bend. The roof stays flat round each slot (the hinge
            # cuts stop short of it), so the whole tab has to pass the slot: its widest edge is made
            # exactly the slot's length (b - a) and the rest is narrower.
            left_out = nx * -ty + ny * tx > 0
            sgn = 1 if left_out else -1

            def edges(lo, hi):
                sg = substring(path, lo, hi)
                return sg.offset_curve(-sgn * tw / 2, join_style=1), sg.offset_curve(sgn * o, join_style=1)

            near, far = edges(max(0.0, a), min(path.length, b))
            widest = max(near.length, far.length)
            if near.geom_type == far.geom_type == "LineString" and widest > 0:
                c, half = (a + b) / 2, (b - a) / 2 * (b - a) / widest
                near, far = edges(max(0.0, c - half), min(path.length, c + half))
                ok = near.geom_type == far.geom_type == "LineString"
                poly = Polygon(list(near.coords) + list(far.coords)[::-1]).buffer(0) if ok else None
                if poly is not None and not poly.is_empty and poly.area > 0.5 * (b - a) * tw:
                    out.append(poly)
                    continue
        pts = [(px - tx * h - nx * tw / 2, py - ty * h - ny * tw / 2),
               (px + tx * h - nx * tw / 2, py + ty * h - ny * tw / 2),
               (px + tx * h + nx * o, py + ty * h + ny * o),
               (px - tx * h + nx * o, py - ty * h + ny * o)]
        out.append(Polygon(pts))
    return out


def open_path(area, y_floor):
    """The boundary of `area` above the line y = y_floor as one path, starting at its left end."""
    big = rect(area.bounds[0] - 10, y_floor, area.bounds[2] + 10, area.bounds[3] + 10)
    line = area.exterior.intersection(big)
    if line.geom_type != "LineString":
        line = linemerge(line)
    if line.geom_type != "LineString":
        line = max(line.geoms, key=lambda g: g.length)
    if line.coords[0][0] > line.coords[-1][0]:
        line = LineString(list(line.coords)[::-1])
    return line


def round_corners(area, r):
    """Round every corner of an area by r: valleys first, then points."""
    if r <= 0:
        return area
    return area.buffer(r, join_style=1).buffer(-2 * r, join_style=1).buffer(r, join_style=1)


class ShapeDrawing:
    """Mixin for Boxes generators that draw shapely geometry directly."""

    def _path(self, coords, close=True):
        coords = list(coords)
        self.ctx.move_to(*coords[0])
        for p in coords[1:]:
            self.ctx.line_to(*p)
        if close:
            self.ctx.line_to(*coords[0])

    def draw_shape(self, geom, dx, dy):
        """Draw a shapely (multi)polygon, kerf already applied: holes in the inner-cut colour
        first, then the outlines. Every hole (a slot, a socket, a bolt hole) is cut SLOT_PLAY bigger
        in total than drawn, so what goes into it slides in."""
        from shapely import affinity
        geom = affinity.translate(geom, dx, dy)
        polys = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
        sp = getattr(self, "slot_play", SLOT_PLAY)
        self.ctx.stroke()
        self.set_source_color(Color.INNER_CUT)
        for p in polys:
            for ring in p.interiors:
                if sp > 0:
                    grown = Polygon(ring).buffer(sp / 2, join_style=2)
                    for q in getattr(grown, "geoms", [grown]):
                        self._path(q.exterior.coords)
                else:
                    self._path(ring.coords)
        self.ctx.stroke()
        self.set_source_color(Color.OUTER_CUT)
        for p in polys:
            self._path(p.exterior.coords)
        self.ctx.stroke()

    def draw_lines(self, lines, dx, dy, color=Color.INNER_CUT):
        self.ctx.stroke()
        self.set_source_color(color)
        for (x0, y0), (x1, y1) in lines:
            self.ctx.move_to(x0 + dx, y0 + dy)
            self.ctx.line_to(x1 + dx, y1 + dy)
        self.ctx.stroke()
        self.set_source_color(Color.OUTER_CUT)

    def render_geom(self, geom, label, where="right", lines=(), before=None):
        """Place a part: kerf-buffered outline (plus hinge cut lines) at the next spot."""
        geom = geom.buffer(self.burn, join_style=2)
        x0, y0, x1, y1 = geom.bounds
        w, h = x1 - x0, y1 - y0
        if self.move(w, h, where, before=True):
            return
        if before:
            before(-x0, -y0)
        self.draw_lines(lines, -x0, -y0)
        self.draw_shape(geom, -x0, -y0)
        self.move(w, h, where, label=label)


def outline_runs(full, y_floor, tw, min_turn=10.0, split_curves=False):
    """The outline above y_floor split at its points: ([run lines], [convex? per point]) left to right.
    `full` is the outline's area carried on below y_floor. split_curves: also split where a straight
    stretch runs smoothly into a curve (a tower's side into its dome)."""
    return path_runs(open_path(full, y_floor), full, tw, min_turn, split_curves)


def path_runs(outer, full, tw, min_turn=10.0, split_curves=False):
    """Like outline_runs, for any open path along the edge of the area `full`."""
    pts = []
    for p in outer.coords:
        if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-6:
            pts.append(p)
    corners = []
    for k in range(1, len(pts) - 1):
        a1 = math.atan2(pts[k][1] - pts[k - 1][1], pts[k][0] - pts[k - 1][0])
        a2 = math.atan2(pts[k + 1][1] - pts[k][1], pts[k + 1][0] - pts[k][0])
        turn = abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
        if turn > math.radians(min_turn):
            corners.append((k, turn))
    # a tight little curve reads as several points in a row: keep the sharpest of each cluster
    dist = [0.0]
    for a, b in zip(pts, pts[1:]):
        dist.append(dist[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    merged = []
    for k, turn in corners:
        if merged and dist[k] - dist[merged[-1][0]] < 2 * tw + 4:
            if turn > merged[-1][1]:
                merged[-1] = (k, turn)
        else:
            merged.append((k, turn))
    corners = [k for k, _ in merged]
    if split_curves:
        # straight stretches are long single segments; curves are many short ones
        long_seg = [math.hypot(b[0] - a[0], b[1] - a[1]) > max(6.0, 2 * tw + 4) for a, b in zip(pts, pts[1:])]
        extra = []
        for k in range(1, len(pts) - 1):
            if long_seg[k - 1] != long_seg[k] and k not in corners:
                lo = max([c for c in corners if c < k], default=0)
                hi = min([c for c in corners if c > k], default=len(pts) - 1)
                if dist[k] - dist[lo] >= 2 * tw + 4 and dist[hi] - dist[k] >= 2 * tw + 4:
                    extra.append(k)
        corners = sorted(corners + extra)
    cuts = [0] + corners + [len(pts) - 1]
    runs = [LineString(pts[a:b + 1]) for a, b in zip(cuts, cuts[1:])]
    convex = []
    for ci in corners:
        s_c = outer.project(Point(pts[ci]))
        p0, p1 = outer.interpolate(max(0.0, s_c - 2)), outer.interpolate(min(outer.length, s_c + 2))
        convex.append(full.contains(Point((p0.x + p1.x) / 2, (p0.y + p1.y) / 2)))
    return runs, convex


def is_straight(run):
    x0, y0 = run.coords[0]
    x1, y1 = run.coords[-1]
    chord = LineString([(x0, y0), (x1, y1)])
    return max(Point(p).distance(chord) for p in run.coords) < 0.3


def _extend(line, a, b):
    """Part of a line from a to b along it, carried on straight past either end when a < 0 or b > length."""
    L = line.length
    coords = list(substring(line, max(a, 0.0), min(b, L)).coords)
    if a < 0:
        (x0, y0), (x1, y1) = coords[0], coords[1]
        d = math.hypot(x0 - x1, y0 - y1) or 1.0
        coords.insert(0, (x0 + (x0 - x1) / d * -a, y0 + (y0 - y1) / d * -a))
    if b > L:
        (x0, y0), (x1, y1) = coords[-2], coords[-1]
        d = math.hypot(x1 - x0, y1 - y0) or 1.0
        coords.append((x1 + (x1 - x0) / d * (b - L), y1 + (y1 - y0) / d * (b - L)))
    return LineString(coords)


def _flare(line, at_end, length, angle, full):
    """The line carried on past one end by `length`, turning steadily through `angle` degrees away
    from the area `full` (a flared eave: the roof's overhang kicks up and out)."""
    coords = list(line.coords)
    (x0, y0), (x1, y1) = (coords[-2], coords[-1]) if at_end else (coords[1], coords[0])
    d = math.hypot(x1 - x0, y1 - y0) or 1.0
    dx, dy = (x1 - x0) / d, (y1 - y0) / d
    # turn so it heads away from the house and towards level (an eave kicks up and out): try both
    # ways and keep the one that ends further outside, then higher
    def end_of(sgn):
        h0, qx, qy = math.atan2(dy, dx), x1, y1
        k = 8
        for _ in range(k):
            h0 += math.radians(angle) / k * sgn
            qx, qy = qx + math.cos(h0) * length / k, qy + math.sin(h0) * length / k
        return qx, qy

    def score(sgn):
        qx, qy = end_of(sgn)
        return (full.distance(Point(qx, qy)), qy)

    sign = max((1.0, -1.0), key=score)
    n = max(4, int(length / 0.5))
    pts, px, py, h = [], x1, y1, math.atan2(dy, dx)
    step = length / n
    turn = math.radians(angle) / n * sign
    for _ in range(n):
        h += turn
        px, py = px + math.cos(h) * step, py + math.sin(h) * step
        pts.append((px, py))
    return LineString(coords + pts) if at_end else LineString(pts[::-1] + coords)


def _line_meet(p, d, q, e):
    """Where the line through p along d meets the line through q along e (None if parallel)."""
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-9:
        return None
    s_ = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return (p[0] + d[0] * s_, p[1] + d[1] * s_)


def _end_dir(line, at_end):
    c = list(line.coords)
    (x0, y0), (x1, y1) = (c[-2], c[-1]) if at_end else (c[1], c[0])
    d = math.hypot(x1 - x0, y1 - y0) or 1.0
    return (x1 - x0) / d, (y1 - y0) / d


def place_sections(full, runs, convex, roles, tw, finger, tr=None, eave=0.0, cover="left",
                   flare_len=0.0, flare_angle=0.0):
    """Wall ("in": inside the outline, outer face on it) and roof ("out": lying on the outline,
    underside on it) pieces for each run. Walls meet as outline_sections describes; roof pieces meet
    on their undersides at a ridge and at their tops in a valley; a roof runs past a wall below it
    by `eave`, and walls stop under a roof. At a ridge one roof runs on and laps over the end of the
    other (`cover`: the left or the right one). Returns a dict per run: path (middle line), fingers
    (along the path), core (start, end) of the path that is over the outline, straight, role."""
    tr = tw if tr is None else tr

    def offset(line, d, inside):
        for sgn in (1, -1):
            o = line.offset_curve(sgn * d, join_style=2, mitre_limit=10)
            if o.geom_type == "MultiLineString":
                o = linemerge(o)
                if o.geom_type == "MultiLineString":
                    o = max(o.geoms, key=lambda g: g.length)
            if not o.is_empty and full.contains(o.interpolate(0.5, normalized=True)) == inside:
                return o
        raise ValueError("can't follow the outline here: a part of it is too narrow for the wall")

    mids, faces = [], []
    for r, role in zip(runs, roles):
        if role == "in":
            mids.append(offset(r, tw / 2, True))
            faces.append(offset(r, tw, True))            # inner face
        else:
            mids.append(offset(r, tr / 2, False))
            faces.append(offset(r, tr, False))           # top face
    starts, ends = [0.0] * len(runs), [m.length for m in mids]
    eave_start, eave_end = set(), set()
    stops = []                                          # (wall, its end, roof) where a wall stops under a roof
    for k, cvx in enumerate(convex):
        ra, rb = roles[k], roles[k + 1]
        if ra == rb == "out" and cvx:
            # ridge: the covering roof runs on until its underside meets the other's top face,
            # the other stops short against its underside
            vertex = runs[k].coords[-1]
            if cover == "left":
                over, under, o_end = k, k + 1, True
            else:
                over, under, o_end = k + 1, k, False
            d_over = _end_dir(runs[over], o_end)            # pointing past the ridge
            top = list(faces[under].coords)
            q = top[0] if o_end else top[-1]                # the under piece's top face at the ridge
            e = _end_dir(faces[under], not o_end)
            P = _line_meet(vertex, d_over, q, e)
            if P is not None:
                run_on = (P[0] - vertex[0]) * d_over[0] + (P[1] - vertex[1]) * d_over[1]
                if 0 <= run_on < 20 * tr:
                    if o_end:
                        ends[k] = mids[k].length + run_on
                        starts[k + 1] = max(0.0, mids[k + 1].project(Point(P)))
                    else:
                        starts[k + 1] = -run_on
                        ends[k] = min(mids[k].length, mids[k].project(Point(P)))
        elif ra == rb:
            # walls meet inside a point; roofs meet on top in a valley
            if (ra == "in" and cvx) or (ra == "out" and not cvx):
                meet = faces[k].intersection(faces[k + 1])
                if meet.is_empty:
                    raise ValueError("can't join two pieces at a point of the outline")
                vertex = Point(runs[k].coords[-1])
                cand = [g for g in getattr(meet, "geoms", [meet])]
                I = min(cand, key=lambda g: g.distance(vertex))
                ends[k] = mids[k].project(I)
                starts[k + 1] = mids[k + 1].project(I)
        elif ra == "out" and cvx:
            ends[k] = mids[k].length + eave             # roof over the top of the wall below it
            eave_end.add(k)
            stops.append((k + 1, 0, k))
        elif rb == "out" and cvx:
            starts[k + 1] = -eave
            eave_start.add(k + 1)
            stops.append((k, 1, k + 1))
        else:
            # a roof running into a taller wall stops where its top face meets the wall's face
            vertex = runs[k].coords[-1]
            if ra == "out":
                r_top = list(faces[k].coords)
                P = _line_meet(r_top[-1], _end_dir(faces[k], True), vertex, _end_dir(runs[k + 1], False))
                if P is not None:
                    ends[k] = min(mids[k].length, mids[k].project(Point(P)))
            else:
                r_top = list(faces[k + 1].coords)
                P = _line_meet(r_top[0], _end_dir(faces[k + 1], False), vertex, _end_dir(runs[k], True))
                if P is not None:
                    starts[k + 1] = max(0.0, mids[k + 1].project(Point(P)))
    out = []
    flaring = flare_angle > 0 and flare_len > 0
    for i, (m, r, a, b, role) in enumerate(zip(mids, runs, starts, ends, roles)):
        fl_start, fl_end = flaring and i in eave_start, flaring and i in eave_end
        if role == "out" and (fl_start or fl_end):
            # flared eaves: the overhang past the wall curves up and out instead of running straight
            core = (max(a, 0.0), min(b, m.length))
            # straight carry-on where it isn't an eave (a ridge lap), the flare where it is
            path = _extend(m, a if not fl_start else core[0], b if not fl_end else core[1])
            shift = -a if (a < 0 and not fl_start) else 0.0
            spans = []
            if fl_start:
                path = _flare(path, False, max(-a, flare_len), flare_angle, full)
                shift = max(-a, flare_len)
                spans.append((0.0, shift + 2 * tw))
            if fl_end:
                L0 = path.length
                path = _flare(path, True, max(b - m.length, flare_len), flare_angle, full)
                spans.append((L0 - 2 * tw, path.length))
            if core[1] - core[0] < 2 * tw + 2:
                raise ValueError(f"a stretch of the outline is too short for a piece ({core[1] - core[0]:.0f} mm): "
                                 f"simplify the drawing there or make it bigger")
            fingers = [(x + shift, y + shift) for x, y in finger_spans(core[1] - core[0], finger, min_n=1)]
            out.append({"path": path, "fingers": fingers, "core": (shift, shift + core[1] - core[0]),
                        "straight": False, "role": role, "hinge_spans": spans})
            continue
        core = (max(a, 0.0), min(b, m.length))
        if core[1] - core[0] < 2 * tw + 2:
            raise ValueError(f"a stretch of the outline is too short for a piece ({core[1] - core[0]:.0f} mm): "
                             f"simplify the drawing there or make it bigger")
        path = _extend(m, a, b)
        shift = -a if a < 0 else 0.0
        core = (shift, shift + core[1] - core[0])
        fingers = [(x + shift, y + shift) for x, y in finger_spans(core[1] - core[0], finger, min_n=1)]
        out.append({"path": path, "fingers": fingers, "core": core, "straight": is_straight(r), "role": role})
    # a flare that would run into another piece is cut short until it clears it
    if flaring:
        strips = [sec["path"].buffer(tw / 2, cap_style=2, join_style=2) for sec in out]
        for i, sec in enumerate(out):
            spans = sec.get("hinge_spans")
            if not spans:
                continue
            others = unary_union([g for j, g in enumerate(strips) if j != i])
            p_, c0, c1 = sec["path"], sec["core"][0], sec["core"][1]
            lo, hi = 0.0, p_.length
            for _ in range(200):
                q = substring(p_, lo, hi)
                if q.buffer(tw / 2, cap_style=2, join_style=2).intersection(others).area < 0.5:
                    break
                # trim whichever flared end is still in the way
                trimmed = False
                if lo < c0 and substring(p_, lo, c0).buffer(tw / 2, cap_style=2).intersection(others).area > 0.1:
                    lo, trimmed = min(c0, lo + 0.5), True
                if hi > c1 and substring(p_, c1, hi).buffer(tw / 2, cap_style=2).intersection(others).area > 0.1:
                    hi, trimmed = max(c1, hi - 0.5), True
                if not trimmed:
                    break
            if lo > 0 or hi < p_.length:
                sec["path"] = substring(p_, lo, hi)
                sec["fingers"] = [(a - lo, b - lo) for a, b in sec["fingers"]]
                sec["core"] = (c0 - lo, c1 - lo)
                sec["hinge_spans"] = [(max(0.0, h0 - lo), min(hi - lo, h1 - lo)) for h0, h1 in spans]
                strips[i] = sec["path"].buffer(tw / 2, cap_style=2, join_style=2)
    # at a sharp point the wall's square end would poke up into the roof: cut it back until it clears
    for w, end, r in stops:
        sec, roof = out[w], out[r]["path"].buffer(tr / 2, cap_style=2, join_style=2)
        p_ = sec["path"]
        L = p_.length
        d = 0.0
        while d < 10 * tw:
            q = substring(p_, d, L) if end == 0 else substring(p_, 0.0, L - d)
            if q.buffer(tw / 2, cap_style=2, join_style=2).intersection(roof).area < 0.01:
                break
            d += 0.1
        if d == 0.0:
            continue
        c0, c1 = sec["core"]
        c0, c1 = (max(0.0, c0 - d), c1 - d) if end == 0 else (c0, min(c1, L - d))
        if c1 - c0 < 2 * tw + 2:
            raise ValueError("a wall is too short where it meets the roof at a sharp point: simplify the drawing there")
        sec["path"] = q
        sec["core"] = (c0, c1)
        sec["fingers"] = [(x + c0, y + c0) for x, y in finger_spans(c1 - c0, finger, min_n=1)]
    # a finger can't bend: none across a sharp bend in a piece (a valley in a hinged roof), on the runs between
    for sec in out:
        p_, (c0, c1) = sec["path"], sec["core"]
        pts, s, bends = list(p_.coords), 0.0, []
        for i in range(1, len(pts) - 1):
            s += math.dist(pts[i - 1], pts[i])
            a1 = math.atan2(pts[i][1] - pts[i - 1][1], pts[i][0] - pts[i - 1][0])
            a2 = math.atan2(pts[i + 1][1] - pts[i][1], pts[i + 1][0] - pts[i][0])
            if abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi) > math.radians(20):
                bends.append(s)
        bends = [b for b in bends if c0 < b < c1]
        if not bends or not any(a - tw < b < c + tw for a, c in sec["fingers"] for b in bends):
            continue
        cuts = [c0] + sorted(bends) + [c1]
        fingers = []
        for lo, hi in zip(cuts, cuts[1:]):
            lo, hi = lo + (tw if lo > c0 else 0.0), hi - (tw if hi < c1 else 0.0)
            if hi - lo >= finger:
                fingers += [(lo + x, lo + y) for x, y in finger_spans(hi - lo, finger, min_n=1)]
        if fingers:
            sec["fingers"] = fingers
    return out


def outline_sections(full, y_floor, tw, finger, min_turn=10.0):
    """Split the wall round an outline into sections at its points. `full` is the outline's area
    (outside face of the wall), carried on below y_floor; the wall runs from the floor on the left,
    round, to the floor on the right. Sections meet square-ended: on the inside of a convex point,
    at the outside of a valley. Returns [(middle line, fingers, straight?)] left to right."""
    runs, convex = outline_runs(full, y_floor, tw, min_turn)
    secs = place_sections(full, runs, convex, ["in"] * len(runs), tw, finger)
    return [(s["path"], s["fingers"], s["straight"]) for s in secs]

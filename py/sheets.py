"""Split a cut file by stock and by laser bed.

Every part in a boxes.py SVG is its own group with its label, and the studio's labels end with the stock
they're cut from ("lip front face layer 1 - 1.5 mm"); a label without one is the main sheet. A material
named in the label (acrylic, paper, felt...) keeps its parts apart from wood of the same thickness. The parts of
each stock are packed in rows onto sheets the size of the bed (turned a quarter if that's the only way a
part fits), one SVG per sheet."""

import re

PART = re.compile(r'<g id="p-\d+".*?</g>', re.S)
LABEL = re.compile(r"<text[^>]*>([^<]*)</text>")
STOCK = re.compile(r" - (\d+(?:\.\d+)?) mm\s*$")
NUM = re.compile(r"-?\d+(?:\.\d+)?(?:e-?\d+)?")
GAP, EDGE = 3.0, 5.0                                     # between parts, round the sheet
MATERIALS = ("acrylic", "paper", "vellum", "felt", "fabric", "cork", "mirror")


def _bbox(group):
    xs, ys = [], []
    for d in re.findall(r' d="([^"]*)"', group):
        cmd = None
        toks = re.findall(r"[A-Za-z]|-?\d+(?:\.\d+)?(?:e-?\d+)?", d)
        i, x, y = 0, 0.0, 0.0
        while i < len(toks):
            tk = toks[i]
            if tk.isalpha():
                cmd = tk
                i += 1
                if cmd in "Zz":
                    continue
            if cmd == "H":
                x = float(toks[i]); i += 1
            elif cmd == "V":
                y = float(toks[i]); i += 1
            elif cmd in "ML":
                x, y = float(toks[i]), float(toks[i + 1]); i += 2
            elif cmd == "C":
                for j in (0, 2):
                    xs.append(float(toks[i + j])); ys.append(float(toks[i + j + 1]))
                x, y = float(toks[i + 4]), float(toks[i + 5]); i += 6
            else:                                       # anything else: skip a number
                i += 1
                continue
            xs.append(x); ys.append(y)
    for m in re.finditer(r"matrix\(\s*\S+\s+\S+\s+\S+\s+\S+\s+(\S+)\s+(\S+)\s*\)", group):
        xs.append(float(m.group(1))); ys.append(float(m.group(2)))
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def split(svg, main_t, bed_w, bed_h):
    """[((material, mm), sheet number, svg text, part labels)] - or None when it's all one stock and fits
    one bed as it is (then the file is saved unchanged). The material is "" for wood."""
    head_end = svg.find('<g id="p-')
    if head_end < 0:
        return None
    head, tail = svg[:head_end], "</svg>\n"
    parts = []
    for m in PART.finditer(svg):
        g = m.group(0)
        bb = _bbox(g)
        if bb is None:
            continue
        lab = LABEL.search(g)
        label = lab.group(1).strip() if lab else ""
        st = STOCK.search(label)
        mat = next((m for m in MATERIALS if m in label.lower()), "")
        parts.append(((mat, float(st.group(1)) if st else float(main_t)), label, g, bb))
    if not parts:
        return None
    stocks = sorted({p[0] for p in parts}, key=lambda k: (k[0] != "", -k[1], k[0]))
    X0, Y0 = min(p[3][0] for p in parts), min(p[3][1] for p in parts)
    X1, Y1 = max(p[3][2] for p in parts), max(p[3][3] for p in parts)
    if len(stocks) == 1 and X1 - X0 <= bed_w - 2 * EDGE and Y1 - Y0 <= bed_h - 2 * EDGE:
        return None
    W, H = bed_w - 2 * EDGE, bed_h - 2 * EDGE
    out = []
    for t in stocks:
        mine = [p for p in parts if p[0] == t]
        mine.sort(key=lambda p: -(p[3][3] - p[3][1]))
        sheets, sheet = [], []
        x = y = row_h = 0.0
        for _, label, g, (a, b, c, d) in mine:
            w, h = c - a, d - b
            turn = (w > W or h > H) and h <= W and w <= H
            if turn:
                w, h = h, w
            if x > 0 and x + w > W:                     # next row
                x, y, row_h = 0.0, y + row_h + GAP, 0.0
            if sheet and y + h > H:                     # next sheet
                sheets.append(sheet)
                sheet, x, y, row_h = [], 0.0, 0.0, 0.0
            tx, ty = EDGE + x, EDGE + y
            tf = (f"translate({tx + h:.3f},{ty:.3f}) rotate(90) translate({-a:.3f},{-b:.3f})" if turn
                  else f"translate({tx - a:.3f},{ty - b:.3f})")
            sheet.append((label, f'<g transform="{tf}">\n{g}\n</g>', tx + w, ty + h))
            x += w + GAP
            row_h = max(row_h, h)
        if sheet:
            sheets.append(sheet)
        for n, sh in enumerate(sheets, 1):
            sw = max(r[2] for r in sh) + EDGE
            shh = max(r[3] for r in sh) + EDGE
            top = re.sub(r'height="[^"]*"', f'height="{shh:.2f}mm"', head, count=1)
            top = re.sub(r'viewBox="[^"]*"', f'viewBox="0.0 0.0 {sw:.2f} {shh:.2f}"', top, count=1)
            top = re.sub(r'width="[^"]*"', f'width="{sw:.2f}mm"', top, count=1)
            body = "\n".join(r[1] for r in sh)
            out.append((t, n, top + body + "\n" + tail, [r[0] for r in sh]))
    return out

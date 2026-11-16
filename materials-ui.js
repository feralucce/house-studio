// Material estimate under the parts list: the parts' area, and how many 4' x 8' sheets (the local
// store's plywood) or 5' x 5' sheets (Baltic birch) the build takes.
//
// Each sheet is cut into pieces the laser bed takes (as many full bed-sized pieces as fit, and the
// strips left over), and the parts are packed into those, biggest first, a few mm apart. It's an
// estimate - a nesting program can do better, and you'll want a little spare for test cuts.
(function () {
  const SHEETS = [
    { name: "4′ × 8′ plywood", sub: "local store", w: 1219.2, h: 2438.4 },
    { name: "5′ × 5′ Baltic birch", sub: "", w: 1524, h: 1524 },
  ];
  const GAP = 3;      // between parts (kerf and a little)
  const EDGE = 5;     // round the edge of each piece of sheet
  const MIN_PIECE = 40;

  // the pieces a sheet is cut into for a bed bw x bh
  function blanks(W, H, bw, bh) {
    if (!(bw > 0 && bh > 0)) return [[W, H]];
    let best = null;
    for (const [b, c] of [[bw, bh], [bh, bw]]) {
      const bb = Math.min(b, W), cc = Math.min(c, H);
      const nx = Math.floor(W / bb), ny = Math.floor(H / cc);
      const out = [];
      for (let i = 0; i < nx * ny; i++) out.push([bb, cc]);
      const rw = W - nx * bb, th = H - ny * cc;
      if (rw >= MIN_PIECE) for (let j = 0; j < ny; j++) out.push([rw, cc]);
      if (th >= MIN_PIECE) for (let i = 0; i < nx; i++) out.push([bb, th]);
      if (rw >= MIN_PIECE && th >= MIN_PIECE) out.push([rw, th]);
      const used = out.reduce((a, [x, y]) => a + x * y, 0);
      if (!best || used > best.used || (used === best.used && out.length < best.out.length)) best = { out, used };
    }
    return best.out;
  }

  // shelf packing of `parts` ([w, h]) into one piece W x H: returns the parts left over
  function fill(parts, W, H) {
    const iw = W - 2 * EDGE, ih = H - 2 * EDGE;
    const shelves = [];           // {y, h, x}
    let top = 0;
    const left = [];
    for (const [w, h] of parts) {
      let placed = false;
      // lying flat (short side up) or stood up, whichever fits a shelf best
      const ways = [[Math.max(w, h), Math.min(w, h)], [Math.min(w, h), Math.max(w, h)]];
      let best = null;
      for (const s of shelves) for (const [pw, ph] of ways) {
        if (ph <= s.h && s.x + pw <= iw) {
          const waste = s.h - ph;
          if (!best || waste < best.waste) best = { s, pw, waste };
        }
      }
      if (best) { best.s.x += best.pw + GAP; placed = true; }
      else for (const [pw, ph] of ways) {
        if (pw <= iw && top + ph <= ih) {
          shelves.push({ y: top, h: ph, x: pw + GAP });
          top += ph + GAP;
          placed = true;
          break;
        }
      }
      if (!placed) left.push([w, h]);
    }
    return left;
  }

  function sheetsFor(parts, sheet, bw, bh) {
    let rest = parts.slice().sort((a, b) => Math.max(b[0], b[1]) * Math.min(b[0], b[1]) - Math.max(a[0], a[1]) * Math.min(a[0], a[1]));
    const pieces = blanks(sheet.w, sheet.h, bw, bh);
    const big = Math.max(...pieces.map(([x, y]) => Math.max(x, y))), small = Math.max(...pieces.map(([x, y]) => Math.min(x, y)));
    const tooBig = rest.filter(([w, h]) => Math.max(w, h) > big - 2 * EDGE || Math.min(w, h) > small - 2 * EDGE);
    rest = rest.filter(p => !tooBig.includes(p));
    let n = 0;
    while (rest.length && n < 500) {
      n++;
      for (const [x, y] of pieces) {
        if (!rest.length) break;
        rest = fill(rest, x, y);
      }
    }
    return { n, tooBig: tooBig.length, pieces };
  }

  const m2 = a => a / 1e6;
  const sqft = a => a / 92903.04;

  window.showMaterials = function (parts, opts = {}) {
    const host = document.getElementById("parts");
    if (!host || !parts) return;
    const bw = +opts.bedW || 0, bh = +opts.bedH || 0, tDefault = +opts.thickness || 0;
    const groups = {};
    let approx = false;
    // anything not plywood (felt, a paper or acrylic diffuser) is listed on its own
    const others = {};
    for (const p of parts.filter(p => p.stock && p.stock !== "wood")) (others[p.stock] = others[p.stock] || []).push(p);
    parts = parts.filter(p => !p.stock || p.stock === "wood");
    for (const p of parts) {
      const t = +(p.t || tDefault || 0).toFixed(2);
      const g = groups[t] || (groups[t] = { t, rects: [], area: 0, count: 0 });
      const n = p.count || 1;
      for (let i = 0; i < n; i++) g.rects.push([p.w, p.h]);
      if (p.area == null) approx = true;
      g.area += n * (p.area != null ? p.area : p.w * p.h);
      g.count += n;
    }
    const list = Object.values(groups).sort((a, b) => a.t - b.t);
    const rows = list.map(g => {
      const cells = SHEETS.map(sh => {
        const r = sheetsFor(g.rects, sh, bw, bh);
        const pct = r.n ? Math.round(100 * g.area / (r.n * sh.w * sh.h)) : 0;
        return `<td><b>${r.n}</b> ${r.n === 1 ? "sheet" : "sheets"}<small style="display:block;opacity:.7">${pct}% of the wood used</small>`
          + (r.tooBig ? `<small class="bad" style="display:block">${r.tooBig} part${r.tooBig > 1 ? "s" : ""} bigger than the bed or sheet</small>` : "") + `</td>`;
      }).join("");
      return `<tr><td>${g.t ? g.t + " mm" : "—"}</td><td>${g.count}</td><td>${m2(g.area).toFixed(3)} m²<small style="display:block;opacity:.7">${sqft(g.area).toFixed(2)} sq ft</small></td>${cells}</tr>`;
    }).join("");
    const total = list.reduce((a, g) => a + g.area, 0);
    const bed = bw && bh ? `Each sheet is cut into pieces your ${bw} × ${bh} mm bed takes (and the strips left over), and the parts packed into them ${GAP} mm apart.` : "";
    const html = `<div class="materials" style="margin-top:14px;border-top:1px solid var(--line);padding-top:10px">
      <h3 style="margin:0 0 6px">Material</h3>
      <table><tr><th>Stock</th><th>Parts</th><th>Area${approx ? " (outer size)" : ""}</th>${SHEETS.map(s => `<th>${s.name}${s.sub ? `<small style="display:block;font-weight:normal;opacity:.7">${s.sub}</small>` : ""}</th>`).join("")}</tr>${rows}
      ${list.length > 1 ? `<tr><td><b>All</b></td><td>${parts.reduce((a, p) => a + (p.count || 1), 0)}</td><td><b>${m2(total).toFixed(3)} m²</b><small style="display:block;opacity:.7">${sqft(total).toFixed(2)} sq ft</small></td><td colspan="${SHEETS.length}"><small>each thickness is its own stock</small></td></tr>` : ""}
      </table>
      ${Object.entries(others).map(([stock, ps]) => {
        const n = ps.reduce((a, p) => a + (p.count || 1), 0), area = ps.reduce((a, p) => a + (p.count || 1) * (p.area || p.w * p.h), 0);
        return `<div style="margin-top:6px"><b>${stock[0].toUpperCase() + stock.slice(1)}:</b> ${n} piece${n > 1 ? "s" : ""}, ${m2(area).toFixed(3)} m² (${sqft(area).toFixed(2)} sq ft) - not counted in the plywood.</div>`;
      }).join("")}
      <div class="hint" style="margin-top:6px">${bed} An estimate: a nesting program may fit more, and it's worth having a little spare for test cuts.${approx ? " Some parts' areas are their outer rectangles, so the area is a little high." : ""}</div>
    </div>`;
    const old = host.querySelector(".materials");
    if (old) old.remove();
    host.insertAdjacentHTML("beforeend", html);
  };
})();

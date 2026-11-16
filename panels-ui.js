// Settings grouped into labelled sub-panels, each with a small picture of what it sets.
//
//   groupPanels(controls, [{ key, title, sub, img, cards: ["Card title", ...] }], storeKey)
//
// Call it after building the controls: every card whose <h2> names one of a group's cards moves into
// that group, in the order given. Groups fold open and shut by their heading; which are shut is
// remembered per page. A group with no cards showing is left out; cards in no group stay at the end.
(function () {
  function shut(storeKey) {
    try { return new Set(JSON.parse(localStorage.getItem(storeKey + "-shut") || "[]")); } catch (e) { return new Set(); }
  }
  function remember(storeKey, set) {
    try { localStorage.setItem(storeKey + "-shut", JSON.stringify([...set])); } catch (e) {}
  }
  // pictures every page can use
  window.PANEL_PICS = {
    sheet: `<svg viewBox="0 0 64 48" stroke-width="1" stroke-linejoin="round">
      <path d="M6 30 L34 18 L58 26 L30 38 Z" fill="var(--panel)" stroke="var(--muted)"/>
      <path d="M6 30 V34 L30 42 L58 30 V26 L30 38 Z" fill="var(--accent)" stroke="var(--accent)"/>
      <path d="M24 26 C30 22 38 24 42 28" fill="none" stroke="var(--muted)" stroke-dasharray="2 1.5"/>
      <line x1="40" y1="4" x2="40" y2="27" stroke="var(--accent)" stroke-width="1.5"/>
      <rect x="35" y="2" width="10" height="6" rx="1" fill="var(--panel)" stroke="var(--muted)"/>
    </svg>`,
  };
  window.groupPanels = function (controls, groups, storeKey) {
    const cards = [...controls.children].filter(c => c.classList.contains("card"));
    const byTitle = new Map(cards.map(c => [(c.querySelector("h2") || {}).textContent, c]));
    const closed = shut(storeKey);
    const used = new Set();
    const frag = document.createDocumentFragment();
    for (const g of groups) {
      const mine = g.cards.map(t => byTitle.get(t)).filter(Boolean);
      if (!mine.length) continue;
      const sec = document.createElement("section");
      sec.className = "pgroup" + (closed.has(g.key) ? " shut" : "");
      const head = document.createElement("button");
      head.type = "button";
      head.className = "pghead";
      head.setAttribute("aria-expanded", closed.has(g.key) ? "false" : "true");
      head.innerHTML = `<span class="pgimg" aria-hidden="true">${g.img || ""}</span>
        <span class="pgtitle">${g.title}${g.sub ? `<small>${g.sub}</small>` : ""}</span><span class="pgchev" aria-hidden="true"></span>`;
      head.addEventListener("click", () => {
        const now = shut(storeKey);
        if (sec.classList.toggle("shut")) now.add(g.key); else now.delete(g.key);
        head.setAttribute("aria-expanded", sec.classList.contains("shut") ? "false" : "true");
        remember(storeKey, now);
      });
      const body = document.createElement("div");
      body.className = "pgbody";
      for (const c of mine) { body.appendChild(c); used.add(c); }
      sec.append(head, body);
      frag.appendChild(sec);
    }
    for (const c of cards) if (!used.has(c)) frag.appendChild(c);
    controls.appendChild(frag);
  };
})();

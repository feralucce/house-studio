// The "Stand" controls, shared by the house, lantern and shadow box pages: radial legs from your drawing
// (a hand, a spider, a stump) or two chicken legs on a bottom plate.
(function () {
  const DEFAULTS = {
    stand: "none", stand_leg: "sample:hand_finger", stand_leg_b: "sample:hand_thumb", stand_leg_b_where: "one", stand_count: 5,
    stand_rotate: 0, stand_collars: 2, stand_toes: "sample:chicken_toes", stand_toe_width: 0,
    stand_spacing: 0, stand_plate: 10,
  };
  let samples = [];
  const ready = fetch("/api/stand_samples").then(r => r.json()).then(d => { samples = d.samples || []; }).catch(() => {});

  window.standDefaults = function (state, height, styleKey) {
    for (const [k, v] of Object.entries(DEFAULTS)) {
      const key = k === "stand" && styleKey ? styleKey : k;
      if (!(key in state)) state[key] = v;
    }
    if (styleKey && !("stand_hold" in state)) Object.assign(state, { stand_hold: "cradle", stand_adjust: 40, stand_step: 10 });
    if (!("stand_height" in state)) state.stand_height = height;
  };
  window.standReady = ready;

  const label = n => "Sample: " + n.replace(/_/g, " ");

  window.standControls = function (state, changed, rebuild, opts) {
    opts = opts || {};
    const sk = opts.styleKey || "stand";
    const box = document.createElement("div");
    const styles = [["none", "None"], ["radial", "Radial legs (a hand, a spider, a stump)"], ["legs", "Two legs (chicken legs) on a bottom plate"]];
    box.innerHTML = `<div class="hint" style="margin:0 0 8px">${opts.hint || "Legs underneath, from your drawings. Each leg goes up through the bottom on a tenon, held by a pin on top."}</div>
      <select data-style style="width:100%;margin-bottom:8px">${styles.map(([v, l]) => `<option value="${v}" ${state[sk] === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    box.querySelector("[data-style]").addEventListener("change", e => {
      state[sk] = e.target.value;
      // a sample leg follows the style
      if (!state.stand_leg || state.stand_leg.startsWith("sample:")) {
        state.stand_leg = state[sk] === "legs" ? "sample:chicken_leg" : "sample:hand_finger";
        if (state[sk] === "radial" && (!state.stand_leg_b || state.stand_leg_b.startsWith("sample:"))) state.stand_leg_b = "sample:hand_thumb";
      }
      rebuild(); changed(sk);
    });
    if (state[sk] === "none") return box;

    const pick = (key, title, allowNone, hint) => {
      const div = document.createElement("div");
      div.style.cssText = "margin:6px 0 8px";
      const cur = state[key] || "";
      const isUpload = cur && !cur.startsWith("sample:");
      const options = (allowNone ? [["", allowNone]] : []).concat(samples.map(n => ["sample:" + n, label(n)])).concat(isUpload ? [[cur, cur]] : []);
      div.innerHTML = `<div style="margin:0 0 4px"><b>${title}</b></div>
        <select style="width:100%;margin-bottom:6px">${options.map(([v, l]) => `<option value="${v}" ${cur === v ? "selected" : ""}>${l}</option>`).join("")}</select>
        <label class="ghost button" style="display:inline-block;cursor:pointer;padding:6px 12px;border:1px solid var(--line);border-radius:8px">Load a drawing…<input type="file" accept=".svg,image/svg+xml" style="display:none"></label>
        ${hint ? `<div class="hint">${hint}</div>` : ""}`;
      div.querySelector("select").addEventListener("change", e => { state[key] = e.target.value; rebuild(); changed(key); });
      div.querySelector("input").addEventListener("change", async e => {
        const f = e.target.files[0];
        if (!f) return;
        try {
          const res = await (await fetch("/api/upload?name=" + encodeURIComponent(f.name), { method: "POST", body: await f.text() })).json();
          if (!res.ok) throw new Error(res.error);
          state[key] = res.name;
          rebuild(); changed(key);
        } catch (err) { alert("Couldn't load it: " + err.message); }
      });
      box.appendChild(div);
    };
    const num = (key, title, unit, step, hint) => {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `<label>${title}</label><div class="num"><input type="number" step="${step}" value="${state[key]}"><span>${unit}</span></div>${hint ? `<div class="hint">${hint}</div>` : ""}`;
      row.querySelector("input").addEventListener("input", e => {
        if (e.target.value === "" || isNaN(+e.target.value)) return;
        state[key] = +e.target.value; changed(key);
      });
      box.appendChild(row);
    };

    if (opts.adjustable) {
      const sel = document.createElement("select");
      sel.style.cssText = "width:100%;margin-bottom:8px";
      sel.innerHTML = [["cradle", "The box rests in a cradle (lifts off)"], ["back", "Pinned to an upright behind it, through the back"]].map(([v, l]) => `<option value="${v}" ${state.stand_hold === v ? "selected" : ""}>${l}</option>`).join("");
      sel.addEventListener("change", e => { state.stand_hold = e.target.value; changed("stand_hold"); });
      box.appendChild(sel);
      num("stand_adjust", "Height adjusts by", "mm", 5, "A post slides up and down; a pin through one of its holes, resting on the top plate, sets the height.");
      num("stand_step", "Hole spacing", "mm", 1, "");
    }
    if (state[sk] === "radial") {
      // the hands: a finger on every leg and a thumb at the front - plain, or a skeleton's (bones engraved)
      const hands = document.createElement("div");
      hands.className = "seg"; hands.style.cssText = "flex-wrap:wrap;margin:0 0 6px";
      for (const [kind, txt] of [["hand", "Hand"], ["skeleton", "Skeleton hand (bones engraved)"]]) {
        const b = document.createElement("button");
        b.textContent = txt;
        b.className = state.stand_leg === `sample:${kind}_finger` ? "on" : "";
        b.addEventListener("click", () => {
          Object.assign(state, { stand_leg: `sample:${kind}_finger`, stand_leg_b: `sample:${kind}_thumb`, stand_leg_b_where: "one" });
          rebuild(); changed("stand_leg");
        });
        hands.appendChild(b);
      }
      box.appendChild(hands);
      pick("stand_leg", "Leg", null, "Side view of one leg: the centre on the left, its flat top edge against the underside, its foot on the ground. Magenta lines across it: where the collars go.");
      pick("stand_leg_b", "Second leg", "None", "A different leg - a thumb - on one leg, or every other.");
      if (state.stand_leg_b) {
        const sel = document.createElement("select");
        sel.style.cssText = "width:100%;margin-bottom:8px";
        sel.innerHTML = [["one", "On one leg (the front one)"], ["alternate", "On every other leg"]].map(([v, l]) => `<option value="${v}" ${state.stand_leg_b_where === v ? "selected" : ""}>${l}</option>`).join("");
        sel.addEventListener("change", e => { state.stand_leg_b_where = e.target.value; changed("stand_leg_b_where"); });
        box.appendChild(sel);
      }
      num("stand_count", "Legs", "", 1, "3 to 8.");
      num("stand_height", "Height", "mm", 1, "From the ground to the underside. The drawings scale to it.");
      num("stand_rotate", "Turn", "°", 5, "0 = the first leg points to the front.");
      num("stand_collars", "Collars", "", 1, "Used when the drawing has no magenta lines.");
    } else {
      pick("stand_leg", "Leg", null, "Side view: the front on the left, its flat top edge against the underside, a flat foot at the bottom.");
      pick("stand_toes", "Toes", "No toes", "Front view, flat bottom: slotted across the foot.");
      num("stand_height", "Height", "mm", 1, "From the bottom plate to the underside.");
      num("stand_toe_width", "Toe width", "mm", 1, "0 = from the height.");
      num("stand_spacing", "Leg spacing", "mm", 1, "Between the legs. 0 = automatic.");
      num("stand_plate", "Bottom plate margin", "mm", 1, "How far the plate reaches past the feet.");
    }
    return box;
  };
})();

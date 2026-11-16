// Saved configurations, on every studio page: "Save configuration" names and keeps the page's whole setup on
// this computer (studio/configs), or downloads it as a file; "Load configuration" lists the kept ones to load
// or delete, or opens a file. Each page keeps its setup in localStorage under STORE; loading one puts it there
// and reloads the page.
(function () {
  function store() { return typeof STORE === "string" ? STORE : location.pathname.replace(/\W+/g, "") || "studio"; }
  function current() {
    try { if (typeof save === "function") save(); } catch (e) {}
    try {
      const s = localStorage.getItem(store());
      if (s) return JSON.parse(s);
    } catch (e) {}
    return typeof state === "object" ? JSON.parse(JSON.stringify(state)) : {};
  }
  async function api(path, opts) {
    const res = await (await fetch(path, opts)).json();
    if (!res.ok) throw new Error(res.error || "it didn't work");
    return res;
  }
  const q = name => `store=${encodeURIComponent(store())}` + (name ? `&name=${encodeURIComponent(name)}` : "");
  // the configuration last saved or loaded here: the SVG is saved under its name (Reset forgets it)
  const nameKey = () => store() + ":config-name";
  function named(name) {
    try { if (name) localStorage.setItem(nameKey(), name); else localStorage.removeItem(nameKey()); } catch (e) {}
    const tag = document.getElementById("configs-name");
    if (tag) tag.textContent = name ? `· ${name}` : "";
  }
  function configName() { try { return localStorage.getItem(nameKey()) || ""; } catch (e) { return ""; } }
  const fetch0 = window.fetch.bind(window);
  window.fetch = (url, opts) => {
    if (typeof url === "string" && url.startsWith("/api/save?") && configName() && !/[?&]config_name=/.test(url))
      url += "&config_name=" + encodeURIComponent(configName());
    return fetch0(url, opts);
  };
  function apply(config, name) {
    localStorage.setItem(store(), JSON.stringify(config));
    named(name);
    location.reload();
  }

  function setup() {
    const reset = document.getElementById("reset");
    if (!reset || document.getElementById("configs-save")) return;
    const wrap = document.createElement("span");
    wrap.className = "configs";
    wrap.innerHTML = `<button class="ghost" id="configs-save" title="Name and keep this whole setup">Save configuration</button>
      <button class="ghost" id="configs-load" title="Load a setup you kept">Load configuration</button>
      <span class="tip" id="configs-name" title="The SVG is saved under this name"></span>
      <div class="configs-pop" data-for="save" hidden>
        <div class="configs-row"><input type="text" placeholder="Name this configuration" maxlength="60"><button data-save>Save</button></div>
        <div class="configs-msg"></div>
        <button class="ghost small" data-file>Download it as a file instead…</button>
      </div>
      <div class="configs-pop" data-for="load" hidden>
        <div class="configs-msg"></div>
        <div class="configs-list"></div>
        <label class="ghost small configs-open">Open a configuration file…<input type="file" accept=".json,application/json" hidden></label>
      </div>`;
    reset.parentNode.insertBefore(wrap, reset);
    const savePop = wrap.querySelector('[data-for="save"]'), loadPop = wrap.querySelector('[data-for="load"]');
    const input = savePop.querySelector("input"), list = loadPop.querySelector(".configs-list");
    const say = (pop, t, bad) => { const m = pop.querySelector(".configs-msg"); m.textContent = t || ""; m.classList.toggle("bad", !!bad); };

    async function refresh() {
      list.innerHTML = "";
      try {
        const { configs } = await api("/api/configs?" + q());
        if (!configs.length) { list.innerHTML = `<div class="configs-empty">Nothing saved yet for this design.</div>`; return; }
        for (const c of configs) {
          const row = document.createElement("div");
          row.className = "configs-item";
          row.innerHTML = `<button class="ghost small" data-load title="Load this setup (replaces the current one)"></button><small></small><button class="ghost small" data-del title="Delete it">×</button>`;
          row.querySelector("[data-load]").textContent = c.name;
          row.querySelector("small").textContent = new Date(c.saved * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
          row.querySelector("[data-load]").addEventListener("click", async () => {
            try { apply((await api("/api/config?" + q(c.name))).config, c.name); }
            catch (e) { say(loadPop, "Couldn't load it: " + e.message, true); }
          });
          row.querySelector("[data-del]").addEventListener("click", async () => {
            if (!confirm(`Delete the configuration "${c.name}"?`)) return;
            try { await api("/api/config_delete?" + q(c.name), { method: "POST" }); refresh(); }
            catch (e) { say(loadPop, "Couldn't delete it: " + e.message, true); }
          });
          list.appendChild(row);
        }
      } catch (e) { say(loadPop, "Couldn't list them: " + e.message, true); }
    }

    async function doSave() {
      const name = input.value.trim();
      if (!name) { say(savePop, "Give it a name first.", true); input.focus(); return; }
      try {
        const { configs } = await api("/api/configs?" + q());
        if (configs.some(c => c.name.toLowerCase() === name.toLowerCase()) && !confirm(`Replace the saved "${name}"?`)) return;
        const res = await api("/api/config?" + q(name), { method: "POST", body: JSON.stringify(current()) });
        say(savePop, `Saved as "${res.name}" - Load configuration brings it back. Save SVG now uses this name.`);
        named(res.name);
        input.value = "";
      } catch (e) { say(savePop, "Couldn't save it: " + e.message, true); }
    }

    function open(pop) {
      const was = !pop.hidden;
      savePop.hidden = loadPop.hidden = true;
      if (was) return;
      pop.hidden = false;
      say(pop, "");
      if (pop === loadPop) refresh(); else input.focus();
    }
    wrap.querySelector("#configs-save").addEventListener("click", e => { e.stopPropagation(); open(savePop); });
    wrap.querySelector("#configs-load").addEventListener("click", e => { e.stopPropagation(); open(loadPop); });
    savePop.querySelector("[data-save]").addEventListener("click", doSave);
    input.addEventListener("keydown", e => { if (e.key === "Enter") doSave(); if (e.key === "Escape") savePop.hidden = true; });
    savePop.querySelector("[data-file]").addEventListener("click", () => {
      const name = (input.value.trim() || document.title.replace(/\s+/g, " ") || "configuration").replace(/[\\/:*?"<>|]+/g, "_");
      const blob = new Blob([JSON.stringify({ studio: store(), config: current() }, null, 1)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name + ".json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    loadPop.querySelector("input[type=file]").addEventListener("change", async e => {
      const f = e.target.files[0];
      if (!f) return;
      try {
        const data = JSON.parse(await f.text());
        const config = data && data.config && typeof data.config === "object" ? data.config : data;
        if (data && data.studio && data.studio !== store() &&
            !confirm(`That file was saved from a different design (${data.studio}). Load it here anyway?`)) return;
        if (!config || typeof config !== "object" || Array.isArray(config)) throw new Error("that isn't a configuration file");
        apply(config, f.name.replace(/\.json$/i, ""));
      } catch (err) { say(loadPop, "Couldn't open it: " + err.message, true); }
      e.target.value = "";
    });
    for (const p of [savePop, loadPop]) p.addEventListener("click", e => e.stopPropagation());
    reset.addEventListener("click", () => named(""));
    named(configName());
    document.addEventListener("click", () => { savePop.hidden = loadPop.hidden = true; });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup);
  else setup();
})();

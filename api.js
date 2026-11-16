// The website's stand-in for the studio's server: the page's fetch("/api/...") calls go to the house
// generator running in a worker (worker.js), and saved configurations and your drawings are kept in this
// browser. Nothing leaves your computer.
(function () {
  const worker = new Worker("worker.js");
  let next = 1;
  const waiting = new Map();
  let loaded = false;
  worker.onmessage = e => {
    if (e.data.progress) { note(e.data.progress); return; }
    const done = waiting.get(e.data.id);
    if (done) { waiting.delete(e.data.id); done(e.data.text); }
  };
  function note(t) {
    if (loaded) return;
    const s = document.getElementById("status");
    if (s) s.textContent = t;
  }
  function call(path, qs, body) {
    return new Promise(res => {
      const id = next++;
      waiting.set(id, t => { loaded = true; res(t); });
      worker.postMessage({ id, path, qs, body });
    });
  }

  // your drawings, kept in this browser so they're there after a reload
  const DB = "house-studio-files";
  function db() {
    return new Promise((res, rej) => {
      const r = indexedDB.open(DB, 1);
      r.onupgradeneeded = () => r.result.createObjectStore("files");
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    });
  }
  async function keepFile(name, text) {
    try {
      const d = await db();
      d.transaction("files", "readwrite").objectStore("files").put(text, name);
    } catch (e) {}
  }
  const restored = (async () => {
    try {
      const d = await db();
      const st = d.transaction("files").objectStore("files");
      const names = await new Promise(r => { const q = st.getAllKeys(); q.onsuccess = () => r(q.result); q.onerror = () => r([]); });
      for (const n of names) {
        const text = await new Promise(r => { const q = d.transaction("files").objectStore("files").get(n); q.onsuccess = () => r(q.result); q.onerror = () => r(null); });
        if (text) await call("/api/upload", "name=" + encodeURIComponent(n), text);
      }
    } catch (e) {}
  })();

  // saved configurations, in this browser
  const CFG = "house-studio-configs";
  const configs = () => { try { return JSON.parse(localStorage.getItem(CFG) || "{}"); } catch (e) { return {}; } };
  const keepConfigs = c => localStorage.setItem(CFG, JSON.stringify(c));

  function download(name, text) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "image/svg+xml" }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }

  const json = o => new Response(JSON.stringify(o), { headers: { "Content-Type": "application/json" } });
  const fetch0 = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    if (typeof url !== "string" || !url.startsWith("/api/")) return fetch0(url, opts);
    const [path, qs = ""] = url.split("?");
    const q = new URLSearchParams(qs);
    const body = opts && typeof opts.body === "string" ? opts.body : "";
    if (path === "/api/stand_samples") return json({ samples: [] });
    if (path === "/api/reveal") return json({ ok: true });
    if (path === "/api/configs") {
      const c = configs();
      return json({ ok: true, configs: Object.entries(c).map(([name, v]) => ({ name, saved: v.saved })).sort((a, b) => b.saved - a.saved) });
    }
    if (path === "/api/config") {
      const name = q.get("name") || "";
      const c = configs();
      if (opts && opts.method === "POST") {
        if (!name.trim()) return json({ ok: false, error: "give it a name" });
        c[name] = { saved: Math.floor(Date.now() / 1000), config: JSON.parse(body || "{}") };
        try { keepConfigs(c); } catch (e) { return json({ ok: false, error: "this browser's storage is full" }); }
        return json({ ok: true, name });
      }
      if (!c[name]) return json({ ok: false, error: "there's no configuration called " + name });
      return json({ ok: true, name, config: c[name].config });
    }
    if (path === "/api/config_delete") {
      const c = configs();
      delete c[q.get("name") || ""];
      keepConfigs(c);
      return json({ ok: true });
    }
    await restored;
    const text = await call(path, qs, body);
    if (path === "/api/upload") {
      const r = JSON.parse(text);
      if (r.ok) keepFile(r.name, body);
    }
    if (path === "/api/save") {
      const r = JSON.parse(text);
      if (r.ok) for (const f of r.files || []) download(f.name, f.text);
      if (r.files) delete r.files;
      return json(r);
    }
    return new Response(text, { headers: { "Content-Type": "application/json" } });
  };
  note("starting the house builder (the first visit takes a minute)…");
})();

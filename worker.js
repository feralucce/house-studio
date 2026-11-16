// Runs the house generator (Python, in Pyodide) off the page's main thread. The page's api.js sends it
// the studio's /api/ calls; it answers with the same JSON the studio's own server would.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.2/full/";
importScripts(PYODIDE + "pyodide.js");

let handle = null;
const ready = (async () => {
  const py = await loadPyodide({ indexURL: PYODIDE });
  postMessage({ progress: "loading the geometry tools…" });
  await py.loadPackage(["numpy", "shapely", "pillow", "micropip"]);
  const micropip = py.pyimport("micropip");
  await micropip.install(["svgelements", "affine", "qrcode", "markdown", "typing_extensions"]);
  postMessage({ progress: "loading the house builder…" });
  const zip = await (await fetch("py.zip", { cache: "no-cache" })).arrayBuffer();
  py.unpackArchive(zip, "zip", { extractDir: "/home/pyodide/house" });
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide/house')");
  handle = py.pyimport("engine").handle;
})();

onmessage = async e => {
  const { id, path, qs, body } = e.data;
  try {
    await ready;
    postMessage({ id, text: handle(path, qs || "", body || "") });
  } catch (err) {
    postMessage({ id, text: JSON.stringify({ ok: false, error: "the house builder didn't start: " + (err.message || err) }) });
  }
};

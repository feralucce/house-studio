// The "Autocorrect" button beside a build error, shared by every page: it asks the server for the
// nearest value that builds of the number setting changed last (else the one the error names, else
// whichever single number setting needs the smallest change), puts it in, and rebuilds. The page's own state, changed(),
// buildControls(), query() and GROUPS are used.
(function () {
  // the number setting changed last: autocorrect tries it first, back the nearer way
  let lastParam = null;
  document.addEventListener("input", e => {
    const row = e.target.closest && e.target.closest(".row");
    const num = row && row.querySelector("input[type=number][id^='n_']");
    if (num) lastParam = num.id.slice(2);
  }, true);

  function labelOf(name) {
    try {
      for (const [, items] of GROUPS) for (const c of items) if (c[0] === name) return c[1];
    } catch (e) {}
    return name.replace(/_/g, " ");
  }

  window.offerFix = function (err, data) {
    const f = data.fix;
    const btn = document.createElement("button");
    btn.className = "small";
    btn.style.cssText = "margin-left:10px;vertical-align:middle";
    btn.textContent = lastParam ? `Autocorrect ${labelOf(lastParam)}` : "Autocorrect";
    btn.title = "Change the one setting that stops it building, by as little as it takes";
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Finding the nearest setting that builds…";
      try {
        let q = query();
        if (lastParam) q += "&fix_param=" + encodeURIComponent(lastParam) + "&fix_way=0";
        const res = await (await fetch("/api/fix?" + q)).json();
        if (!res.ok) throw new Error(res.error);
        if (!res.builds) {
          const before = state[res.param];
          state[res.param] = res.value;
          window.lastFix = `${labelOf(res.param)}: ${before} → ${res.value}`;
          lastParam = res.param;
          if (typeof buildControls === "function") buildControls();
          changed(res.param);
        } else {
          changed();
        }
      } catch (e) {
        btn.textContent = "Couldn't autocorrect: " + e.message;
      }
    });
    err.appendChild(btn);
  };
})();

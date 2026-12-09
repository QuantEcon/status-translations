/* Shared chrome + data loading for the status-translations dashboard.
   Each page defines render(DATA) and calls STDash.boot({page, render}).

   The masthead, tabs, theme switch, freshness badge and the family bar come
   from the QuantEcon dashboards kit (kit/kit.js, the global QEKit), which the
   build step vendors into kit/ at a pinned tag. The kit's theme-early.js, in
   each page's <head>, applies the reader's theme before paint and carries a
   choice saved under the old "st-theme" key over to the family's key. */
"use strict";

const STDash = (() => {
  const esc = QEKit.esc;
  const gh = (repo) => `https://github.com/QuantEcon/${repo}`;

  /* Freshness thresholds in whole UTC days: green up to 7, orange up to 14,
     red beyond. They must equal MANIFEST in collector/collect.py, which the
     hub at dashboards.quantecon.org reads, so both grade an age alike. */
  const FRESHNESS = { good_days: 7, warn_days: 14 };

  const PAGES = [
    { id: "overview", href: "index.html", label: "Overview" },
    { id: "rollout", href: "rollout.html", label: "Rollout" },
    { id: "sync", href: "sync.html", label: "Sync detail" },
    { id: "projects", href: "projects.html", label: "Projects" },
  ];

  /* The chrome is drawn once, before the data arrives; the dateline is then
     filled in, so the family bar is fetched once per page. */
  function renderChrome(page) {
    QEKit.renderChrome(document.getElementById("chrome"), {
      slug: "translations",          // this dashboard's slug in the hub's dashboards.yml
      eyebrow: "QuantEcon · Internationalisation program",
      title: "Translation progress",
      dateline: "Loading…",
      tabs: PAGES,
      current: page,
    });
  }
  function renderDateline(DATA) {
    document.querySelector("#chrome .dateline").innerHTML = QEKit.dateline({
      generatedAt: DATA.generated_at,
      thresholds: FRESHNESS,
      extra: '<a href="data/latest.json">data/latest.json</a>',
    });
  }

  function footer(DATA, extra) {
    document.getElementById("foot").innerHTML = `
      ${extra || ""}
      <p><b>How this page works.</b> Static HTML on GitHub Pages reading <a href="data/latest.json">data/latest.json</a>; a nightly collector compares each source repo with its editions (file coverage, per-lecture state files or last-commit dates, sync activity, workflow wiring, review labels) and appends dated snapshots to <b>data/history/</b>. ${esc(DATA.collected_by)}.</p>
      <p><b>Counting rule.</b> ${esc(DATA.counting_rule)}</p>
      <p>Engine: <a href="https://github.com/QuantEcon/action-translation">action-translation</a> · dashboard source: <a href="https://github.com/QuantEcon/status-translations">status-translations</a> · program docs: QuantEcon/project-translation</p>`;
  }

  /* ---- shared tooltip (pages opt in by giving cells data-tip HTML) ---- */
  function enableTooltip() {
    const tip = document.getElementById("tip");
    if (!tip) return;
    document.addEventListener("mouseover", (ev) => {
      const c = ev.target.closest("[data-tip]");
      if (!c) { tip.style.display = "none"; return; }
      tip.innerHTML = c.dataset.tip;
      tip.style.display = "block";
    });
    document.addEventListener("mousemove", (ev) => {
      if (tip.style.display !== "block") return;
      const pad = 14;
      let x = ev.clientX + pad, y = ev.clientY + pad;
      const r = tip.getBoundingClientRect();
      if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - pad;
      if (y + r.height > innerHeight - 8) y = ev.clientY - r.height - pad;
      tip.style.left = x + "px"; tip.style.top = y + "px";
    });
  }

  function boot({ page, render, footExtra }) {
    renderChrome(page);
    fetch("data/latest.json?v=" + Date.now())
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(DATA => {
        renderDateline(DATA);
        render(DATA);
        footer(DATA, footExtra ? footExtra(DATA) : "");
        enableTooltip();
      })
      .catch(err => {
        document.getElementById("main").innerHTML =
          `<div class="error-card"><b>Could not load data/latest.json</b> — ${esc(err.message)}. ` +
          `The data file deploys with the site; if this persists, check the latest publish run in ` +
          `<a href="https://github.com/QuantEcon/status-translations/actions">Actions</a>.</div>`;
      });
  }

  return { esc, gh, boot };
})();

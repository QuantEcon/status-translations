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

  /* Freshness thresholds in whole UTC days: green up to 2, orange up to 7,
     red beyond, the family's rule for a nightly collector, so a badge turns
     orange after two missed nights rather than a week. They must equal
     MANIFEST in collector/collect.py, which the hub at
     dashboards.quantecon.org reads, so both grade an age alike. The verdict
     capture badge uses the same thresholds: it runs in the same nightly job. */
  const FRESHNESS = { good_days: 2, warn_days: 7 };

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
  /* The verdict store has its own age, because its capture step runs with
     continue-on-error: a green run and a fresh snapshot don't show that
     capture ran. verdicts.py records its last run in data/verdicts-capture.json
     and collect.py copies it into latest.json. The badge ages from the last
     run in which every read succeeded (each edition's pull requests, their
     comments and edit histories), so a capture that fails quietly, or only
     in part, turns it orange. */
  function verdictBadge(DATA) {
    const vc = DATA.verdict_capture;
    if (!vc || !vc.last_complete_run) {
      return '<span class="freshness warn" title="No complete verdict capture has been recorded yet.">verdict capture not recorded</span>';
    }
    const days = QEKit.daysSince(vc.last_complete_run);
    const label = days === 0 ? "verdicts captured today" : days === 1 ? "verdicts captured 1 day ago" : `verdicts captured ${days} days ago`;
    const tip = `Age of the last verdict capture in which every read succeeded, in whole UTC days: ` +
      `green up to ${FRESHNESS.good_days}, orange up to ${FRESHNESS.warn_days}, red beyond. ` +
      `Last run ${QEKit.dateOf(vc.last_run)}: ${vc.repos_listed} of ${vc.repos} editions listed, ` +
      `${vc.failed_reads} failed reads, ${vc.new_events} new events.`;
    return `<span class="freshness ${days === null ? "crit" : QEKit.freshnessClass(days, FRESHNESS)}" title="${esc(tip)}">${label}</span>`;
  }
  function renderDateline(DATA) {
    document.querySelector("#chrome .dateline").innerHTML = QEKit.dateline({
      generatedAt: DATA.generated_at,
      thresholds: FRESHNESS,
      extra: verdictBadge(DATA) + '<span class="sep">·</span><a href="data/latest.json">data/latest.json</a>',
    });
  }

  function footer(DATA, extra) {
    document.getElementById("foot").innerHTML = `
      ${extra || ""}
      <p><b>How this page works.</b> Static HTML on a Cloudflare Worker reading <a href="data/latest.json">data/latest.json</a>; a nightly collector compares each source repo with its editions (file coverage, per-lecture state files or last-commit dates, sync activity, workflow wiring, review labels) and appends dated snapshots to <b>data/history/</b>. ${esc(DATA.collected_by)}.</p>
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
    // "no-cache" revalidates with the server on every load, so the page never
    // shows a stale copy, but an unchanged file comes back as a 304.
    fetch("data/latest.json", { cache: "no-cache" })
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

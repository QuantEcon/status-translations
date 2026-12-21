# status-translations

*Translation-progress dashboard for the QuantEcon lecture series — public data store + static site, served from its own Cloudflare Worker, tracking coverage, freshness, automation and review state for every language edition.*

**Live dashboard:** <https://dashboard-translations.quantecon.workers.dev/> (listed on the hub at [dashboards.quantecon.org/#translations](https://dashboards.quantecon.org/#translations))

This repo follows the org's `status-*` pattern (sibling of [status-lectures](https://github.com/QuantEcon/status-lectures), which tracks build/environment configuration, and of the [projects dashboard](https://dashboards.quantecon.org/#projects), which tracks what projects the org has and how each is going): data lives in-repo as JSON, the dashboard is a static site on its own Cloudflare Worker, and the collector needs no credentials beyond `GITHUB_TOKEN` — every fact is computed from public GitHub state. Only the deploy holds a credential: a Cloudflare token that can deploy this one Worker (see [Hosting and deploy](#hosting-and-deploy)). Every QuantEcon dashboard is listed on the hub, [dashboards.quantecon.org](https://dashboards.quantecon.org).

## What it answers

Translation health is two-dimensional: **coverage** (how much of the source series is translated) and **freshness** (how current those translations are against the moving English source). An edition can be 100% translated and rotting, or 65% and perfectly synced. The dashboard shows, per source series → edition:

- coverage (lectures translated / total, with per-lecture detail)
- last sync and upstream drift (source PRs merged since)
- automation wiring (sync / AI review / rebase workflows)
- human review: the routing lanes derived from review verdicts, and the backlog of open `translation-review` issues, which predates verdicts
- a synthesised status (healthy / drifting / stalled / planned), plus the language-expansion pipeline

## How it works

1. `collector/collect.py` blobless-clones each source repo and its editions, compares `lectures/*.md` file sets, decides each translated lecture's staleness (see the stale rule below), checks workflow wiring, and counts sync-era PRs and review issues.
2. It writes `data/latest.json` and a dated snapshot in `data/history/` — history accumulates from day one, so trend views come free later.
3. `collector/verdicts.py` (nightly, same workflow, separate step) captures `translation-review-verdict` blocks from review comments on translation PRs into `data/verdicts.jsonl` — an **append-only event store**, keyed `(repo, pr, reviewedHeadSha, timestamp)`, holding each verdict verbatim. Verdicts are events rather than state (the population includes merged/closed PRs; re-review edits the comment in place), so they don't belong in the snapshots. Parsing follows the engine's [metadata contract](https://github.com/QuantEcon/action-translation/blob/main/docs/user/metadata-contract.md) fail-closed: last block only, unparseable recorded as `no-verdict`, never defaulted. Superseded verdicts are recovered from GitHub comment edit history (`userContentEdits`) and flagged `superseded: true`. Routing analysis keys on `recommendation` (present on every verdict); `wouldAutoMerge` is shadow-only and stored as confirmation. This store is the input to the Stage 4 review lanes and the shadow-window analysis ([status-translations#1](https://github.com/QuantEcon/status-translations/issues/1)).
4. The site (static, no dependencies) fetches `data/latest.json` and renders three pages — **Overview** (stat tiles, series × edition table, language pipeline), **Rollout** (per-edition lifecycle steppers: scaffolded → seeded → automated → published → reviewed), and **Sync detail** (per-lecture cells + orphan files). A fourth, **Projects**, links to the projects running in the translation programme on the [projects dashboard](https://dashboards.quantecon.org/#projects)'s hub entry. Until the projects dashboard moved behind Cloudflare Access it read them live from that dashboard's published `data/latest.json`; the live list returns with its first public export (QuantEcon/status-projects#208). The `publish` workflow deploys `site/` + `data/` to the dashboard's Cloudflare Worker on every push, and the `collect` workflow redeploys after committing fresh data (see [Hosting and deploy](#hosting-and-deploy)). Every page carries a freshness badge (green up to 2 days since collection, orange up to 7, red beyond), a second badge for the verdict capture (the same thresholds, counted from the last capture in which every read succeeded), and a light/dark theme toggle (system preference by default).

Editorial facts the collector can't compute (series titles, phase labels, review-campaign notes, the language pipeline) live in `collector/config.json`. To add a language or series, extend that file.

## The dashboards kit

The masthead, tabs, theme switch, freshness badge and the family bar linking the other QuantEcon dashboards come from the shared kit in [QuantEcon/dashboards](https://github.com/QuantEcon/dashboards/tree/main/kit). The kit is not kept in this repository. All three deploy jobs (in `publish.yml`, `collect.yml` and `textstrata.yml`) run the dashboards build step, `QuantEcon/dashboards/assemble@kit-v1.1.1`, which checks `data/qe.dashboard.json`, copies `site/` and `data/`, vendors the kit into `kit/` from that same tag, publishes the manifest at the site root, and writes the `_headers` file the Worker applies. To move to a newer kit, change the tag in all three workflows.

To preview the site locally, assemble it with the same script and the same two inputs the workflows pass, then serve the result with wrangler, which applies `_headers` as the Worker does:

```bash
git clone --depth 1 --branch kit-v1.1.1 https://github.com/QuantEcon/dashboards /tmp/dashboards
ASSEMBLE_ALLOW_INLINE_SCRIPTS=true ASSEMBLE_ALLOW_INLINE_STYLES=true node /tmp/dashboards/assemble/assemble.mjs
npx wrangler@4.171.0 dev --assets dist --compatibility-date 2026-09-01
```

`python3 -m http.server -d dist` also serves it, without the headers.

## Hosting and deploy

The site is served from the Cloudflare Worker **`dashboard-translations`**, as a public site, at <https://dashboard-translations.quantecon.workers.dev/>. Each dashboard in the family runs on its own Worker, named for its repository ([conventions](https://github.com/QuantEcon/dashboards/blob/main/docs/conventions.md)). It was served from GitHub Pages, at `quantecon.github.io/status-translations`, until this move (step 5.2 of the [hub's plan](https://github.com/QuantEcon/dashboards/blob/main/PLAN.md)).

**The deploy.** The deploy jobs in `publish.yml` (on a push to `main`), `collect.yml` (after the nightly data commit) and `textstrata.yml` (after the monthly one) each check out `main`, run the build step, and hand its output to [`quantecon/actions/deploy-cloudflare`](https://github.com/QuantEcon/actions/blob/main/docs/user/actions/deploy-cloudflare.md), pinned to `v0.24.1`, with `visibility: public`. The three jobs share the concurrency group `deploy-worker`, so one deploy runs at a time and none is cancelled mid-upload, and they run only on `main`. Before uploading, `deploy-cloudflare` checks that the Worker is not behind Cloudflare Access; after the deploy, that production and the new version's preview URL serve the site to an anonymous request. If a check fails, the job fails. The result of each deploy is in its run's job summary.

**Secrets.** Two repository secrets, under *Settings → Secrets and variables → Actions*:

| Secret | Value |
|---|---|
| `CLOUDFLARE_API_TOKEN` | An account-owned Cloudflare API token with *Individual Workers Editor* on `dashboard-translations` alone. It can deploy that Worker but cannot create one, so a mistyped Worker name fails instead of creating a new Worker |
| `CLOUDFLARE_ACCOUNT_ID` | The ID of the Cloudflare account that owns the Worker |

`textstrata.yml` also reads `QUANTECON_SERVICES_PAT`, for the reviewer roster (see the workflow).

**Response headers.** Unlike GitHub Pages, the Worker applies the `_headers` file the build step writes:
- a Content Security Policy from the kit's baseline. It allows `'unsafe-inline'` in `script-src` and `style-src`, through the build step's `allow-inline-scripts` and `allow-inline-styles` inputs, because each page renders from an inline `<script>` block and draws meters and legend swatches with `style=""` attributes. Without either input the pages fail to render or draw wrongly. Once the scripts are files and the styles are set from script or by class, both inputs can go;
- `X-Content-Type-Options: nosniff` and `Referrer-Policy: strict-origin-when-cross-origin`;
- `Access-Control-Allow-Origin: https://dashboards.quantecon.org` on `/qe.dashboard.json`, so the hub can read the dashboard's freshness. GitHub Pages sent `Access-Control-Allow-Origin: *` on every file; the Worker sends it on the manifest alone, so a page on another origin can no longer read `data/latest.json` from a browser.

**Addresses.** The Worker serves each page at its name without `.html` (`/rollout`), and answers `/rollout.html` with a redirect there, so old links and the tabs keep working.

### Setting up the Worker

A Cloudflare account admin does this once, before the first deploy (the hub plan's step 5.1). Until it is done every deploy job fails, and nothing is uploaded.

1. **Create the Worker `dashboard-translations` by hand,** as a placeholder that holds no data (the Hello World template will do), with its `workers.dev` route on. The deploy token cannot create it.
2. **Leave Cloudflare Access off for it,** for production and preview URLs alike, and check that the account-wide "Protect all Workers" switch is off. The site is public, and `deploy-cloudflare` refuses to deploy a public site to a Worker behind Access.
3. **Check the placeholder** from a clone of [QuantEcon/actions](https://github.com/QuantEcon/actions): `bash scripts/check-access-gate.sh --public https://dashboard-translations.quantecon.workers.dev/` must pass.
4. **Create the deploy token** under *Manage account → Account API tokens → Create token*: *Individual Workers Editor*, scoped to *Specified Workers* and `dashboard-translations` alone. A token made under *My Profile* cannot be scoped to one Worker.
5. **Store the token and the account ID** as the repository secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` above.
6. **Run `publish` by hand** (*Actions → publish → Run workflow*, on `main`) and read the job summary: production and this version's preview URL should both be marked public.

## Layout

```
data/
  latest.json         # current snapshot (the dashboard reads this)
  qe.dashboard.json   # the dashboard's manifest, read by the hub at dashboards.quantecon.org
  history/            # dated snapshots, append-only
  verdicts.jsonl      # review-verdict event store, append-only (one JSON event per line)
  verdicts-capture.json  # the capture's last run: when, editions listed, failed reads
  textstrata/         # lifecycle metrics (QuantEcon/textstrata#7): latest/ + dated history/
                      # per edition: run.json + documents.json (human_ids removed)
site/
  index.html          # Overview page (static, client-side rendering)
  rollout.html        # Rollout tracker: per-edition lifecycle steppers
  sync.html           # Sync detail: per-lecture cells + orphan files
  projects.html       # Translation projects: a link to the projects dashboard on the hub
  style.css           # this dashboard's own styles, after the kit's (light/dark themes)
  app.js              # shared chrome through the dashboards kit (QEKit), data loading
collector/
  collect.py          # computes the numbers (git + gh + python stdlib)
  verdicts.py         # captures review-verdict blocks into data/verdicts.jsonl
  textstrata_record.py  # records a textstrata scan into data/textstrata/
  config.json         # repo pairs + editorial fields
.github/workflows/
  publish.yml         # deploy site + data to the Worker on push
  collect.yml         # nightly data collection (cron, 03:17 UTC) + redeploy to the Worker
  textstrata.yml      # monthly lifecycle-metrics scan (needs QUANTECON_SERVICES_PAT secret) + redeploy
```

## Counting rule

A "lecture" is a top-level `lectures/*.md` file in the **source** repo, excluding `README` and `status` (the build-status page). Coverage counts files present in both source and edition; edition-only files are reported as **orphans** (e.g. pre-rename leftovers). Program docs have historically counted raw `.md` files including `status`, so figures here can sit one lower (48/51 vs 49/52) — this repo's rule is the canonical one for reporting.

## Stale rule

An edition's `.translate/state/<file>.md.yml` records, for each lecture, the English commit it was last synced from (`source-sha`), as action-translation writes it. Where a translated lecture has such a file, it is **stale** when the English file's content has changed since that commit, as `translate status` decides (`reason: source`; a commit the clone lacks, or a renamed file, counts as changed), or when its `##` section count differs from the English's (`reason: sections`, a dropped or extra heading). A lecture without a state file keeps the older rule: stale when the English file's last commit is newer than the edition's (`reason: dates`). Each edition lists those lectures in `no_state_file`; an edition with no `.translate/state/` is measured wholly by dates. Coverage still counts the files present in both repositories. The state files are only as good as their records: a sync PR merged after a newer one can leave an older `source-sha` behind, and the lecture then reads as stale until the record is advanced.

## Status & verification

- The collector was **verified on 2026-07-18** against the hand-seeded 2026-07-09 snapshot: coverage and orphan lists reproduced exactly; the computed per-lecture staleness supersedes the seed's hand-set values. The nightly cron in `collect.yml` has been on since.
- Two measurement caveats, stated in the data itself (`last_sync_note`, `drift_approx`): the per-edition **activity date** is the newest commit touching a matched lecture file in the edition, so edition-local maintenance moves it too (read it as activity, not sync — per-lecture staleness is the reliable currency signal); and **drift-PR counts** are approximate by design (all merged source PRs since last activity, not only lecture-touching ones). The [translation-sync-metadata contract](https://github.com/QuantEcon/action-translation/issues/66) is the upgrade path to exact per-file drift.

## Placement (provisional)

This repo is the dashboard's **current** home, not a permanent commitment. How QuantEcon organises project and dashboard reporting is still being worked out (see the reporting-strategy discussions at [meta#332](https://github.com/QuantEcon/meta/issues/332) and [meta#321](https://github.com/QuantEcon/meta/issues/321)); if a central reporting hub emerges (e.g. under [QuantEcon/dashboard](https://github.com/QuantEcon/dashboard)), this dashboard is designed to relocate cheaply — the static site and the versioned data contract (`data/latest.json` + `data/history/`) are self-contained, so moving means moving files and updating one URL.

## Related repos

- [action-translation](https://github.com/QuantEcon/action-translation) — the translation engine (sync / review / rebase); its sync metadata (#66) is this dashboard's upgrade path for exact drift.
- [project-translation](https://github.com/QuantEcon/project-translation) — private program workspace: roadmap, decisions, research; this dashboard replaces its hand-maintained coverage tables as the live status layer.
- [status-lectures](https://github.com/QuantEcon/status-lectures) — build/environment-configuration dashboard for the same repo family.
- [dashboard](https://github.com/QuantEcon/dashboard) — curated presentation hub; links here for translation progress.

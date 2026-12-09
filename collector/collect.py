#!/usr/bin/env python3
"""Translation-progress collector (v1).

Compares each English source repo with its language editions and writes
data/latest.json plus a dated snapshot in data/history/. All facts are
computed from public GitHub state:

- coverage:   lectures/*.md present in both source and edition
- staleness:  from the edition's .translate/state/<file>.md.yml where the
              lecture has one: stale when the English file's content changed
              since the commit the state file records (source-sha), as
              `translate status` decides, or when the translation's `##`
              section count differs from the English. A lecture without a
              state file keeps the older rule: stale when the English file's
              last commit is newer than the edition's.
- last sync:  most recent commit touching lectures/ in the edition
- drift:      merged PRs in the source since the edition's last sync
              (all merged PRs, not only lecture-touching — an over-count,
              flagged as approximate in the data)
- automation: sync-translations-<lang>.yml in the source; review/rebase
              workflows in the edition
- review:     open issues labelled translation-review in the edition
              (null when the lookup fails, so the page shows it as unknown)

Requires: git, gh (authenticated — GH_TOKEN in CI), python3.9+.
Status: v1 — verify a run against a hand audit before enabling the cron
(see README). Editorial fields (titles, phases, notes, pipeline) live in
collector/config.json; this script computes the numbers.
"""

import datetime as dt
import json
import pathlib
import re
import subprocess

import lanes

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The dashboard's manifest (QuantEcon/dashboards, kit/qe.dashboard.schema.json),
# written as data/qe.dashboard.json on every run. The hub at
# dashboards.quantecon.org reads it for this dashboard's freshness badge, and
# the kit's dateline on these pages uses the same thresholds (site/app.js
# FRESHNESS, which must agree). Thresholds follow the family's rule for a
# nightly collector: green up to 2 days, orange up to 7, red beyond, so two
# missed nights turn the badge orange.
MANIFEST = {
    "slug": "translations",
    "title": "Translation progress",
    "repo": "QuantEcon/status-translations",
    "visibility": "public",
    "freshness": {"good_days": 2, "warn_days": 7},
}


def dashboard_manifest(started):
    """MANIFEST stamped with the run's start. latest.json's generated_at is a
    date; the manifest's schema requires a full UTC timestamp. Same day."""
    return {"schema_version": 1, **MANIFEST,
            "generated_at": started.isoformat().replace("+00:00", "Z")}

def verdict_capture():
    """The verdict capture's own record of its last run, written by
    verdicts.py, or None before its first recorded run. The page ages the
    verdict store from it: the capture step runs with continue-on-error, so a
    fresh snapshot doesn't show that capture ran."""
    path = ROOT / "data" / "verdicts-capture.json"
    return json.loads(path.read_text()) if path.exists() else None


WORK = ROOT / "work"
ORG = "QuantEcon"


def sh(*cmd, cwd=None, check=True):
    res = subprocess.run(cmd, cwd=cwd, check=check, capture_output=True, text=True)
    return res.stdout.strip()


def clone(repo):
    """Blobless clone (full history metadata, no file contents up front)."""
    dest = WORK / repo
    if dest.exists():
        sh("git", "fetch", "--quiet", "origin", cwd=dest)
        sh("git", "reset", "--hard", "origin/HEAD", "--quiet", cwd=dest)
    else:
        WORK.mkdir(exist_ok=True)
        sh("git", "clone", "--quiet", "--filter=blob:none", "--single-branch",
           f"https://github.com/{ORG}/{repo}.git", str(dest))
    return dest


def lecture_slugs(dest, exclude):
    out = sh("git", "ls-files", "lectures/*.md", cwd=dest)
    slugs = []
    for line in out.splitlines():
        p = pathlib.PurePosixPath(line)
        if len(p.parts) == 2:  # top-level lectures/*.md only
            slug = p.stem
            if slug not in exclude:
                slugs.append(slug)
    return sorted(slugs)


def last_commit_date(dest, path):
    out = sh("git", "log", "-1", "--format=%cI", "--", path, cwd=dest, check=False)
    return dt.datetime.fromisoformat(out) if out else None


# ---- per-lecture state files (status-translations#20, #21) ----
#
# action-translation writes .translate/state/<file>.md.yml in each edition
# (src/cli/translate-state.ts). The file is flat YAML: source-sha (the English
# commit the translation was last synced from), synced-at, model, mode,
# section-count and tool-version, plus any keys an editor adds. Only top-level
# scalars are read here, so no YAML library is needed: the collect workflow
# runs the runner's stock python3 and installs nothing.

STATE_LINE = re.compile(r"([A-Za-z][\w-]*):[ \t]*(.*?)[ \t]*")
# A quoted value, with an optional trailing comment after it.
QUOTED = re.compile(r"""(["'])(.*?)\1(?:[ \t]+#.*)?""")
# A recorded commit is passed to git only as a hex object name, so a
# hand-edited value can never be read as an option (as the engine does).
OBJECT_NAME = re.compile(r"[0-9a-fA-F]{4,64}")


def read_state(dest, slug):
    """The top-level `key: value` pairs of the edition's state file for a
    lecture, or None when it has none. Indented lines (nested blocks) and
    comments are skipped; quotes around a value are removed."""
    path = dest / ".translate" / "state" / f"{slug}.md.yml"
    if path.is_symlink() or not path.is_file():
        return None
    state = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = STATE_LINE.fullmatch(line)
        if not m:
            continue
        value = m[2]
        quoted = QUOTED.fullmatch(value)
        if quoted:
            value = quoted[2]
        else:
            value = re.split(r"[ \t]#", value, 1)[0].rstrip()
        state[m[1]] = value
    return state


def blob_at(dest, rev, path):
    """The blob id of `path` at commit `rev`, or None when git cannot say:
    the commit is not in the clone, the id is not a commit, or the file is
    absent there. Trees are in a blobless clone, so nothing is downloaded."""
    out = sh("git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}:{path}",
             cwd=dest, check=False)
    return out or None


def section_count(path):
    """`##` sections as action-translation counts them (MystParser):
    level-2 headings after the front matter. None when the file is absent."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    except (FileNotFoundError, IsADirectoryError):
        return None
    start = 0
    if lines and lines[0] == "---":
        start = next((i + 1 for i in range(1, len(lines)) if lines[i] == "---"), 0)
    return sum(1 for line in lines[start:] if re.match(r"##[ \t]+\S", line))


def state_staleness(src_dest, tgt_dest, slug, state):
    """Why a lecture that has a state file is stale, or None when current.

    "source": the English file's content at HEAD differs from its content at
    the state's source-sha. This is what `translate status` asks git
    (fileChangedSince): content decides, so a recorded merge commit that did
    not touch the file reads as current. When git cannot tell (no usable
    source-sha, a commit the clone lacks, or a file the commit does not have,
    as after a rename) the lecture is stale, as in the engine.
    "sections": the English is unchanged since source-sha, but the
    translation's `##` section count differs from the English's (a dropped or
    extra heading, which a sha comparison cannot see).
    """
    path = f"lectures/{slug}.md"
    sha = state.get("source-sha", "")
    recorded = blob_at(src_dest, sha, path) if OBJECT_NAME.fullmatch(sha) else None
    if recorded is None or recorded != blob_at(src_dest, "HEAD", path):
        return "source"
    if section_count(src_dest / path) != section_count(tgt_dest / path):
        return "sections"
    return None


def date_staleness(src_dest, tgt_dest, slug):
    """The rule for a lecture without a state file: "dates" when the English
    file's last commit is newer than the edition's, else None."""
    path = f"lectures/{slug}.md"
    s_date = last_commit_date(src_dest, path)
    t_date = last_commit_date(tgt_dest, path)
    return "dates" if s_date and t_date and s_date > t_date else None


def has_workflow(dest, name):
    return (WORK / dest / ".github" / "workflows" / name).exists()


def merged_prs_since(repo, iso_date):
    out = sh("gh", "pr", "list", "-R", f"{ORG}/{repo}", "--state", "merged",
             "--limit", "200", "--search", f"merged:>={iso_date}",
             "--json", "number", check=False)
    try:
        return len(json.loads(out))
    except (json.JSONDecodeError, TypeError):
        return None


def open_review_issues(repo):
    """Open translation-review issues in the edition, or None when the
    lookup fails: the page shows a failed lookup as unknown, never as an
    empty backlog (status-translations#9)."""
    out = sh("gh", "issue", "list", "-R", f"{ORG}/{repo}", "--state", "open",
             "--label", "translation-review", "--limit", "200",
             "--json", "number", check=False)
    try:
        return len(json.loads(out))
    except (json.JSONDecodeError, TypeError):
        return None


def age_label(date):
    days = (dt.datetime.now(dt.timezone.utc) - date).days
    if days <= 0:
        return "today"
    if days == 1:
        return "1 day ago"
    return f"{days} days ago"


def collect_edition(cfg_src, cfg_ed, src_dest, exclude, stalled_after):
    tgt_dest = clone(cfg_ed["target_repo"])
    src_slugs = lecture_slugs(src_dest, exclude)
    tgt_slugs = set(lecture_slugs(tgt_dest, exclude))

    # Each translated lecture is measured from its state file when the edition
    # has one, and by last-commit dates otherwise (an edition with no
    # .translate/state/ is measured wholly by dates, as before). A lecture
    # counts as translated when the edition has its file: a state file
    # without its lecture adds nothing.
    lectures, stale, no_state_file = [], 0, []
    for slug in src_slugs:
        if slug not in tgt_slugs:
            lectures.append({"slug": slug, "state": "missing"})
            continue
        state = read_state(tgt_dest, slug)
        if state is not None:
            reason = state_staleness(src_dest, tgt_dest, slug, state)
        else:
            no_state_file.append(slug)
            reason = date_staleness(src_dest, tgt_dest, slug)
        if reason:
            lectures.append({"slug": slug, "state": "stale", "reason": reason})
            stale += 1
        else:
            lectures.append({"slug": slug, "state": "fresh"})
    translated = sum(1 for c in lectures if c["state"] != "missing")
    orphans = sorted(tgt_slugs - set(src_slugs))

    sync_dates = [d for slug in src_slugs if slug in tgt_slugs
                  if (d := last_commit_date(tgt_dest, f"lectures/{slug}.md"))]
    last_sync = max(sync_dates) if sync_dates else None
    drift = merged_prs_since(cfg_src["repo"], last_sync.date().isoformat()) if last_sync else None

    wired = has_workflow(cfg_src["repo"], f"sync-translations-{cfg_ed['lang']}.yml")
    parts = ("sync" + (" · AI review" if has_workflow(cfg_ed["target_repo"], "review-translations.yml") else "")
             + (" · rebase" if has_workflow(cfg_ed["target_repo"], "rebase-translations.yml") else "")) if wired \
        else cfg_ed.get("automation_note", "not wired")

    days_since = (dt.datetime.now(dt.timezone.utc) - last_sync).days if last_sync else None
    if wired and stale == 0 and translated == len(src_slugs):
        status, label = "healthy", cfg_ed.get("status_label_healthy", "Healthy")
    elif wired and stale == 0:
        # In sync and automated; only untranslated lectures remain (gap-fill,
        # not drift -- nothing here goes stale by itself).
        status, label = "gaps", f"Current · {len(src_slugs) - translated} to translate"
    elif days_since is not None and days_since > stalled_after:
        status, label = "stalled", "Stalled"
    else:
        status, label = "drifting", "Drifting"

    return {
        "lang": cfg_ed["lang"], "lang_label": cfg_ed["lang_label"],
        "target_repo": cfg_ed["target_repo"],
        "site": cfg_ed.get("site"),
        "review_state": cfg_ed.get("review_state", "pending"),
        "lectures_translated": translated, "freshness": "computed", "stale": stale,
        # Translated lectures measured by dates because the edition has no
        # state file for them (additive; empty once every one has a record).
        "no_state_file": no_state_file,
        "last_sync": {"date": last_sync.date().isoformat() if last_sync else None,
                      "lag": age_label(last_sync) if last_sync else "never"},
        "drift_prs": drift, "drift_approx": True,
        "automation": {"wired": wired, "parts": parts},
        "review": {"open": open_review_issues(cfg_ed["target_repo"]),
                   "note": cfg_ed.get("review_note", "")},
        "status": status, "status_label": label,
        "review_lanes": lanes.compute(cfg_ed["target_repo"], tgt_dest),
        "orphans": orphans, "lectures": lectures,
    }


def main():
    config = json.loads((ROOT / "collector" / "config.json").read_text())
    exclude = set(config["exclude_files"])
    started = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    today = started.date().isoformat()

    sources = []
    for cfg_src in config["sources"]:
        if cfg_src.get("phase"):
            # Planned series count toward the org-level denominator, so their
            # totals follow the same canonical rule as active ones.
            src_dest = clone(cfg_src["repo"])
            sources.append({"repo": cfg_src["repo"], "title": cfg_src["title"],
                            "lectures_total": len(lecture_slugs(src_dest, exclude)),
                            "phase": cfg_src["phase"], "editions": cfg_src["editions"]})
            continue
        src_dest = clone(cfg_src["repo"])
        total = len(lecture_slugs(src_dest, exclude))
        editions = [collect_edition(cfg_src, e, src_dest, exclude, config["stalled_after_days"])
                    for e in cfg_src["editions"]]
        sources.append({"repo": cfg_src["repo"], "title": cfg_src["title"],
                        "lectures_total": total, "editions": editions})

    lane_blocks = [e["review_lanes"] for s in sources if not s.get("phase")
                   for e in s["editions"]]
    fleet = {"auto_merge": sum(l["share"]["auto_merge"] for l in lane_blocks),
             "editor": sum(l["share"]["editor"] for l in lane_blocks)}
    routed_total = fleet["auto_merge"] + fleet["editor"]
    fleet["pct_auto_merge"] = round(100 * fleet["auto_merge"] / routed_total) if routed_total else None

    data = {
        # v2: adds per-edition review_lanes + fleet routing share (WS8
        # render half, #3) and switches rollout's Reviewed step to
        # computed data — the breaking change the bump belongs to.
        "schema_version": 2,
        "generated_at": today,
        "collected_by": "collector v1.3 (collect.py)",
        "routing_fleet": fleet,
        "routing_note": ("review_lanes derive from the verdict event store "
                         "(data/verdicts.jsonl) keyed on recommendation; "
                         "wouldAutoMerge is shadow-only and surfaced as "
                         "confirmation, never as the routing signal"),
        "last_sync_note": ("last_sync is the newest commit touching a matched "
                           "lecture file in the edition — edition-local maintenance "
                           "moves it too, so read it as activity, not sync"),
        # v1.3 (additive): how "stale" is decided, and each stale lecture's
        # "reason" (source | sections | dates).
        "stale_rule": ("a lecture with a .translate/state file is stale when the "
                       "English file has changed since the commit the state "
                       "file records (reason: source), or when its ## section "
                       "count differs from the English (reason: sections); a "
                       "lecture without one is stale when the English file's "
                       "last commit is newer than the edition's (reason: dates)"),
        "counting_rule": ("lectures/*.md in the source repo, excluding "
                          + "/".join(sorted(exclude))
                          + "; coverage = files present in both source and edition"),
        "sources": sources,
        "pipeline": config["pipeline"],
        "verdict_capture": verdict_capture(),
    }
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    (ROOT / "data" / "latest.json").write_text(payload)
    (ROOT / "data" / "history" / f"{today}.json").write_text(payload)
    (ROOT / "data" / "qe.dashboard.json").write_text(json.dumps(dashboard_manifest(started), indent=2) + "\n")
    print(f"wrote data/latest.json + data/history/{today}.json + data/qe.dashboard.json")


if __name__ == "__main__":
    main()

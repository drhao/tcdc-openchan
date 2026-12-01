#!/usr/bin/env python3
"""check_upstream.py - detect changes in Taiwan CDC's open-data site that could break the skill.

Compares the live catalog and data files with a stored baseline (tools/baseline.json) and
prints a Markdown report. It makes no model calls and only talks to *.cdc.gov.tw.

  python3 tools/check_upstream.py                    # compare with the baseline
  python3 tools/check_upstream.py --update-baseline  # accept the current state as the new baseline

Exit code: 0 = nothing that needs attention, 1 = something changed (read the report),
2 = the check itself could not run (site unreachable etc.).

What it looks at
  * the catalog answers, and its software version / dataset count
  * datasets and files added or removed since the baseline
  * the header row (column names) of every CSV in the catalog - fetched with a ranged
    request, so large files are not downloaded
  * value sets of the categorical columns in a few sentinel files (new codes, renamed
    categories, new age bands, 台/臺 spelling)
  * whether daily-updated sentinel files are still being refreshed
  * the week-numbering rule in tcdc.py against the official date-to-week table
  * that phrase search still behaves the way the skill's search command assumes
"""

import argparse
import csv
import datetime
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, ".claude", "skills", "tcdc-opendata", "scripts", "tcdc.py")
BASELINE = os.path.join(ROOT, "tools", "baseline.json")
CALENDAR_URL = "https://nidss.cdc.gov.tw/config/DIM_CAL.csv"

# Small files that stand for each dataset family the skill documents. Their categorical
# value sets are part of the baseline.
SENTINELS = [
    "aagstable-dengue", "aagstable-weekly-dengue", "aagsdctable-weekly-dengue-fever",
    "aagstable-influenza", "aagstable-weekly-19sc", "death-week-statistics-cases-19sc",
    "hi-outpatient-emergency-visit-enteroviral-infection", "rods-enteroviral-infection",
    "dengue-daily-determined-cases-latest-12m", "tbcare", "labantibiogram",
]
# Sentinels that the catalog says are refreshed daily; stale files mean upstream stopped.
DAILY = ["aagstable-dengue", "hi-outpatient-emergency-visit-enteroviral-infection",
         "rods-enteroviral-infection", "dengue-daily-determined-cases-latest-12m"]
STALE_DAYS = 10
# Columns whose set of values is part of how the skill tells agents to read the data. A new
# value here (a new sex code, a re-cut age band, 臺 instead of 台) means the docs need a look.
# Other columns (villages, countries, antibiotics...) gain values all the time and are ignored.
WATCHED_COLUMNS = {"性別", "年齡層", "年齡別", "是否為境外移入", "是否境外移入", "就診類別",
                   "確定病名", "縣市", "縣市別", "醫院層級"}
MAX_VALUES = 60


def load_tcdc():
    spec = importlib.util.spec_from_file_location("tcdc", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    return mod


def csv_header(tcdc, url):
    """Column names of a remote CSV, from the first few KB only."""
    with tcdc.http_open(tcdc.normalize_url(url), headers={"Range": "bytes=0-8191"},
                        timeout=40) as f:
        raw = f.read(8192)
    text = raw.decode("utf-8-sig", "replace")
    first = text.splitlines()[0] if text.splitlines() else ""
    return [c.strip() for c in next(csv.reader(io.StringIO(first)), [])]


def categorical_values(tcdc, path):
    """{column: sorted distinct values} for columns with few distinct values."""
    encoding = tcdc.detect_encoding(path)
    rows = tcdc.iter_csv(path, encoding)
    header = [h.strip() for h in next(rows, [])]
    seen = [set() for _ in header]
    full = [False] * len(header)
    for row in rows:
        for i, value in enumerate(row[:len(header)]):
            if not full[i]:
                seen[i].add(value.strip())
                if len(seen[i]) > MAX_VALUES:
                    full[i] = True
    return {h: sorted(seen[i]) for i, h in enumerate(header)
            if not full[i] and not is_measure(h, seen[i])}


def is_measure(name, values):
    """Counts, rates and coordinates take new values all the time; they are not categories."""
    if re.search(r"(數|人次|率|金額|比例)$", name):
        return True
    numeric = [v for v in values if v]
    return len(numeric) > 12 and all(re.match(r"^-?\d+(\.\d+)?$", v) for v in numeric)


def snapshot(tcdc, cache, progress):
    """Collect the current upstream state."""
    state = {"taken": datetime.datetime.now(tcdc.TAIWAN).strftime("%Y-%m-%d %H:%M (UTC+8)")}
    status = tcdc.api("status_show")
    state["ckan_version"] = status.get("ckan_version")
    state["dataset_count"] = tcdc.catalog_size()
    packages = tcdc.api("package_search", q="*:*", rows=1000)["results"]
    if len(packages) != state["dataset_count"]:
        raise tcdc.TcdcError("catalog listing returned %d of %d datasets"
                             % (len(packages), state["dataset_count"]))

    datasets, headers, errors = {}, {}, []
    by_name = {}
    for pkg in packages:
        by_name[pkg["name"]] = pkg
        datasets[pkg["name"]] = {
            "title": tcdc.pkg_title(pkg),
            "resources": sorted("%s %s" % (tcdc.res_format(r), r.get("url") or "")
                                for r in pkg.get("resources") or []),
        }
    csv_urls = sorted({r.get("url") for pkg in packages for r in pkg.get("resources") or []
                       if tcdc.res_format(r) == "CSV" and r.get("url")})
    for i, url in enumerate(csv_urls):
        if progress and i % 50 == 0:
            print("  headers %d/%d" % (i, len(csv_urls)), file=sys.stderr, flush=True)
        try:
            headers[url] = csv_header(tcdc, url)
        except (tcdc.TcdcError, urllib.error.URLError, OSError, TimeoutError) as e:
            errors.append("%s: %s" % (url, e))
        time.sleep(0.05)
    state["datasets"], state["csv_headers"], state["header_errors"] = datasets, headers, errors

    values, freshness = {}, {}
    for name in SENTINELS:
        pkg = by_name.get(name)
        if pkg is None:
            values[name] = None
            continue
        try:
            res = tcdc.pick_resource(pkg, "CSV", None)[0]
            path, meta, _ = tcdc.download(res["url"], cache, max_mb=40)
            values[name] = categorical_values(tcdc, path)
            freshness[name] = meta.get("last_modified")
        except (tcdc.TcdcError, IndexError, OSError) as e:
            values[name] = {"__error__": [str(e)]}
    state["sentinel_values"], state["sentinel_last_modified"] = values, freshness

    # Week rule against the official table.
    path, _, _ = tcdc.download(CALENDAR_URL, cache, max_mb=5)
    bad, days, last = [], 0, None
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            day = datetime.datetime.strptime(row["CAL_YMD"], "%Y%m%d").date()
            days, last = days + 1, day
            if tcdc.epi_week_of(day) != (int(row["CAL_YEAR"]), int(row["CAL_WEEK"])):
                bad.append(day.isoformat())
    state["calendar"] = {"days": days, "last_day": last.isoformat() if last else None,
                         "mismatches": bad[:20], "mismatch_count": len(bad)}

    # Search behaviour the script relies on: quoting a term narrows the match.
    loose = tcdc.api("package_search", q="腸病毒", rows=0)["count"]
    exact = tcdc.api("package_search", q='"腸病毒"', rows=0)["count"]
    state["search_probe"] = {"unquoted": loose, "quoted": exact}
    return state


def compare(old, new):
    """Return (problems, notes): problems need a human look, notes are informational."""
    problems, notes = [], []

    if new["ckan_version"] != old.get("ckan_version"):
        problems.append("Catalog software changed: CKAN %s -> %s. Re-check the API notes."
                        % (old.get("ckan_version"), new["ckan_version"]))
    if new["dataset_count"] != old.get("dataset_count"):
        notes.append("Dataset count: %s -> %s." % (old.get("dataset_count"), new["dataset_count"]))

    old_ds, new_ds = old.get("datasets", {}), new["datasets"]
    removed = sorted(set(old_ds) - set(new_ds))
    added = sorted(set(new_ds) - set(old_ds))
    for name in removed:
        problems.append("Dataset removed: `%s` (%s)." % (name, old_ds[name]["title"]))
    for name in added:
        notes.append("Dataset added: `%s` (%s). Consider adding it to references/datasets.md."
                     % (name, new_ds[name]["title"]))
    for name in sorted(set(old_ds) & set(new_ds)):
        if old_ds[name]["title"] != new_ds[name]["title"]:
            notes.append("Title changed for `%s`: %s -> %s."
                         % (name, old_ds[name]["title"], new_ds[name]["title"]))
        gone = sorted(set(old_ds[name]["resources"]) - set(new_ds[name]["resources"]))
        came = sorted(set(new_ds[name]["resources"]) - set(old_ds[name]["resources"]))
        if gone or came:
            line = "Files changed in `%s`:" % name
            line += "".join(" removed %s;" % g for g in gone)
            line += "".join(" added %s;" % c for c in came)
            (problems if gone else notes).append(line)

    old_h, new_h = old.get("csv_headers", {}), new["csv_headers"]
    for url in sorted(set(old_h) & set(new_h)):
        if old_h[url] != new_h[url]:
            lost = [c for c in old_h[url] if c not in new_h[url]]
            gained = [c for c in new_h[url] if c not in old_h[url]]
            detail = ("columns removed %s, added %s" % (lost, gained) if lost or gained
                      else "column order changed")
            problems.append("CSV header changed: %s - %s." % (url, detail))
    for err in new.get("header_errors", []):
        problems.append("Could not read CSV header: %s" % err)

    old_v, new_v = old.get("sentinel_values", {}), new["sentinel_values"]
    for name in SENTINELS:
        if new_v.get(name) is None:
            problems.append("Sentinel dataset `%s` is no longer in the catalog." % name)
            continue
        if "__error__" in new_v[name]:
            problems.append("Sentinel `%s` could not be read: %s" % (name, new_v[name]["__error__"][0]))
            continue
        for col, vals in (old_v.get(name) or {}).items():
            now = new_v[name].get(col)
            if col not in WATCHED_COLUMNS or now is None:
                continue                      # a changed header is reported above
            fresh = sorted(set(now) - set(vals))
            lost = sorted(set(vals) - set(now))
            if fresh:
                problems.append("New values in `%s`.%s: %s." % (name, col, fresh[:12]))
            if lost:
                notes.append("Values no longer present in `%s`.%s: %s." % (name, col, lost[:12]))

    now = datetime.datetime.now(datetime.timezone.utc)
    for name in DAILY:
        stamp = new.get("sentinel_last_modified", {}).get(name)
        if not stamp:
            continue
        try:
            import email.utils
            age = (now - email.utils.parsedate_to_datetime(stamp)).days
        except (TypeError, ValueError):
            continue
        if age > STALE_DAYS:
            problems.append("`%s` has not been refreshed for %d days (last: %s)." % (name, age, stamp))

    cal = new["calendar"]
    if cal["mismatch_count"]:
        problems.append("Week rule disagrees with the official table on %d days, e.g. %s. "
                        "Fix epi_week_of() in tcdc.py." % (cal["mismatch_count"], cal["mismatches"][:5]))
    if cal["last_day"] != old.get("calendar", {}).get("last_day"):
        notes.append("Official week table now runs to %s (%d days), all consistent with tcdc.py."
                     % (cal["last_day"], cal["days"]) if not cal["mismatch_count"] else
                     "Official week table now runs to %s." % cal["last_day"])

    probe = new["search_probe"]
    if not (0 < probe["quoted"] < probe["unquoted"]):
        problems.append("Search behaviour changed: unquoted 腸病毒 -> %d, quoted -> %d. The "
                        "search command assumes quoting narrows the match."
                        % (probe["unquoted"], probe["quoted"]))
    return problems, notes


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--update-baseline", action="store_true",
                    help="write the current state to tools/baseline.json")
    ap.add_argument("--baseline", default=BASELINE)
    ap.add_argument("--quiet", action="store_true", help="no progress on stderr")
    args = ap.parse_args()

    tcdc = load_tcdc()
    try:
        with tempfile.TemporaryDirectory(prefix="tcdc-check-") as cache:
            state = snapshot(tcdc, cache, not args.quiet)
    except (tcdc.TcdcError, urllib.error.URLError, OSError, TimeoutError, KeyError) as e:
        print("# Upstream check could not run\n\n%s: %s" % (type(e).__name__, e))
        return 2

    if args.update_baseline or not os.path.exists(args.baseline):
        with open(args.baseline, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
        print("Baseline written: %s (%d datasets, %d CSV headers, taken %s)"
              % (args.baseline, state["dataset_count"], len(state["csv_headers"]), state["taken"]))
        return 0

    with open(args.baseline, encoding="utf-8") as f:
        old = json.load(f)
    problems, notes = compare(old, state)
    print("# Taiwan CDC open data: upstream check\n")
    print("Checked %s against the baseline of %s. %d datasets, %d CSV headers, skill version %s.\n"
          % (state["taken"], old.get("taken"), state["dataset_count"],
             len(state["csv_headers"]), tcdc.local_version()))
    if problems:
        print("## Needs attention (%d)\n" % len(problems))
        print("\n".join("- " + p for p in problems) + "\n")
    if notes:
        print("## For information (%d)\n" % len(notes))
        print("\n".join("- " + n for n in notes) + "\n")
    if not problems and not notes:
        print("No changes.\n")
    if problems or notes:
        print("After updating the skill for these changes, run "
              "`python3 tools/check_upstream.py --update-baseline` and commit the new baseline.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

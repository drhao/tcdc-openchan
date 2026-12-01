#!/usr/bin/env python3
"""sweep_datasets.py - run the skill's own fetch/inspect over every dataset in the catalog.

  python3 tools/sweep_datasets.py                 # report problems; rewrite the dataset index
  python3 tools/sweep_datasets.py --max-mb 20     # skip files larger than this (default 60)

For each dataset it downloads the CSV file(s) (up to four per dataset, largest files
skipped) into a temporary cache, inspects them with tcdc.py, and then:

  * prints a Markdown report of anything that failed to parse or looks wrong
  * rewrites .claude/skills/tcdc-opendata/references/all-datasets.md, a one-line-per-file
    index (rows, period covered, columns) that agents can search instead of calling `show`
    on datasets one by one

No model calls; only talks to *.cdc.gov.tw. Takes several minutes. Exit code 0 = no
problems, 1 = problems listed, 2 = could not run.
"""

import argparse
import contextlib
import datetime
import importlib.util
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, ".claude", "skills", "tcdc-opendata")
INDEX = os.path.join(SKILL, "references", "all-datasets.md")
MAX_FILES_PER_DATASET = 4


def load_tcdc():
    spec = importlib.util.spec_from_file_location("tcdc", os.path.join(SKILL, "scripts", "tcdc.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    return mod


def sweep(tcdc, cache, max_mb, progress):
    packages = tcdc.api("package_search", q="*:*", rows=1000, sort="name asc")["results"]
    if len(packages) != tcdc.catalog_size():
        raise tcdc.TcdcError("catalog listing is incomplete")
    records = []
    for i, pkg in enumerate(packages):
        if progress and i % 25 == 0:
            print("  %d/%d" % (i, len(packages)), file=sys.stderr, flush=True)
        name, title = tcdc.clean(pkg.get("name")), tcdc.pkg_title(pkg)
        resources = pkg.get("resources") or []
        csvs = [r for r in resources if tcdc.res_format(r) == "CSV"]
        base = {"dataset": name, "title": title, "freq": tcdc.clean(pkg.get("updated_freq")),
                "formats": sorted({tcdc.res_format(r) for r in resources}),
                "n_csv": len(csvs)}
        if not csvs:
            records.append(dict(base, file=None))
            continue
        for res in csvs[:MAX_FILES_PER_DATASET]:
            rec = dict(base, url=tcdc.clean(res.get("url")), file=os.path.basename(
                tcdc.clean(res.get("url")) or ""))
            try:
                size, _ = tcdc.head_info(res.get("url") or "")
                rec["size"] = size
                if size is not None and size > max_mb * 1024 * 1024:
                    rec["skipped"] = "larger than %d MB" % max_mb
                    records.append(rec)
                    continue
                path, meta, _ = tcdc.download(res.get("url"), cache, max_mb=max_mb)
                rec["size"] = os.path.getsize(path)
                rec["stale"] = tcdc.staleness_note(pkg.get("updated_freq"), meta.get("last_modified"))
                rec["last_modified"] = tcdc.iso_http_date(meta.get("last_modified"))[:10]
                summary = {}
                with contextlib.redirect_stdout(io.StringIO()):
                    tcdc.inspect_file(path, 0, None, brief=True, summary=summary)
                rec.update(summary)
            except Exception as e:                      # record and carry on
                rec["error"] = tcdc.clean(tcdc.describe_error(e))[:300]
            records.append(rec)
    return records


def find_problems(records):
    problems, notes = [], []
    for r in records:
        where = "`%s` %s" % (r["dataset"], r.get("file") or "")
        if r.get("error"):
            problems.append("%s: %s" % (where, r["error"]))
        elif r.get("file") and not r.get("skipped") and "format" not in r:
            notes.append("%s: not a table (archive or other format mislabelled as CSV)" % where)
        elif r.get("format") and r["format"] != "CSV":
            problems.append("%s: listed as CSV but parsed as %s" % (where, r["format"]))
        elif r.get("columns") is not None and len(set(r["columns"])) != len(r["columns"]):
            problems.append("%s: duplicate column names" % where)
        if r.get("stale"):
            notes.append("%s: %s" % (where, r["stale"].replace("note: ", "")
                                     .replace(" Tell the user the data may be out of date.", "")))
        if r.get("skipped"):
            notes.append("%s: not inspected, %s" % (where, r["skipped"]))
    return problems, notes


def write_index(tcdc, records, taken):
    lines = [
        "# 全部資料集索引",
        "",
        "由 `tools/sweep_datasets.py` 於 %s 自動產生，請勿手動編輯。每一列是一個 CSV 檔：" % taken,
        "資料集名稱、標題、更新頻率、列數、涵蓋期間（檔案中第一列到最後一列的年週/年月）與欄位。",
        "",
        "這份檔案很長，不要整份讀進來：用 `grep` 找關鍵字（病名、欄位名、資料集名稱）。",
        "列數與期間是產生當時的狀況，最新數字以 `tcdc fetch` 為準。「0 列」表示檔案只有表頭",
        "（涵蓋期間內沒有紀錄）。沒有 CSV 的資料集列在最後。",
        "",
        "| 資料集 | 標題 | 更新 | 列數 | 涵蓋期間 | 欄位 |",
        "|---|---|---|---|---|---|",
    ]
    no_csv = []
    for r in records:
        if not r.get("file"):
            no_csv.append(r)
            continue
        name = "`%s`" % r["dataset"]
        if r["n_csv"] > 1:
            name += " (%s)" % r["file"]
        if r.get("error"):
            rows, period, cols = "?", "", "無法解析：" + r["error"][:80]
        elif r.get("skipped"):
            rows, period, cols = "?", "", "未檢視（%s）" % tcdc.human(r.get("size"))
        elif "format" not in r:
            rows, period, cols = "", "", "非表格（壓縮檔等）"
        else:
            rows = "{:,}".format(r["rows"])
            period = (r.get("period") or "").split(": ", 1)[-1]
            cols = "、".join(r.get("columns") or [])
        cells = [name, r["title"], r["freq"] or "", rows, period, cols]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    lines += ["", "## 沒有 CSV 的資料集", ""]
    for r in no_csv:
        lines.append("- `%s` %s（%s）" % (r["dataset"], r["title"], "、".join(r["formats"]) or "無檔案"))
    with open(INDEX, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--max-mb", type=float, default=60)
    ap.add_argument("--cache-dir", help="keep downloads here instead of a temporary folder")
    ap.add_argument("--no-index", action="store_true", help="do not rewrite all-datasets.md")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    tcdc = load_tcdc()
    taken = datetime.datetime.now(tcdc.TAIWAN).strftime("%Y-%m-%d")
    try:
        if args.cache_dir:
            records = sweep(tcdc, os.path.abspath(args.cache_dir), args.max_mb, not args.quiet)
        else:
            with tempfile.TemporaryDirectory(prefix="tcdc-sweep-") as cache:
                records = sweep(tcdc, cache, args.max_mb, not args.quiet)
    except Exception as e:
        print("# Dataset sweep could not run\n\n%s" % tcdc.describe_error(e))
        return 2
    problems, notes = find_problems(records)
    files = [r for r in records if r.get("file")]
    tables = [r for r in files if r.get("format") == "CSV"]
    print("# Dataset sweep, %s (skill %s)\n" % (taken, tcdc.local_version()))
    print("%d datasets, %d CSV files looked at, %d parsed as tables (%d of them header-only), "
          "%d skipped for size.\n" % (len({r["dataset"] for r in records}), len(files), len(tables),
                                      sum(1 for r in tables if r.get("rows") == 0),
                                      sum(1 for r in files if r.get("skipped"))))
    if problems:
        print("## Problems (%d)\n\n%s\n" % (len(problems), "\n".join("- " + p for p in problems)))
    if notes:
        print("## Notes (%d)\n\n%s\n" % (len(notes), "\n".join("- " + n for n in notes)))
    if not problems and not notes:
        print("Nothing to report.\n")
    if not args.no_index:
        write_index(tcdc, records, taken)
        print("Index written: %s" % os.path.relpath(INDEX, ROOT))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

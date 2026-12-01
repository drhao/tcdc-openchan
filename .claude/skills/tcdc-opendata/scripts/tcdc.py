#!/usr/bin/env python3
"""tcdc.py - Taiwan CDC open data helper (standard library only).

Catalog : https://data.cdc.gov.tw  (CKAN 2.9 action API, /api/3/action/*)
Files   : https://od.cdc.gov.tw    (static CSV / JSON / GeoJSON / ZIP)

Subcommands
  search   search datasets in the catalog
  show     show one dataset and its file URLs
  fetch    download a file into the local cache, print schema + sample rows
  inspect  print schema + sample rows of a local file
  topics   list groups / organizations / formats with dataset counts
  week     convert between Taiwan CDC epidemiological weeks and dates
  version  show the installed version; --check compares it with the published one
  cache    list files in the local cache

Output is deliberately small: it never prints whole data files. Do the real
analysis with pandas on the cached path that `fetch` prints.
"""

import argparse
import codecs
import concurrent.futures
import csv
import datetime
import email.utils
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

CATALOG = "https://data.cdc.gov.tw"
API = CATALOG + "/api/3/action/"
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "drhao/tcdc-openchan"
REPO_URL = "https://github.com/" + REPO
VERSION_URL = ("https://raw.githubusercontent.com/%s/main/.claude/skills/tcdc-opendata/VERSION"
               % REPO)


def local_version():
    try:
        with open(os.path.join(SKILL_DIR, "VERSION"), encoding="utf-8") as f:
            return f.read().strip() or "unknown"
    except OSError:
        return "unknown"


UA = "tcdc-opendata-skill/%s (python-urllib)" % local_version()
ALLOWED_SUFFIX = "cdc.gov.tw"
FORMAT_PREFERENCE = ["CSV", "JSON", "GeoJSON", "XML", "ZIP", "7Z"]
_CANON = {"GEOJSON": "GeoJSON"}
EXTRA_HOSTS = set()


class TcdcError(Exception):
    pass


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def host_allowed(host):
    host = (host or "").lower()
    return (host == ALLOWED_SUFFIX or host.endswith("." + ALLOWED_SUFFIX)
            or host in EXTRA_HOSTS)


def normalize_url(url):
    """Percent-encode non-ASCII paths, force https, enforce the host allowlist."""
    s = urllib.parse.urlsplit(url.strip())
    if s.scheme not in ("http", "https"):
        raise TcdcError("unsupported URL scheme: %r" % url)
    if not host_allowed(s.hostname):
        raise TcdcError(
            "host %r is not under %s; pass --allow-host %s if you trust it"
            % (s.hostname, ALLOWED_SUFFIX, s.hostname))
    path = urllib.parse.quote(s.path, safe="/%:@!$&'()*+,;=~-._")
    query = urllib.parse.quote(s.query, safe="=&%:@!$'()*+,;/?~-._")
    return urllib.parse.urlunsplit(("https", s.netloc, path, query, ""))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not host_allowed(urllib.parse.urlsplit(newurl).hostname):
            raise TcdcError("refusing redirect to non-allowlisted host: %s" % newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def http_open(url, method="GET", headers=None, timeout=60, retries=2):
    hdrs = {"User-Agent": UA, "Accept": "*/*"}
    hdrs.update(headers or {})
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdrs, method=method)
            return _opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (500, 502, 503, 504) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


def api(action, **params):
    """Call a CKAN action; return the `result` member or raise TcdcError."""
    params = {k: v for k, v in params.items() if v is not None}
    url = API + action + ("?" + urllib.parse.urlencode(params) if params else "")
    try:
        with http_open(url, timeout=45) as f:
            payload = json.load(f)
    except urllib.error.HTTPError as e:
        msg = "HTTP %s" % e.code
        try:
            err = json.loads(e.read().decode("utf-8", "replace")).get("error", {})
            msg = "%s: %s" % (err.get("__type", msg), err.get("message", ""))
        except Exception:
            pass
        raise TcdcError("CKAN %s failed (%s)" % (action, msg))
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise TcdcError("cannot reach %s (%s)" % (CATALOG, e))
    if not payload.get("success"):
        raise TcdcError("CKAN %s returned success=false: %s"
                        % (action, json.dumps(payload.get("error"), ensure_ascii=False)))
    return payload["result"]


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def human(n):
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


TAIWAN = datetime.timezone(datetime.timedelta(hours=8))


def iso_http_date(value):
    """HTTP date -> Taiwan local time, the timezone the data is published in."""
    try:
        return (email.utils.parsedate_to_datetime(value).astimezone(TAIWAN)
                .strftime("%Y-%m-%d %H:%M") + " (UTC+8)")
    except Exception:
        return value or "?"


def clip(text, width):
    text = "" if text is None else str(text)
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def canon_format(fmt):
    fmt = (fmt or "").strip().upper()
    return _CANON.get(fmt, fmt)


def res_format(res):
    """Normalise a CKAN resource format (the catalog has a few odd labels)."""
    fmt = (res.get("format") or "").strip().upper()
    ext = os.path.splitext(urllib.parse.urlsplit(res.get("url") or "").path)[1].lstrip(".").upper()
    if fmt.startswith("CSV"):
        return "CSV"
    if ext == "7Z":
        return "7Z"
    return canon_format(fmt or ext) or "?"


def pkg_title(pkg):
    # On this portal `title` is just the slug; the real titles are c_title / e_title.
    return pkg.get("c_title") or pkg.get("title") or pkg.get("name")


def pkg_summary(pkg):
    formats = []
    for r in pkg.get("resources") or []:
        f = res_format(r)
        if f not in formats:
            formats.append(f)
    return {
        "name": pkg.get("name"),
        "title": pkg_title(pkg),
        "title_en": pkg.get("e_title"),
        "description": pkg.get("cd_notes") or pkg.get("notes"),
        "description_en": pkg.get("ed_notes"),
        "fields": pkg.get("cm_notes"),
        "update_freq": pkg.get("updated_freq"),
        "metadata_modified": (pkg.get("metadata_modified") or "")[:10],
        "organization": (pkg.get("organization") or {}).get("title"),
        "groups": [g.get("display_name") or g.get("name") for g in pkg.get("groups") or []],
        "tags": [t.get("name") for t in pkg.get("tags") or []],
        "license": pkg.get("license_title"),
        "formats": formats,
        "num_resources": pkg.get("num_resources"),
        "page": "%s/dataset/%s" % (CATALOG, pkg.get("name")),
    }


# --------------------------------------------------------------------------
# search / topics / show
# --------------------------------------------------------------------------

def build_query(text, raw=False):
    """Turn user keywords into a Solr query.

    The catalog indexes Chinese as overlapping character pairs and ORs them, so a
    bare `流感疫苗` matches anything containing 流感 *or* 疫苗. Quoting each
    whitespace-separated term makes it an exact phrase; terms are then ANDed.
    """
    if not text:
        return "*:*"
    if raw or re.search(r'[":*()\[\]]|\b(AND|OR|NOT)\b', text):
        return text
    return " AND ".join('"%s"' % term for term in text.split())


def catalog_size(attempts=3):
    """Total dataset count; raises if the catalog keeps answering with an empty index."""
    for i in range(attempts):
        count = api("package_search", q="*:*", rows=0)["count"]
        if count:
            return count
        time.sleep(2 * (i + 1))
    raise TcdcError(
        "the catalog answered with an empty index (0 datasets in total). That is a transient "
        "backend glitch, not a real result: wait a minute and rerun, and do not run several "
        "tcdc.py commands in parallel.")


def cmd_search(args):
    fq = []
    if args.format:
        fq.append('res_format:"%s"' % canon_format(args.format))
    if args.group:
        fq.append('groups:"%s"' % args.group)
    if args.org:
        fq.append('organization:"%s"' % args.org)
    query = " ".join(args.query).strip()
    sort = {"relevance": "score desc, metadata_modified desc",
            "modified": "metadata_modified desc",
            "name": "name asc"}[args.sort or ("relevance" if query else "modified")]
    params = dict(q=build_query(query, args.raw), fq=" AND ".join(fq) or None,
                  rows=args.rows, start=args.start, sort=sort)
    result = api("package_search", **params)
    checked = ""
    if result["count"] == 0:
        # The backend sometimes returns an empty result with HTTP 200 under load.
        # "Nothing found" is an answer in itself, so make sure it is a real one.
        size = catalog_size()
        time.sleep(1)
        result = api("package_search", **params)
        checked = " (asked twice; the catalog is reachable and holds %d datasets)" % size
    items = [pkg_summary(p) for p in result["results"]]
    if args.json:
        print(json.dumps({"count": result["count"], "start": args.start, "results": items},
                         ensure_ascii=False))
        return 0
    total = result["count"]
    if not items:
        print("0 datasets match%s. Each term is matched as an exact phrase and terms are "
              "ANDed: try fewer or shorter terms (at least two Chinese characters each), a "
              "synonym in the other language, or browse with `topics` and "
              "`search --group NAME` / `search --org NAME`." % checked)
        return 0
    print("%d datasets match (showing %d-%d). Columns: name | title | update_freq | "
          "metadata_modified | formats" % (total, args.start + 1, args.start + len(items)))
    for it in items:
        print("%s | %s | %s | %s | %s" % (it["name"], it["title"], it["update_freq"] or "?",
                                         it["metadata_modified"], ",".join(it["formats"])))
        if args.verbose:
            if it["title_en"]:
                print("    en: %s" % clip(it["title_en"], 160))
            if it["description"]:
                print("    desc: %s" % clip(it["description"], 200))
            if it["fields"]:
                print("    fields: %s" % clip(it["fields"], 240))
    if args.start + len(items) < total:
        print("... more: add --start %d" % (args.start + len(items)))
    return 0


def cmd_topics(args):
    catalog_size()                      # fail loudly on a transient empty index
    result = {"count": 0}
    for attempt in range(3):
        result = api("package_search", q="*:*", rows=0,
                     **{"facet.field": '["groups","organization","res_format"]',
                        "facet.limit": 100})
        if result["count"]:
            break
        time.sleep(2 * (attempt + 1))
    if not result["count"]:
        raise TcdcError("the catalog answered with an empty index; rerun in a minute")
    facets = result.get("search_facets") or {}
    print("%d datasets in catalog" % result["count"])
    labels = (("groups", "groups (use with: search --group NAME)"),
              ("organization", "organizations (use with: search --org NAME)"),
              ("res_format", "formats (use with: search --format FMT)"))
    for key, label in labels:
        items = sorted((facets.get(key) or {}).get("items") or [], key=lambda x: -x["count"])
        print(label + ":")
        for it in items:
            shown = it.get("display_name") or it["name"]
            suffix = "" if shown == it["name"] else "  (%s)" % shown
            print("  %-14s %4d%s" % (it["name"], it["count"], suffix))
    return 0


def head_info(url):
    try:
        with http_open(normalize_url(url), method="HEAD", timeout=20, retries=1) as f:
            size = f.headers.get("Content-Length")
            lm = f.headers.get("Last-Modified")
            return (int(size) if size and size.isdigit() else None,
                    email.utils.parsedate_to_datetime(lm).astimezone(TAIWAN).date().isoformat()
                    if lm else None)
    except Exception:
        return (None, None)


def cmd_show(args):
    pkg = api("package_show", id=args.dataset)
    info = pkg_summary(pkg)
    resources = pkg.get("resources") or []
    heads = [(None, None)] * len(resources)
    if not args.no_head and resources:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            heads = list(pool.map(head_info, [r.get("url") or "" for r in resources]))
    res_out = []
    for i, r in enumerate(resources):
        res_out.append({"index": i, "format": res_format(r), "name": r.get("name"),
                        "description": r.get("description"), "url": r.get("url"),
                        "size_bytes": heads[i][0], "last_modified": heads[i][1],
                        "id": r.get("id")})
    if args.json:
        info["resources"] = res_out
        print(json.dumps(info, ensure_ascii=False))
        return 0
    print("name: %s" % info["name"])
    print("title: %s" % info["title"])
    if info["title_en"]:
        print("title_en: %s" % info["title_en"])
    if info["description"]:
        print("description: %s" % clip(info["description"], 500))
    if info["description_en"]:
        print("description_en: %s" % clip(info["description_en"], 300))
    if info["fields"]:
        print("fields: %s" % clip(info["fields"], 700))
    print("update_freq: %s | metadata_modified: %s | license: %s"
          % (info["update_freq"] or "?", info["metadata_modified"], info["license"] or "?"))
    print("organization: %s | groups: %s" % (info["organization"] or "?",
                                             ", ".join(info["groups"]) or "-"))
    if info["tags"]:
        print("tags: %s" % clip(", ".join(info["tags"]), 200))
    print("page: %s" % info["page"])
    print("resources (%d): [index] format | size | file last-modified (UTC+8) | url | name"
          % len(res_out))
    for r in res_out:
        label = clip(r["name"] or "", 50)
        if r["description"] and r["description"] != r["name"]:
            label = "%s (%s)" % (label, clip(r["description"], 40))
        host = urllib.parse.urlsplit(r["url"] or "").hostname or ""
        if host == "www.cdc.gov.tw" and "/Uploads/" in (r["url"] or ""):
            label += " [shared blank template, not this dataset's data: use the CSV]"
        elif r["size_bytes"] is not None and r["size_bytes"] <= 1024 and r["format"] == "CSV":
            label += " [tiny: a handful of rows or header only]"
        print("  [%d] %s | %s | %s | %s | %s" % (r["index"], r["format"], human(r["size_bytes"]),
                                               r["last_modified"] or "?", r["url"], label))
    return 0


# --------------------------------------------------------------------------
# cache + download
# --------------------------------------------------------------------------

def cache_root(arg=None):
    if arg:
        return os.path.abspath(os.path.expanduser(arg))
    env = os.environ.get("TCDC_CACHE_DIR")
    if env:
        return os.path.abspath(os.path.expanduser(env))
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "tcdc-opendata")


def _safe_component(part):
    part = re.sub(r'[\x00-\x1f\\:*?"<>|]', "_", part).strip()
    if part in ("", ".", ".."):
        return None
    if len(part.encode("utf-8")) > 180:
        ext = os.path.splitext(part)[1][:12]
        part = hashlib.sha1(part.encode("utf-8")).hexdigest()[:20] + ext
    return part


def cache_path(url, root):
    s = urllib.parse.urlsplit(url)
    parts = [_safe_component(p) for p in urllib.parse.unquote(s.path).split("/")]
    parts = [p for p in parts if p] or ["index"]
    if s.query:
        stem, ext = os.path.splitext(parts[-1])
        parts[-1] = "%s_q%s%s" % (stem, hashlib.sha1(s.query.encode()).hexdigest()[:8], ext)
    return os.path.join(root, _safe_component(s.hostname or "host") or "host", *parts)


def download(url, root, force=False, max_mb=300):
    """Download `url` into the cache (conditional GET). Returns (path, meta, status)."""
    url = normalize_url(url)
    path = cache_path(url, root)
    meta_path = path + ".meta.json"
    meta = {}
    if os.path.exists(path) and os.path.exists(meta_path) and not force:
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            meta = {}
    headers = {}
    if meta.get("etag"):
        headers["If-None-Match"] = meta["etag"]
    elif meta.get("last_modified"):
        headers["If-Modified-Since"] = meta["last_modified"]
    elif meta.get("fetched_at") and time.time() - meta["fetched_at"] < 86400:
        return path, meta, "cached (no validator; younger than 24h)"
    limit = int(max_mb * 1024 * 1024)
    try:
        resp = http_open(url, headers=headers, timeout=120)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return path, meta, "cached (server says not modified)"
        raise TcdcError("download failed: HTTP %s for %s" % (e.code, url))
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        if meta:
            return path, meta, "STALE cache (network error: %s)" % e
        raise TcdcError("download failed: %s (%s)" % (url, e))
    with resp:
        length = resp.headers.get("Content-Length")
        if length and length.isdigit() and int(length) > limit:
            raise TcdcError(
                "file is %s, over the %d MB limit. Prefer the CSV resource "
                "(usually ~6x smaller than JSON) or raise --max-mb." % (human(int(length)), max_mb))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.part" % (path, os.getpid())
        got = 0
        with open(tmp, "wb") as out:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > limit:
                    out.close()
                    os.remove(tmp)
                    raise TcdcError("download exceeded --max-mb %d; aborted" % max_mb)
                out.write(chunk)
        if length and length.isdigit() and got != int(length):
            os.remove(tmp)
            raise TcdcError("incomplete download (%d of %s bytes)" % (got, length))
        os.replace(tmp, path)
        meta = {"url": url, "etag": resp.headers.get("ETag"),
                "last_modified": resp.headers.get("Last-Modified"),
                "content_type": resp.headers.get("Content-Type"),
                "size": got, "fetched_at": time.time()}
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    return path, meta, "downloaded"


def pick_resource(pkg, fmt=None, selector=None):
    resources = pkg.get("resources") or []
    if not resources:
        raise TcdcError("dataset %s has no resources" % pkg.get("name"))

    def listing(cands):
        return "\n".join("  [%d] %s | %s | %s" % (resources.index(r), res_format(r),
                                                 r.get("url"), r.get("name") or "")
                         for r in cands)

    if selector is not None and selector.lower() != "all":
        picked = []
        for part in [x.strip() for x in selector.split(",") if x.strip()]:
            if part.isdigit() and int(part) < len(resources):
                picked.append(resources[int(part)])
                continue
            match = [r for r in resources if r.get("id") == part]
            if not match:
                raise TcdcError("no resource %r in %s. Available:\n%s"
                                % (part, pkg.get("name"), listing(resources)))
            picked.append(match[0])
        return picked
    if fmt:
        cands = [r for r in resources if res_format(r) == canon_format(fmt)]
        if not cands:
            raise TcdcError("no %s resource in %s. Available:\n%s"
                            % (canon_format(fmt), pkg.get("name"), listing(resources)))
    else:
        cands = []
        for pref in FORMAT_PREFERENCE:
            cands = [r for r in resources if res_format(r) == pref]
            if cands:
                break
        cands = cands or resources
    if selector is not None:           # --resource all
        return cands if fmt else resources
    if len(cands) > 1:
        raise TcdcError("%s has %d candidate files; choose with --resource INDEX "
                        "(or 0,2 or all):\n%s" % (pkg.get("name"), len(cands), listing(cands)))
    return cands


def cmd_fetch(args):
    EXTRA_HOSTS.update(h.lower() for h in args.allow_host or [])
    jobs, failed = [], 0
    for target in args.targets:
        if re.match(r"^https?://", target, re.I):
            jobs.append((None, target))
            continue
        try:
            pkg = api("package_show", id=target)
            for res in pick_resource(pkg, args.format, args.resource):
                label = "%s / %s [%s]" % (pkg.get("name"), pkg_title(pkg), res_format(res))
                if (pkg.get("num_resources") or 0) > 2 and res.get("name"):
                    label += " " + clip(res["name"], 50)
                jobs.append((label, res.get("url")))
        except TcdcError as e:
            print("error: %s" % e, file=sys.stderr)
            failed += 1
    root = cache_root(args.cache_dir)
    for i, (label, url) in enumerate(jobs):
        if i:
            print("-----")
        try:
            path, meta, status = download(url, root, args.force, args.max_mb)
            if label:
                print("dataset: %s" % label)
            print("source: %s" % meta.get("url", url))
            print("cache: %s | file last-modified: %s"
                  % (status, iso_http_date(meta.get("last_modified"))))
            if args.no_inspect:
                print("file: %s" % path)
                print("size: %s" % human(os.path.getsize(path)))
            else:
                inspect_file(path, args.rows, args.profile_rows, brief=args.brief)
        except TcdcError as e:
            sys.stdout.flush()
            print("error: %s" % e, file=sys.stderr)
            failed += 1
    return 2 if failed else 0


# --------------------------------------------------------------------------
# inspect: schema + sample rows, streaming, bounded output
# --------------------------------------------------------------------------

_FLOAT_RE = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")
_INT_RE = re.compile(r"^[+-]?\d+$")
_DATE_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$")
_DT_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$")
_CODE_NAME_RE = re.compile(r"代碼|代號|編號|郵遞區號|(?i:code|zip)|(?i:(^|_)id$)")
_YEAR_COL_RE = re.compile(r"年(份|度)?$")
_SUB_COL_RE = re.compile(r"(週|週別|月|月份)$")
_DISTINCT_CAP = 40


def natural_key(text):
    return [(0, int(p), "") if p.isascii() and p.isdigit() else (1, 0, p)
            for p in re.split(r"(\d+)", text)]


class Period:
    """Tracks the first/last (year, week-or-month) pair when a table has such columns."""

    def __init__(self, names):
        years = [n for n in names if _YEAR_COL_RE.search(n)]
        subs = [n for n in names if _SUB_COL_RE.search(n)]
        self.year = years[0] if len(years) == 1 and len(subs) == 1 else None
        self.sub = subs[0] if self.year else None
        self.lo = self.hi = None

    def observe(self, year, sub):
        try:
            key = (int(year), int(sub))
        except (TypeError, ValueError):
            return
        if self.lo is None or key < self.lo:
            self.lo = key
        if self.hi is None or key > self.hi:
            self.hi = key

    def text(self):
        if not self.year or self.lo is None:
            return None
        fmt = "%d-W%02d" if "週" in self.sub else "%d-%02d"
        return "%s + %s: %s .. %s" % (self.year, self.sub, fmt % self.lo, fmt % self.hi)


def classify(s):
    """Classify one non-empty string cell."""
    if s.isascii() and s.isdigit():
        return "code" if len(s) > 1 and s[0] == "0" else "int"
    c = s[0]
    if c.isdigit() or c in "+-.":
        if _INT_RE.match(s):
            return "int"
        if _FLOAT_RE.match(s):
            return "float"
        if _DATE_RE.match(s):
            return "date"
        if _DT_RE.match(s):
            return "datetime"
    return "str"


class Column:
    __slots__ = ("name", "filled", "empty", "kinds", "lo", "hi", "distinct", "overflow")

    def __init__(self, name):
        self.name = name
        self.filled = 0
        self.empty = 0
        self.kinds = set()
        self.lo = None
        self.hi = None
        self.distinct = {}
        self.overflow = False

    def observe(self, v):
        if v is None:
            self.empty += 1
            return
        if isinstance(v, bool):
            kind, s, key = "bool", str(v).lower(), None
        elif isinstance(v, (int, float)):
            kind, s, key = ("int" if isinstance(v, int) else "float"), str(v), v
        elif isinstance(v, (dict, list)):
            kind, s, key = "object", json.dumps(v, ensure_ascii=False)[:60], None
        else:
            s = str(v).strip()
            if not s:
                self.empty += 1
                return
            kind = classify(s)
            key = None
            if kind in ("int", "float", "code"):
                try:
                    key = float(s)
                except ValueError:
                    key = None
            elif kind in ("date", "datetime"):
                key = tuple(int(x) for x in re.findall(r"\d+", s)[:6])
        self.filled += 1
        self.kinds.add(kind)
        if key is not None:
            if self.lo is None or key < self.lo[0]:
                self.lo = (key, s)
            if self.hi is None or key > self.hi[0]:
                self.hi = (key, s)
        if not self.overflow and s not in self.distinct:
            if len(self.distinct) >= _DISTINCT_CAP:
                self.overflow = True
            else:
                self.distinct[s] = True

    def type_name(self):
        k = self.kinds
        if not k:
            return "empty"
        if k == {"int"}:
            # identifier-like integer columns (admin codes etc.) are labels, not quantities
            return "code" if _CODE_NAME_RE.search(self.name) else "int"
        if k <= {"int", "float"}:
            return "float"
        if k <= {"code", "int"}:
            # zero-padded weeks/months ("01".."53") are numbers; other digit strings with
            # leading zeros are identifiers and must stay strings
            if _SUB_COL_RE.search(self.name) or _YEAR_COL_RE.search(self.name):
                return "int"
            return "code"
        if k == {"date"}:
            return "date"
        if k <= {"date", "datetime"}:
            return "datetime"
        if k == {"bool"}:
            return "bool"
        if k == {"object"}:
            return "object"
        return "str"

    def notes(self):
        t = self.type_name()
        if not self.filled:
            return ""
        out = []
        ranged = t in ("int", "float", "date", "datetime")
        if ranged and self.lo and (len(self.kinds) == 1 or t in ("int", "float", "datetime")):
            out.append("%s..%s" % (clip(self.lo[1], 22), clip(self.hi[1], 22)))
        values = sorted(self.distinct, key=natural_key)

        def listing(vals, width):
            return clip(", ".join(clip(v, 24) for v in vals), width)

        if self.overflow:
            if not ranged:
                out.append(">%d distinct, e.g. %s" % (_DISTINCT_CAP, listing(list(self.distinct)[:3], 80)))
        elif not ranged:
            out.append("%d distinct: %s" % (len(values), listing(values, 400)))
        elif t == "int":
            if len(values) <= 15:
                out.append("%d distinct: %s" % (len(values), listing(values, 200)))
            else:
                out.append("%d distinct" % len(values))
            lo, hi = int(self.lo[0]), int(self.hi[0])
            if 1900 <= lo and hi <= 2100 and len(values) < hi - lo + 1:   # year-like column
                have = {v.lstrip("0") or "0" for v in self.distinct}
                missing = [str(y) for y in range(lo, hi + 1) if str(y) not in have]
                if 0 < len(missing) <= 8:
                    out.append("no rows for " + ", ".join(missing))
        return "; ".join(out)


def detect_encoding(path):
    with open(path, "rb") as f:
        head = f.read(1 << 18)
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    for enc in ("utf-8", "cp950"):
        try:
            codecs.getincrementaldecoder(enc)().decode(head, final=False)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def iter_csv(path, encoding):
    csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))
    with open(path, encoding=encoding, errors="replace", newline="") as f:
        first = f.readline()
        delim = max(",\t;|", key=first.count) if first else ","
        f.seek(0)
        for row in csv.reader(f, delimiter=delim):
            yield row


_WS_COMMA = re.compile(r"[\s,]*")


def iter_json_array(path, chunk=1 << 20):
    """Stream the elements of a top-level JSON array without loading the file.

    Raises ValueError("not-array") if the document is not an array.
    """
    dec = json.JSONDecoder()
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        buf = f.read(chunk)
        pos = _WS_COMMA.match(buf, 0).end()
        if pos >= len(buf) or buf[pos] != "[":
            raise ValueError("not-array")
        pos += 1
        eof = False
        while True:
            pos = _WS_COMMA.match(buf, pos).end()
            if pos >= len(buf):
                if eof:
                    return
                more = f.read(chunk)
                eof = not more
                buf, pos = buf[pos:] + more, 0
                continue
            if buf[pos] == "]":
                return
            try:
                obj, end = dec.raw_decode(buf, pos)
                # A bare number may be cut by the chunk boundary ("4." of "4.5"):
                # only accept it once a delimiter follows.
                incomplete = (not eof and not isinstance(obj, (dict, list, str))
                              and (end == len(buf) or buf[end] not in ",] \t\r\n"))
            except json.JSONDecodeError:
                if eof:
                    raise
                incomplete = True
            if incomplete:
                more = f.read(chunk)
                eof = not more
                buf, pos = buf[pos:] + more, 0
                continue
            yield obj
            pos = end


def rows_from_json_object(doc):
    """Find the tabular part of a top-level JSON object. Returns (rows, how)."""
    if isinstance(doc.get("features"), list):          # GeoJSON FeatureCollection
        rows = []
        for feat in doc["features"]:
            row = dict((feat or {}).get("properties") or {})
            geom = (feat or {}).get("geometry") or {}
            row["geometry.type"] = geom.get("type")
            rows.append(row)
        return rows, "one row per feature: properties + geometry.type"
    for key, val in doc.items():
        if isinstance(val, list) and val and isinstance(val[0], dict):
            return val, "records under key %r" % key
    return None, None


def inspect_file(path, n_rows=5, profile_rows=200000, brief=False):
    if not os.path.isfile(path):
        raise TcdcError("no such file: %s" % path)
    size = os.path.getsize(path)
    ext = os.path.splitext(path)[1].lower()
    print("file: %s" % path)

    if ext == ".zip" or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            print("size: %s | format: ZIP | members: %d (listed, not extracted)"
                  % (human(size), len(infos)))
            for zi in infos[:40]:
                name = zi.filename
                if not zi.flag_bits & 0x800:      # legacy names are usually Big5 here
                    try:
                        name = name.encode("cp437").decode("cp950")
                    except (UnicodeEncodeError, UnicodeDecodeError):
                        pass
                print("  %s  %s" % (human(zi.file_size), name))
            if len(infos) > 40:
                print("  ... %d more" % (len(infos) - 40))
        return 0

    with open(path, "rb") as f:
        head = f.read(4096)
    sniff = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    if ext in (".7z", ".xls", ".xlsx", ".pdf", ".ods") or head[:2] == b"7z":
        print("size: %s | format: %s (binary; no schema available from this script)"
              % (human(size), ext.lstrip(".").upper() or "?"))
        return 0
    if ext == ".xml" or sniff == b"<":
        print("size: %s | format: XML | head: %s"
              % (human(size), clip(head.decode("utf-8", "replace"), 400)))
        return 0

    is_json = ext in (".json", ".geojson") or sniff in (b"[", b"{")
    how = None
    counted_all = True
    if is_json:
        fmt, encoding = "JSON", "utf-8-sig"
        try:
            source = iter_json_array(path)
            first = next(source, None)
            records = (r for r in _chain_first(first, source)) if first is not None else iter(())
            stop_at_profile = True
        except ValueError:
            if size > 200 * 1024 * 1024:
                print("size: %s | format: JSON (top-level object, too large to load) | head: %s"
                      % (human(size), clip(head.decode("utf-8", "replace"), 300)))
                return 0
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                doc = json.load(f)
            rows, how = rows_from_json_object(doc) if isinstance(doc, dict) else (None, None)
            if rows is None:
                keys = list(doc.keys())[:40] if isinstance(doc, dict) else type(doc).__name__
                print("size: %s | format: JSON (not tabular) | top-level: %s"
                      % (human(size), clip(json.dumps(keys, ensure_ascii=False), 400)))
                return 0
            if doc.get("type") == "FeatureCollection":
                fmt = "GeoJSON"
            records = iter(rows)
            stop_at_profile = False
        header = None
    else:
        fmt, encoding = "CSV", detect_encoding(path)
        reader = iter_csv(path, encoding)
        header = next(reader, None)
        if header is None:
            print("size: %s | format: CSV | empty file" % human(size))
            return 0
        header = [h.strip() or "col%d" % (i + 1) for i, h in enumerate(header)]
        records = reader
        stop_at_profile = False

    cols, order, samples = {}, [], []
    total = profiled = ragged = 0
    period = None
    if header is not None:
        for h in header:
            name, k = h, 2
            while name in cols:
                name, k = "%s.%d" % (h, k), k + 1
            cols[name] = Column(name)
            order.append(name)
    for rec in records:
        total += 1
        if total > profile_rows:
            if stop_at_profile:        # JSON: counting the rest would be slow
                counted_all = False
                total -= 1
                break
            if period is not None and period.year:     # CSV: keep counting rows cheaply
                try:
                    period.observe(rec[order.index(period.year)], rec[order.index(period.sub)])
                except IndexError:
                    pass
            continue
        profiled += 1
        if header is not None:
            if len(rec) != len(order):
                ragged += 1
            row = dict(zip(order, rec))
            for name in order:
                cols[name].observe(row.get(name))
        else:
            row = rec if isinstance(rec, dict) else {"value": rec}
            for name, v in row.items():
                col = cols.get(name)
                if col is None:
                    col = cols[name] = Column(name)
                    col.empty = profiled - 1
                    order.append(name)
                col.observe(v)
            for name in order:
                if name not in row:
                    cols[name].empty += 1
        if period is None:
            period = Period(order)
        if period.year:
            period.observe(row.get(period.year), row.get(period.sub))
        if len(samples) < n_rows:
            samples.append(row)

    rows_txt = "{:,}".format(total) + ("" if counted_all else "+ (stopped counting at --profile-rows)")
    print("size: %s | format: %s%s | encoding: %s | rows: %s | columns: %d"
          % (human(size), fmt, " (%s)" % how if how else "", encoding, rows_txt, len(order)))
    if ragged:
        print("warning: %d rows have a different field count than the header" % ragged)
    if total and all(cols[n].filled == 0 for n in order):
        print("note: every value is empty - this is a blank template row, not a record. The "
              "catalog links such templates as the JSON of some rare-disease datasets even "
              "when the CSV has real rows, so fetch the CSV before concluding zero cases.")
    if total == 0:
        what = ("an empty FeatureCollection (0 features)" if fmt == "GeoJSON"
                else "a header but 0 data rows" if order else "no records")
        print("note: the file holds %s. Downloads are length-checked, so this is its real "
              "content, not a truncated download: it means no records (for case tables, zero "
              "cases; for cluster/area files, nothing listed)." % what)
    if period is not None and period.text():
        print("period (first .. last row present): %s%s"
              % (period.text(), "" if counted_all else " (within the rows scanned only)"))
    if brief and order:
        print("columns: %s" % clip(", ".join(order), 600))
    if brief or not order:
        return 0
    note = "" if profiled == total and counted_all else " (types from first {:,} rows)".format(profiled)
    print("schema%s: # | column | type | non-empty | notes" % note)
    shown = order[:80]
    for i, name in enumerate(shown, 1):
        c = cols[name]
        print("  %d | %s | %s | %s | %s" % (i, name, c.type_name(), "{:,}".format(c.filled), c.notes()))
    if len(order) > len(shown):
        print("  ... %d more columns not shown" % (len(order) - len(shown)))
    if samples:
        print("sample rows (first %d):" % len(samples))
        print("  " + " | ".join(shown))
        for row in samples:
            cells = []
            for name in shown:
                v = row.get(name)
                if isinstance(v, (dict, list)):
                    v = json.dumps(v, ensure_ascii=False)
                cells.append(clip(v, 32))
            print("  " + " | ".join(cells))
    print_pandas_hint(path, fmt, encoding, how, order, cols, size)
    return 0


def _chain_first(first, rest):
    yield first
    for item in rest:
        yield item


def print_pandas_hint(path, fmt, encoding, how, order, cols, size):
    numeric = [n for n in order if cols[n].type_name() in ("int", "float")]
    dates = [n for n in order if cols[n].type_name() in ("date", "datetime")]
    codes = [n for n in order if cols[n].type_name() == "code"]
    p = json.dumps(path, ensure_ascii=False)
    if fmt == "GeoJSON":
        print("pandas:")
    else:
        print("pandas (load everything as str so codes keep leading zeros, then convert):")
    if fmt == "CSV":
        enc = "utf-8-sig" if encoding.startswith("utf-8") else encoding   # -sig also reads BOM-less files
        print("  import pandas as pd")
        print("  df = pd.read_csv(%s, dtype=str, encoding=%r)" % (p, enc))
    elif fmt == "GeoJSON":
        print("  import json, pandas as pd")
        print("  feats = json.load(open(%s, encoding='utf-8-sig'))['features']" % p)
        print("  df = pd.DataFrame([f['properties'] for f in feats])   # geometry: f['geometry']")
        return
    elif how:
        key = how.split("key ", 1)[-1]
        print("  import json, pandas as pd")
        print("  df = pd.DataFrame(json.load(open(%s, encoding='utf-8-sig'))[%s])" % (p, key))
    else:
        print("  import json, pandas as pd")
        print("  df = pd.DataFrame(json.load(open(%s, encoding='utf-8-sig')))" % p)
    if numeric:
        print("  num = %s" % json.dumps(numeric, ensure_ascii=False))
        print("  df[num] = df[num].apply(pd.to_numeric, errors='coerce')")
    if dates:
        print("  for c in %s: df[c] = pd.to_datetime(df[c], errors='coerce')"
              % json.dumps(dates, ensure_ascii=False))
    if codes:
        print("  # codes/identifiers, keep as str: %s" % ", ".join(codes))
    if size > 100 * 1024 * 1024:
        print("  # large file: pass usecols=[...] and/or chunksize=200_000 to read_csv")


def cmd_inspect(args):
    return inspect_file(os.path.abspath(os.path.expanduser(args.path)), args.rows,
                        args.profile_rows, brief=args.brief)


NEW_WEEK_RULE_FROM = 2010


def _sunday_on_or_before(day):
    return day - datetime.timedelta(days=(day.weekday() + 1) % 7)


def epi_week_start(year, week=1):
    """First day of a Taiwan CDC epidemiological week.

    2010 onward: weeks run Sunday-Saturday and week 1 is the week containing 4 January.
    This is the definition Taiwan CDC publishes in the NIDSS FAQ
    (https://nidss.cdc.gov.tw/Home/FAQContent).

    Before 2010 an older convention applies: week 1 starts on 1 January and ends on the
    first Saturday, later weeks run Sunday-Saturday, and the last week is cut at
    31 December (so most years have a short week 53). 2009-W53 runs on to 2 Jan 2010,
    where the current rule takes over.

    Both halves agree with the official date-to-week table
    (https://nidss.cdc.gov.tw/config/DIM_CAL.csv) on every day it lists (2007-2026), and
    with the daily vs weekly dengue case files for every week of 2003-2026.
    """
    if year >= NEW_WEEK_RULE_FROM:
        return _sunday_on_or_before(datetime.date(year, 1, 4)) + datetime.timedelta(weeks=week - 1)
    jan1 = datetime.date(year, 1, 1)
    if week == 1:
        return jan1
    return _sunday_on_or_before(jan1) + datetime.timedelta(weeks=week - 1)


def epi_week_end(year, week):
    if year >= NEW_WEEK_RULE_FROM:
        return epi_week_start(year, week) + datetime.timedelta(days=6)
    full = (_sunday_on_or_before(datetime.date(year, 1, 1))
            + datetime.timedelta(weeks=week - 1, days=6))
    last = (epi_week_start(NEW_WEEK_RULE_FROM) - datetime.timedelta(days=1)
            if year == NEW_WEEK_RULE_FROM - 1 else datetime.date(year, 12, 31))
    return min(full, last)


def epi_week_of(day):
    switch = epi_week_start(NEW_WEEK_RULE_FROM)
    if day >= switch:
        year = day.year + 1
        while epi_week_start(year) > day:
            year -= 1
        return year, (day - epi_week_start(year)).days // 7 + 1
    year = min(day.year, NEW_WEEK_RULE_FROM - 1)     # 1-2 Jan 2010 still belong to 2009-W53
    first_sunday = _sunday_on_or_before(datetime.date(year, 1, 1))
    week = (day - first_sunday).days // 7 + 1
    return year, min(week, weeks_in_year(year))


def weeks_in_year(year):
    if year >= NEW_WEEK_RULE_FROM:
        return (epi_week_start(year + 1) - epi_week_start(year)).days // 7
    first_sunday = _sunday_on_or_before(datetime.date(year, 1, 1))
    return (datetime.date(year, 12, 31) - first_sunday).days // 7 + 1


_RULE_NEW = ("rule (2010 onward, as published in the NIDSS FAQ): Sunday-Saturday weeks; "
             "week 1 contains 4 January; a year has 52 or 53 weeks")
_RULE_OLD = ("rule (before 2010): week 1 starts 1 January and ends the first Saturday; later "
             "weeks run Sunday-Saturday; the last week is cut at 31 December, so most years "
             "have a short week 53")
_RULE_SOURCE = ("official date-to-week table (2007-2026): "
                "https://nidss.cdc.gov.tw/config/DIM_CAL.csv")


def cmd_week(args):
    def span(year, week):
        start, end = epi_week_start(year, week), epi_week_end(year, week)
        return "%s (%s) .. %s (%s)" % (start, start.strftime("%a"), end, end.strftime("%a"))

    if args.date or args.year is None:
        try:
            day = (datetime.date.fromisoformat(args.date.replace("/", "-")) if args.date
                   else datetime.datetime.now(TAIWAN).date())
        except ValueError:
            raise TcdcError("--date must look like 2026-12-01")
        year, week = epi_week_of(day)
        print("%s falls in %d-W%02d = %s" % (day, year, week, span(year, week)))
    elif args.week is None:
        year, n = args.year, weeks_in_year(args.year)
        print("%d has %d epi weeks: W01 starts %s, W%02d ends %s"
              % (year, n, epi_week_start(year), n, epi_week_end(year, n)))
    else:
        year = args.year
        m = re.match(r"^[Ww]?(\d{1,2})(?:\s*-\s*[Ww]?(\d{1,2}))?$", args.week)
        if not m:
            raise TcdcError("week must look like 47 or 44-47")
        first, last = int(m.group(1)), int(m.group(2) or m.group(1))
        if not 1 <= first <= last <= weeks_in_year(year):
            raise TcdcError("%d has weeks 1..%d" % (year, weeks_in_year(year)))
        for week in range(first, last + 1):
            print("%d-W%02d = %s" % (year, week, span(year, week)))
    print(_RULE_NEW if year >= NEW_WEEK_RULE_FROM else _RULE_OLD)
    print(_RULE_SOURCE)
    return 0


def _version_key(text):
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def cmd_version(args):
    mine = local_version()
    print("tcdc-opendata %s (installed at %s)" % (mine, SKILL_DIR))
    if not args.check:
        print("run `version --check` to compare with the published version")
        return 0
    # The only request this script ever makes outside *.cdc.gov.tw, and only on --check.
    try:
        req = urllib.request.Request(VERSION_URL, headers={"User-Agent": "tcdc-opendata-skill"})
        with urllib.request.urlopen(req, timeout=15) as f:
            latest = f.read(64).decode("utf-8", "replace").strip()
    except Exception as e:
        print("could not check for updates (%s). See %s" % (e, REPO_URL))
        return 1
    if not _version_key(latest) or mine == "unknown":
        print("published version: %s (cannot compare). See %s" % (latest or "?", REPO_URL))
        return 1
    if _version_key(latest) > _version_key(mine):
        print("UPDATE AVAILABLE: %s is published. What changed: %s/blob/main/CHANGELOG.md"
              % (latest, REPO_URL))
        print("to update: `git pull` in your clone of the repository, or copy the skill "
              "folder again from %s" % REPO_URL)
    else:
        print("up to date (published version: %s)" % latest)
    return 0


def cmd_cache(args):
    root = cache_root(args.cache_dir)
    print("cache dir: %s" % root)
    entries = []
    for base, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith((".meta.json", ".part")):   # sidecars and in-flight downloads
                continue
            full = os.path.join(base, name)
            entries.append((os.path.getmtime(full), os.path.getsize(full), full))
    if not entries:
        print("(empty)")
        return 0
    for mtime, size, full in sorted(entries, reverse=True):
        stamp = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        print("  %s | %s | %s" % (stamp, human(size), full))
    print("total: %d files, %s" % (len(entries), human(sum(e[1] for e in entries))))
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        prog="tcdc.py", description="Taiwan CDC open data: search, show, fetch, inspect.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="search datasets (CKAN package_search)")
    s.add_argument("query", nargs="*",
                   help="keywords, Chinese or English; each term is an exact phrase, terms are ANDed")
    s.add_argument("--rows", type=int, default=20)
    s.add_argument("--start", type=int, default=0)
    s.add_argument("--format", help="only datasets with this file format (CSV, JSON, GeoJSON, ZIP)")
    s.add_argument("--group", help="group slug, e.g. dengue (see `topics`)")
    s.add_argument("--org", help="organization slug, e.g. eic (see `topics`)")
    s.add_argument("--sort", choices=["relevance", "modified", "name"])
    s.add_argument("--raw", action="store_true",
                   help="pass the query to Solr unchanged (default: each term is a quoted phrase)")
    s.add_argument("-v", "--verbose", action="store_true",
                   help="also print English title, description and field list")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("topics", help="list groups, organizations and formats with counts")
    s.set_defaults(func=cmd_topics)

    s = sub.add_parser("show", help="show a dataset and its file URLs (CKAN package_show)")
    s.add_argument("dataset", help="dataset name (slug) or id")
    s.add_argument("--no-head", action="store_true",
                   help="skip the HEAD requests that report file size / last-modified")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.set_defaults(func=cmd_show)

    def add_inspect_opts(sp):
        sp.add_argument("--rows", type=int, default=5, help="sample rows to print (default 5)")
        sp.add_argument("--profile-rows", type=int, default=200000,
                        help="rows used for type inference (default 200000)")
        sp.add_argument("--brief", action="store_true",
                        help="only path, size, row count, period and notes (no schema/samples)")

    s = sub.add_parser("fetch", help="download to the cache, then print schema + sample rows")
    s.add_argument("targets", nargs="+", metavar="target",
                   help="dataset name(s), or direct https://od.cdc.gov.tw/... URL(s)")
    s.add_argument("--format", help="pick the resource with this format (default: CSV, then JSON)")
    s.add_argument("--resource", help="resource index from `show`, a list like 0,2, or `all`")
    s.add_argument("--force", action="store_true", help="re-download even if the cache is fresh")
    s.add_argument("--no-inspect", action="store_true", help="download only; print the path")
    s.add_argument("--max-mb", type=float, default=300, help="refuse larger downloads (default 300)")
    s.add_argument("--cache-dir", help="default: $TCDC_CACHE_DIR or ~/.cache/tcdc-opendata")
    s.add_argument("--allow-host", action="append", metavar="HOST",
                   help="also allow this host (default allowlist: *.cdc.gov.tw)")
    add_inspect_opts(s)
    s.set_defaults(func=cmd_fetch)

    s = sub.add_parser("inspect", help="schema + sample rows of a local CSV/JSON/GeoJSON/ZIP")
    s.add_argument("path")
    add_inspect_opts(s)
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("week", help="epi week <-> dates (no arguments: the current week)")
    s.add_argument("year", nargs="?", type=int)
    s.add_argument("week", nargs="?", help="a week number, or a range like 44-47")
    s.add_argument("--date", help="find the epi week containing this date (YYYY-MM-DD)")
    s.set_defaults(func=cmd_week)

    s = sub.add_parser("version", help="installed version; --check looks for a newer one")
    s.add_argument("--check", action="store_true",
                   help="compare with the version published on GitHub (one request to github)")
    s.set_defaults(func=cmd_version)

    s = sub.add_parser("cache", help="list cached files")
    s.add_argument("--cache-dir")
    s.set_defaults(func=cmd_cache)
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except TcdcError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

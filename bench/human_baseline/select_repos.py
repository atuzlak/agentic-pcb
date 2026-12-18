#!/usr/bin/env python3
"""Select the repositories for the human-design readability baseline.

Two steps, both deterministic once the frame is fixed:

1. **Frame**: GitHub REST *repository* search (not code search) for KiCad repositories, one query per
   kind (Linguist language "KiCad Schematic", Linguist language "KiCad Layout", topic `kicad`), each split
   into creation-date windows so that no window has more than the 1000 results the search API returns.
   Unauthenticated by default; a token in GITHUB_TOKEN is used if set (never stored or printed).
2. **Sample**: eligible repositories (no forks, pushed after KiCad 6 existed, not very large, not
   excluded), stratified by creation year with proportional allocation, ranked inside each year by a
   seeded hash of the repository name. Repositories created from 2026 on (they may include AI-generated
   designs) are a separate stratum with its own size and are reported apart. The sample is oversampled because only KiCad 6+ projects
   (`.kicad_pro` + `.kicad_sch`) are usable, which is only known after cloning (measure.py).

Outputs (default: this folder): sample.csv, selection_meta.json, frame.csv.gz.

    python3 select_repos.py                      # full selection (network; about 20-40 min unauthenticated)
    python3 select_repos.py --frame frame.csv.gz # redraw from a saved frame (no network)
    python3 select_repos.py --start 2024-01-01 --end 2024-01-31 --queries kicad-schematic --out-dir /tmp/x

Standard library only. Only public metadata is requested; no repository is cloned here.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://api.github.com/search/repositories"
USER_AGENT = "agentic-pcb-bench"          # generic on purpose: no names or e-mail addresses in requests
QUERIES = {
    "kicad-schematic": 'language:"KiCad Schematic"',
    "kicad-layout": 'language:"KiCad Layout"',      # GitHub labels most KiCad repositories as Layout, not Schematic
    "topic-kicad": "topic:kicad",
    "kicad-text": "kicad in:name,description",       # optional, broader frame (not in the default set)
}
DEFAULT_QUERIES = ["kicad-schematic", "kicad-layout", "topic-kicad"]
SEARCH_CAP = 1000                         # the search API returns at most 1000 results per query
PER_PAGE = 100
DEFAULT_SEED = 20261218
DEFAULT_TARGET = 500                      # usable repositories wanted from before RECENT_FROM (the baseline)
DEFAULT_OVERSAMPLE = 3.0                  # usable share unknown before cloning (KiCad 5, libraries, tools)
# Repositories created from 2026 on are a separate stratum: the topic `kicad` jumped from about 550
# repositories in 2025 to 2815 in 2026 (2155 of them in the second half), so 2026 may include
# AI-generated designs. They are sampled on their own and reported apart from the human baseline.
DEFAULT_RECENT_FROM = "2026-01-01"
DEFAULT_RECENT_TARGET = 100
DEFAULT_RECENT_OVERSAMPLE = 2.5
DEFAULT_MAX_SIZE_KB = 204800              # 200 MB: larger repositories are mostly libraries, 3D models, monorepos
DEFAULT_PUSHED_SINCE = "2021-11-01"       # KiCad 6.0 file format (20211123); older pushes cannot hold KiCad 6+ files
# Never part of the human baseline: the AI-designed reference itself (it is measured separately).
EXCLUDE = {"atuzlak/bass-interface"}

FRAME_FIELDS = ["id", "full_name", "html_url", "default_branch", "stars", "created_at", "pushed_at",
                "license_spdx", "size_kb", "fork", "archived", "language", "queries"]
SAMPLE_FIELDS = ["idx", "full_name", "html_url", "default_branch", "stars", "created_at", "pushed_at",
                 "license_spdx", "size_kb", "created_year", "group", "stratum_rank", "language", "queries"]


# ------------------------------------------------------------------------------------------ HTTP

class GitHubSearch:
    """Paced GitHub search client. `fetch(q, page)` returns the decoded JSON response."""

    def __init__(self, token: str | None = None, min_interval: float | None = None, max_requests: int = 0,
                 log=None):
        self.token = token
        self.min_interval = min_interval if min_interval is not None else (2.2 if token else 6.5)
        self.max_requests = max_requests
        self.requests = 0
        self.last = 0.0
        self.log = log or (lambda m: print(m, file=sys.stderr, flush=True))

    def _get(self, url: str):
        h = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
             "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60)

    def fetch(self, q: str, page: int = 1, per_page: int = PER_PAGE) -> dict:
        if self.max_requests and self.requests >= self.max_requests:
            raise RuntimeError(f"request limit {self.max_requests} reached")
        url = API + "?" + urllib.parse.urlencode({"q": q, "per_page": per_page, "page": page})
        for attempt in range(8):
            wait = self.min_interval - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.requests += 1
            try:
                with self._get(url) as r:
                    data = json.loads(r.read().decode("utf-8"))
                    rem, reset = r.headers.get("X-RateLimit-Remaining"), r.headers.get("X-RateLimit-Reset")
                    if rem is not None and rem.isdigit() and int(rem) == 0 and reset and reset.isdigit():
                        time.sleep(max(0.0, int(reset) - time.time()) + 2)
                    return data
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")[:300]
                if e.code == 422:          # e.g. "Only the first 1000 search results are available"
                    return {"total_count": 0, "items": [], "incomplete_results": True, "error_422": body}
                if e.code in (403, 429):
                    ra = e.headers.get("Retry-After")
                    reset = e.headers.get("X-RateLimit-Reset")
                    if ra and ra.isdigit():
                        pause = int(ra) + 1
                    elif reset and reset.isdigit():
                        pause = max(5.0, int(reset) - time.time() + 2)
                    else:
                        pause = 60 * (attempt + 1)
                    self.log(f"  rate limited (HTTP {e.code}), waiting {pause:.0f} s")
                    time.sleep(pause)
                    continue
                if e.code >= 500:
                    time.sleep(10 * (attempt + 1))
                    continue
                raise RuntimeError(f"HTTP {e.code} for q={q!r} page={page}: {body}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                self.log(f"  network error ({e}), retrying")
                time.sleep(10 * (attempt + 1))
        raise RuntimeError(f"giving up on q={q!r} page={page}")


# ------------------------------------------------------------------------------------------ frame

def year_windows(start: date, end: date) -> list[tuple[date, date]]:
    out, a = [], start
    while a <= end:
        b = min(date(a.year, 12, 31), end)
        out.append((a, b))
        a = b + timedelta(days=1)
    return out


def enumerate_query(base_q: str, start: date, end: date, fetch, log=lambda m: None) -> tuple[list[dict], dict]:
    """All results of `base_q` created in [start, end], splitting windows with more than 1000 results.

    `fetch(q, page)` -> {"total_count", "items", "incomplete_results"}. Returns (items, stats); items
    may contain duplicates (pagination of the search API is not stable), the caller deduplicates by id.
    """
    items: list[dict] = []
    stats = {"windows": 0, "reported": 0, "fetched": 0, "incomplete": 0, "truncated_windows": []}
    stack = list(reversed(year_windows(start, end)))
    while stack:
        a, b = stack.pop()
        q = f"{base_q} fork:false created:{a.isoformat()}..{b.isoformat()}"
        first = fetch(q, 1)
        total = int(first.get("total_count", 0))
        if total > SEARCH_CAP and a < b:
            mid = a + (b - a) // 2
            stack += [(mid + timedelta(days=1), b), (a, mid)]   # earlier half next
            log(f"  {a}..{b}: {total} results, split")
            continue
        stats["windows"] += 1
        stats["reported"] += total
        got = list(first.get("items", []))
        stats["incomplete"] += bool(first.get("incomplete_results"))
        pages = math.ceil(min(total, SEARCH_CAP) / PER_PAGE)
        for p in range(2, pages + 1):
            d = fetch(q, p)
            stats["incomplete"] += bool(d.get("incomplete_results"))
            if not d.get("items"):
                break
            got += d["items"]
        if total > SEARCH_CAP:
            stats["truncated_windows"].append(f"{a}..{b}: {total}")
        stats["fetched"] += len(got)
        items += got
        log(f"  {a}..{b}: {total} results, {len(got)} fetched")
    return items, stats


def frame_row(it: dict, query: str) -> dict:
    lic = it.get("license") or {}
    return {"id": it.get("id"), "full_name": it.get("full_name", ""), "html_url": it.get("html_url", ""),
            "default_branch": it.get("default_branch", ""), "stars": it.get("stargazers_count", 0),
            "created_at": it.get("created_at", ""), "pushed_at": it.get("pushed_at") or "",
            "license_spdx": lic.get("spdx_id") or "", "size_kb": it.get("size", 0),
            "fork": bool(it.get("fork")), "archived": bool(it.get("archived")),
            "language": it.get("language") or "", "queries": query}


def build_frame(query_names: list[str], start: date, end: date, client: GitHubSearch) -> tuple[list[dict], dict]:
    by_id: dict = {}
    stats = {}
    for name in query_names:
        client.log(f"query {name}: {QUERIES[name]}  created {start}..{end}")
        items, st = enumerate_query(QUERIES[name], start, end, client.fetch, client.log)
        for it in items:
            r = frame_row(it, name)
            old = by_id.get(r["id"])
            if old is None:
                by_id[r["id"]] = r
            elif name not in old["queries"].split("+"):
                old["queries"] += "+" + name
        st["unique_after_query"] = len(by_id)
        stats[name] = st
        client.log(f"query {name}: {st['reported']} reported, {st['fetched']} fetched, frame now {len(by_id)}")
    rows = sorted(by_id.values(), key=lambda r: r["full_name"].lower())
    return rows, stats


def write_frame(rows: list[dict], path: Path) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FRAME_FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows({k: r.get(k, "") for k in FRAME_FIELDS} for r in rows)
    with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as f:
        f.write(buf.getvalue().encode("utf-8"))      # no name, no timestamp: same frame -> same bytes


def read_frame(path: Path) -> list[dict]:
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["stars"] = int(r.get("stars") or 0)
        r["size_kb"] = int(r.get("size_kb") or 0)
        r["fork"] = str(r.get("fork")).lower() == "true"
        r["archived"] = str(r.get("archived")).lower() == "true"
    return rows


# ------------------------------------------------------------------------------------------ sample

def rank_key(seed: int, full_name: str) -> str:
    return hashlib.sha256(f"{seed}:{full_name.lower()}".encode()).hexdigest()


def eligibility(r: dict, pushed_since: str, max_size_kb: int) -> str:
    """'' if eligible, else the reason."""
    if r["full_name"].lower() in EXCLUDE:
        return "excluded"
    if r["fork"]:
        return "fork"
    if not r["pushed_at"] or r["pushed_at"][:10] < pushed_since:
        return "pushed_before_kicad6"
    if r["size_kb"] > max_size_kb:
        return "too_large"
    return ""


def allocate(counts: dict, n: int) -> dict:
    """Proportional allocation of n over strata (largest remainder), capped at the stratum size."""
    total = sum(counts.values())
    if total == 0 or n <= 0:
        return {k: 0 for k in counts}
    n = min(n, total)
    exact = {k: n * c / total for k, c in counts.items()}
    alloc = {k: min(counts[k], int(math.floor(v))) for k, v in exact.items()}
    rest = n - sum(alloc.values())
    for k in sorted(counts, key=lambda k: (-(exact[k] - math.floor(exact[k])), str(k))):
        if rest <= 0:
            break
        if alloc[k] < counts[k]:
            alloc[k] += 1
            rest -= 1
    return alloc


def draw_sample(frame: list[dict], target: int, oversample: float, seed: int, pushed_since: str,
                max_size_kb: int, recent_from: str | None = None, recent_target: int = 0,
                recent_oversample: float | None = None) -> tuple[list[dict], dict]:
    """Main group (created before recent_from): target x oversample candidates, allocated over creation
    years in proportion to the eligible repositories. Recent group (created on or after recent_from):
    its own stratum of recent_target x recent_oversample candidates."""
    reasons = Counter()
    strata: dict[int, list[dict]] = {}
    recent: list[dict] = []
    for r in frame:
        why = eligibility(r, pushed_since, max_size_kb)
        if why:
            reasons[why] += 1
            continue
        if recent_from and r["created_at"][:10] >= recent_from:
            recent.append(r)
        else:
            strata.setdefault(int(r["created_at"][:4]), []).append(r)
    n = int(round(target * oversample))
    alloc = allocate({y: len(v) for y, v in strata.items()}, n)
    sample = []
    for y in sorted(strata):
        ranked = sorted(strata[y], key=lambda r: rank_key(seed, r["full_name"]))
        for i, r in enumerate(ranked[:alloc[y]]):
            sample.append(dict(r, created_year=y, group="main", stratum_rank=i + 1))
    n_recent = min(len(recent), int(round(recent_target * (recent_oversample or oversample))))
    for i, r in enumerate(sorted(recent, key=lambda r: rank_key(seed, r["full_name"]))[:n_recent]):
        sample.append(dict(r, created_year=int(r["created_at"][:4]), group="recent", stratum_rank=i + 1))
    # order across strata by the same hash, so that array chunks get a random mix of years and sizes
    sample.sort(key=lambda r: rank_key(seed, r["full_name"]))
    for i, r in enumerate(sample):
        r["idx"] = i
    meta = {"candidates": len(sample), "eligible": sum(len(v) for v in strata.values()) + len(recent),
            "ineligible": dict(reasons),
            "per_year": {str(y): {"eligible": len(strata[y]), "sampled": alloc[y]} for y in sorted(strata)},
            "main": {"created_before": recent_from, "eligible": sum(len(v) for v in strata.values()),
                     "sampled": sum(alloc.values()), "target_usable": target, "oversample": oversample},
            "recent": {"created_from": recent_from, "eligible": len(recent), "sampled": n_recent,
                       "target_usable": recent_target, "oversample": recent_oversample or oversample,
                       "label": "may include AI-generated designs"} if recent_from else None}
    return sample, meta


def write_sample(rows: list[dict], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SAMPLE_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in SAMPLE_FIELDS} for r in rows)


def read_sample(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["idx"] = int(r["idx"])
    return rows


# ------------------------------------------------------------------------------------------ main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(HERE))
    ap.add_argument("--frame", help="reuse a saved frame (frame.csv.gz) instead of querying GitHub")
    ap.add_argument("--queries", default=",".join(DEFAULT_QUERIES), help=f"comma-separated subset of {list(QUERIES)}")
    ap.add_argument("--start", default="2008-01-01", help="earliest creation date (GitHub opened in 2008)")
    ap.add_argument("--end", default=date.today().isoformat(), help="latest creation date")
    ap.add_argument("--target", type=int, default=DEFAULT_TARGET,
                    help="usable repositories wanted from before --recent-from (the human baseline)")
    ap.add_argument("--oversample", type=float, default=DEFAULT_OVERSAMPLE,
                    help="candidates drawn = target x oversample (many repositories hold only KiCad 5 files)")
    ap.add_argument("--recent-from", default=DEFAULT_RECENT_FROM,
                    help="repositories created on or after this date form a separate stratum ('' = none)")
    ap.add_argument("--recent-target", type=int, default=DEFAULT_RECENT_TARGET)
    ap.add_argument("--recent-oversample", type=float, default=DEFAULT_RECENT_OVERSAMPLE)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--max-size-kb", type=int, default=DEFAULT_MAX_SIZE_KB)
    ap.add_argument("--pushed-since", default=DEFAULT_PUSHED_SINCE)
    ap.add_argument("--max-requests", type=int, default=0, help="stop after this many API requests (tests)")
    a = ap.parse_args(argv)

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = [q.strip() for q in a.queries.split(",") if q.strip()]
    for q in names:
        if q not in QUERIES:
            ap.error(f"unknown query {q}")
    query_stats: dict = {}
    t0 = time.time()
    if a.frame:
        frame = read_frame(Path(a.frame))
        prev = out / "selection_meta.json"
        if prev.is_file():
            old = json.loads(prev.read_text())
            query_stats = old.get("frame", {}).get("queries", {})
            frame_info = {k: old.get("frame", {}).get(k) for k in ("retrieved_at", "created_range", "token_used",
                                                                   "requests", "minutes")}
        else:
            frame_info = {"retrieved_at": None, "created_range": None, "token_used": None}
        frame_info["source"] = f"GitHub REST repository search, redrawn from {Path(a.frame).name}"
    else:
        token = os.environ.get("GITHUB_TOKEN") or None
        client = GitHubSearch(token=token, max_requests=a.max_requests)
        print(f"GitHub repository search, {'with' if token else 'without'} token, "
              f"{client.min_interval:.1f} s between requests", file=sys.stderr)
        frame, query_stats = build_frame(names, date.fromisoformat(a.start), date.fromisoformat(a.end), client)
        write_frame(frame, out / "frame.csv.gz")
        frame_info = {"retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "created_range": [a.start, a.end], "token_used": bool(token),
                      "requests": client.requests, "minutes": round((time.time() - t0) / 60, 1),
                      "source": "GitHub REST repository search"}
    sample, smeta = draw_sample(frame, a.target, a.oversample, a.seed, a.pushed_since, a.max_size_kb,
                                a.recent_from or None, a.recent_target, a.recent_oversample)
    write_sample(sample, out / "sample.csv")
    meta = {
        "what": "frame and sample of GitHub repositories for the human-design readability baseline",
        "frame": dict(frame_info, size=len(frame), queries=query_stats,
                      query_strings={k: QUERIES[k] + " fork:false created:<window>" for k in names},
                      by_query=dict(Counter(q for r in frame for q in r["queries"].split("+"))),
                      by_created_year=dict(sorted(Counter(r["created_at"][:4] for r in frame).items()))),
        "sample": dict(smeta, target_usable=a.target, oversample=a.oversample, seed=a.seed,
                       recent_from=a.recent_from or None,
                       rank="sha256(f'{seed}:{full_name.lower()}') ascending within each stratum",
                       allocation="main group: proportional to eligible repositories per creation year (largest "
                                  "remainder); recent group (created on or after recent_from): one separate stratum",
                       eligibility={"forks": "excluded", "pushed_since": a.pushed_since,
                                    "max_size_kb": a.max_size_kb, "excluded_repos": sorted(EXCLUDE)}),
        "note": "A sample of public GitHub repositories found by repository search; not all KiCad designs. "
                "Usability (KiCad 6+ project present) is decided at measurement time.",
    }
    (out / "selection_meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"frame {len(frame)} repositories, {smeta['eligible']} eligible, {len(sample)} candidates drawn "
          f"-> {out / 'sample.csv'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

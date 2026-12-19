"""Requirements phase (profile general-fine): SPEC.md turned into numbered, testable requirements.

The requirements file (default ``docs/00_requirements.md``) holds one Markdown table, or several with the same
columns, with at least these columns::

    | ID | SPEC | Requirement | Verification |
    |----|------|-------------|--------------|
    | R1 | 2.1, 3.1 | 3.3 V from a USB-C source that provides 5 V, also through a C-to-C cable | bench test A1: output present |
    | R2 | 5.1 | output 3.20-3.40 V at 0-500 mA, input 4.75-5.25 V | simulation (sim/load.cir) and bench test A2 |

The gate: every ID is numbered and unique; every row names SPEC numbers that exist in SPEC.md; every row says
how it will be verified (simulation, bench test or measurement, inspection, analysis or calculation, a gate
check, or a demonstration); and every **must** of SPEC.md is covered by at least one row. A **should** that no
row covers is reported as a warning. Whether a requirement is worded well is the reviewer's judgement.

The helpers (SPEC numbers and levels, Markdown tables, requirement numbers in a ``req`` text) are shared with
the simulation gate (``sim_spec.py``)."""
from __future__ import annotations

import re

from . import register

DOTTED = r"\d+(?:\.\d+)+"
_LINE = re.compile(r"^\s*(?:\|\s*|[-*+]\s+)?(?:\*\*|__)?(\d+(?:\.\d+)*)\.?(?:\*\*|__)?(?=[\s|:)\-–]|$)(.*)$")
_LEVEL = re.compile(r"\b(must|should)\b", re.I)
# words of the verification column that name a method (each matched from the start of a word)
METHODS = {"simulation": ("sim", "sims", "simulat", "ngspice", "spice"),
           "bench test": ("bench", "measur", "test", "oscilloscope", "scope", "multimeter", "meter"),
           "inspection": ("inspect", "visual", "review", "caliper"),
           "analysis": ("analys", "calculat", "datasheet", "estimat", "budget", "derat"),
           "gate check": ("gate", "check", "drc", "erc", "agentic-pcb"),
           "demonstration": ("demonstrat", "demo")}
_WHOLE = ("sim", "sims", "demo", "erc", "drc", "meter", "scope")      # these only as whole words
COLUMNS = {"id": ("id", "req", "req id", "requirement id", "no", "#", "number"),
           "spec": ("spec", "spec ref", "spec refs", "spec no", "spec #", "spec number", "spec numbers", "source",
                    "spec requirement", "spec requirements", "spec.md"),
           "text": ("requirement", "requirements", "text", "description", "statement"),
           "verify": ("verification", "verified by", "verify", "how verified", "verification method", "method",
                      "how it is verified")}


def clean(cell: str) -> str:
    return re.sub(r"\*\*|__|`", "", str(cell or "")).strip()


def spec_requirements(text: str) -> dict[str, str | None]:
    """Numbered requirements of a SPEC.md -> {number: "must" | "should" | None}. A requirement is a line (or a table
    row) that starts with its number (``2.1 **must** ...``, ``| 5.1 **must** | ...``); its level is the first
    must/should after the number. A plain number without a level counts only when it has a dot (``1.1``)."""
    out: dict[str, str | None] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        m = _LINE.match(line)
        if not m:
            continue
        num, rest = m.group(1), m.group(2)
        lv = _LEVEL.search(rest)
        level = lv.group(1).lower() if lv else None
        if "." not in num and level is None:
            continue
        if num not in out or (out[num] is None and level):
            out[num] = level
    return out


def split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def md_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """Markdown tables of a text: [(header cells, rows of cells)]; a table needs its separator line."""
    blocks, cur = [], []
    for line in text.splitlines() + [""]:
        if line.strip().startswith("|"):
            cur.append(line)
        else:
            if len(cur) >= 2:
                blocks.append(cur)
            cur = []
    out = []
    for b in blocks:
        if not re.fullmatch(r"\s*\|?[\s|:\-]+\|?\s*", b[1]) or "-" not in b[1]:
            continue
        out.append((split_row(b[0]), [split_row(r) for r in b[2:]]))
    return out


def columns(header: list[str], wanted: dict) -> dict[str, int]:
    """{key: column index} for the header cells that match one of the names of each key."""
    norm = [re.sub(r"[^a-z0-9#.]+", " ", clean(h).lower()).strip() for h in header]
    out = {}
    for key, names in wanted.items():
        for i, h in enumerate(norm):
            if h in names and i not in out.values():
                out[key] = i
                break
    return out


def numbers_in(cell: str) -> list[str]:
    """SPEC numbers named in a cell: 5.1, 2.1-2.3 is not expanded, plain integers count (a whole section)."""
    return re.findall(r"(?<![\d.])\d+(?:\.\d+)*(?![\d.])", clean(cell).replace("§", " "))


def req_numbers(req: str) -> list[str]:
    """Requirement numbers at the start of a ``req`` text of a limits file: '5.2 (SPEC limit 30 mV)' -> ['5.2'],
    '4.2, 3.2: ...' -> ['4.2', '3.2'], 'study of ...' -> []. Numbers later in the text are values, not requirements."""
    m = re.match(rf"\s*(?:SPEC\s*)?((?:{DOTTED})(?:\s*(?:,|;|/|&|and)\s*(?:SPEC\s*)?{DOTTED})*)", str(req or ""), re.I)
    return re.findall(DOTTED, m.group(1)) if m else []


def methods_named(cell: str) -> list[str]:
    low = clean(cell).lower()

    def has(w: str) -> bool:
        return re.search(r"(?<![a-z0-9])" + re.escape(w) + (r"(?![a-z0-9])" if w in _WHOLE else ""), low) is not None
    return [m for m, words in METHODS.items() if any(has(w) for w in words)]


def read_requirements(path) -> tuple[list[dict], str]:
    """Rows of the requirements file: [{id, spec, text, verify, numbers, methods}] and '' or why none were read."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as ex:
        return [], str(ex)
    rows = []
    for header, body in md_tables(text):
        col = columns(header, COLUMNS)
        if not {"id", "spec", "verify"} <= set(col):
            continue
        for r in body:
            cell = lambda k: clean(r[col[k]]) if k in col and col[k] < len(r) else ""   # noqa: E731
            if not any(c.strip() for c in r):
                continue
            rows.append({"id": cell("id"), "spec": cell("spec"), "text": cell("text"), "verify": cell("verify"),
                         "numbers": numbers_in(cell("spec")), "methods": methods_named(cell("verify"))})
    return rows, "" if rows else "no table with the columns ID, SPEC and Verification"


@register("requirements_trace")
def requirements_trace(ctx, file: str = "docs/00_requirements.md", spec: str = "SPEC.md",
                       min_text: int = 10):
    rel = ctx.fmt(file)
    p, sp = ctx.path(file), ctx.path(spec)
    if not ctx.check(p.is_file(), f"requirements file {rel} exists"):
        return
    if not ctx.check(sp.is_file(), f"{ctx.fmt(spec)} exists"):
        return
    reqs = spec_requirements(sp.read_text(encoding="utf-8", errors="replace"))
    musts = [n for n, lv in reqs.items() if lv == "must"]
    shoulds = [n for n, lv in reqs.items() if lv == "should"]
    if not ctx.check(bool(musts), "SPEC.md has numbered must requirements",
                     "" if musts else "no line of the form '2.1 **must** ...' or '| 5.1 **must** | ...' found"):
        return
    rows, why = read_requirements(p)
    if not ctx.check(bool(rows), f"{rel}: requirements table (columns ID, SPEC, Requirement, Verification)", why):
        return
    ids = [r["id"] for r in rows]
    bad = [i or "(empty)" for i in ids if not re.fullmatch(r"[A-Za-z][A-Za-z]*[-_.]?\d+(?:\.\d+)*[a-z]?", i)]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    ctx.check(not bad and not dup, f"{rel}: every requirement has a unique number (R1, REQ-01, ...)",
              "; ".join(([f"not numbered: {', '.join(bad[:10])}"] if bad else [])
                        + ([f"used twice: {', '.join(dup[:10])}"] if dup else [])))
    unknown = [f"{r['id']}: {', '.join(n for n in r['numbers'] if n not in reqs)}"
               for r in rows if any(n not in reqs for n in r["numbers"])]
    none = [r["id"] for r in rows if not r["numbers"]]
    ctx.check(not unknown and not none, f"{rel}: every requirement names SPEC numbers that exist in SPEC.md",
              "; ".join(([f"no SPEC number: {', '.join(none[:10])}"] if none else [])
                        + ([f"not in SPEC.md: {'; '.join(unknown[:10])}"] if unknown else [])))
    short = [r["id"] for r in rows if len(r["text"]) < min_text]
    ctx.check(not short, f"{rel}: every requirement is written out",
              f"no or very short text: {', '.join(short[:10])}" if short else "")
    unverified = [r["id"] for r in rows if not r["methods"]]
    ctx.check(not unverified, f"{rel}: every requirement says how it is verified (simulation, bench test, inspection, "
              "analysis, gate check or demonstration)",
              f"no method named: {', '.join(unverified[:15])}" if unverified else f"{len(rows)} requirements")

    def covered(n: str) -> bool:   # by its own number: a row that names section 5 does not cover 5.1 to 5.8
        return any(n in r["numbers"] for r in rows)
    open_musts = [n for n in musts if not covered(n)]
    ctx.check(not open_musts, "every must of SPEC.md maps to at least one requirement",
              f"not covered: {', '.join(open_musts)}" if open_musts else
              f"{len(musts)} musts covered by {len(rows)} requirements")
    open_shoulds = [n for n in shoulds if not covered(n)]
    if open_shoulds:
        ctx.warn("shoulds of SPEC.md without a requirement", ", ".join(open_shoulds))

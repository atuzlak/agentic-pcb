"""The gallery website: plain HTML and CSS, one small script for sorting. Built from entry folders.

Everything is relative, so the folder works under any address and from ``file://``. Nothing is loaded
from elsewhere. Every value from an entry is escaped; a value that was not recorded is shown as such.
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

from .. import __version__, tracking
from . import costs, markdown
from .entry import NOT_RECORDED, now

ASSETS = Path(__file__).resolve().parent / "assets"
MARKER = ".agentic-pcb-gallery"
DEFAULT_SITE = {
    "title": "agentic-pcb board gallery",
    "lead": "Boards designed by AI agents with agentic-pcb, a gated and recorded workflow.",
    "intro": "", "author": "", "home": "", "repository": "",
}
esc = html.escape
NR = f'<span class="nr">{NOT_RECORDED}</span>'
NA = '<span class="muted" title="not a notion of this workflow">–</span>'


# ------------------------------------------------------------------ formats

def amount(x) -> str:
    """A whole number stays whole (a figure that its source gives without cents), everything else has cents."""
    return f"{x:,}" if isinstance(x, int) else f"{x:,.2f}"


def usd(x) -> str:
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return NR
    return "USD 0.00" if x == 0 else "< USD 0.01" if x < 0.005 else f"USD {amount(x)}"


def money(x, cur) -> str:
    return f"{esc(str(cur or ''))} {amount(x)}".strip() if isinstance(x, (int, float)) and not isinstance(x, bool) else NR


def duration(s) -> str:
    if not isinstance(s, (int, float)):
        return NR
    if s < 90:
        return f"{s:.0f} s"
    if s < 2 * 3600:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h"


def compact(n) -> str:
    if not isinstance(n, (int, float)):
        return NR
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div * 10 or (unit == "M" and abs(n) >= div):
            return f"{n / div:.1f}{unit}"
    return f"{n:,.0f}"


def when(t) -> str:
    m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})", str(t or ""))
    return f"{m.group(1)} {m.group(2)}" if m else esc(str(t)) if t else ""


def val(x) -> str:
    return esc(str(x)) if x not in (None, "", [], {}) else NR


ICONS = {"good": "✓", "bad": "✗", "warn": "!", "open": "●", "idle": "○"}


def chip(kind: str, label: str, title: str = "") -> str:
    t = f' title="{esc(title)}"' if title else ""
    return (f'<span class="chip s-{kind}"{t}><span class="ico" aria-hidden="true">{ICONS[kind]}</span>'
            f'{esc(label)}</span>')


RESULT_KIND = {"PASS": "good", "FAIL": "bad", "CHECKS FAIL": "bad", "OPEN": "open"}
RESULT_LABEL = {"PASS": "PASS", "FAIL": "FAIL", "CHECKS FAIL": "gate failed", "OPEN": "open"}
PHASE_KIND = {"done": ("good", "done"), "active": ("open", "in progress"), "pending": ("idle", "not started"),
              "blocked": ("warn", "blocked")}


def stage_chip(e: dict) -> str:
    """The highest step of the status ladder that the board reached (rules: ``costs.ladder``)."""
    st = e["status"]
    stage = st.get("stage", "in progress")
    if stage == "in progress" and st.get("run") in ("paused", "blocked", "not started"):
        return chip("warn" if st["run"] != "not started" else "idle", st["run"])
    return chip("open" if stage == "in progress" else "good", stage)


def history_chips(p: dict, base: str = "") -> str:
    out = []
    for h in p.get("history") or []:
        label = RESULT_LABEL.get(h.get("result"), str(h.get("result")))
        if h.get("result") == "OPEN":
            label = str(h.get("summary") or "open")
        c = chip(RESULT_KIND.get(h.get("result"), "idle"), label,
                 f"attempt {h['attempt']}" if h.get("attempt") else "")
        if h.get("doc") and base is not None:
            c = f'<a href="{esc(base + _doc_href(h["doc"]))}" style="text-decoration:none">{c}</a>'
        out.append(c)
    return '<span class="arrow" aria-hidden="true"> → </span>'.join(out)


def _doc_href(file: str) -> str:
    return re.sub(r"\.md$", ".html", file)


def attempts_total(e: dict) -> tuple[int | None, bool, int]:
    """(attempts over all phases, whether a phase's number is unknown, failed attempts)."""
    return costs.attempts(e.get("phases") or [])


def attempts_text(e: dict) -> str:
    total, unknown, failed = attempts_total(e)
    if total is None:
        return "0" if e.get("workflow", {}).get("kind") == "agentic-pcb" else NR
    return ("at least " if unknown else "") + str(total)


def models_text(e: dict, sep: str = ", ") -> str:
    m = (e.get("method") or {}).get("models") or []
    return sep.join(f'<span class="nowrap">{esc(str(x))}</span>' for x in m) if m else NR


def api_cost(e: dict):
    return ((e.get("numbers") or {}).get("api_cost") or {}).get("usd")


def mfg(e: dict) -> dict:
    return (e.get("numbers") or {}).get("manufacturing") or {}


def unit_cost(e: dict) -> str:
    m = mfg(e)
    return money(m["per_unit"], m.get("currency")) if m.get("per_unit") is not None else not_yet(e)


def batch_cost(e: dict) -> tuple[str, float | None]:
    """What the batch cost or will cost: the invoice if the owner entered one, else the estimate."""
    m = mfg(e)
    if m.get("invoice"):
        i = m["invoice"]
        return money(i["total"], i["currency"]) + '<span class="sub">invoice</span>', i["total"]
    if m.get("total") is not None:
        return (money(m["total"], m.get("currency")) + f'<span class="sub">estimate, {esc(str(m.get("units")))} units</span>',
                m["total"])
    return not_yet(e), None


def total_cost(e: dict) -> tuple[str, float | None]:
    """Design cost plus manufacturing total, as text and as a number to sort by (None unless it is one sum)."""
    t = (e.get("cost_card") or {}).get("total") or {}
    parts = t.get("parts") or []
    if not parts:
        return not_yet(e), None
    if t.get("sum") is not None:
        return ("about " if t.get("approx") else "") + money(t["sum"], t["currency"]), t["sum"]
    if t.get("unbilled_design"):
        d, rest = parts[0], parts[1:]
        text = " + ".join(money(p["amount"], p["currency"]) for p in rest) if rest else not_yet(e)
        return text + f'<span class="sub">design not billed ({money(d["amount"], d["currency"])} at list prices)</span>', None
    text = " + ".join(money(p["amount"], p["currency"]) for p in parts)
    if t.get("missing"):
        text += f'<span class="sub">{esc(" and ".join(x.replace(" cost", "") for x in t["missing"]))} cost: not yet</span>'
    return text, None


def first_image(e: dict) -> dict | None:
    order = {"photo": 0, "render_top": 1, "render_bottom": 2, "render": 3, "schematic": 4}
    imgs = [i for i in e.get("images") or [] if i.get("kind") in order]
    return min(imgs, key=lambda i: order[i["kind"]]) if imgs else None


def spec_line(e: dict) -> str:
    s, parts = e.get("spec") or {}, []
    if s.get("profile"):
        parts.append(f"profile {esc(str(s['profile']))}")
    if s.get("device"):
        level = f", level {esc(str(s['level']))}" if s.get("level") is not None else ""
        draft = f" ({esc(str(s['level_status']))})" if s.get("level_status") else ""
        parts.append(f"spec {esc(str(s['device']))}{level}{draft}")
    if s.get("variant"):
        parts.append(f"variant {esc(str(s['variant']))}")
    return " · ".join(parts)


# ------------------------------------------------------------------ page frame

def page(title: str, body: str, site: dict, depth: int, description: str = "") -> str:
    up = "../" * depth
    foot = []
    if site.get("author"):
        a = esc(site["author"])
        foot.append(f'<a href="{esc(site["home"])}">{a}</a>' if site.get("home") else a)
    if site.get("repository"):
        foot.append(f'<a href="{esc(site["repository"])}">agentic-pcb on GitHub</a>')
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description or site.get('lead', ''))}">
<link rel="stylesheet" href="{up}assets/style.css">
</head>
<body>
<div class="wrap">
{body}
<footer class="site-foot">
<p>{' · '.join(foot)}</p>
<p>Generated {esc(when(site.get('generated')))} from recorded run data with agentic-pcb {esc(__version__)}. \
Values that were not recorded are marked as such; nothing here is estimated by the generator.</p>
</footer>
</div>
<script src="{up}assets/gallery.js" defer></script>
</body>
</html>
"""


# ------------------------------------------------------------------ index

def card(e: dict, lazy: bool = False) -> str:
    href = f"boards/{esc(e['slug'])}/index.html"
    img = first_image(e)
    if img:
        size = f' width="{img["width"]}" height="{img["height"]}"' if img.get("width") and img.get("height") else ""
        shot = (f'<a class="shot" href="{href}"><img src="boards/{esc(e["slug"])}/{esc(img["file"])}" '
                f'alt="{esc(img.get("caption") or e["title"])}"{" loading=lazy" if lazy else ""}{size}></a>')
    else:
        shot = (f'<a class="shot" href="{href}" style="text-decoration:none"><span class="placeholder">'
                f'{esc(no_picture_text(e))}</span></a>')
    st = e["status"]
    note = f'<p class="small muted">{esc(st["note"])}</p>' if st.get("note") else ""
    design = (e.get("numbers") or {}).get("api_cost") or {}
    return f"""<article class="card">
{shot}
<div class="body">
<div class="chips"><span class="badge">{esc(e.get('category') or 'Other')}</span>\
<span class="badge">{esc(e['workflow']['label'])}</span></div>
<h3><a href="{href}">{esc(e['title'])}</a></h3>
<p>{esc(e.get('description') or '')}</p>
<div class="chips">{stage_chip(e)}<span class="small muted">{st['phases_done']} of {st['phases_total']} phases done</span></div>
{note}
<p class="small muted">{spec_line(e)}</p>
<div class="mini">
<div><span class="k">{'Design cost' if design.get('billed') is False else 'API cost'}</span><span class="v">{usd(api_cost(e))}</span></div>
<div><span class="k">Attempts</span><span class="v">{attempts_text(e)}</span></div>
<div><span class="k">Per unit</span><span class="v">{unit_cost(e)}</span></div>
</div>
</div>
</article>"""


def no_picture_text(e: dict) -> str:
    if e["workflow"]["kind"] == "agentic-pcb" and not e["status"]["complete"]:
        return "No picture yet: the schematic and board phases are not finished"
    return "No picture"


def not_yet(e: dict) -> str:
    """A value that a later phase of a run in progress will produce is 'not yet', not 'not recorded'."""
    if e["workflow"]["kind"] == "agentic-pcb" and not e["status"]["complete"]:
        return '<span class="nr">not yet</span>'
    return NR


def compare_table(entries: list[dict]) -> str:
    rows = []
    for e in entries:
        st = e["status"]
        run = e["workflow"]["kind"] == "agentic-pcb"
        total, unknown, failed = attempts_total(e)
        m = mfg(e)
        t = ((e.get("numbers") or {}).get("time") or {}).get("active_s")
        c = api_cost(e)
        design = (e.get("numbers") or {}).get("api_cost") or {}
        frac = st["phases_done"] / st["phases_total"] if st["phases_total"] else 0
        stage = st.get("stage", "in progress")
        order = costs.LADDER.index(stage) if stage in costs.LADDER else 0
        batch, batch_v = batch_cost(e)
        tot, tot_v = total_cost(e)
        sub = '<span class="sub">at list prices, not billed</span>' if design.get("billed") is False and c is not None else ""
        rows.append(f"""<tr>
<td data-v="{esc(e['title'])}"><a href="boards/{esc(e['slug'])}/index.html">{esc(e['title'])}</a>\
<span class="sub">{esc(e.get('category') or 'Other')} · {esc(e['workflow']['label'])}</span></td>
<td>{models_text(e, "<br>")}</td>
<td>{val((e.get('spec') or {}).get('variant')) if run or (e.get('spec') or {}).get('variant') else NA}</td>
<td data-v="{order + 0.99 * frac:.4f}">{stage_chip(e)}<span class="sub">{st['phases_done']} of {st['phases_total']} phases</span></td>
<td class="num" data-v="{'' if total is None else total}">{attempts_text(e)}<span class="sub">{failed} failed</span></td>
<td class="num" data-v="{'' if c is None else c}">{usd(c)}{sub}</td>
<td class="num" data-v="{'' if t is None else t}">{duration(t)}</td>
<td class="num" data-v="{'' if m.get('per_unit') is None else m['per_unit']}">{unit_cost(e)}</td>
<td class="num" data-v="{'' if batch_v is None else batch_v}">{batch}</td>
<td class="num" data-v="{'' if tot_v is None else tot_v}">{tot}</td>
</tr>""")
    head = [("Board", "text", ""), ("Models", "text", ""), ("Variant", "text", ""), ("Status", "num", ""),
            ("Attempts", "num", "num"), ("Design cost", "num", "num"), ("Active time", "num", "num"),
            ("Cost per unit", "num", "num"), ("Batch cost", "num", "num"), ("Total to first batch", "num", "num")]
    ths = "".join(f'<th scope="col" data-type="{t}"' + (f' class="{c}"' if c else "") + f">{h}</th>"
                  for h, t, c in head)
    return (f'<div class="table-wrap"><table data-sortable><thead><tr>{ths}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def index_page(entries: list[dict], site: dict) -> str:
    intro = f'<div class="intro">{markdown.render(site["intro"])}</div>' if site.get("intro") else ""
    cards = "\n".join(card(e, lazy=i >= 12) for i, e in enumerate(entries)) or '<p class="muted">No boards yet.</p>'
    body = f"""<header class="site-head">
<h1>{esc(site['title'])}</h1>
<p class="lead">{esc(site.get('lead', ''))}</p>
{intro}
</header>
<section aria-label="Boards">
<h2>Boards</h2>
<div class="cards">
{cards}
</div>
</section>
<section aria-label="Comparison">
<h2>Comparison</h2>
<p class="small muted">One row per board; the columns sort. Status is the highest step reached on the ladder \
in progress, designed, production-ready, ordered, built, measured. Attempts count every try of a phase, including \
tries that failed the gate checks or the review. Design cost is what the model calls of the run cost; active time \
is the sum of the gaps between recorded events that are shorter than 15 minutes. Cost per unit and batch cost are \
the project's own estimate, or the invoice where one was entered. Amounts in different currencies are shown side \
by side and never converted.</p>
{compare_table(entries)}
</section>"""
    return page(site["title"], body, site, 0)


# ------------------------------------------------------------------ detail

def tile(label: str, value: str, sub: str = "", nr: bool = False) -> str:
    cls = "v nr" if nr or value == NR or 'class="nr"' in value else "v"
    value = re.sub(r"</?span[^>]*>", "", value) if cls == "v nr" else value
    return (f'<div class="tile"><span class="k">{esc(label)}</span><span class="{cls}">{value}</span>'
            + (f'<span class="sub">{sub}</span>' if sub else "") + "</div>")


def meter_list(title: str, data: dict, fmt=usd) -> str:
    items = sorted(((k, v) for k, v in (data or {}).items() if isinstance(v, (int, float))),
                   key=lambda kv: -kv[1])
    if not items:
        return ""
    top = max(v for _, v in items) or 1
    rows = "".join(
        f'<tr><td class="name">{esc(str(k))}</td><td class="bar"><span class="bar-track">'
        f'<span class="bar-fill" style="width:{max(0.0, v / top * 100):.1f}%" title="{esc(str(k))}: '
        f'{esc(re.sub("<[^>]+>", "", fmt(v)))}"></span></span></td><td class="num">{fmt(v)}</td></tr>'
        for k, v in items)
    return f'<div class="panel"><h3>{esc(title)}</h3><table class="meter-list"><tbody>{rows}</tbody></table></div>'


def pictures(e: dict) -> str:
    figs = []
    kinds = {i.get("kind") for i in e.get("images") or []}
    run = e["workflow"]["kind"] == "agentic-pcb"
    status = {p["name"]: p["status"] for p in e.get("phases") or []}
    for n, i in enumerate(e.get("images") or []):
        kind = str(i.get("kind") or "")
        cls = "sheet" if kind == "schematic" else "wide" if kind == "figure" else ""
        size = f' width="{i["width"]}" height="{i["height"]}"' if i.get("width") and i.get("height") else ""
        cap = esc(i.get("caption") or "")
        phase = "schematic" if kind == "schematic" else "pcb" if kind.startswith("render_") else None
        if run and phase and status.get(phase) not in (None, "done"):
            cap += f' <span class="muted">(work in progress: the {phase} phase has not passed yet)</span>'
        figs.append(f'<figure class="{cls}"><a href="{esc(i["file"])}"><img src="{esc(i["file"])}" '
                    f'alt="{esc(i.get("caption") or "")}"{" loading=lazy" if n >= 12 else ""}{size}></a>'
                    f'<figcaption>{cap}</figcaption></figure>')
    if run:
        for kind, phase, what in (("schematic", "schematic", "Schematic pages"), ("render_top", "pcb", "Board renders")):
            if kind in kinds or phase not in status:
                continue
            why = {"pending": f"the {phase} phase has not started", "active": f"the {phase} phase is in progress",
                   "blocked": f"the {phase} phase is blocked"}.get(status[phase], "no picture was made")
            figs.append(f'<div class="placeholder">{what}: {esc(why)}</div>')
    notes = "".join(f"<li>{esc(n)}</li>" for n in e.get("notes") or [])
    return (f'<div class="shots">{"".join(figs)}</div>' if figs else '<p class="muted">No pictures.</p>') + \
        (f'<ul class="small muted">{notes}</ul>' if notes else "")


def phases_table(e: dict) -> str:
    rows, notes = [], []
    with_gates = e["workflow"]["kind"] == "agentic-pcb" or any(p.get("gates") or p.get("checks")
                                                               for p in e.get("phases") or [])
    for p in e.get("phases") or []:
        kind, label = PHASE_KIND.get(p["status"], ("idle", p["status"]))
        att = val(p.get("attempts")) if p.get("attempts") is not None else NR
        if isinstance(p.get("attempts"), int) and p.get("max_attempts"):
            att = f'{p["attempts"]} <span class="muted">of {esc(str(p["max_attempts"]))}</span>'
        ck = p.get("checks")
        gate = (f'{ck["passed"]} of {ck["total"]} checks pass' if ck else
                ('<span class="nr">not run yet</span>' if e["workflow"]["kind"] == "agentic-pcb" else NR))
        if ck and ck.get("failed"):
            gate += '<span class="sub">failing: ' + esc("; ".join(ck["failed"][:3])) + "</span>"
        gates = ", ".join(f"<code>{esc(g)}</code>" for g in p.get("gates") or []) or \
            (NR if e["workflow"]["kind"] != "agentic-pcb" else '<span class="muted">none</span>')
        done = f'<span class="sub">{esc(when(p["done_at"]))}</span>' if p.get("done_at") else ""
        rows.append(f"""<tr><td><strong>{esc(p['name'])}</strong>{done}</td>
<td>{chip(kind, label)}</td><td class="num">{att}</td>
<td>{history_chips(p) or '<span class="muted">no review yet</span>'}</td>"""
                    + (f"<td>{gate}</td><td>{gates}</td>" if with_gates else "") + "</tr>")
        for h in p.get("history") or []:
            if h.get("result") == "OPEN":
                continue
            f = h.get("findings") or {}
            counts = ", ".join(f"{n} {k}" for k, n in f.items())
            text = h.get("summary") or ""
            bits = [esc(text)] if text else []
            if counts:
                bits.append(f'<span class="muted">Findings: {esc(counts)}.</span>')
            if h.get("inferred"):
                bits.append('<span class="muted">Review not kept.</span>')
            if h.get("doc"):
                bits.append(f'<a href="{esc(_doc_href(h["doc"]))}">Full review</a>')
            if bits:
                a = f", attempt {h['attempt']}" if h.get("attempt") else ""
                notes.append(f'<li><span>{chip(RESULT_KIND.get(h.get("result"), "idle"), RESULT_LABEL.get(h.get("result"), ""))}'
                             f' <strong>{esc(p["name"])}</strong>{a}</span><span>{" ".join(bits)}</span></li>')
    out = (f'<div class="table-wrap"><table><thead><tr><th scope="col">Phase</th><th scope="col">Status</th>'
           f'<th scope="col" class="num">Attempts</th><th scope="col">Results, in order</th>'
           + ('<th scope="col">Gate, last run</th><th scope="col">Gate checks</th>' if with_gates else "")
           + f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
    if not with_gates:
        out += ('<p class="small muted" style="margin-top:10px">The gate checks of this workflow were scripts of the '
                'project itself; their runs were not recorded in a form this page can read.</p>')
    if e.get("phases_note"):
        out += f'<p class="small muted" style="margin-top:10px">{esc(e["phases_note"])}</p>'
    if notes:
        out += f'<h3 style="margin-top:20px">What the reviewer said</h3><ul class="notes">{"".join(notes)}</ul>'
    return out


def method(e: dict) -> str:
    m, wf, s = e.get("method") or {}, e["workflow"], e.get("spec") or {}
    harness = "; ".join(f'{esc(str(h.get("name")))}, version {val(h.get("version"))}' for h in m.get("harness") or []) or NR
    version = esc(wf["label"]) + (f' <span class="muted">(commit {esc(str(wf["commit"]))})</span>' if wf.get("commit") else "")
    if wf.get("note"):
        version += f'<br><span class="small muted">{esc(wf["note"])}</span>'
    budget = m.get("budget") or {}
    if isinstance(budget.get("usd_per_run"), (int, float)):
        cap = f'USD {budget["usd_per_run"]:g} per run' + (f', USD {budget["usd_per_month"]:g} per month'
                                                          if isinstance(budget.get("usd_per_month"), (int, float)) else "")
    else:
        cap = esc(str(budget["text"])) if budget.get("text") else NR
    hi = m.get("human_inputs")
    if hi:
        kinds = ", ".join(f"{n} {esc(str(k))}" for k, n in (hi.get("by_kind") or {}).items())
        human = f'{hi.get("total", 0)}' + (f' <span class="muted">({kinds})</span>' if kinds else "")
        if hi.get("note"):
            human += f'<br><span class="small muted">{esc(hi["note"])}</span>'
    else:
        human = NR
    rv = m.get("reviewer") or {}
    reviewer = ", ".join(f"{esc(str(k).replace('_', ' '))}: {esc(str(v))}" for k, v in rv.items())
    limits = s.get("limits") or {}
    lim = []
    c = limits.get("cost") or {}
    if c.get("hard_limit") is not None:
        lim.append(f'unit cost at most {esc(str(c.get("currency", "")))} {esc(str(c["hard_limit"]))} '
                   f'(target {esc(str(c.get("target")))}) at {esc(str(c.get("units")))} units')
    b = limits.get("board") or {}
    if b.get("copper_layers") is not None:
        lim.append(f'{esc(str(b["copper_layers"]))} copper layers')
    if b.get("max_outline_mm"):
        lim.append("outline at most " + " × ".join(esc(str(x)) for x in b["max_outline_mm"]) + " mm")
    if (limits.get("jlcpcb") or {}).get("max_extended") is not None:
        lim.append(f'at most {esc(str(limits["jlcpcb"]["max_extended"]))} Extended part types')
    if limits.get("text"):
        lim.append(esc(str(limits["text"])))
    kv = [("Workflow", version), ("Agent harness", harness)]
    if wf["kind"] == "agentic-pcb" or spec_line(e):          # profiles and variants are notions of agentic-pcb
        kv += [("Profile and spec", spec_line(e) or NR),
               ("Variant", (esc(str(s["variant"])) + (f' <span class="muted">({esc(str(s["variant_description"]))})</span>'
                                                      if s.get("variant_description") else "")) if s.get("variant") else NR)]
    kv += [("Limits of the spec", "; ".join(lim) or NR),
          ("Attempts allowed per phase", val(m.get("max_attempts"))),
          ("Budget cap", cap), ("Human inputs during the run", human)]
    if reviewer:
        kv.append(("Reviewer", reviewer))
    if m.get("prompt_fragments"):
        kv.append(("Prompt fragments", ", ".join(f"<code>{esc(str(x))}</code>" for x in m["prompt_fragments"])))
    if m.get("toolchain"):
        kv.append(("Tools", ", ".join(f'{esc(str(t.get("name")))} {esc(str(t.get("version") or ""))}'.strip()
                                      for t in m["toolchain"])))
    if m.get("source"):
        kv.append(("Source of these facts", esc(str(m["source"]))))
    dl = '<dl class="kv">' + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in kv) + "</dl>"
    roles = ""
    if m.get("roles"):
        run = wf["kind"] == "agentic-pcb"
        rows = "".join(
            f'<tr><td>{esc(str(r.get("role")))}' + (f'<span class="sub">{esc(str(r["note"]))}</span>' if r.get("note") else "")
            + f'</td><td>{val(r.get("agent"))}</td><td>{val(r.get("model"))}</td><td>{val(r.get("effort"))}</td>'
            + (f'<td>{", ".join(esc(str(x)) for x in r.get("models_billed") or []) or "<span class=muted>no session yet</span>"}</td>'
               f'<td class="num">{r.get("sessions") or 0}</td><td class="num">{usd(r.get("cost_usd")) if r.get("sessions") else "–"}</td>'
               if run else "") + "</tr>" for r in m["roles"])
        extra = ('<th scope="col">Models billed</th><th scope="col" class="num">Sessions</th>'
                 '<th scope="col" class="num">API cost</th>') if run else ""
        roles = (f'<h3 style="margin-top:20px">Model and effort per role</h3><div class="table-wrap"><table><thead><tr>'
                 f'<th scope="col">Role</th><th scope="col">Agent</th><th scope="col">Model</th>'
                 f'<th scope="col">Effort</th>{extra}</tr></thead><tbody>{rows}</tbody></table></div>')
    return f'<div class="panel">{dl}</div>{roles}'


def numbers(e: dict) -> str:
    n = e.get("numbers") or {}
    t, tok = n.get("time") or {}, n.get("tokens") or {}
    blocks = [meter_list("Tokens by model", tok.get("by_model"), fmt=compact)]
    kv = [("Time inside agent sessions", duration(t.get("session_s")))]
    if tok:
        cls = tok.get("by_class") or {}
        detail = ", ".join(f"{esc(k.replace('_', ' '))} {compact(v)}" for k, v in cls.items())
        kv.append(("Tokens", compact(tok.get("total")) + (f' <span class="muted">({detail})</span>' if detail else "")
                   + (f'<br><span class="small muted">{esc(str(tok["note"]))}</span>' if tok.get("note") else "")))
    else:
        kv.append(("Tokens", NR))
    if n.get("check_runs") is not None:
        kv.append(("Gate runs", f'{n["check_runs"]} <span class="muted">({n.get("failed_check_runs") or 0} with a failing check)</span>'))
    if n.get("budget_pauses"):
        kv.append(("Pauses at the budget cap", str(n["budget_pauses"])))
    if n.get("source"):
        kv.append(("Source of these numbers", esc(str(n["source"]))))
    checks = []
    for p in e.get("phases") or []:
        for k in p.get("key_checks") or []:
            checks.append(f'<tr><td>{esc(p["name"])}</td><td>{esc(k["check"])}</td><td>{esc(k["name"])}</td>'
                          f'<td>{chip("good" if k["ok"] else "bad", "pass" if k["ok"] else "fail")}</td>'
                          f'<td>{esc(k.get("detail") or "")}</td></tr>')
        if p.get("readability_score") is not None:
            checks.append(f'<tr><td>{esc(p["name"])}</td><td>Schematic readability</td><td>score</td><td></td>'
                          f'<td>{esc(str(p["readability_score"]))} of 100</td></tr>')
    out = '<div class="panel"><dl class="kv">' + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in kv) + "</dl></div>"
    blocks = [b for b in blocks if b]
    if blocks:
        out += f'<div class="cols" style="margin-top:16px">{"".join(blocks)}</div>'
    if checks:
        out += ('<h3 style="margin-top:20px">Check results (last gate run of each phase)</h3><div class="table-wrap"><table>'
                '<thead><tr><th scope="col">Phase</th><th scope="col">Check</th><th scope="col">What</th>'
                f'<th scope="col">Result</th><th scope="col">Detail</th></tr></thead><tbody>{"".join(checks)}</tbody></table></div>')
    elif e["workflow"]["kind"] == "agentic-pcb":
        out += '<p class="small muted" style="margin-top:12px">ERC, DRC and the readability score appear here when the schematic and board phases have run their gates.</p>'
    return out


def ladder_html(e: dict) -> str:
    st = e["status"]
    lad = st.get("ladder") or {}
    items, ready = [], None
    for step in lad.get("steps") or []:
        cur = step["name"] == lad.get("step")
        name = step["name"]
        if name == "in progress":
            kind, name = ("open", "in progress") if cur else ("good", "started")
        else:
            kind = "good" if step["reached"] else "idle"
        if step["name"] == "production-ready":
            ready = step
        date = f'<span class="sub">{esc(str(step["date"]))}</span>' if step.get("date") else ""
        items.append(f'<li{" class=cur" if cur else ""} title="{esc(step.get("rule") or "")}">{chip(kind, name)}{date}</li>')
    design = next((s_["rule"] for s_ in lad.get("steps") or [] if s_["name"] == "designed"), "")
    rules = [f"<strong>Designed:</strong> {esc(design)}."] if design else []
    if ready:
        rules.append(f'<strong>Production-ready:</strong> {esc(ready["rule"])}. '
                     + ("Reached; " if ready["reached"] else "Not reached: ") + esc(ready.get("detail") or "") + ".")
    rules.append("<strong>Ordered, built, measured:</strong> stated by the owner, with the date where one was given.")
    return (f'<ol class="ladder" aria-label="Status ladder">{"".join(items)}</ol>'
            f'<p class="small muted">{" ".join(rules)}</p>')


def _panel(title: str, kv: list, notes: list) -> str:
    return (f'<div class="panel"><h3>{esc(title)}</h3><dl class="kv">'
            + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in kv) + "</dl>"
            + "".join(f'<p class="small muted note">{esc(str(x))}</p>' for x in notes if x) + "</div>")


def cost_card_html(e: dict) -> str:
    """The cost card: status ladder, design cost, manufacturing cost, total to the first working batch."""
    c = e.get("cost_card") or costs.cost_card(e)
    d, m, tot = c["design"], c.get("manufacturing") or {}, c["total"]
    n = e.get("numbers") or {}
    t, sess = n.get("time") or {}, d.get("sessions") or {}
    run = e["workflow"]["kind"] == "agentic-pcb"
    muted = lambda x: f' <span class="muted">{esc(str(x))}</span>'  # noqa: E731

    # design cost
    billed = d.get("billed") is not False
    kv = [("API cost" if billed else "At API list prices", usd(d.get("api_usd")) + ("" if billed else muted("not billed")))]
    if d.get("failed_attempts_usd") is not None:
        kv.append(("in attempts that failed", usd(d["failed_attempts_usd"]) if d.get("failed_attempts") else "USD 0.00"))
    elif not run:
        kv.append(("in attempts that failed", NR))
    kv.append(("Sessions", (f'{sess["total"]}' + (muted(f'{sess["failed"]} with an error') if sess.get("failed") else ""))
               if sess.get("total") is not None else NR))
    kv.append(("Attempts", NR if d.get("attempts") is None and not run else
               ("at least " if d.get("attempts_at_least") else "") + f'{d.get("attempts") or 0}'
               + muted(f'{d.get("failed_attempts") or 0} failed')))
    kv.append(("Wall time", duration(t.get("wall_s")) if t.get("wall_s") is not None else
               (esc(str(t["wall_text"])) if t.get("wall_text") else NR)))
    kv.append(("Active time", duration(t.get("active_s"))))
    kv.append(("Human inputs", str(d["human_inputs"]) if d.get("human_inputs") is not None else NR))
    design = _panel("Design cost", kv, [d.get("note"), t.get("note"),
                                        "Failed attempts are tries of a phase that did not pass the gate checks or "
                                        "the review; their cost is part of the total." if run else "",
                                        f'Source: {d["source"]}.' if d.get("source") else ""])

    # manufacturing cost
    kv, notes = [], []
    if m.get("per_unit") is not None or m.get("total") is not None:
        cur = m.get("currency")
        kv.append(("Per unit", money(m.get("per_unit"), cur) + muted("estimate")))
        kv.append((f'Total, {esc(str(m.get("units")))} units', money(m.get("total"), cur) + muted("estimate")))
        for b in m.get("quantity_breaks") or []:
            kv.append((f'At {esc(str(b["units"]))} units', " · ".join(x for x in (
                money(b["per_unit"], cur) + " per unit" if b.get("per_unit") is not None else "",
                money(b["total"], cur) + " total" if b.get("total") is not None else "") if x)))
        notes += [m.get("note"), f'Estimate: {m["source"]}, written by the project.']
    else:
        kv += [("Per unit", not_yet(e)), ("Total", not_yet(e))]
        if run and not e["status"]["complete"]:
            notes.append("The project writes its cost estimate (docs/cost_summary.json) in the docs phase.")
    inv = m.get("invoice")
    if inv:
        kv.append(("Invoice", money(inv["total"], inv["currency"])
                   + (muted(f'on {inv["date"]}') if inv.get("date") else "")
                   + (muted(f'for {inv["units"]} units') if inv.get("units") else "")))
        notes += [f'Invoice: {inv["note"]}' if inv.get("note") else "",
                  f'Source of the invoice figure: {inv["source"]}.' if inv.get("source") else ""]
    else:
        kv.append(("Invoice", '<span class="nr">none entered</span>'))
    manufacturing = _panel("Manufacturing cost", kv, notes)

    # total
    kv = [(esc(p_["what"]), money(p_["amount"], p_["currency"])) for p_ in tot["parts"]]
    if tot.get("sum") is not None:
        kv.append(("<strong>Total</strong>", f'<strong>{"about " if tot.get("approx") else ""}'
                                             f'{money(tot["sum"], tot["currency"])}</strong>'))
    kv += [(esc(miss), not_yet(e)) for miss in tot.get("missing") or []]
    total = _panel("Total to first working batch", kv,
                   [tot["note"].capitalize() + "." if tot.get("note") else "",
                    "Design cost plus manufacturing total (the invoice where one was entered, else the estimate), "
                    "each as recorded."])

    api = n.get("api_cost") or {}
    cur = m.get("currency")
    blocks = [meter_list("Design cost by role", api.get("by_role")), meter_list("Design cost by model", api.get("by_model")),
              meter_list("Design cost by phase, failed attempts included", api.get("by_phase"))]
    blocks = "".join(b for b in blocks if b)
    items = meter_list(f"Manufacturing estimate by item, in {cur} (names as in the project's cost summary)",
                       {str(k).replace("_", " "): v for k, v in (m.get("items") or {}).items()}, fmt=amount)
    return (ladder_html(e) + f'<div class="cols" style="margin-top:16px">{design}{manufacturing}{total}</div>'
            + (f'<div class="cols" style="margin-top:16px">{blocks}</div>' if blocks else "")
            + (f'<div style="margin-top:16px">{items}</div>' if items else ""))


def facts(e: dict) -> str:
    groups: dict[str, list] = {}
    for f in e.get("facts") or []:
        if isinstance(f, dict) and f.get("label"):
            groups.setdefault(str(f.get("group") or "Facts"), []).append(f)
    out = []
    for g, items in groups.items():
        rows = "".join(f'<tr><td>{esc(str(f["label"]))}</td><td>{esc(str(f.get("value", "")))}</td>'
                       f'<td class="small muted">{esc(str(f.get("source") or ""))}</td></tr>' for f in items)
        out.append(f'<h3 style="margin-top:20px">{esc(g)}</h3><div class="table-wrap"><table><thead><tr>'
                   f'<th scope="col">Quantity</th><th scope="col">Value</th><th scope="col">Source</th></tr></thead>'
                   f'<tbody>{rows}</tbody></table></div>')
    return "".join(out)


def links(e: dict) -> str:
    items = [f'<li><a href="{esc(_doc_href(d["file"]))}">{esc(d["title"])}</a></li>' for d in e.get("docs") or []]
    items += [f'<li><a href="{esc(l["url"])}" rel="noopener">{esc(l["label"])}</a></li>' for l in e.get("links") or []]
    items.append('<li><a href="entry.json">The data behind this page (JSON)</a></li>')
    return f'<ul class="links">{"".join(items)}</ul>'


def detail_page(e: dict, site: dict) -> str:
    st, n = e["status"], e.get("numbers") or {}
    total, unknown, failed = attempts_total(e)
    t, m = n.get("time") or {}, mfg(e)
    hi = (e.get("method") or {}).get("human_inputs")
    cost = n.get("api_cost") or {}
    tiles = [
        tile("Phases done", f'{st["phases_done"]} of {st["phases_total"]}',
             f'<span class="bar-track" style="background:var(--track);border-radius:4px;margin-top:4px">'
             f'<span class="bar-fill" style="border-radius:4px;min-width:0;width:{(st["phases_done"] / st["phases_total"] * 100) if st["phases_total"] else 0:.0f}%">'
             f'</span></span>'),
        tile("Attempts", attempts_text(e), f"{failed} failed the gate or the review"),
        tile("Design cost", usd(cost.get("usd")), "API cost" + (" so far" if st.get("run") == "in progress" else "")
             if cost.get("billed", True) else "at API list prices, not billed"),
        tile("Active time", duration(t.get("active_s")), "gaps under 15 min between events" if t.get("active_s") is not None else ""),
        tile("Cost per unit", unit_cost(e), f'estimate at {esc(str(m["units"]))} units' if m.get("units") else ""),
        tile("Human inputs", str(hi["total"]) if hi and hi.get("total") is not None else NR, "during the run"),
    ]
    note = f'<p class="small muted">{esc(st["note"])}</p>' if st.get("note") else ""
    extra = f'<p class="small muted">{esc(e["note"])}</p>' if e.get("note") else ""
    run = e.get("run") or {}
    stamp = (f'<p class="small muted">Run {esc(str(run["id"]))}, started {esc(when(run.get("started")))}, last recorded '
             f'event {esc(when(run.get("last_event")))}.</p>') if run.get("id") else ""
    fact_html = facts(e)
    body = f"""<nav class="crumb"><a href="../../index.html">← {esc(site['title'])}</a></nav>
<header class="board-head">
<p class="eyebrow">{esc(e.get('category') or 'Other')} · {esc(e['workflow']['label'])}</p>
<h1>{esc(e['title'])}</h1>
<p class="lead">{esc(e.get('description') or '')}</p>
<div class="chips">{stage_chip(e)}<span class="small muted">{st['phases_done']} of {st['phases_total']} phases done</span></div>
{note}{extra}{stamp}
</header>
<section aria-label="Key numbers"><div class="tiles">{''.join(tiles)}</div></section>
<section id="costs"><h2>Cost card</h2>{cost_card_html(e)}</section>
<section id="pictures"><h2>Pictures</h2>{pictures(e)}</section>
<section id="phases"><h2>Phases, gates and reviews</h2>{phases_table(e)}</section>
<section id="method"><h2>Method</h2>{method(e)}</section>
<section id="numbers"><h2>Tokens and checks</h2>{numbers(e)}</section>
{f'<section id="facts"><h2>Results and stated facts</h2>{fact_html}</section>' if fact_html else ''}
<section id="links"><h2>Specification, reviews and files</h2>{links(e)}</section>"""
    return page(f"{e['title']} · {site['title']}", body, site, 2, e.get("description") or "")


def doc_page(e: dict, d: dict, text: str, site: dict) -> str:
    body = f"""<nav class="crumb"><a href="../../../index.html">← {esc(site['title'])}</a> · \
<a href="../index.html">{esc(e['title'])}</a></nav>
<header class="board-head"><h1>{esc(d['title'])}</h1>
<p class="small muted">Copy of a file of the design project, as it was when this page was generated.</p></header>
<section><div class="doc">{markdown.render(text)}</div></section>"""
    return page(f"{d['title']} · {e['title']}", body, site, 3)


# ------------------------------------------------------------------ build

class SiteError(ValueError):
    pass


def build_site(entries: list[tuple[dict, Path]], out: Path, site: dict | None = None, force: bool = False) -> dict:
    """Write the site from (entry, entry folder) pairs. Returns counts and the size of the output."""
    site = {**DEFAULT_SITE, **{k: v for k, v in (site or {}).items() if v is not None}}
    site.setdefault("generated", now())
    out = Path(out)
    if out.exists() and any(out.iterdir()) and not (out / MARKER).is_file() and not force:
        raise SiteError(f"{out} is not empty and was not made by `agentic-pcb gallery build` (use --force)")
    out.mkdir(parents=True, exist_ok=True)
    (out / MARKER).write_text("made by `agentic-pcb gallery build`; rebuilt from scratch on every build\n")
    for old in ("boards", "assets"):
        shutil.rmtree(out / old, ignore_errors=True)
    shutil.copytree(ASSETS, out / "assets")
    listed = [e for e, _ in entries]
    for e, folder in entries:
        dst = out / "boards" / e["slug"]
        (dst / "img").mkdir(parents=True, exist_ok=True)
        for i in e.get("images") or []:
            src = folder / i["file"]
            if src.is_file() and re.fullmatch(r"img/[\w.\-]+", i["file"]):
                shutil.copy2(src, dst / i["file"])
        for d in e.get("docs") or []:
            src = folder / d["file"]
            if src.is_file() and re.fullmatch(r"docs/[\w.\-]+\.md", d["file"]):
                (dst / "docs").mkdir(exist_ok=True)
                (dst / _doc_href(d["file"])).write_text(doc_page(e, d, src.read_text(encoding="utf-8"), site),
                                                        encoding="utf-8")
        (dst / "entry.json").write_text(json.dumps(e, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        (dst / "index.html").write_text(detail_page(e, site), encoding="utf-8")
    (out / "index.html").write_text(index_page(listed, site), encoding="utf-8")
    files = [f for f in out.rglob("*") if f.is_file() and "_shots" not in f.parts]
    return {"boards": len(listed), "files": len(files), "bytes": sum(f.stat().st_size for f in files)}


def privacy_scan(out: Path) -> list[str]:
    """Text files of the site that still contain a private path, the user name or the host name."""
    tokens = [a for a, _ in tracking._private_tokens()]
    pats = [re.compile(r"/home/[A-Za-z0-9_.-]+"), re.compile(r"/Users/[A-Za-z0-9_.-]+"),
            re.compile(r"[A-Za-z]:\\\\?Users\\")]
    bad = []
    for f in sorted(out.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".html", ".json", ".svg", ".css", ".js", ".md", ".txt"):
            continue
        if "_shots" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        hits = [t for t in tokens if t in text] + [m.group(0) for p in pats for m in [p.search(text)] if m]
        if hits:
            bad.append(f"{f.relative_to(out)}: {', '.join(sorted(set(hits)))}")
    return bad

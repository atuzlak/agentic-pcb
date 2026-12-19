"""The gallery website: plain HTML and CSS, one small script. Built from entry folders.

* ``index.html``    the boards and nothing else: one render per board, each a link to its page
* ``boards/<slug>/`` the page of a board: the board, its name, one short list, one line of links
                     (``reviews.html`` and ``schematic.html`` beside it, the project's documents in ``docs/``)
* ``compare.html``  the sortable comparison table, ``about.html`` what the site is

No boxes, borders or panels anywhere: text and pictures stand on the page. The numbers that a page does not
show stay in the board's ``entry.json``, which the page links.

Everything is relative, so the folder works under any address and from ``file://``. Nothing is loaded
from elsewhere. Every value from an entry is escaped; a value that was not recorded is shown as such.
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

from .. import __version__
from . import boardfacts, bundle, costs, markdown
from .entry import NOT_RECORDED, now

ASSETS = Path(__file__).resolve().parent / "assets"
MARKER = ".agentic-pcb-gallery"
DEFAULT_SITE = {
    "title": "agentic-pcb",                 # the wordmark at the top of every page
    "lead": "Boards designed by AI agents with agentic-pcb, a gated and recorded workflow.",
    "intro": "", "author": "", "home": "", "repository": "", "submit": "",
}
HERO_KIND = "render_top"                         # the board itself, large at the top of its page
SITE_KINDS = (HERO_KIND, "cover", "schematic")    # the pictures the site uses; photos and figures are not shown
HERO_PX = 520                                     # on its own page: the longer side of the largest board ...
HERO_MIN_PX = 300                                 # ... and the least width of a small one
EAGER = 6                                         # pictures that load at once; the rest load when scrolled to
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


def when(t) -> str:
    m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})", str(t or ""))
    return f"{m.group(1)} {m.group(2)}" if m else esc(str(t)) if t else ""


def val(x) -> str:
    return esc(str(x)) if x not in (None, "", [], {}) else NR


ICONS = {"good": "✓", "bad": "✗", "warn": "!", "open": "●", "idle": "○"}


def mark(kind: str, label: str) -> str:
    """A status as an icon and a word (never colour alone), plain text without a frame."""
    return f'<span class="st s-{kind}"><span class="ico" aria-hidden="true">{ICONS[kind]}</span> {esc(label)}</span>'


def stage(e: dict) -> tuple[str, str]:
    """(kind, word) of the highest step of the status ladder that the board reached (rules: ``costs.ladder``)."""
    st = e["status"]
    step = st.get("stage", "in progress")
    if step == "in progress" and st.get("run") in ("paused", "blocked", "not started"):
        return ("warn" if st["run"] != "not started" else "idle"), st["run"]
    return ("open" if step == "in progress" else "good"), step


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


def cover_image(e: dict) -> dict | None:
    """The picture of a board on the index: its render (or the cover named in the registry). Photos and
    schematic pages are never used here, so that all boards look alike."""
    return next((i for i in e.get("images") or [] if i.get("kind") == "cover"), None)


def _size(i: dict) -> str:
    return f' width="{i["width"]}" height="{i["height"]}"' if i.get("width") and i.get("height") else ""


def page(title: str, body: str, site: dict, depth: int, description: str = "", cls: str = "") -> str:
    up = "../" * depth
    foot = [f'<a href="{up}about.html">About</a>', f'<a href="{up}compare.html">Compare</a>']
    if site.get("repository"):
        foot.append(f'<a href="{esc(site["repository"])}">GitHub</a>')
    if site.get("submit"):
        foot.append(f'<a href="{esc(site["submit"])}">Submit a board</a>')
    if site.get("author"):
        a = esc(site["author"])
        foot.append(f'<a href="{esc(site["home"])}">{a}</a>' if site.get("home") else a)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description or site.get('lead', ''))}">
<link rel="stylesheet" href="{up}assets/style.css">
</head>
<body{f' class="{cls}"' if cls else ''}>
<header class="top"><a class="wordmark" href="{up}index.html">{esc(site['title'])}</a></header>
<main class="wrap">
{body}
</main>
<footer class="foot">{' · '.join(foot)}</footer>
<script src="{up}assets/gallery.js" defer></script>
</body>
</html>
"""


# ------------------------------------------------------------------ index: the boards

def largest_mm(entries: list[dict]) -> float:
    """The longer side of the largest board picture of the site, in millimetres: what fills a cell of the
    index. All boards are drawn to this one scale."""
    return max((max((e.get("board") or {}).get("image_mm") or [0]) for e in entries), default=0)


def rel_size(e: dict, img: dict, top: float) -> tuple[float, float]:
    """(width, height) of a board picture as a part of the longer side of the largest board: its true relative
    size, so that a small board looks small beside a large one. A picture whose size in millimetres is not
    known (a cover given by hand, a board without an outline) counts as a largest board."""
    w, h = img.get("width") or 1, img.get("height") or 1
    mm = (e.get("board") or {}).get("image_mm")
    rendered = img.get("kind") == HERO_KIND or str(img.get("file") or "").rsplit("/", 1)[-1].startswith("cover.")
    if mm and top and rendered:
        return mm[0] / top, mm[1] / top
    return min(1.0, w / h), min(1.0, h / w)


def board_tile(e: dict, lazy: bool = False, top: float = 0) -> str:
    """One board on the index: its render at the scale of the page (the style sheet keeps a very small board
    wide enough to be seen), a link to its page. The name shows on hover and focus (always on touch screens).
    A board without a render yet is its name in light text where the board would be."""
    href = f"boards/{esc(e['slug'])}/index.html"
    name = esc(e["title"])
    img = cover_image(e)
    if not img:
        st = e["status"]
        why = st.get("stage", "in progress") + ": no board to show yet" if not st.get("complete") else "no render"
        return f'<a class="board empty" href="{href}" title="{esc(why)}"><span class="ghost">{name}</span></a>'
    width = rel_size(e, img, top)[0] * 100            # of the cell, which the largest board fills
    return (f'<a class="board" href="{href}"><span class="pic"><img src="boards/{esc(e["slug"])}/{esc(img["file"])}" '
            f'alt="{name}"{" loading=\"lazy\"" if lazy else ""}{_size(img)} style="width:{width:.1f}%"></span>'
            f'<span class="name">{name}</span></a>')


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
        step = st.get("stage", "in progress")
        order = costs.rank(step)
        batch, batch_v = batch_cost(e)
        tot, tot_v = total_cost(e)
        sub = '<span class="sub">at list prices, not billed</span>' if design.get("billed") is False and c is not None else ""
        rows.append(f"""<tr>
<td data-v="{esc(e['title'])}"><a href="boards/{esc(e['slug'])}/index.html">{esc(e['title'])}</a>\
<span class="sub">{esc(e.get('category') or 'Other')} · {esc(e['workflow']['label'])}</span></td>
<td>{models_text(e, "<br>")}</td>
<td>{val((e.get('spec') or {}).get('variant')) if run or (e.get('spec') or {}).get('variant') else NA}</td>
<td data-v="{order + 0.99 * frac:.4f}">{mark(*stage(e))}<span class="sub">{st['phases_done']} of {st['phases_total']} phases</span></td>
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
    entries = sorted(entries, key=lambda e: cover_image(e) is None)      # boards without a picture yet come last
    top = largest_mm(entries)
    tiles = "\n".join(board_tile(e, lazy=i >= EAGER, top=top) for i, e in enumerate(entries))
    body = f'<h1 class="sr">{esc(site["title"])}</h1>\n<div class="boards">\n{tiles}\n</div>' if entries else \
        '<p class="ghost">No boards yet.</p>'
    return page(site["title"], body, site, 0, cls="index")


def compare_page(entries: list[dict], site: dict) -> str:
    body = f"""<header class="board-head">
<h1>Compare</h1>
<p class="small muted">One row per board; the columns sort. Status is the highest step reached on the ladder \
in progress, designed, production-ready, ordered, built, measured (a project with a smaller scope ends at schematic \
done or layout done). Attempts count every try of a phase, including \
tries that failed the gate checks or the review. Design cost is what the model calls of the run cost; active time \
is the sum of the gaps between recorded events that are shorter than 15 minutes. Cost per unit and batch cost are \
the project's own estimate, or the invoice where one was entered. Amounts in different currencies are shown side \
by side and never converted.{' For a board submitted through GitHub these figures are reported by the submitter.'
                         if any(e.get('submission') for e in entries) else ''}</p>
</header>
<section aria-label="Comparison">
{compare_table(entries) if entries else '<p class="muted">No boards yet.</p>'}
</section>"""
    return page(f"Compare · {site['title']}", body, site, 0)


def about_page(entries: list[dict], site: dict) -> str:
    intro = f'<div class="intro">{markdown.render(site["intro"])}</div>' if site.get("intro") else ""
    body = f"""<header class="board-head">
<h1>About</h1>
<p class="lead">{esc(site.get('lead', ''))}</p>
</header>
{intro}
<p class="small muted">{len(entries)} board{'s' if len(entries) != 1 else ''}. Generated \
{esc(when(site.get('generated')))} from recorded run data with agentic-pcb {esc(__version__)}. Values that were not \
recorded are marked as such; nothing here is estimated by the generator.</p>"""
    return page(f"About · {site['title']}", body, site, 0)


# ------------------------------------------------------------------ the page of a board

def hero(e: dict, top: float = 0) -> str:
    """The board itself (top side) without a frame, at a moderate size: the largest board of the site
    HERO_PX on its longer side, a smaller board smaller by the same scale but at least HERO_MIN_PX wide, never
    wider than the page; a click enlarges. Without a board yet: one quiet line where it would be."""
    img = next((i for i in e.get("images") or [] if i.get("kind") == HERO_KIND), None)
    if not img:
        status = {p["name"]: p["status"] for p in e.get("phases") or []}
        layout = "routing" if "routing" in status else "pcb"          # general-fine: the board is routed in routing
        why = {"pending": f"the {layout} phase has not started", "active": f"the {layout} phase is in progress",
               "blocked": f"the {layout} phase is blocked"}.get(status.get(layout), "no render was made")
        return f'<section class="hero empty" aria-label="Board"><p class="ghost">No board to show yet: {esc(why)}</p></section>'
    width = max(HERO_MIN_PX, round(HERO_PX * rel_size(e, img, top)[0]))
    return (f'<section class="hero" aria-label="Board"><a href="{esc(img["file"])}" data-zoom aria-label="Enlarge the board">'
            f'<img src="{esc(img["file"])}" alt="{esc(e["title"])}, top side"{_size(img)} '
            f'style="width:{width}px"></a></section>')


def status_line(e: dict) -> str:
    st = e["status"]
    kind, word = stage(e)
    step = next((x for x in (st.get("ladder") or {}).get("steps") or [] if x["name"] == st.get("stage")), {})
    out = mark(kind, word)
    if step.get("date") and word == st.get("stage"):
        out += f", {esc(str(step['date']))}"
    if not st.get("complete") and st.get("phases_total"):
        out += f", {st['phases_done']} of {st['phases_total']} phases done"
    return out


def design_cost_line(e: dict) -> str:
    c = (e.get("numbers") or {}).get("api_cost") or {}
    if c.get("usd") is None:
        return not_yet(e)
    if c.get("billed") is False:
        return f"not billed; {'about ' if c.get('approx') else ''}{usd(c['usd'])} at API list prices"
    return f"{usd(c['usd'])} API cost" + (" so far" if e["status"].get("run") == "in progress" else "")


def manufacturing_line(e: dict) -> str:
    m, parts = mfg(e), []
    nowrap = lambda t: f'<span class="nowrap">{t}</span>'  # noqa: E731
    if m.get("per_unit") is not None:
        parts.append(nowrap(f"{money(m['per_unit'], m.get('currency'))} per unit"))
    if m.get("total") is not None:
        parts.append(nowrap(f"{money(m['total'], m.get('currency'))} for {esc(str(m.get('units')))} units"))
    text = ", ".join(parts) + (f" ({esc(str(m.get('kind') or 'estimate'))})" if parts else "")
    if m.get("invoice"):
        i = m["invoice"]
        text += ("; " if text else "") + nowrap(f"invoice {money(i['total'], i['currency'])}")
    if not text and costs.outside_scope(e):
        return '<span class="nr">not in the scope of this project</span>'
    return text or not_yet(e)


def time_line(e: dict) -> str:
    t = (e.get("numbers") or {}).get("time") or {}
    if t.get("active_s") is None:
        return not_yet(e)
    text = f"{duration(t['active_s'])} active"
    if t.get("wall_text"):
        text += f", over {esc(str(t['wall_text']))}"
    elif t.get("wall_s") is not None:
        text += f", {duration(t['wall_s'])} from first to last event"
    return text


def workflow_line(e: dict) -> str:
    text = esc(str(e["workflow"].get("label") or ""))
    variant = (e.get("spec") or {}).get("variant")
    return text + (f", variant {esc(str(variant))}" if variant else "")


def facts_list(e: dict) -> list[tuple[str, str]]:
    """The short list of how the board was made. Everything else is in its entry.json."""
    total, unknown, failed = attempts_total(e)
    rows = [("Status", status_line(e)),
            ("Models", models_text(e) if (e.get("method") or {}).get("models") else not_yet(e)),
            ("Design cost", design_cost_line(e)),
            ("Manufacturing", manufacturing_line(e)),
            ("Design time", time_line(e)),
            ("Attempts", f"{attempts_text(e)}, {failed} failed"),
            ("Workflow", workflow_line(e))]
    who = (e.get("submission") or {}).get("submitter") or {}
    if who.get("name") or who.get("github"):
        name = esc(who.get("name") or f"@{who['github']}")
        url = who.get("homepage") or (f"https://github.com/{who['github']}" if who.get("github") else "")
        rows.append(("Submitted by", f'<a href="{esc(url)}" rel="noopener">{name}</a>' if url else name))
    return rows


BOARD_LINES = (("board", "Board"), ("parts", "Parts"), ("power", "Power"), ("chips", "Chips"),
               ("connectors", "Connectors"))


def checks_line(e: dict) -> str:
    """ERC and DRC of a submitted board, as the gallery re-ran them on its KiCad files."""
    v = e.get("verified") or {}
    if not v.get("kicad"):
        return '<span class="nr">not re-checked (KiCad was not available when this page was made)</span>'
    erc, drc = v.get("erc") or {}, v.get("drc")
    ok = bool(erc.get("ok")) and (drc is None or bool(drc.get("ok")))
    what = "ERC and DRC with schematic parity" if drc is not None else "ERC"
    text = (mark("good" if ok else "bad", f"{what}: {'no errors' if ok else 'errors'}")
            + f', <span title="{esc(str(v.get("date") or ""))}">verified (re-checked with KiCad {esc(str(v["kicad"]))})</span>')
    off = list(erc.get("ignored_beyond_defaults") or []) + list((drc or {}).get("ignored_beyond_defaults") or [])
    if off:
        text += (f'; <span title="{esc(", ".join(off))}">the project switches off {len(off)} '
                 f'rule{"s" if len(off) != 1 else ""} that KiCad checks by default</span>')
    if drc is None:
        text += "; no board file yet"
    return text


def board_rows(e: dict) -> list[tuple[str, str]]:
    """What the board is, computed from its KiCad files (size, parts, power, chips, connectors), and for a
    submitted board the result of ERC and DRC as the gallery re-ran them."""
    f = e.get("board_facts") or {}
    text = (f.get("text") or boardfacts.lines(f)) if f else {}
    rows = [(label, esc(str(text[key]))) for key, label in BOARD_LINES if text.get(key)]
    if e.get("submission"):
        rows.append(("Checks", checks_line(e)))
    return rows


def reviews(e: dict) -> list[dict]:
    return [d for d in e.get("docs") or [] if d.get("kind") == "review"]


def sheets(e: dict) -> list[dict]:
    return [i for i in e.get("images") or [] if i.get("kind") == "schematic"]


def link_line(e: dict, download: dict | None = None) -> str:
    """One line of plain links: Specification, Decisions, Reviews, Schematic, Repository, what else the registry
    names, the data of the page, and all files of the board in one archive. A page of this site comes before a
    link of the same name to elsewhere."""
    docs = {d.get("kind"): _doc_href(d["file"]) for d in e.get("docs") or [] if d.get("kind") in ("spec", "decisions")}
    own = {"specification": docs.get("spec"), "decisions": docs.get("decisions"),
           "reviews": "reviews.html" if reviews(e) else None, "schematic": "schematic.html" if sheets(e) else None}
    given = [(str(l["label"]), str(l["url"])) for l in e.get("links") or [] if l.get("label") and l.get("url")]
    out = []
    for name in ("Specification", "Decisions", "Reviews", "Schematic", "Repository"):
        if own.get(name.lower()):
            out.append(f'<a href="{esc(own[name.lower()])}">{name}</a>')
            continue
        url = next((u for label, u in given if label.lower() == name.lower()), None)
        if url:
            out.append(f'<a href="{esc(url)}" rel="noopener">{name}</a>')
    fixed = {"specification", "decisions", "reviews", "schematic", "repository"}
    out += [f'<a href="{esc(u)}" rel="noopener">{esc(label)}</a>' for label, u in given if label.lower() not in fixed]
    out.append('<a href="entry.json">Data (JSON)</a>')
    if e.get("download"):
        size = f' title="{download["bytes"] / 1e6:.1f} MB, {download["files"]} files"' if download else ""
        out.append(f'<a href="{esc(e["download"]["file"])}" download{size}>{bundle.LABEL}</a>')
    return " · ".join(out)


def origin_lines(e: dict, site: dict) -> list[str]:
    """Where a board comes from, for the README of its archive: workflow, status, and the links of its page."""
    plain = lambda t: html.unescape(re.sub(r"<[^>]+>", "", t)).lstrip("".join(ICONS.values()) + " ")  # noqa: E731
    own = (e.get("workflow") or {}).get("kind") == "agentic-pcb" and site.get("repository")
    lines = [f"Workflow: {plain(workflow_line(e))}" + (f" ({site['repository']})" if own else ""),
             f"Status: {plain(status_line(e))} (as of {str(e.get('generated') or '')[:10]})",
             f"Models: {plain(models_text(e))}"]
    lines += [f"{l['label']}: {l['url']}" for l in e.get("links") or [] if l.get("label") and l.get("url")]
    return lines


def detail_page(e: dict, site: dict, download: dict | None = None, top: float = 0) -> str:
    dl = lambda rows: "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)  # noqa: E731
    board = board_rows(e)
    board = f'<dl class="plain facts">{dl(board)}</dl>\n' if board else ""
    said = ('<p class="small muted reported">Status, models, cost, time and attempts: reported by the submitter.</p>\n'
            if e.get("submission") else "")
    body = f"""{hero(e, top)}
<article class="sheet">
<h1>{esc(e['title'])}</h1>
<p class="lead">{esc(e.get('description') or '')}</p>
{board}<dl class="plain">{dl(facts_list(e))}</dl>
{said}<p class="linkline">{link_line(e, download)}</p>
</article>"""
    return page(f"{e['title']} · {site['title']}", body, site, 2, e.get("description") or "")


def back(e: dict, up: str) -> str:
    return f'<nav class="crumb"><a href="{up}index.html">← {esc(e["title"])}</a></nav>'


def reviews_page(e: dict, site: dict) -> str:
    """Every review of the board's phases, in order, each a link to the full text."""
    items = "".join(f'<li><a href="{esc(_doc_href(d["file"]))}">{esc(d["title"])}</a></li>' for d in reviews(e))
    body = f"""{back(e, "")}
<article class="sheet">
<h1>Reviews</h1>
<p class="small muted">An independent reviewer agent reads every phase after its automatic checks have passed. A phase counts as done only after a PASS; a FAIL sends it back for another attempt.</p>
<ul class="plainlist">{items}</ul>
</article>"""
    return page(f"Reviews · {e['title']}", body, site, 2)


def schematic_page(e: dict, site: dict) -> str:
    """The schematic, one sheet under the other, as the SVG pages KiCad exports; a click opens the file."""
    status = {p["name"]: p["status"] for p in e.get("phases") or []}
    wip = ('<p class="small muted">Work in progress: the schematic phase has not passed yet.</p>'
           if e["workflow"]["kind"] == "agentic-pcb" and status.get("schematic") not in (None, "done") else "")
    figs = "".join(f'<figure><a href="{esc(i["file"])}"><img src="{esc(i["file"])}" alt="{esc(i.get("caption") or "")}"'
                   f'{" loading=\"lazy\"" if n else ""}{_size(i)}></a><figcaption>{esc(i.get("caption") or "")}</figcaption></figure>'
                   for n, i in enumerate(sheets(e)))
    body = f"""{back(e, "")}
<header class="sheet"><h1>Schematic</h1>{wip}</header>
<div class="sheets">{figs}</div>"""
    return page(f"Schematic · {e['title']}", body, site, 2)


def doc_page(e: dict, d: dict, text: str, site: dict) -> str:
    body = f"""{back(e, "../")}
<article class="sheet doc">
<h1>{esc(d['title'])}</h1>
<p class="small muted">Copy of a file of the design project, as it was when this page was generated.</p>
{markdown.render(text)}
</article>"""
    return page(f"{d['title']} · {e['title']}", body, site, 3)


# ------------------------------------------------------------------ build

class SiteError(ValueError):
    pass


def build_site(entries: list[tuple[dict, Path]], out: Path, site: dict | None = None, force: bool = False,
               sources: dict | None = None, ready: dict | None = None) -> dict:
    """Write the site from (entry, entry folder) pairs. ``sources``: per slug, where the archive of the board's
    files is made from (``bundle.source``); ``ready``: per slug, an archive that exists already (that of a
    submission, checked file by file). A board with neither has no download. Returns counts, the size of the
    output and what was done for each archive."""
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
    # the site shows the board and its schematic; other pictures of an entry (photos, figures) are not published
    entries = [({**e, "images": [i for i in e.get("images") or [] if i.get("kind") in SITE_KINDS]}, f)
               for e, f in entries]
    listed = [e for e, _ in entries]
    downloads: dict[str, dict] = {}
    top = largest_mm(listed)
    for e, folder in entries:
        dst = out / "boards" / e["slug"]
        dst.mkdir(parents=True, exist_ok=True)
        for i in e["images"]:
            src = folder / i["file"]
            if src.is_file() and re.fullmatch(r"img/[\w.\-]+", i["file"]):
                (dst / "img").mkdir(exist_ok=True)
                shutil.copy2(src, dst / i["file"])
        for d in e.get("docs") or []:
            src = folder / d["file"]
            if src.is_file() and re.fullmatch(r"docs/[\w.\-]+\.md", d["file"]):
                (dst / "docs").mkdir(exist_ok=True)
                (dst / _doc_href(d["file"])).write_text(doc_page(e, d, src.read_text(encoding="utf-8"), site),
                                                        encoding="utf-8")
        as_json = lambda: json.dumps(e, indent=1, ensure_ascii=False) + "\n"  # noqa: E731
        got = None
        if (ready or {}).get(e["slug"]):
            e["download"] = {"file": f"{e['slug']}.zip"}
            shutil.copy2(ready[e["slug"]], dst / e["download"]["file"])
            got = bundle.describe(dst / e["download"]["file"])
            downloads[e["slug"]] = got
        elif (sources or {}).get(e["slug"]):
            e["download"] = {"file": f"{e['slug']}.zip"}
            try:
                got = bundle.make(dst / e["download"]["file"], e, as_json(), licence=str(e.get("license") or ""),
                                  origin=origin_lines(e, site), **sources[e["slug"]])
            except bundle.BundleError as ex:
                downloads[e["slug"]] = {"error": str(ex)}
            if got is None:
                del e["download"]
            else:
                downloads[e["slug"]] = got
        (dst / "entry.json").write_text(as_json(), encoding="utf-8")
        (dst / "index.html").write_text(detail_page(e, site, got, top), encoding="utf-8")
        if reviews(e):
            (dst / "reviews.html").write_text(reviews_page(e, site), encoding="utf-8")
        if sheets(e):
            (dst / "schematic.html").write_text(schematic_page(e, site), encoding="utf-8")
    (out / "index.html").write_text(index_page(listed, site), encoding="utf-8")
    (out / "compare.html").write_text(compare_page(listed, site), encoding="utf-8")
    (out / "about.html").write_text(about_page(listed, site), encoding="utf-8")
    files = [f for f in out.rglob("*") if f.is_file() and "_shots" not in f.parts]
    return {"boards": len(listed), "files": len(files), "bytes": sum(f.stat().st_size for f in files),
            "downloads": downloads}


def privacy_scan(out: Path) -> list[str]:
    """Text files of the site that still contain a private path (also one that starts at the home folder,
    ``~/...``: paths on the site are project-relative), the user name or the host name, an e-mail address, a
    key or token, or an account, organisation or session id; and archives of the site with a file that must
    not be published (``bundle.check``, the same rules)."""
    tokens = [a for a, _ in bundle.machine_tokens()]
    pats = [re.compile(r"/home/[A-Za-z0-9_.-]+"), re.compile(r"/Users/[A-Za-z0-9_.-]+"),
            re.compile(r"[A-Za-z]:\\\\?Users\\"), re.compile(r"(?<![\w/.~-])~/[A-Za-z0-9_.-]+")]
    bad = []
    for f in sorted(out.rglob("*")):
        if not f.is_file() or "_shots" in f.parts:
            continue
        if f.suffix.lower() == ".zip":
            bad += [f"{f.relative_to(out)}: {why}" for why in bundle.check(f.read_bytes())]
        if f.suffix.lower() not in (".html", ".json", ".svg", ".css", ".js", ".md", ".txt"):
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        hits = [t for t in tokens if t in text] + [m.group(0) for p in pats for m in [p.search(text)] if m]
        hits += [f"{kind} (line {line})" for kind, line in bundle.findings(text)
                 if kind in (bundle.EMAIL, bundle.KEY, bundle.ACCOUNT)]       # named by kind: the string is not printed
        if hits:
            bad.append(f"{f.relative_to(out)}: {', '.join(sorted(set(hits)))}")
    return bad

"""A small Markdown-to-HTML renderer for the gallery's copies of SPEC.md, reviews and DECISIONS.md.

Only what those files use: headings, paragraphs, lists, tables, fenced code, block quotes, rules, and
inline code, bold, italic and links. Everything is escaped first, so text of a design repository can
never become markup or script on the site. Images and links without ``http(s)`` are shown as text:
the site loads nothing from elsewhere and does not link to files that are not part of it.
"""
from __future__ import annotations

import html
import re

_LINK = re.compile(r"(!?)\[([^\]\n]+)\]\(([^)\s]+)(?:\s+&quot;[^)]*&quot;)?\)")
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_AUTOLINK = re.compile(r"&lt;(https?://[^\s&]+)&gt;")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def _safe_url(url: str) -> str | None:
    u = html.unescape(url)
    return url if re.match(r"https?://", u) or u.startswith("mailto:") else None


def _link(m: re.Match) -> str:
    bang, text, url = m.group(1), m.group(2), m.group(3)
    if bang:                                        # an image: its description only, nothing is loaded
        return f"<em>[image: {text}]</em>"
    safe = _safe_url(url)
    return f'<a href="{safe}" rel="noopener">{text}</a>' if safe else text


def inline(text: str) -> str:
    """Inline Markdown of one line or paragraph -> HTML (escaped)."""
    out = []
    for i, part in enumerate(re.split(r"(`+)(.+?)\1", text)):
        k = i % 3
        if k == 1:                                  # the backticks themselves
            continue
        if k == 2:
            out.append(f"<code>{html.escape(part)}</code>")
            continue
        s = html.escape(part)
        s = _LINK.sub(_link, s)
        s = _AUTOLINK.sub(lambda m: f'<a href="{m.group(1)}" rel="noopener">{m.group(1)}</a>', s)
        s = _BOLD.sub(r"<strong>\1</strong>", s)
        s = _ITALIC.sub(r"<em>\1</em>", s)
        out.append(s)
    return "".join(out)


def _cells(line: str) -> list[str]:
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def render(text: str) -> str:
    """A Markdown document -> an HTML fragment."""
    lines = text.replace("\r\n", "\n").expandtabs(4).split("\n")
    out: list[str] = []
    para: list[str] = []
    i, n = 0, len(lines)

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(s.strip() for s in para)) + "</p>")
            para.clear()

    while i < n:
        line = lines[i]
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            flush()
            fence, body = s[:3], []
            i += 1
            while i < n and not lines[i].strip().startswith(fence):
                body.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html.escape("\n".join(body)) + "</code></pre>")
            continue
        if not s:
            flush()
            i += 1
            continue
        m = _HEADING.match(s)
        if m:
            flush()
            level = min(6, len(m.group(1)) + 1)          # the page title is the only h1
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if re.fullmatch(r"(-\s*){3,}|(\*\s*){3,}|(_\s*){3,}", s):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if "|" in s and i + 1 < n and _TABLE_RULE.match(lines[i + 1]) and "-" in lines[i + 1]:
            flush()
            head = _cells(s)
            i += 2
            rows = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            t = ['<div class="table-wrap"><table><thead><tr>']
            t += [f"<th>{inline(c)}</th>" for c in head]
            t.append("</tr></thead><tbody>")
            for r in rows:
                t.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            t.append("</tbody></table></div>")
            out.append("".join(t))
            continue
        if s.startswith(">"):
            flush()
            quote = []
            while i < n and lines[i].strip().startswith(">"):
                quote.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>" + render("\n".join(quote)) + "</blockquote>")
            continue
        m = _LIST.match(line)
        if m:
            flush()
            ordered = m.group(2)[0].isdigit()
            items: list[str] = []
            while i < n:
                m = _LIST.match(lines[i])
                if m:
                    items.append(m.group(3))
                elif lines[i].strip() and lines[i].startswith(" ") and items:
                    items[-1] += " " + lines[i].strip()           # continuation of the item above
                else:
                    break
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>")
            continue
        para.append(line)
        i += 1
    flush()
    return "\n".join(out)

"""File presence checks: nonempty files, plain existence, glob counts."""
from __future__ import annotations

from . import register


@register("nonempty")
def nonempty(ctx, paths: list[str], min_bytes: int = 200):
    """Each file exists and has at least min_bytes."""
    for rel in paths:
        rel = ctx.fmt(rel)
        p = ctx.path(rel)
        good = p.is_file() and p.stat().st_size >= min_bytes
        ctx.check(good, f"file {rel}", "" if good else "missing or nearly empty")


@register("exists")
def exists(ctx, paths: list[str], name: str = "{path} exists", kind: str = "file"):
    for rel in paths:
        rel = ctx.fmt(rel)
        p = ctx.path(rel)
        good = p.is_file() if kind == "file" else p.is_dir() if kind == "dir" else p.exists()
        ctx.check(good, name.replace("{path}", rel).replace("{name}", p.name))


@register("glob_count")
def glob_count(ctx, pattern: str, name: str, min_count: int = 1, min_bytes: int = -1, show_count: bool = False):
    """At least min_count files larger than min_bytes match the glob (relative to the project root)."""
    found = [p for p in ctx.root.glob(ctx.fmt(pattern)) if p.is_file() and p.stat().st_size > min_bytes]
    ctx.check(len(found) >= min_count, name, f"found {len(found)}" if show_count else "")

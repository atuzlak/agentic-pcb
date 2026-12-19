"""Pictures of a gallery entry: KiCad renders, schematic pages, photos.

Rules that keep the gallery safe to publish and small:

* KiCad never runs inside the design project. Its folder is copied to a temporary folder first, so a
  render can leave no lock, cache or backup file in a project (a run commits everything it finds there).
* Raster images are re-encoded with Pillow: at most ``MAX_PX`` wide or high, without metadata (a phone
  photo carries the place it was taken in its EXIF block). Without Pillow, an image that carries EXIF data
  or is too large is left out and the reason is recorded.
* SVG schematic pages are kept as they are, minus the title and description elements, with private paths
  masked.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

MAX_PX = 1600                 # longest side of a raster image on the site
JPEG_QUALITY = 82
FIGURE_QUANTIZE_KB = 250      # a PNG figure above this size is reduced to 256 colours if that is smaller
RENDER_SIZE = (1600, 1200)
MAX_COPY_MB = 400             # largest KiCad folder that is copied for a render
MAX_PLAIN_COPY_KB = 1500      # without Pillow: largest image copied unchanged
RENDER_BG = (244, 244, 242)   # behind a board render (the render itself has a transparent background)
SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules"}


class MediaError(Exception):
    pass


def have_pillow() -> bool:
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


def sha_files(files: list[Path]) -> str:
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def has_exif(data: bytes) -> bool:
    return b"Exif\x00\x00" in data[:131072]


def image_size(path: Path) -> tuple[int, int] | None:
    """Pixel size of a PNG or JPEG without Pillow (for the width/height attributes of the page)."""
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:2] != b"\xff\xd8":
                return None
            f.seek(2)
            while True:
                b = f.read(4)
                if len(b) < 4 or b[0] != 0xFF:
                    return None
                marker, length = b[1], int.from_bytes(b[2:4], "big")
                if marker in (0xC0, 0xC1, 0xC2):
                    d = f.read(5)
                    return int.from_bytes(d[3:5], "big"), int.from_bytes(d[1:3], "big")
                f.seek(length - 2, os.SEEK_CUR)
    except OSError:
        return None


def fit_image(src: Path, dst_stem: Path, kind: str = "photo", background=RENDER_BG) -> Path:
    """Copy an image into an entry: at most MAX_PX on its longest side, no metadata. Photos and renders
    become JPEG; line art (``kind`` figure) stays PNG. Returns the file written (the suffix is chosen here)."""
    dst_stem.parent.mkdir(parents=True, exist_ok=True)
    if have_pillow():
        from PIL import Image
        with Image.open(src) as im:
            im.load()
            keep_png = kind == "figure" and (im.format == "PNG")
            if max(im.size) > MAX_PX:
                im.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
            if im.mode in ("RGBA", "LA", "P") and not keep_png:
                rgba = im.convert("RGBA")
                flat = Image.new("RGB", rgba.size, background)
                flat.paste(rgba, mask=rgba.split()[3])
                im = flat
            if keep_png:
                out = dst_stem.with_suffix(".png")
                clean = Image.new(im.mode, im.size)            # a new image: no metadata is carried over
                clean.paste(im)
                if im.mode == "P":
                    clean.putpalette(im.getpalette())
                clean.save(out, "PNG", optimize=True)
                if out.stat().st_size > FIGURE_QUANTIZE_KB * 1024 and clean.mode in ("RGB", "RGBA"):
                    small = out.with_suffix(".q.png")          # drawings and plots: 256 colours are enough
                    clean.quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE) \
                        .save(small, "PNG", optimize=True)
                    if small.stat().st_size < out.stat().st_size:
                        small.replace(out)
                    else:
                        small.unlink()
            else:
                out = dst_stem.with_suffix(".jpg")
                im.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        return out
    data = src.read_bytes()
    size = image_size(src)
    if has_exif(data):
        raise MediaError("the image carries EXIF metadata and Pillow is not installed to remove it "
                         "(pip install 'agentic-pcb[gallery]')")
    if len(data) > MAX_PLAIN_COPY_KB * 1024 or (size and max(size) > MAX_PX):
        raise MediaError(f"larger than {MAX_PX} px or {MAX_PLAIN_COPY_KB} KB and Pillow is not installed to "
                         "resize it (pip install 'agentic-pcb[gallery]')")
    out = dst_stem.with_suffix(src.suffix.lower().replace(".jpeg", ".jpg"))
    out.write_bytes(data)
    return out


# ------------------------------------------------------------------ KiCad, on a copy

def _dir_mb(d: Path) -> float:
    total = 0
    for base, dirs, names in os.walk(d):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.endswith("-backups")]
        for n in names:
            try:
                total += (Path(base) / n).stat().st_size
            except OSError:
                pass
    return total / 1e6


def work_copy(folder: Path, tmp: Path) -> Path:
    """Copy a project's KiCad folder for rendering. KiCad then writes its locks and caches there."""
    mb = _dir_mb(folder)
    if mb > MAX_COPY_MB:
        raise MediaError(f"KiCad folder is {mb:.0f} MB (limit {MAX_COPY_MB} MB): not copied for rendering")
    free = shutil.disk_usage(tmp).free / 1e6
    if free < mb * 2 + 200:
        raise MediaError(f"not enough free disk for a render copy ({free:.0f} MB free, {mb:.0f} MB needed twice)")
    dst = tmp / folder.name

    def ignore(base, names):
        return [x for x in names if x in SKIP_DIRS or x.endswith("-backups") or x.endswith(".lck")
                or x == "fp-info-cache"]
    shutil.copytree(folder, dst, ignore=ignore, symlinks=False, ignore_dangling_symlinks=True)
    return dst


def _run(cmd: list[str], cwd: Path, timeout: int) -> None:
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise MediaError(f"{cmd[0]} {cmd[1]} {cmd[2]}: no result after {timeout} s") from None
    except OSError as ex:
        raise MediaError(f"{cmd[0]} could not be started: {ex.strerror or ex}") from None
    if r.returncode != 0:
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        raise MediaError(f"{cmd[0]} {cmd[1]} {cmd[2]} failed (exit {r.returncode}): {tail[0][:160]}")


def render_board(pcb: Path, out_dir: Path, stem: str = "board", quality: str = "basic",
                 timeout: int = 300) -> list[tuple[str, Path]]:
    """3D render of the top and the bottom of a board -> [(side, image file)]."""
    kicad = shutil.which("kicad-cli")
    if not kicad:
        raise MediaError("kicad-cli is not installed")
    out = []
    with tempfile.TemporaryDirectory(prefix="apcb-gallery-") as t:
        tmp = Path(t)
        work = work_copy(pcb.parent, tmp)
        for side in ("top", "bottom"):
            png = tmp / f"{side}.png"
            _run([kicad, "pcb", "render", "--side", side, "--width", str(RENDER_SIZE[0]), "--height",
                  str(RENDER_SIZE[1]), "--quality", quality, "--background", "transparent", "-o", str(png),
                  str(work / pcb.name)], work, timeout)
            if png.is_file():
                out.append((side, fit_image(png, out_dir / f"{stem}_{side}", kind="render")))
    return out


_SVG_DROP = re.compile(r"<(title|desc|metadata)\b[^>]*>.*?</\1>", re.S | re.I)


def clean_svg(text: str, mask=None) -> str:
    """A KiCad SVG page for the site: no title/description/metadata elements, no script, private paths masked."""
    text = _SVG_DROP.sub("", text)
    text = re.sub(r"<script\b.*?</script>", "", text, flags=re.S | re.I)
    text = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", text)
    return mask(text) if mask else text


def export_schematic(sch: Path, out_dir: Path, stem: str = "sch", mask=None,
                     timeout: int = 180) -> list[tuple[str, Path]]:
    """Every page of a schematic as SVG -> [(sheet name, file)], the root sheet first."""
    kicad = shutil.which("kicad-cli")
    if not kicad:
        raise MediaError("kicad-cli is not installed")
    out = []
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="apcb-gallery-") as t:
        tmp = Path(t)
        work = work_copy(sch.parent, tmp)
        svg_dir = tmp / "svg"
        _run([kicad, "sch", "export", "svg", "--output", str(svg_dir), str(work / sch.name)], work, timeout)
        root = sch.stem
        pages = sorted(svg_dir.glob("*.svg"), key=lambda p: (p.stem != root, p.stem.lower()))
        for n, p in enumerate(pages, 1):
            name = "top sheet" if p.stem == root else p.stem[len(root) + 1:] if p.stem.startswith(root + "-") \
                else p.stem
            dst = out_dir / f"{stem}_{n:02d}.svg"
            dst.write_text(clean_svg(p.read_text(encoding="utf-8", errors="replace"), mask), encoding="utf-8")
            out.append((name, dst))
    return out

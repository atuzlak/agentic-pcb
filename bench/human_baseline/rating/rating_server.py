"""Local blind rating page for schematic readability (stdlib only, localhost only).

  python3 -I bench/human_baseline/rating/rating_server.py [--rater rater_A] [--port 8765]

Serves build/rating/img/*.png and the page; every rating is appended to
bench/human_baseline/ratings/<rater>.jsonl (the latest entry per id counts).
"""
import argparse, json, re, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--rater", default="rater_A")
ap.add_argument("--port", type=int, default=8765)
ap.add_argument("--data", default="build/rating")
a = ap.parse_args()
if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", a.rater):
    raise SystemExit("rater: letters, digits, _ and - only")
DATA = Path(a.data).resolve()
IMG = DATA / "img"
OUT = HERE.parent / "ratings"; OUT.mkdir(exist_ok=True)
RATINGS = OUT / f"{a.rater}.jsonl"
ITEMS = json.loads((DATA / "manifest.json").read_text())["items"]
IDS = {i["id"] for i in ITEMS}


def pages(sid):
    return sorted(p.name for p in IMG.glob(f"{sid}_p-*.png"))


class H(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self.send(200, (HERE / "rating_page.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/items":
            return self.send(200, {"rater": a.rater, "items": [{"id": i["id"], "pages": pages(i["id"])} for i in ITEMS]})
        if self.path == "/api/ratings":
            latest = {}
            if RATINGS.exists():
                for line in RATINGS.read_text().splitlines():
                    d = json.loads(line); latest[d["id"]] = d
            return self.send(200, latest)
        m = re.fullmatch(r"/img/(S\d{2}_p-\d{1,2}\.png)", self.path)
        if m and (IMG / m.group(1)).is_file():
            return self.send(200, (IMG / m.group(1)).read_bytes(), "image/png")
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/rate":
            return self.send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length", "0") or 0)
        if n > 20000:
            return self.send(413, {"error": "too large"})
        try:
            d = json.loads(self.rfile.read(n))
            assert d["id"] in IDS and int(d["rating"]) in (1, 2, 3, 4, 5)
        except Exception:
            return self.send(400, {"error": "bad rating"})
        rec = {"id": d["id"], "rating": int(d["rating"]),
               "issues": [str(x)[:40] for x in d.get("issues", [])][:12],
               "comment": str(d.get("comment", ""))[:2000],
               "seconds": round(float(d.get("seconds", 0)), 1),
               "pages_viewed": [int(x) for x in d.get("pages_viewed", [])][:10],
               "zoomed": bool(d.get("zoomed", False)),
               "rater": a.rater, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        with RATINGS.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        self.send(200, {"ok": True})


print(f"rating page: http://127.0.0.1:{a.port}/   rater {a.rater}, {len(ITEMS)} schematics, ratings -> {RATINGS}")
ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()

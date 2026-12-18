"""AI rater: do Claude models rate schematic readability like the human rater?

Sends the pages rater A already rated (sets 1-3, `build/rating*/`) to Claude models through the
Message Batches API (50 % price) with the same question and scale as the rating page, and compares.
Protocol: preregistration.md. Commands (run from the repository root):
  estimate                      local only: pages, image tokens, cost per model (no network)
  submit --max-usd X [--models ...] [--reps 2]   creates one batch per model (spends API credits)
  collect                       downloads finished results to bench/ai_rater/results/<model>.jsonl
  analyze                       compares with rater A, writes bench/ai_rater/analysis.md
Needs `anthropic` and `pillow`; credentials from `ant auth login` (or ANTHROPIC_API_KEY).
"""
import argparse, base64, io, json, math, random, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "bench/ai_rater"
CACHE = ROOT / "build/ai_rater"
SETS = {1: ("build/rating", "bench/human_baseline/ratings/rater_A.jsonl"),
        2: ("build/rating2", "bench/human_baseline/ratings/rater_A_set2.jsonl"),
        3: ("build/rating3", "bench/human_baseline/ratings/rater_A_set3.jsonl")}
MODELS = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
BATCH = 0.5            # Message Batches price factor
MAX_EDGE, MAX_TOK = 2576, 4784
OUT_TOKENS_EST = 1500  # per request, upper estimate (thinking + JSON)
TEXT_TOKENS_EST = 450

SCALE = ["1 = Very hard: I can't follow the circuit", "2 = Hard: only with a lot of effort",
         "3 = OK: readable with some effort", "4 = Good: easy to follow", "5 = Excellent: I'd happily work on it"]
ISSUES = {"wires": "messy or crossing wires", "labels": "too many labels instead of wires",
          "cramped": "cramped, overlapping text", "structure": "no clear blocks or structure",
          "flow": "signal flow hard to follow", "sheets": "connections between sheets unclear",
          "info": "missing values, names or notes", "other": "something else"}
PROMPT = ("The image(s) show {n} page(s) of one electronic schematic drawn in KiCad.\n"
          "How easy is it for you to read and understand this schematic: could you follow the circuit and "
          "change it? Judge the drawing, not the circuit's design.\nScale:\n" + "\n".join(SCALE) +
          "\nAlso list the issues that apply, from: " + "; ".join(f"{k} ({v})" for k, v in ISSUES.items()) +
          ".\nGive your first-impression rating and one short sentence as the reason.")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["rating", "issues", "reason"],
          "properties": {"rating": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                         "issues": {"type": "array", "items": {"type": "string", "enum": list(ISSUES)}},
                         "reason": {"type": "string"}}}


def items():
    """Rated items of sets 1-3 (set 2: new items only), with page images and the human rating."""
    out = []
    for s, (d, rfile) in SETS.items():
        priv = {i["id"]: i for i in json.load(open(ROOT / d / "manifest_private.json"))["items"]}
        pub = {i["id"]: i for i in json.load(open(ROOT / d / "manifest.json"))["items"]}
        rat = {json.loads(l)["id"]: json.loads(l)["rating"] for l in open(ROOT / rfile)}
        for sid, p in priv.items():
            if s == 2 and p.get("kind") != "new":
                continue
            pages = [ROOT / d / "img" / f"{sid}_p-{k}.png" for k in range(1, pub[sid].get("sheets", 1) + 1)]
            out.append({"key": f"s{s}_{sid}", "set": s, "id": sid, "kind": p.get("kind", "human"),
                        "page": p.get("page"), "score_v02": p.get("score_v02"), "human": rat[sid], "pages": pages})
    return out


def fit(w, h):
    s = min(1.0, MAX_EDGE / max(w, h))
    while math.ceil(w * s / 28) * math.ceil(h * s / 28) > MAX_TOK:
        s *= 0.98
    return max(1, int(w * s)), max(1, int(h * s))


def prepared(png):
    """Downscaled, palette-quantised copy (fits the model's image limit, small upload); returns (path, tokens)."""
    from PIL import Image
    CACHE.mkdir(parents=True, exist_ok=True)
    dst = CACHE / f"{png.parent.parent.name}_{png.name}"
    im = Image.open(png).convert("RGB")
    w, h = fit(*im.size)
    if not dst.exists():
        im.resize((w, h), Image.LANCZOS).quantize(64).save(dst, optimize=True)
    return dst, math.ceil(w / 28) * math.ceil(h / 28)


def requests(models, reps):
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    per = {m: [] for m in models}
    for it in items():
        content = []
        for p in it["pages"]:
            path, _ = prepared(p)
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                        "data": base64.standard_b64encode(path.read_bytes()).decode()}})
        content.append({"type": "text", "text": PROMPT.format(n=len(it["pages"]))})
        for m in models:
            for r in range(1, reps + 1):
                per[m].append(Request(custom_id=f"{it['key']}_r{r}", params=MessageCreateParamsNonStreaming(
                    model=m, max_tokens=8000, messages=[{"role": "user", "content": content}],
                    output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}})))
    return per


def estimate(models, reps, quiet=False):
    its = items(); tok = 0; npages = 0
    for it in its:
        for p in it["pages"]:
            tok += prepared(p)[1]; npages += 1
    inp = tok + TEXT_TOKENS_EST * len(its)
    total = 0.0
    if not quiet:
        print(f"{len(its)} items, {npages} pages, {tok} image tokens; x{reps} repetitions")
    for m in models:
        pi, po = MODELS[m]
        usd = reps * BATCH * (inp * pi + len(its) * OUT_TOKENS_EST * po) / 1e6
        total += usd
        if not quiet:
            print(f"  {m:20s} about ${usd:.2f} (batch price, output estimated {OUT_TOKENS_EST} tokens/request)")
    if not quiet:
        print(f"  total about ${total:.2f}")
    return total


def submit(models, reps, max_usd):
    est = estimate(models, reps)
    if est > max_usd:
        sys.exit(f"estimate ${est:.2f} is above --max-usd {max_usd}; nothing sent")
    import anthropic
    client = anthropic.Anthropic()
    log = HERE / "batches.json"
    done = json.loads(log.read_text()) if log.exists() else {}
    for m, reqs in requests(models, reps).items():
        b = client.messages.batches.create(requests=reqs)
        done[m] = {"batch": b.id, "requests": len(reqs), "submitted": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        print(m, b.id, b.processing_status, len(reqs), "requests")
        log.write_text(json.dumps(done, indent=1))


def collect():
    import anthropic
    client = anthropic.Anthropic()
    (HERE / "results").mkdir(exist_ok=True)
    for m, info in json.loads((HERE / "batches.json").read_text()).items():
        b = client.messages.batches.retrieve(info["batch"])
        if b.processing_status != "ended":
            print(m, b.processing_status, b.request_counts); continue
        rows, cost = [], 0.0
        pi, po = MODELS[m]
        for res in client.messages.batches.results(info["batch"]):
            row = {"custom_id": res.custom_id, "type": res.result.type}
            if res.result.type == "succeeded":
                msg = res.result.message
                row["stop_reason"] = msg.stop_reason
                u = msg.usage
                row["usage"] = {"input": u.input_tokens, "output": u.output_tokens}
                cost += BATCH * (u.input_tokens * pi + u.output_tokens * po) / 1e6
                if msg.stop_reason == "end_turn":
                    text = next((blk.text for blk in msg.content if blk.type == "text"), "")
                    try:
                        row.update(json.loads(text))
                    except json.JSONDecodeError:
                        row["parse_error"] = text[:200]
            rows.append(row)
        (HERE / "results" / f"{m}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        print(f"{m}: {sum('rating' in r for r in rows)}/{len(rows)} rated, cost ${cost:.2f}")


def rank(v):
    s = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0] * len(v); i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and v[s[j + 1]] == v[s[i]]:
            j += 1
        for k in range(i, j + 1):
            r[s[k]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a, b):
    ra, rb = rank(a), rank(b); n = len(a); ma, mb = sum(ra) / n, sum(rb) / n
    den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / den if den else float("nan")


def boot_ci(a, b, n=2000, seed=20261218):
    rng = random.Random(seed); idx = range(len(a)); vals = []
    for _ in range(n):
        s = [rng.choice(idx) for _ in idx]
        v = spearman([a[i] for i in s], [b[i] for i in s])
        if v == v:
            vals.append(v)
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def analyze():
    its = {it["key"]: it for it in items()}
    lines = ["# AI rater vs rater A", "", f"Protocol: `preregistration.md`. Items: {len(its)} (sets 1-3).", "",
             "| model | items | set 1 | set 2 | set 3 | all (95 % CI) | retest exact | redrawn > original | cost |",
             "|---|---|---|---|---|---|---|---|---|"]
    for f in sorted((HERE / "results").glob("*.jsonl")):
        m = f.stem; per = {}
        for l in open(f):
            r = json.loads(l)
            if "rating" in r:
                per.setdefault(r["custom_id"].rsplit("_r", 1)[0], []).append(r["rating"])
        keys = [k for k in its if k in per]
        mean = {k: sum(per[k]) / len(per[k]) for k in keys}
        def rho(s=None):
            ks = [k for k in keys if s is None or its[k]["set"] == s]
            return spearman([mean[k] for k in ks], [its[k]["human"] for k in ks]) if len(ks) > 3 else float("nan")
        allk = keys
        lo, hi = boot_ci([mean[k] for k in allk], [its[k]["human"] for k in allk])
        pairs = [k for k in keys if len(per[k]) > 1]
        exact = sum(per[k][0] == per[k][1] for k in pairs) / len(pairs) if pairs else float("nan")
        orig = {its[k]["page"]: mean[k] for k in keys if its[k]["kind"] == "bass_original"}
        red = {its[k]["page"]: mean[k] for k in keys if its[k]["kind"] == "bass_redrawn"}
        better = sum(red[p] > orig[p] for p in red if p in orig)
        cost = 0.0
        pi, po = MODELS[m]
        for l in open(f):
            u = json.loads(l).get("usage")
            if u:
                cost += BATCH * (u["input"] * pi + u["output"] * po) / 1e6
        lines.append(f"| {m} | {len(keys)} | {rho(1):.2f} | {rho(2):.2f} | {rho(3):.2f} | {rho():.2f} ({lo:.2f}–{hi:.2f}) "
                     f"| {exact:.0%} | {better} of {len(red)} | ${cost:.2f} |")
    (HERE / "analysis.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["estimate", "submit", "collect", "analyze"])
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--max-usd", type=float, default=0.0)
    a = ap.parse_args()
    {"estimate": lambda: estimate(a.models, a.reps), "submit": lambda: submit(a.models, a.reps, a.max_usd),
     "collect": collect, "analyze": analyze}[a.command]()

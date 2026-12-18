"""Repository selection: window splitting past the 1000-result cap, eligibility and the stratified sample.
Offline: the GitHub search is replaced by a fake that follows the API's rules."""
import math
import re
from datetime import date, timedelta

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the bench scripts are plain files

import select_repos as sr  # noqa: E402


def make_population():
    pop = []
    i = 0
    # 2500 repositories in March 2023 (forces several splits), a few elsewhere
    for k in range(2500):
        i += 1
        pop.append({"id": i, "full_name": f"o{i}/r{i}", "created_at": f"2023-03-{1 + k % 28:02d}T10:00:00Z"})
    for y, n in ((2019, 50), (2024, 3)):
        for k in range(n):
            i += 1
            pop.append({"id": i, "full_name": f"o{i}/r{i}", "created_at": f"{y}-06-01T10:00:00Z"})
    for it in pop:
        it.update({"html_url": "https://github.com/" + it["full_name"], "default_branch": "main",
                   "stargazers_count": 1, "pushed_at": "2024-01-01T00:00:00Z", "size": 100, "fork": False})
    return pop


class FakeSearch:
    def __init__(self, pop):
        self.pop = pop
        self.calls = []

    def fetch(self, q, page, per_page=100):
        a, b = re.search(r"created:(\S+)\.\.(\S+)", q).groups()
        self.calls.append((a, b, page))
        assert page <= 10, "the API serves at most 1000 results"
        hits = [it for it in self.pop if a <= it["created_at"][:10] <= b]
        return {"total_count": len(hits), "incomplete_results": False,
                "items": hits[(page - 1) * per_page: page * per_page][: max(0, 1000 - (page - 1) * per_page)]}


def test_enumerate_gets_everything_past_the_cap():
    pop = make_population()
    fake = FakeSearch(pop)
    items, st = sr.enumerate_query("topic:kicad", date(2018, 1, 1), date(2024, 12, 31), fake.fetch)
    assert {it["id"] for it in items} == {it["id"] for it in pop}
    assert st["truncated_windows"] == []
    assert st["reported"] == len(pop)


def test_single_day_over_cap_is_recorded_as_truncated():
    pop = [{"id": i, "full_name": f"a/{i}", "created_at": "2022-05-05T00:00:00Z"} for i in range(1200)]
    items, st = sr.enumerate_query("q", date(2022, 5, 5), date(2022, 5, 5), FakeSearch(pop).fetch)
    assert len(items) == 1000
    assert st["truncated_windows"] == ["2022-05-05..2022-05-05: 1200"]


def test_year_windows_cover_range_without_gaps():
    w = sr.year_windows(date(2019, 7, 1), date(2021, 2, 3))
    assert w[0] == (date(2019, 7, 1), date(2019, 12, 31))
    assert w[-1] == (date(2021, 1, 1), date(2021, 2, 3))
    for (a1, b1), (a2, b2) in zip(w, w[1:]):
        assert a2 == b1 + timedelta(days=1)


def test_allocate_is_proportional_and_capped():
    al = sr.allocate({2020: 100, 2021: 300, 2022: 600}, 100)
    assert al == {2020: 10, 2021: 30, 2022: 60}
    al = sr.allocate({2020: 2, 2021: 1000}, 500)
    assert sum(al.values()) == 500 and al[2020] <= 2
    assert sr.allocate({2020: 3}, 10) == {2020: 3}


def frame(n_per_year=200):
    rows = []
    for y in (2019, 2022, 2024):
        for k in range(n_per_year * (2 if y == 2024 else 1)):
            rows.append({"id": f"{y}{k}", "full_name": f"user{k}/board-{y}-{k}", "html_url": "", "default_branch": "main",
                         "stars": k, "created_at": f"{y}-01-01T00:00:00Z", "pushed_at": "2024-05-01T00:00:00Z",
                         "license_spdx": "MIT", "size_kb": 1000, "fork": False, "archived": False, "language": "",
                         "queries": "topic-kicad"})
    rows[0]["fork"] = True
    rows[1]["pushed_at"] = "2020-01-01T00:00:00Z"
    rows[2]["size_kb"] = 10 ** 7
    rows[3]["full_name"] = "atuzlak/bass-interface"
    return rows


def test_draw_sample_filters_and_is_deterministic():
    fr = frame()
    s1, m1 = sr.draw_sample(fr, 100, 2.0, 7, "2021-11-01", 204800)
    s2, _ = sr.draw_sample(fr, 100, 2.0, 7, "2021-11-01", 204800)
    s3, _ = sr.draw_sample(fr, 100, 2.0, 8, "2021-11-01", 204800)
    assert [r["full_name"] for r in s1] == [r["full_name"] for r in s2]
    assert [r["full_name"] for r in s1] != [r["full_name"] for r in s3]
    assert len(s1) == 200
    assert m1["ineligible"] == {"fork": 1, "pushed_before_kicad6": 1, "too_large": 1, "excluded": 1}
    names = {r["full_name"] for r in s1}
    assert "atuzlak/bass-interface" not in names
    # proportional to the eligible repositories per year (2024 has twice as many)
    per = {y: v["sampled"] for y, v in m1["per_year"].items()}
    assert per["2024"] == 2 * per["2022"] or abs(per["2024"] - 2 * per["2022"]) <= 2
    assert [r["idx"] for r in s1] == list(range(len(s1)))


def test_larger_sample_keeps_the_earlier_draw():
    fr = frame()
    small, _ = sr.draw_sample(fr, 100, 1.0, 7, "2021-11-01", 204800)
    big, _ = sr.draw_sample(fr, 100, 2.0, 7, "2021-11-01", 204800)
    assert {r["full_name"] for r in small} <= {r["full_name"] for r in big}


def test_frame_and_sample_round_trip(tmp_path):
    fr = frame(5)
    sr.write_frame(fr, tmp_path / "frame.csv.gz")
    back = sr.read_frame(tmp_path / "frame.csv.gz")
    assert [r["full_name"] for r in back] == [r["full_name"] for r in fr]
    assert back[0]["fork"] is True and back[2]["size_kb"] == 10 ** 7
    s, _ = sr.draw_sample(back, 5, 1.0, 1, "2021-11-01", 204800)
    sr.write_sample(s, tmp_path / "sample.csv")
    assert [r["full_name"] for r in sr.read_sample(tmp_path / "sample.csv")] == [r["full_name"] for r in s]
    # identical frames give identical bytes (gzip without a timestamp)
    sr.write_frame(fr, tmp_path / "again.csv.gz")
    assert (tmp_path / "again.csv.gz").read_bytes() == (tmp_path / "frame.csv.gz").read_bytes()


def test_no_token_or_identity_in_requests(monkeypatch):
    seen = {}

    class Resp:
        headers = {"X-RateLimit-Remaining": "5"}

        def read(self):
            return b'{"total_count": 0, "items": []}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        seen.update(dict(req.header_items()))
        seen["url"] = req.full_url
        return Resp()

    monkeypatch.setattr(sr.urllib.request, "urlopen", fake_urlopen)
    sr.GitHubSearch(token=None, min_interval=0).fetch("topic:kicad", 1)
    assert seen["User-agent"] == "agentic-pcb-bench"
    assert "Authorization" not in seen
    assert math.isclose(len([k for k in seen if k.lower() == "authorization"]), 0)


def test_recent_repositories_form_their_own_stratum():
    fr = frame()
    for k in range(300):        # many new repositories in 2026
        fr.append({"id": f"26{k}", "full_name": f"new{k}/board", "html_url": "", "default_branch": "main", "stars": 0,
                   "created_at": "2026-09-01T00:00:00Z", "pushed_at": "2026-10-01T00:00:00Z", "license_spdx": "",
                   "size_kb": 10, "fork": False, "archived": False, "language": "", "queries": "topic-kicad"})
    s, m = sr.draw_sample(fr, 100, 2.0, 7, "2021-11-01", 204800, "2026-01-01", 30, 2.0)
    main = [r for r in s if r["group"] == "main"]
    recent = [r for r in s if r["group"] == "recent"]
    assert len(main) == 200 and len(recent) == 60
    assert all(r["created_at"] < "2026" for r in main) and all(r["created_at"] >= "2026" for r in recent)
    assert "2026" not in m["per_year"]                       # not part of the proportional allocation
    assert m["recent"]["eligible"] == 300 and m["recent"]["sampled"] == 60
    # the main draw does not change when the recent stratum is added
    s0, _ = sr.draw_sample(frame(), 100, 2.0, 7, "2021-11-01", 204800)
    assert {r["full_name"] for r in s0} == {r["full_name"] for r in main}

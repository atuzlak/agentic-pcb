from pathlib import Path

import pytest

from agentic_pcb.readability.structure import _rects_from_segments, derived

BASS = Path.home() / "bass-interface/hardware/bass-interface.kicad_sch"


def test_rectangle_from_four_lines():
    segs = [(0, 0, 50, 0), (0, 30, 50, 30), (0, 0, 0, 30), (50, 0, 50, 30)]
    r = _rects_from_segments(segs)
    assert len(r) == 1 and (r[0].x0, r[0].y0, r[0].x1, r[0].y1) == (0, 0, 50, 30)


def test_open_frame_is_not_a_rectangle():
    segs = [(0, 0, 50, 0), (0, 30, 50, 30), (0, 0, 0, 30)]      # right side missing
    assert _rects_from_segments(segs) == []


def test_derived_ratios():
    d = derived({"symbols": 10, "small_parts": 4, "small_parts_label_only": 2, "sheets_with_parts": 2,
                 "pins_label_only_small": 6, "pins_label_only_large": 10, "parts_in_frames": 5,
                 "parts_in_titled_frames": 3})
    assert d["small_label_only_share"] == 0.5 and d["label_only_small_per_sheet"] == 3
    assert d["parts_in_frames_ratio"] == 0.5 and d["parts_in_titled_frames_ratio"] == 0.3


@pytest.mark.skipif(not BASS.exists(), reason="bass-interface checkout not present")
def test_bass_interface_scores_unchanged_and_label_only_small_parts(tmp_path):
    from agentic_pcb.readability import report as rr
    d = rr.run(BASS, tmp_path, render=False)
    assert d["score"] == 43.5 and d["score_v02"]["score"] == 17.7
    assert d["metrics"]["small_label_only_share"] > 0.8
    assert d["metrics"]["parts_in_titled_frames_ratio"] > 0.9

"""agentic-pcb parts: read-only look-ups in a kicad-jlcpcb-tools style catalogue (tiny synthetic fixture)."""
import json
import sqlite3

import pytest

from agentic_pcb import parts
from agentic_pcb.cli import main as cli_main


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "parts-fts5.db"
    con = sqlite3.connect(path)
    con.execute("""CREATE VIRTUAL TABLE parts using fts5('LCSC Part','First Category','Second Category','MFR.Part',
        'Package','Solder Joint' unindexed,'Manufacturer','Library Type','Description','Datasheet' unindexed,
        'Price' unindexed,'Stock' unindexed, tokenize="trigram")""")
    con.execute("CREATE TABLE meta('filename','size','partcount','date','last_update')")
    con.execute("INSERT INTO meta VALUES('cache.sqlite3', 1, 3, '2026-11-26', '2026-11-26T16:03:37')")
    rows = [
        ("C780769", "Power", "DC-DC", "AP63203WU-7", "TSOT-23-6", "6", "Diodes Inc", "Extended",
         "2A 3.3V Buck", "https://example.invalid/ap.pdf", "1-9:1.346,10-29:1.202", "2"),
        ("C6186", "Power", "LDO", "AMS1117-3.3", "SOT-223", "4", "AMS", "Basic",
         "1A 3.3V LDO", "https://example.invalid/ams.pdf", "1-9:0.12", "250000"),
        ("C99999", "Power", "LDO", "XC6206P332MR", "SOT-23", "3", "Torex", "Extended",
         "0.2A 3.3V LDO", "https://example.invalid/xc.pdf", "1-9:0.05", "90000"),
    ]
    con.executemany("INSERT INTO parts VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    monkeypatch.setenv("AGENTIC_PCB_PARTS_DB", str(path))
    return path


def test_search_ranks_basic_first_and_filters(db, capsys):
    assert cli_main(["parts", "search", "3.3V", "LDO", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["snapshot"]["date"] == "2026-11-26"
    assert [p["lcsc"] for p in out["parts"]] == ["C6186", "C99999"]
    assert cli_main(["parts", "search", "3.3V", "--basic", "--json"]) == 0
    assert [p["lcsc"] for p in json.loads(capsys.readouterr().out)["parts"]] == ["C6186"]
    assert cli_main(["parts", "search", "3.3V", "--in-stock", "100", "--package", "SOT-23", "--json"]) == 0
    assert [p["lcsc"] for p in json.loads(capsys.readouterr().out)["parts"]] == ["C99999"]   # SOT-223 is not SOT-23


def test_show_reports_stock_price_and_missing(db, capsys):
    assert cli_main(["parts", "show", "C780769", "c0000001"]) == 0
    text = capsys.readouterr().out
    assert "snapshot 2026-11-26" in text and "stock        2" in text and "USD 1.346" in text
    assert "C0000001: not in the catalogue snapshot" in text


def test_db_is_opened_read_only(db):
    con = parts.connect(db)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("DELETE FROM meta")


def test_missing_db_says_unverified(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTIC_PCB_PARTS_DB", str(tmp_path / "nope.db"))
    monkeypatch.setattr(parts, "DEFAULT_DB", tmp_path / "also-nope.db")
    assert cli_main(["parts", "info"]) == 2
    assert "unverified" in capsys.readouterr().err

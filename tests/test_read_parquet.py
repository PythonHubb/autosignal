import sys
from pathlib import Path

import pandas as pd

from autosignal.pipeline import runner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import read_parquet  # noqa: E402

FIXTURE = "tests/fixtures/sample_raw.tsv"


def test_reads_only_the_columns_and_rows_it_needs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)
    runner.run_pipeline(FIXTURE, db_path=tmp_path / "a.db", out_root=tmp_path)
    path = tmp_path / "data" / "clean" / "complaints.parquet"
    full = pd.read_parquet(path)
    want = full[(full["make"] == "HONDA") & (full["model_year"] == 2018)]
    part = read_parquet.read(path, "honda", 2018)
    assert list(part.columns) == read_parquet.COLUMNS and len(part) == len(want) > 0
    assert sorted(part["odino"]) == sorted(want["odino"])
    read_parquet.main(["--make", "HONDA", "--year", "2018", "--file", str(path), "--benchmark"])
    shown = capsys.readouterr().out
    assert "full read" in shown and f"{len(want):,}" in shown and "MB" in shown


def test_a_normal_call_never_reads_the_whole_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)
    runner.run_pipeline(FIXTURE, db_path=tmp_path / "a.db", out_root=tmp_path)
    path = tmp_path / "data" / "clean" / "complaints.parquet"
    calls, real = [], pd.read_parquet
    monkeypatch.setattr(read_parquet.pd, "read_parquet", lambda *a, **k: calls.append(k) or real(*a, **k))
    read_parquet.main(["--make", "HONDA", "--year", "2018", "--file", str(path)])
    assert calls and all(k.get("columns") == read_parquet.COLUMNS and k.get("filters") for k in calls)
    assert "full read" not in capsys.readouterr().out
    calls.clear()
    read_parquet.main(["--make", "HONDA", "--file", str(path), "--benchmark"])
    assert any("columns" not in k for k in calls) and "full read" in capsys.readouterr().out

from pathlib import Path

import pandas as pd
import pytest

from src.tools.risk_free import weo_inflationdiff as weo


class DummyWEO:
    dataframe = pd.DataFrame(
        [
            {"WEO Subject Code": "NGDP_D", "ISO": "USA", "2022": 100.0, "2023": 105.0},
            {"WEO Subject Code": "NGDP_D", "ISO": "GBR", "2022": 102.0, "2023": 110.0},
        ]
    )

    def __init__(self, path: str):
        self.df = DummyWEO.dataframe.copy()


def test_determine_weo_vintage_april_cutoff():
    assert weo.determine_weo_vintage("2024-02-01") == (2023, 2)
    assert weo.determine_weo_vintage("2024-08-15") == (2024, 1)


def test_fetch_inflation_differential_local_file(tmp_path, monkeypatch):
    monkeypatch.setattr(weo, "WEO", DummyWEO)
    monkeypatch.setattr(weo, "download", lambda year, release: (_ for _ in ()).throw(RuntimeError("should not download")))

    local_file = tmp_path / "weoapr2024all.xls"
    local_file.write_text("placeholder")

    result = weo.fetch_inflation_differential(
        base_iso="USA",
        target_iso="GBR",
        valuation_date="2024-06-30",
        weo_directory=str(tmp_path),
    )

    assert "error" not in result
    # USA inflation: ((105/100)-1)*100 = 5%
    # GBR inflation: ((110/102)-1)*100 ≈ 7.843%
    assert result["differential"] == pytest.approx(2.84, rel=0.01)
    assert result["data_vintage"].endswith("2024")
    assert result["base_country"] == "USA"
    assert result["target_country"] == "GBR"


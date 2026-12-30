import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import main as api_main


def _mock_response(status_code: int, payload: dict):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.text = str(payload)
    return resp


def test_enrich_stock_summary_foreign_units_and_non_regular_ratio():
    payload = {
        "data": [
            {
                "StockCode": "LOWP",
                "Volume": 100000,
                "Value": 5000000,
                "Low": 50,
                "High": 51,
                "Close": 50,
                "ForeignBuy": 300000,
                "ForeignSell": 100000,
                "NonRegularValue": 1000000,
            },
            {
                "StockCode": "BBCA",
                "Volume": 1000000,
                "Value": 9500000000,
                "Low": 9400,
                "High": 9600,
                "Close": 9500,
                "ForeignBuy": 200000,
                "ForeignSell": 50000,
                "NonRegularValue": 0,
            },
            {
                "StockCode": "BADU",
                "Volume": 1000,
                "Value": 100000,
                "Low": 100,
                "High": 100,
                "Close": 100,
                "ForeignBuy": 900000,
                "ForeignSell": 100000,
            },
            {
                "StockCode": "ZERO",
                "Volume": 500,
                "Value": 50000,
                "Low": 100,
                "High": 100,
                "Close": 100,
                "ForeignBuy": 0,
                "ForeignSell": 0,
            },
        ]
    }
    enriched = api_main._enrich_stock_summary_payload(payload)
    by_code = {row["StockCode"]: row for row in enriched["data"]}

    assert by_code["LOWP"]["foreign_unit"] == "idr"
    assert by_code["LOWP"]["foreign_net_idr"] == 200000.0
    assert by_code["LOWP"]["non_regular_ratio"] == 0.2

    assert by_code["BBCA"]["foreign_unit"] == "shares"
    assert by_code["BBCA"]["foreign_net_idr"] == 1425000000.0

    assert by_code["BADU"]["foreign_unit"] == "ambiguous"
    assert by_code["BADU"]["foreign_net_idr"] is None

    assert by_code["ZERO"]["foreign_unit"] == "zero"
    assert by_code["ZERO"]["foreign_net_idr"] == 0.0


def test_index_summary_normalizes_and_uses_ttl_cache(monkeypatch):
    api_main._IDX_CACHE.clear()
    monkeypatch.delenv("SCRAPEDO_TOKEN", raising=False)
    monkeypatch.delenv("IDX_PROXY_URL", raising=False)
    monkeypatch.delenv("IDX_PROXY", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)

    mock_payload = {
        "recordsTotal": 2,
        "data": [
            {
                "IndexCode": "composite",
                "Previous": "7100.5",
                "Highest": 7150,
                "Lowest": 7080,
                "Close": "7135.25",
                "Change": 34.75,
                "PerCent": 0.49,
                "Volume": 15000000000,
                "Value": 12000000000000,
                "Frequency": 1100000,
                "MarketCapital": 12000000000000000,
            },
            {
                "IndexCode": "LQ45",
                "Previous": 920,
                "Highest": 930,
                "Lowest": 918,
                "Close": 928,
                "Change": 8,
                "PerCent": 0.87,
                "Volume": 3500000000,
                "Value": 6500000000000,
                "Frequency": 320000,
                "MarketCapital": 6000000000000000,
            },
        ],
    }

    fake_client = AsyncMock()
    fake_client.get.return_value = _mock_response(200, mock_payload)
    fake_ctx = AsyncMock()
    fake_ctx.__aenter__.return_value = fake_client
    fake_ctx.__aexit__.return_value = None

    with patch.object(api_main.httpx, "AsyncClient", return_value=fake_ctx):
        first = asyncio.run(api_main.get_idx_index_summary(length=50, start=0, date="2026-12-29"))
        second = asyncio.run(api_main.get_idx_index_summary(length=50, start=0, date="2026-12-29"))

    assert fake_client.get.call_count == 1
    assert first["by_code"]["COMPOSITE"]["Close"] == 7135.25
    assert first["by_code"]["COMPOSITE"]["Volume"] == 15000000000.0
    assert second["by_code"]["LQ45"]["PerCent"] == 0.87


def test_fetch_idx_primary_maps_cloudflare_403_to_502(monkeypatch):
    api_main._IDX_CACHE.clear()
    monkeypatch.delenv("SCRAPEDO_TOKEN", raising=False)
    monkeypatch.delenv("IDX_PROXY_URL", raising=False)
    monkeypatch.delenv("IDX_PROXY", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)

    fake_client = AsyncMock()
    fake_client.get.return_value = _mock_response(403, {"error": "cf"})
    fake_ctx = AsyncMock()
    fake_ctx.__aenter__.return_value = fake_client
    fake_ctx.__aexit__.return_value = None

    with patch.object(api_main.httpx, "AsyncClient", return_value=fake_ctx):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(api_main.get_idx_stock_summary(length=10, start=0, date="20261229"))

    assert exc.value.status_code == 502
    assert "IDX_PROXY_URL" in exc.value.detail

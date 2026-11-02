from __future__ import annotations

import gzip
import json
from typing import Any

import pytest

from app.clients import UpstreamError, latlon_to_tile, reinfolib
from app.tools import INPUT_MODELS, TOOLS, call_tool


def test_latlon_to_tile_vectors() -> None:
    assert latlon_to_tile(35.681236, 139.767125, 14) == (14552, 6451)
    assert latlon_to_tile(0, 0, 1) == (1, 1)
    assert latlon_to_tile(0, 0, 0) == (0, 0)


def test_reinfolib_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REINFOLIB_API_KEY", "test-key")
    monkeypatch.setattr("app.clients._request_json", lambda *args, **kwargs: {"ok": True})
    assert reinfolib("XKT001", {}) == {"ok": True}
    with pytest.raises(UpstreamError, match="invalid MLIT endpoint"):
        reinfolib("XXX999", {})


def test_appraisal_reports_validation_and_gzip(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="division"):
        INPUT_MODELS["reinfolib_appraisal_reports"].model_validate(
            {"year": 2024, "area": "01", "division": "01"}
        )
    with pytest.raises(ValueError, match="year"):
        INPUT_MODELS["reinfolib_appraisal_reports"].model_validate(
            {"year": 2021, "area": "01", "division": "00"}
        )

    captured: dict[str, Any] = {}

    def fake_request_bytes(service: str, method: str, url: str, **kwargs: Any) -> bytes:
        captured["url"] = url
        captured["params"] = kwargs["params"]
        return gzip.compress(json.dumps([{"id": 1}]).encode())

    monkeypatch.setenv("REINFOLIB_API_KEY", "test-key")
    monkeypatch.setattr("app.clients._request_bytes", fake_request_bytes)
    assert call_tool("reinfolib_appraisal_reports", {"year": 2024, "area": 1, "division": "00"}) == {
        "count": 1,
        "records": [{"id": 1}],
        "truncated": False,
    }
    assert captured["url"].endswith("/XCT001")


def test_appraisal_reports_accepts_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"status": "OK", "data": [{"id": 1}]}

    def fake_request_bytes(*args: Any, **kwargs: Any) -> bytes:
        return gzip.compress(json.dumps(payload).encode())

    monkeypatch.setenv("REINFOLIB_API_KEY", "test-key")
    monkeypatch.setattr("app.clients._request_bytes", fake_request_bytes)
    assert reinfolib("XCT001", {}) == [{"id": 1}]


def test_land_price_points_requires_year(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match=r"\byear:"):
        call_tool("reinfolib_land_price_points", {"z": 14, "x": 1, "y": 2})

    captured: dict[str, Any] = {}

    def fake_reinfolib(endpoint_id: str, params: dict[str, Any]) -> dict[str, Any]:
        captured["endpoint_id"] = endpoint_id
        captured["params"] = params
        return {"type": "FeatureCollection", "features": []}

    monkeypatch.setattr("app.tools.reinfolib", fake_reinfolib)
    call_tool("reinfolib_land_price_points", {"z": 14, "x": 1, "y": 2, "year": 2025})
    assert captured["endpoint_id"] == "XPT002"
    assert captured["params"]["year"] == "2025"


def test_price_points_period_validation() -> None:
    args = {"z": 14, "x": 1, "y": 2, "from": "20231", "to": "202322"}
    with pytest.raises(ValueError, match=r"\bto:"):
        call_tool("reinfolib_price_points", args)


def test_tile_data_truncation_and_enum(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "id": index} for index in range(101)],
    }
    monkeypatch.setenv("REINFOLIB_API_KEY", "test-key")
    monkeypatch.setattr("app.clients._request_json", lambda *args, **kwargs: payload)
    result = call_tool("reinfolib_tile_data", {"dataset": "XKT001", "z": 14, "x": 1, "y": 2})
    assert result["totalFeatures"] == 101
    assert len(result["features"]) == 100
    assert result["truncated"] is True

    with pytest.raises(ValueError, match="dataset"):
        call_tool("reinfolib_tile_data", {"dataset": "XXX999", "z": 14, "x": 1, "y": 2})


def test_tool_definitions_total_37() -> None:
    assert len(TOOLS) == 37
    assert len(INPUT_MODELS) == 37

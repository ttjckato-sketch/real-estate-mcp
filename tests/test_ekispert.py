from __future__ import annotations

import pytest

from app.clients import UpstreamError, ekispert_station
from app.config import configured_all
from app.tools import INPUT_MODELS, TOOLS, call_tool


def test_ekispert_station_normalizes_points_and_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_request_json(*args: object, **kwargs: object) -> dict[str, object]:
        captured.update({"url": args[2], "params": kwargs["params"]})
        return {
            "ResultSet": {
                "Point": [
                    {
                        "Station": {"code": "22815", "Name": "福山", "Yomi": "ふくやま", "Type": "train"},
                        "Prefecture": {"code": "34", "Name": "広島県"},
                        "GeoPoint": {"lati_d": "34.486111", "longi_d": "133.362222", "gcs": "wgs84"},
                        "Line": [{"Name": "山陽新幹線"}, {"Name": "山陽本線"}],
                    }
                ]
            }
        }

    monkeypatch.setenv("EKISPERT_API_KEY", "dummy-key")
    monkeypatch.setattr("app.clients._request_json", fake_request_json)
    result = ekispert_station("福山", prefecture_code="34", limit=20)

    assert captured["url"] == "https://api.ekispert.jp/v1/json/station"
    assert captured["params"]["key"] == "dummy-key"
    assert captured["params"]["gcs"] == "wgs84"
    assert result["count"] == 1
    assert result["stations"] == [{
        "code": "22815",
        "name": "福山",
        "yomi": "ふくやま",
        "type": "train",
        "prefecture_code": "34",
        "prefecture_name": "広島県",
        "lat": 34.486111,
        "lon": 133.362222,
        "lines": ["山陽新幹線", "山陽本線"],
    }]


def test_ekispert_station_normalizes_single_point(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request_json(*args: object, **kwargs: object) -> dict[str, object]:
        return {
            "ResultSet": {
                "Point": {
                    "Station": {"code": "22815", "Name": "福山"},
                    "Prefecture": {"code": "34", "Name": "広島県"},
                    "GeoPoint": {"lati_d": "34.5", "longi_d": "133.4"},
                    "Line": {"Name": "山陽本線"},
                }
            }
        }

    monkeypatch.setenv("EKISPERT_API_KEY", "dummy-key")
    monkeypatch.setattr("app.clients._request_json", fake_request_json)
    result = ekispert_station("福山")
    assert result["count"] == 1
    assert result["stations"][0]["lines"] == ["山陽本線"]
    assert result["stations"][0]["lat"] == 34.5


def test_ekispert_station_name_only_excludes_empty_optional_params(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_request_json(*args: object, **kwargs: object) -> dict[str, object]:
        captured.update({"url": args[2], "params": kwargs["params"]})
        return {"ResultSet": {"Point": []}}

    monkeypatch.setenv("EKISPERT_API_KEY", "dummy-key")
    monkeypatch.setattr("app.clients._request_json", fake_request_json)
    result = ekispert_station("福山")

    params = captured["params"]
    assert params["key"] == "dummy-key"
    assert params["name"] == "福山"
    assert params["offset"] == 1
    assert params["gcs"] == "wgs84"
    assert "code" not in params
    assert "prefectureCode" not in params
    assert result["count"] == 0


def test_ekispert_station_error_is_represented_as_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request_json(*args: object, **kwargs: object) -> dict[str, object]:
        return {"ResultSet": {"Error": {"code": "400", "Message": "invalid parameter"}}}

    monkeypatch.setenv("EKISPERT_API_KEY", "dummy-key")
    monkeypatch.setattr("app.clients._request_json", fake_request_json)
    with pytest.raises(UpstreamError, match="Ekispert API returned an error"):
        call_tool("ekispert_station", {"name": "福山"})


def test_ekispert_configuration_and_tool_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EKISPERT_API_KEY", raising=False)
    assert configured_all()["ekispert"] is False
    assert len(TOOLS) == 37
    assert len(INPUT_MODELS) == 37


def test_ekispert_station_requires_name_or_code() -> None:
    with pytest.raises(ValueError, match="name or code is required"):
        call_tool("ekispert_station", {"limit": 20})

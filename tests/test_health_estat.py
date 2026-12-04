from __future__ import annotations

import time

import pytest

import app.tools as tools
from app.clients import UpstreamError


OTHER_PROVIDERS = (
    "reinfolib",
    "nta",
    "dobox_search",
    "japanpost_postal_lookup",
    "gspace_search_datasets",
    "yahoo_geocode",
    "egov_law_search",
    "jshis_hazard",
    "plateau_city_info",
    "gsi_elevation",
    "kkj_search_procurements",
    "ekispert_station",
)

CONFIG_KEYS = (
    "reinfolib",
    "nta_houjin",
    "hiroshima_dobox",
    "estat",
    "japanpost",
    "gspace",
    "yahoo",
    "egov",
    "jshis",
    "plateau",
    "gsi",
    "kkj",
    "ekispert",
)


@pytest.fixture
def all_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    status = {name: {"configured": True, "missing": []} for name in CONFIG_KEYS}
    monkeypatch.setattr(tools, "configuration_status", lambda: status)
    monkeypatch.setattr(tools, "configured_all", lambda: {name: True for name in CONFIG_KEYS})
    for name in OTHER_PROVIDERS:
        monkeypatch.setattr(tools, name, lambda *args, **kwargs: {"count": 1})


def test_health_estat_ok_when_normal_frame_responds(
    all_configured: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[float | None] = []

    def fake_estat(*args: object, **kwargs: object) -> dict[str, int]:
        calls.append(kwargs.get("timeout"))
        return {"count": 1}

    monkeypatch.setattr(tools, "estat_search_stats", fake_estat)
    result = tools.call_tool("health", {})

    assert result["estat_status"] == "ok"
    assert result["providers"]["estat"]["ok"] is True
    assert result["all_ok"] is True
    assert calls == [tools.HEALTH_ESTAT_EXTENDED_SECONDS]


def test_health_estat_slow_only_in_extended_frame(
    all_configured: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_estat(*args: object, **kwargs: object) -> dict[str, int]:
        time.sleep(0.02)
        return {"count": 1}

    monkeypatch.setattr(tools, "estat_search_stats", fake_estat)
    monkeypatch.setattr(tools, "HEALTH_ESTAT_NORMAL_SECONDS", 0.01)
    monkeypatch.setattr(tools, "HEALTH_ESTAT_EXTENDED_SECONDS", 0.05)
    result = tools.call_tool("health", {})

    assert result["estat_status"] == "slow"
    assert result["providers"]["estat"]["estat_status"] == "slow"
    assert result["all_ok"] is True


def test_health_estat_timeout_when_no_response(
    all_configured: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_estat(*args: object, **kwargs: object) -> dict[str, int]:
        raise UpstreamError("estat", None, "estat request timed out")

    monkeypatch.setattr(tools, "estat_search_stats", fake_estat)
    monkeypatch.setattr(tools, "HEALTH_ESTAT_EXTENDED_SECONDS", 0.05)
    result = tools.call_tool("health", {})

    assert result["estat_status"] == "timeout"
    assert result["providers"]["estat"]["ok"] is False
    assert result["all_ok"] is True

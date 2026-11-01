from __future__ import annotations

from typing import Any

import pytest

from app.clients import UpstreamError, ksj_datasets, ksj_download_links
from app.tools import INPUT_MODELS, TOOLS, call_tool


def original_package(name: str, filename: str, size: int) -> dict[str, Any]:
    return {
        "name": name,
        "title": f"福山市（広島法務局福山支局）登記所備付地図データ {name}",
        "resources": [
            {"name": filename, "url": f"https://example.com/{filename}", "size": size},
            {"name": "summary.pdf", "url": "https://example.com/summary.pdf", "size": 123},
        ],
    }


def converted_package() -> dict[str, Any]:
    return {
        "name": "aigid-moj-34207",
        "resources": [
            {"name": "34207_福山市_公共座標3系_筆R_2024.geojson", "format": "GeoJSON", "size": 397372749, "url": "https://example.com/parcel.geojson"},
            {"name": "34207_福山市_公共座標3系_筆R_2024_shp.zip", "format": "SHP", "size": 58006851, "url": "https://example.com/parcel_shp.zip"},
            {"name": "description.pdf", "format": "PDF", "size": 1000, "url": "https://example.com/description.pdf"},
        ],
    }


def converted_titled_package() -> dict[str, Any]:
    return converted_package() | {"title": "広島県-福山市"}


def test_moj_selects_latest_and_includes_converted(monkeypatch: pytest.MonkeyPatch) -> None:
    packages = [
        original_package("houmusyouchizu-2025-1-1596", "34207-2404-2025.zip", 347211944),
        original_package("houmusyouchizu-2026-1-1596", "34207-2404-2026.zip", 347211945),
    ]

    def fake_search(base: str, query: str, rows: int) -> dict[str, Any]:
        assert query == '"福山市" 登記所備付地図'
        assert rows == 10
        return {"results": packages}

    def fake_show(base: str, package_id: str) -> dict[str, Any]:
        assert package_id == "aigid-moj-34207"
        return converted_package()

    monkeypatch.setattr("app.clients.ckan_package_search", fake_search)
    monkeypatch.setattr("app.clients.ckan_package_show", fake_show)
    result = call_tool("moj_parcel_datasets", {"query": "福山市"})
    assert result["city_code"] == "34207"
    assert result["city_name"] == "福山市"
    assert result["original"]["dataset_name"] == "houmusyouchizu-2026-1-1596"
    assert result["original"]["resources"] == [{
        "filename": "34207-2404-2026.zip",
        "size_bytes": 347211945,
        "size_mb": 347.2,
        "url": "https://example.com/34207-2404-2026.zip",
        "year": 2026,
    }]
    assert result["converted"]["resources"][0]["filename"].endswith(".geojson")
    assert result["converted"]["resources"][0]["size_bytes"] == 397372749
    assert all(not item["filename"].endswith(".pdf") for item in result["converted"]["resources"])
    assert len(result["notes"]) == 3


def test_moj_requires_selector_and_city_code_only(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="one of city_code or query"):
        call_tool("moj_parcel_datasets", {})

    captured: dict[str, Any] = {}

    def fake_search(base: str, query: str, rows: int) -> dict[str, Any]:
        captured["query"] = query
        return {"results": [original_package("houmusyouchizu-2025-1-1596", "34207-2404-2025.zip", 347211944)]}

    def fake_show(base: str, package_id: str) -> dict[str, Any]:
        captured["converted_id"] = package_id
        return converted_package()

    monkeypatch.setattr("app.clients.ckan_package_search", fake_search)
    monkeypatch.setattr("app.clients.ckan_package_show", fake_show)
    result = call_tool("moj_parcel_datasets", {"city_code": "34207"})
    assert captured == {"query": "登記所備付地図", "converted_id": "aigid-moj-34207"}
    assert result["city_code"] == "34207"


def test_moj_city_code_resolves_name_from_converted_then_finds_original(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, int]] = []
    shown: list[str] = []

    def fake_search(base: str, query: str, rows: int) -> dict[str, Any]:
        calls.append((base, query, rows))
        if query == '"福山市" 登記所備付地図':
            return {"results": [original_package("houmusyouchizu-2026-1-1596", "34207-2404-2026.zip", 347211945)]}
        return {"results": []}

    def fake_show(base: str, package_id: str) -> dict[str, Any]:
        shown.append(package_id)
        assert package_id == "aigid-moj-34207"
        return converted_titled_package()

    monkeypatch.setattr("app.clients.ckan_package_search", fake_search)
    monkeypatch.setattr("app.clients.ckan_package_show", fake_show)
    result = call_tool("moj_parcel_datasets", {"city_code": "34207"})
    assert calls == [("https://www.geospatial.jp/ckan/api/3/action", '"福山市" 登記所備付地図', 10)]
    assert shown == ["aigid-moj-34207"]
    assert result["city_code"] == "34207"
    assert result["city_name"] == "福山市"
    assert result["original"]["dataset_name"] == "houmusyouchizu-2026-1-1596"


def test_moj_no_match_returns_empty_result(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fail_show(base: str, package_id: str) -> dict[str, Any]:
        captured["package_id"] = package_id
        raise UpstreamError("ckan", 404, "not found")

    monkeypatch.setattr("app.clients.ckan_package_search", lambda *args: {"results": []})
    monkeypatch.setattr("app.clients.ckan_package_show", fail_show)
    result = call_tool("moj_parcel_datasets", {"city_code": "99999"})
    assert result == {
        "city_code": "99999",
        "city_name": None,
    } | {
        "original": None,
        "converted": None,
        "notes": [
            "原典XMLは全筆を含むが、座標を持たない公図（地図に準ずる図面）も含む",
            "変換版（GeoJSON/SHP）は公共座標を持つ筆のみ",
            "ファイルが大きいため、ダウンロードと解析はPC側で行うこと",
        ],
    }
    assert captured == {"package_id": "aigid-moj-99999"}


def test_ksj_catalog_and_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    all_catalog = ksj_datasets(None)["datasets"]
    assert len(all_catalog) == 11
    assert [item["code"] for item in all_catalog] == [
        "N03", "N02", "P11", "P12", "L03-a", "L03-b", "W05", "W07", "A09", "A10", "C02"
    ]
    assert ksj_datasets("交通")["total"] == 3
    assert ksj_datasets("河川")["total"] == 0

    html = """<script>
    DownLd('427MB','N03-20230101_GML.zip','../data/N03/N03-2023/N03-20230101_GML.zip' ,this);
    DownLd('41.5MB','N03-20230101_34_GML.zip','../data/N03/N03-2023/N03-20230101_34_GML.zip' ,this);
    DownLd('40MB','N03-20240101_34_GML.zip','../data/N03/N03-2024/N03-20240101_34_GML.zip' ,this);
    DownLd('39MB','N03-20230101_34_GML-shp.zip','/ksj/gml/data/N03/N03-2023/N03-20230101_34_GML-shp.zip' ,this);
    DownLd('1MB','N03-20230101_01_GML.zip','../data/N03/N03-2023/N03-20230101_01_GML.zip' ,this);
    DownLd('2MB','N03-20230101_34_GML-alt.zip','data/N03/N03-2023/N03-20230101_34_GML-alt.zip' ,this);
    </script>"""
    monkeypatch.setattr("app.clients.fetch_text", lambda url: html)
    result = ksj_download_links("N03", "34", 2023)
    assert result["total"] == 6
    assert result["returned"] == 3
    assert result["truncated"] is False
    assert [item["url"] for item in result["links"]] == [
        "https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2023/N03-20230101_34_GML.zip",
        "https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2023/N03-20230101_34_GML-shp.zip",
        "https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2023/N03-20230101_34_GML-alt.zip",
    ]


def test_ksj_unknown_code_and_empty_datalist(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="code"):
        call_tool("ksj_download_links", {"code": "XXX"})
    monkeypatch.setattr("app.clients.fetch_text", lambda url: "<html></html>")
    with pytest.raises(UpstreamError, match="no KSJ download links"):
        call_tool("ksj_download_links", {"code": "N03"})


def test_tool_definitions_total_36() -> None:
    assert len(TOOLS) == 36
    assert len(INPUT_MODELS) == 36

from __future__ import annotations

import time
from typing import Any, Callable, Literal, Type

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .clients import (
    dobox_get_dataset,
    dobox_search,
    egov_law_get,
    egov_law_revisions,
    egov_law_search,
    estat_get_stats,
    estat_search_stats,
    gsi_coordinate_convert,
    gsi_distance,
    gsi_elevation,
    gspace_get_dataset,
    gspace_get_resource,
    gspace_search_datasets,
    ksj_datasets,
    ksj_download_links,
    moj_parcel_datasets,
    jshis_ground_info,
    jshis_hazard,
    japanpost_address_search,
    japanpost_postal_lookup,
    kkj_search_procurements,
    UpstreamError,
    nta,
    plateau_city_info,
    plateau_search,
    latlon_to_tile,
    reinfolib,
    yahoo_geocode,
    yahoo_local_search,
    yahoo_reverse_geocode,
    ekispert_station,
)
from .config import configured, configured_all, configuration_status
from .security import safe_error


class ToolInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class EmptyInput(ToolInput):
    pass


class AreaInput(ToolInput):
    area: str = Field(description="Two-digit Japanese prefecture code, for example 34 for Hiroshima.", pattern=r"^[0-9]{2}$")


class TransactionsInput(ToolInput):
    year: int = Field(description="Transaction year (2005 or later).", ge=2005, le=2100)
    city: str | None = Field(default=None, description="Five-digit municipality code, for example 34207.", pattern=r"^[0-9]{5}$")
    area: str | None = Field(default=None, description="Two-digit prefecture code.", pattern=r"^[0-9]{2}$")
    station: str | None = Field(default=None, description="Station name or station identifier accepted by MLIT.", max_length=100)
    quarter: int | None = Field(default=None, description="Quarter from 1 to 4.", ge=1, le=4)
    price_classification: str | None = Field(default=None, description="01 for transaction prices or 02 for contract prices.", pattern=r"^(01|02)$")

    @model_validator(mode="after")
    def require_location(self) -> "TransactionsInput":
        if not any((self.city, self.area, self.station)):
            raise ValueError("one of city, area, station is required")
        return self


REINFOLIB_TILE_DATASETS = {
    "XKT001": "都市計画区域・区域区分",
    "XKT002": "用途地域",
    "XKT003": "立地適正化計画",
    "XKT004": "小学校区",
    "XKT005": "中学校区",
    "XKT006": "学校",
    "XKT007": "保育園・幼稚園等",
    "XKT010": "医療機関",
    "XKT011": "福祉施設",
    "XKT013": "将来推計人口250mメッシュ",
    "XKT014": "防火・準防火地域",
    "XKT015": "駅別乗降客数",
    "XKT016": "災害危険区域",
    "XKT017": "図書館",
    "XKT018": "市区町村役場及び集会施設等",
    "XKT019": "自然公園地域",
    "XKT020": "大規模盛土造成地",
    "XKT021": "地すべり防止地区",
    "XKT022": "急傾斜地崩壊危険区域",
    "XKT023": "地区計画",
    "XKT024": "高度利用地区",
    "XKT025": "液状化発生傾向図",
    "XKT026": "洪水浸水想定区域",
    "XKT027": "高潮浸水想定区域",
    "XKT028": "津波浸水想定",
    "XKT029": "土砂災害警戒区域",
    "XKT030": "都市計画道路",
    "XKT031": "人口集中地区",
    "XGT001": "指定緊急避難場所",
    "XST001": "災害履歴",
    "XNT001": "特別注視区域",
}


class AppraisalReportsInput(ToolInput):
    year: int = Field(description="Appraisal report year (2022-2026).", ge=2022, le=2026)
    area: str = Field(description="Two-digit Japanese prefecture code.", pattern=r"^[0-9]{2}$")
    division: Literal["00", "03", "05", "07", "09", "10", "13", "20"] = Field(
        description="Use classification: 00 residential, 03 prospective residential, 05 commercial, 07 quasi-industrial, 09 industrial, 10 residential in urbanization control area, 13 current woodland, or 20 woodland."
    )

    @field_validator("area", mode="before")
    @classmethod
    def normalize_area(cls, value: Any) -> Any:
        if isinstance(value, int):
            return f"{value:02d}"
        return value


class ReinfolibTileInput(ToolInput):
    z: int = Field(description="Web Mercator zoom level.", ge=11, le=15)
    x: int | None = Field(default=None, description="Tile X coordinate.", ge=0)
    y: int | None = Field(default=None, description="Tile Y coordinate.", ge=0)
    latitude: float | None = Field(default=None, description="WGS84 latitude.", ge=-90, le=90)
    longitude: float | None = Field(default=None, description="WGS84 longitude.", ge=-180, le=180)

    @model_validator(mode="after")
    def require_tile(self) -> "ReinfolibTileInput":
        if self.x is not None and self.y is not None:
            return self
        if self.x is not None or self.y is not None:
            raise ValueError("x and y must be provided together")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be provided together")
        if self.latitude is None or self.longitude is None:
            raise ValueError("provide x/y or latitude/longitude")
        return self


class PricePointsInput(ReinfolibTileInput):
    from_period: str = Field(alias="from", description="Start period in YYYYQ format, for example 20231.", pattern=r"^\d{4}[1-4]$")
    to_period: str = Field(alias="to", description="End period in YYYYQ format, for example 20234.", pattern=r"^\d{4}[1-4]$")
    price_classification: Literal["01", "02"] | None = Field(default=None, description="01 for transaction prices or 02 for contract prices.")
    land_type_code: str | None = Field(
        default=None,
        description="Comma-delimited land type codes selected from 01, 02, 07, 10, and 11.",
        pattern=r"^(01|02|07|10|11)(,(01|02|07|10|11))*$",
    )

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="after")
    def require_period_order(self) -> "PricePointsInput":
        if self.to_period < self.from_period:
            raise ValueError("to must be greater than or equal to from")
        return self


class LandPricePointsInput(ReinfolibTileInput):
    year: int = Field(description="Required appraisal survey year in YYYY format.", ge=1995, le=2100)


class TileDataInput(ReinfolibTileInput):
    dataset: Literal[tuple(REINFOLIB_TILE_DATASETS.keys())] = Field(  # type: ignore[valid-type]
        description="REINFO tile dataset code; Japanese dataset names are listed in the tool description."
    )


class NtaNameInput(ToolInput):
    name: str = Field(description="Japanese corporation name to search.", min_length=1, max_length=200)
    address: str | None = Field(default=None, description="Two-digit prefecture or five-digit municipality code.", pattern=r"^([0-9]{2}|[0-9]{5})$")
    mode: int = Field(default=1, description="1 for prefix match, 2 for substring match.", ge=1, le=2)
    kind: str | None = Field(default=None, description="Optional NTA corporation type code.", max_length=10)
    target: int | None = Field(default=None, description="Optional search target: 1 name, 2 address, or 3 both.", ge=1, le=3)
    change: int = Field(default=0, description="Include historical names/addresses when set to 1.", ge=0, le=1)
    close: int = Field(default=1, description="Include closed corporations when set to 1.", ge=0, le=1)


class NtaNumbersInput(ToolInput):
    numbers: list[str] = Field(description="One to ten 13-digit Japanese corporate numbers.", min_length=1, max_length=10)
    history: bool = Field(default=False, description="Whether to include change history.")

    @field_validator("numbers")
    @classmethod
    def validate_numbers(cls, values: list[str]) -> list[str]:
        for value in values:
            if not value.isdigit() or len(value) != 13:
                raise ValueError("each corporate number must contain exactly 13 digits")
        return values


class DoboxSearchInput(ToolInput):
    keyword: str | None = Field(default=None, description="Keyword such as 福山市 or 土地利用.", max_length=200)
    page: int | None = Field(default=None, description="One-based result page.", ge=1)
    limit: int | None = Field(default=None, description="Maximum number of datasets, up to 100.", ge=1, le=100)


class DoboxDatasetInput(ToolInput):
    dataset_id: str | int = Field(description="DoboX dataset identifier.")

    @field_validator("dataset_id")
    @classmethod
    def validate_dataset_id(cls, value: str | int) -> str | int:
        if isinstance(value, bool):
            raise ValueError("dataset_id must be a non-empty string or integer")
        if isinstance(value, str) and not value.strip():
            raise ValueError("dataset_id must be non-empty")
        if isinstance(value, int) and value < 1:
            raise ValueError("dataset_id must be positive")
        return value


class ResearchInput(ToolInput):
    prefecture_code: str = Field(description="Two-digit Japanese prefecture code.", pattern=r"^[0-9]{2}$")
    municipality_code: str | None = Field(default=None, description="Optional five-digit municipality code.", pattern=r"^[0-9]{5}$")
    year: int = Field(description="MLIT transaction year.", ge=2005, le=2100)
    corporation_name: str | None = Field(default=None, description="Optional corporation name for NTA matching.", max_length=200)
    dobox_keyword: str | None = Field(default=None, description="Optional DoboX dataset keyword.", max_length=200)
    address: str | None = Field(default=None, description="Optional Japanese address for Japan Post and Yahoo geocoding.", max_length=200)
    postal_code: str | None = Field(default=None, description="Optional three-to-seven digit postal code or digital address.", pattern=r"^[A-Za-z0-9-]{3,64}$")
    estat_keyword: str | None = Field(default=None, description="Optional e-Stat table search keyword.", max_length=200)
    stats_code: str | None = Field(default=None, description="Optional e-Stat statistics data ID.", pattern=r"^[A-Za-z0-9_-]{4,100}$")
    area_code: str | None = Field(default=None, description="Optional e-Stat area code.", pattern=r"^[0-9]{2,5}$")
    gspace_query: str | None = Field(default=None, description="Optional G空間 dataset search keyword.", max_length=200)
    yahoo_query: str | None = Field(default=None, description="Optional Yahoo! local search keyword.", max_length=200)
    yahoo_latitude: float | None = Field(default=None, description="Optional latitude for Yahoo! reverse geocoding.", ge=-90, le=90)
    yahoo_longitude: float | None = Field(default=None, description="Optional longitude for Yahoo! reverse geocoding.", ge=-180, le=180)
    latitude: float | None = Field(default=None, description="Optional latitude for J-SHIS and GSI.", ge=-90, le=90)
    longitude: float | None = Field(default=None, description="Optional longitude for J-SHIS and GSI.", ge=-180, le=180)
    plateau_city_code: str | None = Field(default=None, description="Optional five-digit municipality code for PLATEAU.", pattern=r"^[0-9]{5}$")
    include_estat: bool = Field(default=False, description="Run e-Stat using estat_keyword or a default population search.")
    include_japanpost: bool = Field(default=False, description="Run Japan Post using postal_code or address.")
    include_gspace: bool = Field(default=False, description="Run G空間 using gspace_query or a default real-estate search.")
    include_yahoo: bool = Field(default=False, description="Run Yahoo! using address, yahoo_query, or reverse coordinates.")
    include_jshis: bool = Field(default=False, description="Run J-SHIS using latitude and longitude.")
    include_plateau: bool = Field(default=False, description="Run PLATEAU using plateau_city_code or municipality_code.")
    include_gsi: bool = Field(default=False, description="Run GSI elevation using latitude and longitude.")

    @model_validator(mode="after")
    def require_coordinate_pair(self) -> "ResearchInput":
        if (self.yahoo_latitude is None) != (self.yahoo_longitude is None):
            raise ValueError("yahoo_latitude and yahoo_longitude must be provided together")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be provided together")
        return self


class EstatSearchInput(ToolInput):
    keyword: str = Field(description="e-Stat table search keyword.", min_length=1, max_length=200)
    limit: int = Field(default=10, description="Maximum number of table summaries.", ge=1, le=50)
    start_position: int = Field(default=1, description="One-based e-Stat result start position.", ge=1)


class EstatGetInput(ToolInput):
    stats_code: str = Field(description="e-Stat statistics data ID.", min_length=4, max_length=100, pattern=r"^[A-Za-z0-9_-]{4,100}$")
    area_code: str | None = Field(default=None, description="Optional two-to-five digit area code.", pattern=r"^[0-9]{2,5}$")
    survey_year: int | None = Field(default=None, description="Optional survey year.", ge=1900, le=2100)
    limit: int = Field(default=50, description="Maximum number of returned values.", ge=1, le=100)
    start_position: int = Field(default=1, description="One-based data start position.", ge=1)


class JapanPostPostalInput(ToolInput):
    search_code: str = Field(description="At least three characters of postal code, digital address, or business postal code.", min_length=3, max_length=64, pattern=r"^[A-Za-z0-9-]{3,64}$")
    page: int = Field(default=1, description="One-based result page.", ge=1)
    limit: int = Field(default=20, description="Maximum number of addresses.", ge=1, le=100)


class JapanPostAddressInput(ToolInput):
    address: str = Field(description="Part of a Japanese address.", min_length=1, max_length=200)
    page: int = Field(default=1, description="One-based result page.", ge=1)
    limit: int = Field(default=20, description="Maximum number of addresses.", ge=1, le=100)


class GspaceSearchInput(ToolInput):
    query: str = Field(description="G空間 CKAN package search query.", min_length=1, max_length=200)
    rows: int = Field(default=10, description="Maximum number of dataset summaries.", ge=1, le=50)
    start: int = Field(default=0, description="Zero-based result offset.", ge=0)


class GspaceDatasetInput(ToolInput):
    dataset_id: str = Field(description="G空間 CKAN dataset name or ID.", min_length=1, max_length=200)


class GspaceResourceInput(ToolInput):
    resource_id: str = Field(description="G空間 CKAN resource ID.", min_length=1, max_length=200)


class YahooGeocodeInput(ToolInput):
    address: str = Field(description="Japanese address or place name.", min_length=1, max_length=200)


class YahooReverseInput(ToolInput):
    latitude: float = Field(description="WGS84 latitude.", ge=-90, le=90)
    longitude: float = Field(description="WGS84 longitude.", ge=-180, le=180)


class YahooLocalInput(ToolInput):
    query: str | None = Field(default=None, description="Facility or category keyword.", max_length=200)
    area_code: str | None = Field(default=None, description="Five-digit Japanese municipality area code.", pattern=r"^[0-9]{5}$")
    latitude: float | None = Field(default=None, description="Optional WGS84 latitude.", ge=-90, le=90)
    longitude: float | None = Field(default=None, description="Optional WGS84 longitude.", ge=-180, le=180)
    distance: int | None = Field(default=None, description="Optional search radius in kilometers.", ge=1, le=50)
    limit: int = Field(default=10, description="Maximum number of local results.", ge=1, le=50)

    @model_validator(mode="after")
    def require_search_target(self) -> "YahooLocalInput":
        if not (self.query or self.area_code or (self.latitude is not None and self.longitude is not None)):
            raise ValueError("one of query, area_code, or latitude/longitude is required")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be provided together")
        return self


class EgovLawSearchInput(ToolInput):
    query: str = Field(description="Law title or full-text keyword.", min_length=1, max_length=200)
    search_mode: Literal["title", "full_text"] = Field(default="title", description="Search law titles or full text.")
    law_type: str | None = Field(default=None, description="Optional comma-delimited e-Gov law type codes.", pattern=r"^[0-9,]+$")
    asof: str | None = Field(default=None, description="Optional as-of date in YYYY-MM-DD format.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    limit: int = Field(default=10, description="Maximum number of law matches.", ge=1, le=50)
    offset: int = Field(default=0, description="Zero-based result offset.", ge=0)


class EgovLawGetInput(ToolInput):
    law_id: str = Field(description="e-Gov law ID, law number, or revision ID.", min_length=1, max_length=200)
    element: str | None = Field(default=None, description="Optional law XML element selector such as MainProvision-Article[1].", max_length=200)
    asof: str | None = Field(default=None, description="Optional as-of date in YYYY-MM-DD format.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    json_format: Literal["light", "full"] = Field(default="light", description="Use the bounded light law JSON representation by default.")


class EgovLawRevisionsInput(ToolInput):
    law_id: str = Field(description="e-Gov law ID or law number.", min_length=1, max_length=200)


class JshisHazardInput(ToolInput):
    latitude: float = Field(description="WGS84 latitude.", ge=-90, le=90)
    longitude: float = Field(description="WGS84 longitude.", ge=-180, le=180)
    version: str = Field(default="Y2024", description="J-SHIS PSHM version, for example Y2024.", pattern=r"^Y20\d{2}$")
    probability_case: Literal["AVR", "MAX"] = Field(default="AVR", description="Average or maximum earthquake probability case.")
    earthquake_code: str = Field(default="TTL_MTTL", description="J-SHIS earthquake source code.", min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_]+$")
    hazard_attribute: str | None = Field(default=None, description="Optional single J-SHIS probability attribute such as T30_I55_PS.", max_length=80, pattern=r"^[A-Za-z0-9_]+$")
    epsg: str = Field(default="4326", description="Coordinate reference system code.", pattern=r"^[0-9]{4,5}$")


class JshisGroundInput(ToolInput):
    latitude: float = Field(description="WGS84 latitude.", ge=-90, le=90)
    longitude: float = Field(description="WGS84 longitude.", ge=-180, le=180)
    version: str = Field(default="V4", description="J-SHIS surface-ground version, for example V4.", pattern=r"^V[1-9][0-9]*$")
    epsg: str = Field(default="4326", description="Coordinate reference system code.", pattern=r"^[0-9]{4,5}$")


class PlateauSearchInput(ToolInput):
    query: str = Field(description="PLATEAU city, dataset, or keyword search term.", min_length=1, max_length=200)
    dataset_type: str | None = Field(default=None, description="Optional PLATEAU type: bldg, tran, luse, urf, dem, fld, or lsld.", pattern=r"^(bldg|tran|luse|urf|dem|fld|lsld)$")
    prefecture_code: str | None = Field(default=None, description="Optional two-digit prefecture code.", pattern=r"^[0-9]{2}$")
    city_code: str | None = Field(default=None, description="Optional five-digit municipality code.", pattern=r"^[0-9]{5}$")
    limit: int = Field(default=20, description="Maximum number of dataset summaries.", ge=1, le=50)


class PlateauCityInput(ToolInput):
    city_code: str = Field(description="Five-digit Japanese municipality code.", pattern=r"^[0-9]{5}$")


class GsiElevationInput(ToolInput):
    latitude: float = Field(description="WGS84 latitude.", ge=-90, le=90)
    longitude: float = Field(description="WGS84 longitude.", ge=-180, le=180)


class GsiDistanceInput(ToolInput):
    from_latitude: float = Field(description="WGS84 latitude of the first point.", ge=-90, le=90)
    from_longitude: float = Field(description="WGS84 longitude of the first point.", ge=-180, le=180)
    to_latitude: float = Field(description="WGS84 latitude of the second point.", ge=-90, le=90)
    to_longitude: float = Field(description="WGS84 longitude of the second point.", ge=-180, le=180)


class GsiCoordinateInput(ToolInput):
    direction: Literal["latlon_to_xy", "xy_to_latlon"] = Field(default="latlon_to_xy", description="Conversion direction.")
    latitude: float | None = Field(default=None, description="Latitude for latlon_to_xy.", ge=-90, le=90)
    longitude: float | None = Field(default=None, description="Longitude for latlon_to_xy.", ge=-180, le=180)
    public_x: float | None = Field(default=None, description="Plane rectangular public X for xy_to_latlon.")
    public_y: float | None = Field(default=None, description="Plane rectangular public Y for xy_to_latlon.")
    zone: int = Field(default=3, description="Japanese plane rectangular coordinate zone, 1 to 19.", ge=1, le=19)
    ref_frame: Literal[1, 2] = Field(default=2, description="Geodetic datum/reference frame used by GSI.")

    @model_validator(mode="after")
    def require_conversion_pair(self) -> "GsiCoordinateInput":
        if self.direction == "latlon_to_xy":
            if self.latitude is None or self.longitude is None:
                raise ValueError("latitude and longitude are required for latlon_to_xy")
        elif self.public_x is None or self.public_y is None:
            raise ValueError("public_x and public_y are required for xy_to_latlon")
        return self


class KkjSearchInput(ToolInput):
    keyword: str | None = Field(default=None, description="Keyword for procurement search.", max_length=200)
    project_name: str | None = Field(default=None, description="Optional project name selector.", max_length=200)
    organization_name: str | None = Field(default=None, description="Optional ordering organization selector.", max_length=200)
    prefecture_code: str | None = Field(default=None, description="Optional two-digit prefecture code.", pattern=r"^[0-9]{2}$")
    category: int | None = Field(default=None, description="1 goods, 2 construction, 3 services.", ge=1, le=3)
    procedure_type: int | None = Field(default=None, description="Optional KKJ procedure type code.", ge=1, le=99)
    publication_from: str | None = Field(default=None, description="Publication date lower bound YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    publication_to: str | None = Field(default=None, description="Publication date upper bound YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    deadline_from: str | None = Field(default=None, description="Tender deadline lower bound YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    deadline_to: str | None = Field(default=None, description="Tender deadline upper bound YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    limit: int = Field(default=20, description="Maximum number of procurement records.", ge=1, le=50)

    @model_validator(mode="after")
    def require_selector(self) -> "KkjSearchInput":
        if not any((self.keyword, self.project_name, self.organization_name, self.prefecture_code)):
            raise ValueError("one of keyword, project_name, organization_name, or prefecture_code is required")
        return self


class MojParcelDatasetsInput(ToolInput):
    city_code: str | None = Field(default=None, description="Five-digit municipality code, for example 34207.", pattern=r"^[0-9]{5}$")
    query: str | None = Field(default=None, description="Municipality or package name keyword.", min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_selector(self) -> "MojParcelDatasetsInput":
        if not any((self.city_code, self.query)):
            raise ValueError("one of city_code or query is required")
        return self


class KsjDatasetsInput(ToolInput):
    category: str | None = Field(default=None, description="Optional category substring.", min_length=1, max_length=100)


class KsjDownloadLinksInput(ToolInput):
    code: str = Field(description="KSJ dataset code.", pattern=r"^(N03|N02|P11|P12|L03-a|L03-b|W05|W06|W07|A09|A10|C02)$")
    pref_code: str | None = Field(default=None, description="Optional two-digit prefecture code.", pattern=r"^[0-9]{2}$")
    year: int | None = Field(default=None, description="Optional four-digit year.", ge=1000, le=9999)


class EkispertStationInput(ToolInput):
    name: str | None = Field(default=None, description="Station name for partial match.", min_length=1, max_length=100)
    code: str | None = Field(default=None, description="Ekispert station code.", min_length=1, max_length=20)
    prefecture_code: str | None = Field(default=None, description="Optional two-digit prefecture code.", pattern=r"^[0-9]{2}$")
    limit: int = Field(default=20, description="Maximum number of stations.", ge=1, le=100)

    @model_validator(mode="after")
    def require_station_selector(self) -> "EkispertStationInput":
        if not (self.name or self.code):
            raise ValueError("name or code is required")
        return self


ANN = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}

# Keep the order deterministic: clients may cache tools/list by this order.
TOOLS = [
    {
        "name": "health",
        "title": "API connection health",
        "description": "Check configuration and make small live read-only requests to all thirteen production data providers. all_ok is true only when the twelve non-e-Stat providers are configured and return live data; e-Stat is reported separately as estat_status and can be slow.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": ANN,
    },
    {
        "name": "reinfolib_municipalities",
        "title": "MLIT municipalities",
        "description": "List municipalities in a Japanese prefecture using the MLIT Real Estate Information Library XIT002 API.",
        "inputSchema": {
            "type": "object",
            "properties": {"area": {"type": "string", "pattern": "^[0-9]{2}$", "description": "Two-digit prefecture code."}},
            "required": ["area"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "reinfolib_transactions",
        "title": "MLIT real-estate transactions",
        "description": "Retrieve MLIT real-estate transaction or contract price information. Provide at least one of city, area, or station.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "year": {"type": "integer", "minimum": 2005, "maximum": 2100},
                "city": {"type": "string", "pattern": "^[0-9]{5}$"},
                "area": {"type": "string", "pattern": "^[0-9]{2}$"},
                "station": {"type": "string", "maxLength": 100},
                "quarter": {"type": "integer", "minimum": 1, "maximum": 4},
                "price_classification": {"type": "string", "enum": ["01", "02"]},
            },
            "required": ["year"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "nta_search_name",
        "title": "NTA corporation name search",
        "description": "Search Japanese corporations by name using the National Tax Agency Corporate Number Web-API Ver.4 XML endpoint.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 200},
                "address": {"type": "string", "pattern": "^([0-9]{2}|[0-9]{5})$"},
                "mode": {"type": "integer", "enum": [1, 2]},
                "kind": {"type": "string", "maxLength": 10},
                "target": {"type": "integer", "enum": [1, 2, 3]},
                "change": {"type": "integer", "enum": [0, 1]},
                "close": {"type": "integer", "enum": [0, 1]},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "nta_lookup_numbers",
        "title": "NTA corporation number lookup",
        "description": "Look up one to ten 13-digit Japanese corporate numbers through NTA Web-API Ver.4 /num.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "numbers": {"type": "array", "minItems": 1, "maxItems": 10, "items": {"type": "string", "pattern": "^[0-9]{13}$"}},
                "history": {"type": "boolean"},
            },
            "required": ["numbers"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "dobox_search_datasets",
        "title": "DoboX dataset search",
        "description": "Search authenticated Hiroshima Prefecture DoboX datasets for land use, planning, hazards, infrastructure, and related data.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "maxLength": 200},
                "page": {"type": "integer", "minimum": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "dobox_get_dataset",
        "title": "DoboX dataset detail",
        "description": "Retrieve one authenticated DoboX dataset detail record by ID.",
        "inputSchema": {
            "type": "object",
            "properties": {"dataset_id": {"oneOf": [{"type": "string", "minLength": 1}, {"type": "integer", "minimum": 1}]}},
            "required": ["dataset_id"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "real_estate_research",
        "title": "Integrated real-estate research",
        "description": "Coordinate MLIT municipality and transaction data, optional NTA corporation matching, and optional/when-relevant Hiroshima DoboX dataset search. Partial failures are reported per service.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefecture_code": {"type": "string", "pattern": "^[0-9]{2}$"},
                "municipality_code": {"type": "string", "pattern": "^[0-9]{5}$"},
                "year": {"type": "integer", "minimum": 2005, "maximum": 2100},
                "corporation_name": {"type": "string", "maxLength": 200},
                "dobox_keyword": {"type": "string", "maxLength": 200},
                "address": {"type": "string", "maxLength": 200},
                "postal_code": {"type": "string", "pattern": "^[A-Za-z0-9-]{3,64}$"},
                "estat_keyword": {"type": "string", "maxLength": 200},
                "stats_code": {"type": "string", "pattern": "^[A-Za-z0-9_-]{4,100}$"},
                "area_code": {"type": "string", "pattern": "^[0-9]{2,5}$"},
                "gspace_query": {"type": "string", "maxLength": 200},
                "yahoo_query": {"type": "string", "maxLength": 200},
                "yahoo_latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "yahoo_longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "plateau_city_code": {"type": "string", "pattern": "^[0-9]{5}$"},
                "include_estat": {"type": "boolean"},
                "include_japanpost": {"type": "boolean"},
                "include_gspace": {"type": "boolean"},
                "include_yahoo": {"type": "boolean"},
                "include_jshis": {"type": "boolean"},
                "include_plateau": {"type": "boolean"},
                "include_gsi": {"type": "boolean"},
            },
            "required": ["prefecture_code", "year"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "estat_search_stats",
        "title": "e-Stat statistics table search",
        "description": "Use this when you need to find official Japanese statistics tables by keyword through the e-Stat API 3.0.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "minLength": 1, "maxLength": 200},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "start_position": {"type": "integer", "minimum": 1},
            },
            "required": ["keyword"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "estat_get_stats",
        "title": "e-Stat statistics data",
        "description": "Use this when you have an e-Stat statistics data ID and need bounded official statistical values, optionally filtered by area or year.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "stats_code": {"type": "string", "pattern": "^[A-Za-z0-9_-]{4,100}$"},
                "area_code": {"type": "string", "pattern": "^[0-9]{2,5}$"},
                "survey_year": {"type": "integer", "minimum": 1900, "maximum": 2100},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "start_position": {"type": "integer", "minimum": 1},
            },
            "required": ["stats_code"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "japanpost_postal_lookup",
        "title": "Japan Post postal lookup",
        "description": "Use this when you need to resolve a Japanese postal code, digital address, or business postal code with the Japan Post API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "search_code": {"type": "string", "pattern": "^[A-Za-z0-9-]{3,64}$"},
                "page": {"type": "integer", "minimum": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["search_code"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "japanpost_address_search",
        "title": "Japan Post address search",
        "description": "Use this when you need to find postal codes and addresses from part of a Japanese address through the Japan Post API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "address": {"type": "string", "minLength": 1, "maxLength": 200},
                "page": {"type": "integer", "minimum": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["address"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "gspace_search_datasets",
        "title": "G空間 dataset search",
        "description": "Use this when you need to search current G空間情報センター CKAN datasets with the configured API token.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "rows": {"type": "integer", "minimum": 1, "maximum": 50},
                "start": {"type": "integer", "minimum": 0},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "gspace_get_dataset",
        "title": "G空間 dataset detail",
        "description": "Use this when you need metadata and resource summaries for one G空間情報センター CKAN dataset.",
        "inputSchema": {
            "type": "object",
            "properties": {"dataset_id": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["dataset_id"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "gspace_get_resource",
        "title": "G空間 resource detail",
        "description": "Use this when you need metadata for one resource in a G空間情報センター CKAN dataset.",
        "inputSchema": {
            "type": "object",
            "properties": {"resource_id": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["resource_id"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "yahoo_geocode",
        "title": "Yahoo! address geocode",
        "description": "Use this when you need coordinates for a Japanese address using the current Yahoo! JAPAN YOLP geocoder.",
        "inputSchema": {
            "type": "object",
            "properties": {"address": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["address"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "yahoo_reverse_geocode",
        "title": "Yahoo! reverse geocode",
        "description": "Use this when you need a Japanese address for a latitude and longitude using the current Yahoo! JAPAN YOLP reverse geocoder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
            },
            "required": ["latitude", "longitude"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "yahoo_local_search",
        "title": "Yahoo! local search",
        "description": "Use this when you need nearby Japanese facilities or real-estate-related places using the current Yahoo! JAPAN YOLP local search API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": 200},
                "area_code": {"type": "string", "pattern": "^[0-9]{5}$"},
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "distance": {"type": "integer", "minimum": 1, "maximum": 50},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "egov_law_search",
        "title": "e-Gov law search",
        "description": "Search current e-Gov Law API Version 2 law titles or full-text sentences without credentials.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "search_mode": {"type": "string", "enum": ["title", "full_text"]},
                "law_type": {"type": "string", "pattern": "^[0-9,]+$"},
                "asof": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "offset": {"type": "integer", "minimum": 0},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "egov_law_get",
        "title": "e-Gov law text",
        "description": "Retrieve bounded current e-Gov Law API Version 2 metadata and law text, optionally selecting an element such as an article.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "law_id": {"type": "string", "minLength": 1, "maxLength": 200},
                "element": {"type": "string", "maxLength": 200},
                "asof": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                "json_format": {"type": "string", "enum": ["light", "full"]},
            },
            "required": ["law_id"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "egov_law_revisions",
        "title": "e-Gov law revisions",
        "description": "List revision history metadata for one e-Gov law through Law API Version 2.",
        "inputSchema": {
            "type": "object",
            "properties": {"law_id": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["law_id"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "jshis_hazard",
        "title": "J-SHIS earthquake hazard",
        "description": "Retrieve J-SHIS mesh earthquake-hazard probability data for a latitude and longitude using the public GeoJSON API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "version": {"type": "string", "pattern": "^Y20\\d{2}$"},
                "probability_case": {"type": "string", "enum": ["AVR", "MAX"]},
                "earthquake_code": {"type": "string", "pattern": "^[A-Za-z0-9_]+$", "maxLength": 40},
                "hazard_attribute": {"type": "string", "pattern": "^[A-Za-z0-9_]+$", "maxLength": 80},
                "epsg": {"type": "string", "pattern": "^[0-9]{4,5}$"},
            },
            "required": ["latitude", "longitude"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "jshis_ground_info",
        "title": "J-SHIS ground information",
        "description": "Retrieve J-SHIS surface-ground mesh information, including AVS, amplification, and microtopography-related fields when provided by the public API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "version": {"type": "string", "pattern": "^V[1-9][0-9]*$"},
                "epsg": {"type": "string", "pattern": "^[0-9]{4,5}$"},
            },
            "required": ["latitude", "longitude"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "plateau_search",
        "title": "PLATEAU dataset search",
        "description": "Search public PLATEAU city-model catalog datasets, prioritizing bldg, tran, luse, urf, dem, fld, and lsld types. The provider is experimental, so the client tolerates GraphQL/REST schema changes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "dataset_type": {"type": "string", "enum": ["bldg", "tran", "luse", "urf", "dem", "fld", "lsld"]},
                "prefecture_code": {"type": "string", "pattern": "^[0-9]{2}$"},
                "city_code": {"type": "string", "pattern": "^[0-9]{5}$"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "plateau_city_info",
        "title": "PLATEAU city information",
        "description": "Retrieve public PLATEAU city catalog information and priority dataset summaries for a five-digit municipality code.",
        "inputSchema": {
            "type": "object",
            "properties": {"city_code": {"type": "string", "pattern": "^[0-9]{5}$"}},
            "required": ["city_code"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "gsi_elevation",
        "title": "GSI elevation",
        "description": "Retrieve elevation and height-source information for a WGS84 coordinate from the Geospatial Information Authority of Japan public API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
            },
            "required": ["latitude", "longitude"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "gsi_distance",
        "title": "GSI distance and azimuth",
        "description": "Calculate geodesic distance and forward/reverse azimuth between two WGS84 coordinates through the GSI survey-calculation API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "from_latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "from_longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "to_latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "to_longitude": {"type": "number", "minimum": -180, "maximum": 180},
            },
            "required": ["from_latitude", "from_longitude", "to_latitude", "to_longitude"],
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "gsi_coordinate_convert",
        "title": "GSI coordinate conversion",
        "description": "Convert WGS84 latitude/longitude and Japanese plane rectangular coordinates using the GSI public survey-calculation API.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["latlon_to_xy", "xy_to_latlon"]},
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "public_x": {"type": "number"},
                "public_y": {"type": "number"},
                "zone": {"type": "integer", "minimum": 1, "maximum": 19},
                "ref_frame": {"type": "integer", "enum": [1, 2]},
            },
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "kkj_search_procurements",
        "title": "官公需 procurement search",
        "description": "Search the public 官公需情報ポータル procurement API and return normalized project, publication, deadline, organization, location, and URL fields.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "maxLength": 200},
                "project_name": {"type": "string", "maxLength": 200},
                "organization_name": {"type": "string", "maxLength": 200},
                "prefecture_code": {"type": "string", "pattern": "^[0-9]{2}$"},
                "category": {"type": "integer", "minimum": 1, "maximum": 3},
                "procedure_type": {"type": "integer", "minimum": 1, "maximum": 99},
                "publication_from": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                "publication_to": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                "deadline_from": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                "deadline_to": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "additionalProperties": False,
        },
        "annotations": ANN,
    },
    {
        "name": "reinfolib_appraisal_reports",
        "title": "REINFO appraisal reports",
        "description": "Search MLIT appraisal and assessment reports (XCT001) by year, prefecture, and use classification.",
        "inputSchema": AppraisalReportsInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "reinfolib_price_points",
        "title": "REINFO transaction and contract price points",
        "description": "Return transaction or contract price point GeoJSON (XPT001) for a Web Mercator tile or coordinates.",
        "inputSchema": PricePointsInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "reinfolib_land_price_points",
        "title": "REINFO published land price points",
        "description": "Return published land price and land survey point GeoJSON (XPT002) for a Web Mercator tile or coordinates.",
        "inputSchema": LandPricePointsInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "reinfolib_tile_data",
        "title": "REINFO tile dataset",
        "description": "Return one GeoJSON tile dataset. Codes: " + "; ".join(f"{code} {name}" for code, name in REINFOLIB_TILE_DATASETS.items()) + ".",
        "inputSchema": TileDataInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "moj_parcel_datasets",
        "title": "MOJ parcel map datasets",
        "description": "Identify original and converted 登記所備付地図 datasets for a municipality and return exact download URLs and sizes without downloading map data.",
        "inputSchema": MojParcelDatasetsInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "ksj_datasets",
        "title": "KSJ dataset catalog",
        "description": "Return the supported National Land Numerical Information dataset catalog without upstream access.",
        "inputSchema": KsjDatasetsInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "ksj_download_links",
        "title": "KSJ download links",
        "description": "Parse one KSJ datalist page and return exact download URLs, with optional prefecture and year filters.",
        "inputSchema": KsjDownloadLinksInput.model_json_schema(),
        "annotations": ANN,
    },
    {
        "name": "ekispert_station",
        "title": "Ekispert station search",
        "description": "Search Ekispert stations by station name or station code, optionally filtered by prefecture, with WGS84 coordinates.",
        "inputSchema": EkispertStationInput.model_json_schema(),
        "annotations": ANN,
    },
]


INPUT_MODELS: dict[str, Type[ToolInput]] = {
    "health": EmptyInput,
    "reinfolib_municipalities": AreaInput,
    "reinfolib_transactions": TransactionsInput,
    "reinfolib_appraisal_reports": AppraisalReportsInput,
    "reinfolib_price_points": PricePointsInput,
    "reinfolib_land_price_points": LandPricePointsInput,
    "reinfolib_tile_data": TileDataInput,
    "nta_search_name": NtaNameInput,
    "nta_lookup_numbers": NtaNumbersInput,
    "dobox_search_datasets": DoboxSearchInput,
    "dobox_get_dataset": DoboxDatasetInput,
    "real_estate_research": ResearchInput,
    "estat_search_stats": EstatSearchInput,
    "estat_get_stats": EstatGetInput,
    "japanpost_postal_lookup": JapanPostPostalInput,
    "japanpost_address_search": JapanPostAddressInput,
    "gspace_search_datasets": GspaceSearchInput,
    "gspace_get_dataset": GspaceDatasetInput,
    "gspace_get_resource": GspaceResourceInput,
    "yahoo_geocode": YahooGeocodeInput,
    "yahoo_reverse_geocode": YahooReverseInput,
    "yahoo_local_search": YahooLocalInput,
    "egov_law_search": EgovLawSearchInput,
    "egov_law_get": EgovLawGetInput,
    "egov_law_revisions": EgovLawRevisionsInput,
    "jshis_hazard": JshisHazardInput,
    "jshis_ground_info": JshisGroundInput,
    "plateau_search": PlateauSearchInput,
    "plateau_city_info": PlateauCityInput,
    "gsi_elevation": GsiElevationInput,
    "gsi_distance": GsiDistanceInput,
    "gsi_coordinate_convert": GsiCoordinateInput,
    "kkj_search_procurements": KkjSearchInput,
    "moj_parcel_datasets": MojParcelDatasetsInput,
    "ksj_datasets": KsjDatasetsInput,
    "ksj_download_links": KsjDownloadLinksInput,
    "ekispert_station": EkispertStationInput,
}


def _validate_args(name: str, args: dict[str, Any]) -> ToolInput:
    model = INPUT_MODELS.get(name)
    if model is None:
        raise KeyError(name)
    if not isinstance(args, dict):
        raise ValueError("tool arguments must be a JSON object")
    try:
        return model.model_validate(args)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error.get('loc', ())) or 'arguments'}: {error.get('msg', 'invalid value')}"
            for error in exc.errors()
        )
        raise ValueError(f"invalid tool arguments: {details[:700]}") from exc


def _live_ok(value: Any) -> bool:
    if isinstance(value, list):
        return bool(value)
    if not isinstance(value, dict):
        return value is not None
    if value.get("success") is False or value.get("status") in {"NG", "ERROR", "error"}:
        return False
    for key in ("data", "datasets", "results", "corporations", "tables", "values", "addresses", "features", "items", "laws", "revisions", "procurements"):
        if key in value and isinstance(value[key], list):
            return bool(value[key])
    for key in ("dataset", "resource"):
        if key in value and isinstance(value[key], dict):
            return bool(value[key])
    if isinstance(value.get("result"), list):
        return bool(value["result"])
    if "count" in value:
        try:
            return int(value["count"]) > 0
        except (TypeError, ValueError):
            return False
    return bool(value)


def _result_summary(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        for key in ("data", "datasets", "results", "corporations", "tables", "values", "addresses", "features", "items", "laws", "revisions", "procurements"):
            rows = value.get(key)
            if isinstance(rows, list):
                return {"records": len(rows), "field": key}
        for key in ("dataset", "resource"):
            if isinstance(value.get(key), dict):
                return {"records": 1, "field": key}
        if "count" in value:
            return {"records": value.get("count"), "field": "count"}
    if isinstance(value, list):
        return {"records": len(value), "field": "list"}
    return {"response": "received"}


def _tile_response(endpoint: str, dataset_name: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("features"), list):
        raise UpstreamError("reinfolib", None, "MLIT returned an unexpected tile response")
    features = value["features"]
    return {
        "dataset": endpoint,
        "dataset_name": dataset_name,
        "type": "FeatureCollection",
        "totalFeatures": len(features),
        "features": features[:100],
        "truncated": len(features) > 100,
    }


HEALTH_ESTAT_NORMAL_SECONDS = 10.0
HEALTH_ESTAT_EXTENDED_SECONDS = 20.0


def _health() -> dict[str, Any]:
    # e-Stat is probed once with a longer frame than the other providers so a
    # slow upstream cannot flip all_ok.  Responses that arrive within the
    # normal frame are "ok"; responses that only arrive in the extended frame
    # are "slow"; no response in the extended frame is "timeout".
    cfg = configuration_status()
    status: dict[str, Any] = {
        "configured": configured_all(),
        "configuration": cfg,
        "providers": {},
        # ``live`` retains the original provider names for existing clients.
        "live": {},
        "estat_status": "timeout",
        "all_ok": False,
    }
    checks: dict[str, Callable[[], Any]] = {
        "reinfolib": lambda: reinfolib("XIT002", {"area": "34", "language": "ja"}),
        "nta": lambda: nta("name", {"name": "国税庁", "address": "13", "mode": 1, "change": 0, "close": 1}),
        "dobox": lambda: dobox_search({"keyword": "福山市", "limit": 1}),
        "japanpost": lambda: japanpost_postal_lookup("7300001", limit=1),
        "gspace": lambda: gspace_search_datasets("不動産", rows=1),
        "yahoo": lambda: yahoo_geocode("広島県福山市"),
        "egov": lambda: egov_law_search("建築基準法", limit=1),
        "jshis": lambda: jshis_hazard(34.3853, 132.4596),
        "plateau": lambda: plateau_city_info("34207"),
        "gsi": lambda: gsi_elevation(34.3853, 132.4596),
        "kkj": lambda: kkj_search_procurements(keyword="測量", prefecture_code="34", limit=1),
        "ekispert": lambda: ekispert_station("東京", limit=1),
    }
    cfg_names = {
        "reinfolib": "reinfolib",
        "nta": "nta_houjin",
        "dobox": "hiroshima_dobox",
        "estat": "estat",
        "japanpost": "japanpost",
        "gspace": "gspace",
        "yahoo": "yahoo",
        "egov": "egov",
        "jshis": "jshis",
        "plateau": "plateau",
        "gsi": "gsi",
        "kkj": "kkj",
        "ekispert": "ekispert",
    }
    for service, func in checks.items():
        info = cfg[cfg_names[service]]
        if not info.get("configured"):
            status["providers"][service] = {
                "ok": False,
                "reason": "not_configured",
                "missing": info.get("missing", []),
            }
            continue
        try:
            value = func()
            ok = _live_ok(value)
            status["providers"][service] = {
                "ok": ok,
                "reason": "live_response_received" if ok else "empty_live_response",
                "summary": _result_summary(value),
            }
        except Exception as exc:
            status["providers"][service] = {
                "ok": False,
                "reason": "request_failed",
                "error": safe_error(exc),
            }
    estat_info = cfg[cfg_names["estat"]]
    if not estat_info.get("configured"):
        status["providers"]["estat"] = {
            "ok": False,
            "reason": "not_configured",
            "missing": estat_info.get("missing", []),
            "estat_status": "timeout",
        }
    else:
        started = time.monotonic()
        try:
            value = estat_search_stats(
                "人口", limit=1, timeout=HEALTH_ESTAT_EXTENDED_SECONDS
            )
            elapsed = time.monotonic() - started
            estat_status = "ok" if elapsed <= HEALTH_ESTAT_NORMAL_SECONDS else "slow"
            ok = _live_ok(value)
            status["estat_status"] = estat_status
            status["providers"]["estat"] = {
                "ok": ok,
                "reason": "live_response_received" if ok else "empty_live_response",
                "summary": _result_summary(value),
                "estat_status": estat_status,
            }
        except Exception as exc:
            status["estat_status"] = "timeout"
            status["providers"]["estat"] = {
                "ok": False,
                "reason": "request_failed",
                "error": safe_error(exc),
                "estat_status": "timeout",
            }
    status["live"] = {
        "reinfolib": status["providers"]["reinfolib"],
        "nta_houjin": status["providers"]["nta"],
        "hiroshima_dobox": status["providers"]["dobox"],
    }
    status["all_ok"] = len(status["providers"]) == 13 and all(
        item.get("ok") is True
        for service, item in status["providers"].items()
        if service != "estat"
    )
    return status


def _integrated(value: ResearchInput) -> dict[str, Any]:
    city, year, pref = value.municipality_code, value.year, value.prefecture_code
    out: dict[str, Any] = {
        "mlit": {},
        "nta": None,
        "dobox": None,
        "estat": None,
        "japanpost": None,
        "gspace": None,
        "yahoo": None,
        "jshis": None,
        "plateau": None,
        "gsi": None,
        "services": {},
        "warnings": [],
        "all_ok": False,
    }
    for provider in ("reinfolib", "nta", "dobox", "estat", "japanpost", "gspace", "yahoo", "jshis", "plateau", "gsi"):
        out["services"][provider] = {
            "status": "skipped",
            "skipped": True,
            "reason": "not_requested",
        }
    attempts: list[dict[str, Any]] = []
    provider_attempts: dict[str, list[dict[str, Any]]] = {
        name: []
        for name in ("reinfolib", "nta", "dobox", "estat", "japanpost", "gspace", "yahoo", "jshis", "plateau", "gsi")
    }

    def attempt(
        provider: str,
        destination: str,
        func: Callable[[], Any],
        *,
        alias: str | None = None,
    ) -> None:
        try:
            result = func()
            ok = _live_ok(result)
            state = {
                "ok": ok,
                "status": "ok" if ok else "empty",
                "summary": _result_summary(result),
            }
            out[destination] = result
            provider_attempts[provider].append(state)
            attempts.append(state)
            out["services"][provider] = {
                "ok": all(item.get("ok") is True for item in provider_attempts[provider]),
                "status": "ok" if all(item.get("ok") is True for item in provider_attempts[provider]) else "empty",
                "summary": state["summary"],
            }
            if alias:
                out["services"][alias] = state
            if not ok:
                out["warnings"].append(f"{provider}: empty live response")
        except Exception as exc:
            message = safe_error(exc)
            state = {"ok": False, "status": "error", "error": message}
            provider_attempts[provider].append(state)
            attempts.append(state)
            out["services"][provider] = {"ok": False, "status": "error", "error": message}
            if alias:
                out["services"][alias] = state
            out["warnings"].append(f"{provider}: {message}")

    def not_applicable(provider: str, reason: str) -> None:
        out["services"][provider] = {
            "status": "not_applicable",
            "not_applicable": True,
            "reason": reason,
        }

    attempt(
        "reinfolib",
        "_municipalities",
        lambda: reinfolib("XIT002", {"area": pref, "language": "ja"}),
        alias="reinfolib_municipalities",
    )
    if city:
        attempt(
            "reinfolib",
            "_transactions",
            lambda: reinfolib("XIT001", {"year": str(year), "city": city, "language": "ja"}),
            alias="reinfolib_transactions",
        )
    if value.corporation_name:
        attempt(
            "nta",
            "nta",
            lambda: nta("name", {"name": value.corporation_name, "mode": 1, "address": city or pref, "change": 0, "close": 1}),
            alias="nta_houjin",
        )
    if pref == "34" or (city and city.startswith("34")) or value.dobox_keyword:
        attempt(
            "dobox",
            "dobox",
            lambda: dobox_search({"keyword": value.dobox_keyword or city or "不動産", "limit": 20}),
            alias="hiroshima_dobox",
        )

    if value.include_estat or value.estat_keyword or value.stats_code:
        if value.stats_code:
            attempt(
                "estat",
                "estat",
                lambda: estat_get_stats(value.stats_code, area_code=value.area_code, limit=50),
            )
        else:
            attempt(
                "estat",
                "estat",
                lambda: estat_search_stats(value.estat_keyword or "人口", limit=10),
            )

    if value.include_japanpost or value.postal_code or value.address:
        if value.postal_code:
            attempt(
                "japanpost",
                "japanpost",
                lambda: japanpost_postal_lookup(value.postal_code, limit=20),
            )
        elif value.address:
            attempt(
                "japanpost",
                "japanpost",
                lambda: japanpost_address_search(value.address, limit=20),
            )
        else:
            not_applicable("japanpost", "postal_code or address is required")

    if value.include_gspace or value.gspace_query:
        attempt(
            "gspace",
            "gspace",
            lambda: gspace_search_datasets(value.gspace_query or "不動産", rows=10),
        )

    if value.include_yahoo or value.yahoo_query or value.address or value.yahoo_latitude is not None:
        if value.yahoo_latitude is not None and value.yahoo_longitude is not None:
            attempt(
                "yahoo",
                "yahoo",
                lambda: yahoo_reverse_geocode(value.yahoo_latitude, value.yahoo_longitude),
            )
        elif value.yahoo_query:
            attempt(
                "yahoo",
                "yahoo",
                lambda: yahoo_local_search(value.yahoo_query, area_code=city, limit=10),
            )
        elif value.address:
            attempt("yahoo", "yahoo", lambda: yahoo_geocode(value.address))
        else:
            not_applicable("yahoo", "address, yahoo_query, or coordinates are required")

    if value.include_jshis or value.latitude is not None:
        if value.latitude is not None and value.longitude is not None:
            attempt(
                "jshis",
                "jshis",
                lambda: jshis_hazard(value.latitude, value.longitude),
            )
        else:
            not_applicable("jshis", "latitude and longitude are required")

    if value.include_plateau or value.plateau_city_code:
        plateau_city = value.plateau_city_code or value.municipality_code
        if plateau_city:
            attempt(
                "plateau",
                "plateau",
                lambda: plateau_city_info(plateau_city),
            )
        else:
            not_applicable("plateau", "plateau_city_code or municipality_code is required")

    if value.include_gsi or value.latitude is not None:
        if value.latitude is not None and value.longitude is not None:
            attempt(
                "gsi",
                "gsi",
                lambda: gsi_elevation(value.latitude, value.longitude),
            )
        else:
            not_applicable("gsi", "latitude and longitude are required")

    # Keep internal destination names out of the public response while keeping
    # the convenient mlit grouping expected by callers.
    out["mlit"] = {key.removeprefix("_"): result for key, result in list(out.items()) if key in {"_municipalities", "_transactions"}}
    out.pop("_municipalities", None)
    out.pop("_transactions", None)
    out["all_ok"] = bool(attempts) and all(item.get("ok") is True for item in attempts)
    return out


def call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    value = _validate_args(name, args)
    if name == "health":
        return _health()
    if name == "reinfolib_municipalities":
        item = value
        assert isinstance(item, AreaInput)
        return reinfolib("XIT002", {"area": item.area, "language": "ja"})
    if name == "reinfolib_transactions":
        item = value
        assert isinstance(item, TransactionsInput)
        return reinfolib(
            "XIT001",
            {
                "year": str(item.year),
                "city": item.city,
                "area": item.area,
                "station": item.station,
                "quarter": item.quarter,
                "priceClassification": item.price_classification,
                "language": "ja",
            },
        )
    if name == "reinfolib_appraisal_reports":
        item = value
        assert isinstance(item, AppraisalReportsInput)
        reports = reinfolib("XCT001", {"year": str(item.year), "area": item.area, "division": item.division})
        records = reports
        return {"count": len(records), "records": records[:10], "truncated": len(records) > 10}
    if name == "reinfolib_price_points":
        item = value
        assert isinstance(item, PricePointsInput)
        x, y = (item.x, item.y) if item.x is not None and item.y is not None else latlon_to_tile(item.latitude or 0.0, item.longitude or 0.0, item.z)
        params: dict[str, Any] = {"z": item.z, "x": x, "y": y, "from": item.from_period, "to": item.to_period, "response_format": "geojson"}
        if item.price_classification is not None:
            params["price_classification"] = item.price_classification
        if item.land_type_code is not None:
            params["land_type_code"] = item.land_type_code
        return _tile_response("XPT001", "取引価格・成約価格ポイント", reinfolib("XPT001", params))
    if name == "reinfolib_land_price_points":
        item = value
        assert isinstance(item, LandPricePointsInput)
        x, y = (item.x, item.y) if item.x is not None and item.y is not None else latlon_to_tile(item.latitude or 0.0, item.longitude or 0.0, item.z)
        params = {"z": item.z, "x": x, "y": y, "response_format": "geojson"}
        params["year"] = str(item.year)
        return _tile_response("XPT002", "地価公示・地価調査ポイント", reinfolib("XPT002", params))
    if name == "reinfolib_tile_data":
        item = value
        assert isinstance(item, TileDataInput)
        x, y = (item.x, item.y) if item.x is not None and item.y is not None else latlon_to_tile(item.latitude or 0.0, item.longitude or 0.0, item.z)
        params = {"z": item.z, "x": x, "y": y, "response_format": "geojson"}
        return _tile_response(item.dataset, REINFOLIB_TILE_DATASETS[item.dataset], reinfolib(item.dataset, params))
    if name == "nta_search_name":
        item = value
        assert isinstance(item, NtaNameInput)
        return nta(
            "name",
            {
                "name": item.name,
                "mode": item.mode,
                "address": item.address,
                "kind": item.kind,
                "target": item.target,
                "change": item.change,
                "close": item.close,
            },
        )
    if name == "nta_lookup_numbers":
        item = value
        assert isinstance(item, NtaNumbersInput)
        return nta("num", {"number": ",".join(item.numbers), "history": 1 if item.history else 0})
    if name == "dobox_search_datasets":
        item = value
        assert isinstance(item, DoboxSearchInput)
        return dobox_search(item.model_dump(exclude_none=True))
    if name == "dobox_get_dataset":
        item = value
        assert isinstance(item, DoboxDatasetInput)
        return dobox_get_dataset(item.dataset_id)
    if name == "real_estate_research":
        assert isinstance(value, ResearchInput)
        return _integrated(value)
    if name == "estat_search_stats":
        item = value
        assert isinstance(item, EstatSearchInput)
        return estat_search_stats(item.keyword, limit=item.limit, start_position=item.start_position)
    if name == "estat_get_stats":
        item = value
        assert isinstance(item, EstatGetInput)
        return estat_get_stats(
            item.stats_code,
            area_code=item.area_code,
            survey_year=item.survey_year,
            limit=item.limit,
            start_position=item.start_position,
        )
    if name == "japanpost_postal_lookup":
        item = value
        assert isinstance(item, JapanPostPostalInput)
        return japanpost_postal_lookup(item.search_code, page=item.page, limit=item.limit)
    if name == "japanpost_address_search":
        item = value
        assert isinstance(item, JapanPostAddressInput)
        return japanpost_address_search(item.address, page=item.page, limit=item.limit)
    if name == "gspace_search_datasets":
        item = value
        assert isinstance(item, GspaceSearchInput)
        return gspace_search_datasets(item.query, rows=item.rows, start=item.start)
    if name == "gspace_get_dataset":
        item = value
        assert isinstance(item, GspaceDatasetInput)
        return gspace_get_dataset(item.dataset_id)
    if name == "gspace_get_resource":
        item = value
        assert isinstance(item, GspaceResourceInput)
        return gspace_get_resource(item.resource_id)
    if name == "yahoo_geocode":
        item = value
        assert isinstance(item, YahooGeocodeInput)
        return yahoo_geocode(item.address)
    if name == "yahoo_reverse_geocode":
        item = value
        assert isinstance(item, YahooReverseInput)
        return yahoo_reverse_geocode(item.latitude, item.longitude)
    if name == "yahoo_local_search":
        item = value
        assert isinstance(item, YahooLocalInput)
        return yahoo_local_search(
            item.query,
            area_code=item.area_code,
            latitude=item.latitude,
            longitude=item.longitude,
            distance=item.distance,
            limit=item.limit,
        )
    if name == "egov_law_search":
        item = value
        assert isinstance(item, EgovLawSearchInput)
        return egov_law_search(
            item.query,
            search_mode=item.search_mode,
            law_type=item.law_type,
            asof=item.asof,
            limit=item.limit,
            offset=item.offset,
        )
    if name == "egov_law_get":
        item = value
        assert isinstance(item, EgovLawGetInput)
        return egov_law_get(
            item.law_id,
            element=item.element,
            asof=item.asof,
            json_format=item.json_format,
        )
    if name == "egov_law_revisions":
        item = value
        assert isinstance(item, EgovLawRevisionsInput)
        return egov_law_revisions(item.law_id)
    if name == "jshis_hazard":
        item = value
        assert isinstance(item, JshisHazardInput)
        return jshis_hazard(
            item.latitude,
            item.longitude,
            version=item.version,
            probability_case=item.probability_case,
            earthquake_code=item.earthquake_code,
            hazard_attribute=item.hazard_attribute,
            epsg=item.epsg,
        )
    if name == "jshis_ground_info":
        item = value
        assert isinstance(item, JshisGroundInput)
        return jshis_ground_info(item.latitude, item.longitude, version=item.version, epsg=item.epsg)
    if name == "plateau_search":
        item = value
        assert isinstance(item, PlateauSearchInput)
        return plateau_search(
            item.query,
            dataset_type=item.dataset_type,
            prefecture_code=item.prefecture_code,
            city_code=item.city_code,
            limit=item.limit,
        )
    if name == "plateau_city_info":
        item = value
        assert isinstance(item, PlateauCityInput)
        return plateau_city_info(item.city_code)
    if name == "gsi_elevation":
        item = value
        assert isinstance(item, GsiElevationInput)
        return gsi_elevation(item.latitude, item.longitude)
    if name == "gsi_distance":
        item = value
        assert isinstance(item, GsiDistanceInput)
        return gsi_distance(item.from_latitude, item.from_longitude, item.to_latitude, item.to_longitude)
    if name == "gsi_coordinate_convert":
        item = value
        assert isinstance(item, GsiCoordinateInput)
        return gsi_coordinate_convert(
            item.direction,
            latitude=item.latitude,
            longitude=item.longitude,
            public_x=item.public_x,
            public_y=item.public_y,
            zone=item.zone,
            ref_frame=item.ref_frame,
        )
    if name == "kkj_search_procurements":
        item = value
        assert isinstance(item, KkjSearchInput)
        return kkj_search_procurements(
            item.keyword,
            project_name=item.project_name,
            organization_name=item.organization_name,
            prefecture_code=item.prefecture_code,
            category=item.category,
            procedure_type=item.procedure_type,
            publication_from=item.publication_from,
            publication_to=item.publication_to,
            deadline_from=item.deadline_from,
            deadline_to=item.deadline_to,
            limit=item.limit,
        )
    if name == "moj_parcel_datasets":
        item = value
        assert isinstance(item, MojParcelDatasetsInput)
        return moj_parcel_datasets(item.city_code, item.query)
    if name == "ksj_datasets":
        item = value
        assert isinstance(item, KsjDatasetsInput)
        return ksj_datasets(item.category)
    if name == "ksj_download_links":
        item = value
        assert isinstance(item, KsjDownloadLinksInput)
        return ksj_download_links(item.code, item.pref_code, item.year)
    if name == "ekispert_station":
        item = value
        assert isinstance(item, EkispertStationInput)
        return ekispert_station(item.name, item.code, item.prefecture_code, limit=item.limit)
    raise KeyError(name)

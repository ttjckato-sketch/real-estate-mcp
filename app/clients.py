from __future__ import annotations

import base64
import gzip
import json
import math
import re
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from .config import (
    DEFAULT_DOBOX_API_BASE,
    DEFAULT_DOBOX_TOKEN_STYLE,
    DEFAULT_DOBOX_TOKEN_URL,
    DEFAULT_EGOV_BASE,
    DEFAULT_ESTAT_BASE,
    DEFAULT_EKISPERT_BASE,
    DEFAULT_GSPACE_API_BASE,
    DEFAULT_GSI_ELEVATION_BASE,
    DEFAULT_GSI_SURVEY_BASE,
    DEFAULT_JSHIS_BASE,
    DEFAULT_JAPANPOST_API_BASE,
    DEFAULT_JAPANPOST_TOKEN_URL,
    DEFAULT_KKJ_BASE,
    DEFAULT_NTA_BASE,
    DEFAULT_PLATEAU_BASE,
    DEFAULT_PLATEAU_GRAPHQL,
    DEFAULT_REINFOLIB_BASE,
    DEFAULT_YAHOO_API_BASE,
    get,
)
from .security import redact_text


TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0)

REINFOLIB_TILE_ENDPOINTS = {
    "XKT001", "XKT002", "XKT003", "XKT004", "XKT005", "XKT006", "XKT007",
    "XKT010", "XKT011", "XKT013", "XKT014", "XKT015", "XKT016", "XKT017",
    "XKT018", "XKT019", "XKT020", "XKT021", "XKT022", "XKT023", "XKT024",
    "XKT025", "XKT026", "XKT027", "XKT028", "XKT029", "XKT030", "XKT031",
    "XGT001", "XST001", "XNT001",
}


class UpstreamError(RuntimeError):
    def __init__(self, service: str, status: int | None, message: str):
        self.service = service
        self.status = status
        super().__init__(redact_text(message))


def _validate_endpoint(value: str, service: str) -> str:
    url = value.strip().rstrip("/")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise UpstreamError(service, None, "configured endpoint is invalid") from exc
    if parts.scheme not in {"https", "http"} or not parts.netloc:
        raise UpstreamError(service, None, "configured endpoint must be an absolute HTTP(S) URL")
    return url


def _clean_params(params: dict[str, Any] | None) -> dict[str, Any]:
    return {key: value for key, value in (params or {}).items() if value is not None and value != ""}


def _raise_http_error(response: httpx.Response, service: str) -> None:
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        # Do not include an upstream body in an exception.  Some providers
        # reflect request headers, query strings, or bearer tokens in errors.
        raise UpstreamError(service, response.status_code, f"{service} HTTP {response.status_code}") from exc


def _request_json(
    service: str,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    data: Any = None,
    json_body: Any = None,
    timeout: float | httpx.Timeout | None = None,
) -> Any:
    try:
        with httpx.Client(timeout=timeout if timeout is not None else TIMEOUT, follow_redirects=True) as client:
            if hasattr(client, "request"):
                response = client.request(
                    method,
                    url,
                    params=_clean_params(params),
                    headers=headers or {},
                    data=data,
                    json=json_body,
                )
            elif method == "GET":  # pragma: no cover - compatibility with tiny test doubles
                response = client.get(url, params=_clean_params(params), headers=headers or {})
            elif json_body is not None:  # pragma: no cover - compatibility with tiny test doubles
                response = client.post(url, headers=headers or {}, json=json_body)
            else:  # pragma: no cover - compatibility with tiny test doubles
                response = client.post(url, headers=headers or {}, data=data)
        _raise_http_error(response, service)
        try:
            return response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise UpstreamError(service, response.status_code, "upstream returned invalid JSON") from exc
    except UpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise UpstreamError(service, None, f"{service} request timed out") from exc
    except httpx.RequestError as exc:
        # Do not surface httpx's request string: it may contain query credentials.
        raise UpstreamError(service, None, f"{service} network request failed") from exc


def _request_bytes(
    service: str,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> bytes:
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
            if hasattr(client, "request"):
                response = client.request(
                    method,
                    url,
                    params=_clean_params(params),
                    headers=headers or {},
                )
            elif method == "GET":  # pragma: no cover - compatibility with tiny test doubles
                response = client.get(url, params=_clean_params(params), headers=headers or {})
            else:  # pragma: no cover - compatibility with tiny test doubles
                response = client.post(url, headers=headers or {}, data=None)
        _raise_http_error(response, service)
        return response.content
    except UpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise UpstreamError(service, None, f"{service} request timed out") from exc
    except httpx.RequestError as exc:
        raise UpstreamError(service, None, f"{service} network request failed") from exc


def latlon_to_tile(latitude: float, longitude: float, z: int) -> tuple[int, int]:
    latitude_rad = math.radians(latitude)
    scale = 2**z
    x = math.floor((longitude + 180.0) / 360.0 * scale)
    y = math.floor((1.0 - math.log(math.tan(latitude_rad) + 1.0 / math.cos(latitude_rad)) / math.pi) / 2.0 * scale)
    return x, y


def reinfolib(endpoint: str, params: dict[str, Any]) -> Any:
    key = get("REINFOLIB_API_KEY")
    if not key:
        raise UpstreamError("reinfolib", None, "REINFOLIB_API_KEY is not configured")
    base = _validate_endpoint(get("REINFOLIB_BASE_URL", DEFAULT_REINFOLIB_BASE), "reinfolib")
    endpoint_id = endpoint.strip().upper()
    allowed = {"XIT001", "XIT002", "XCT001", "XPT001", "XPT002", *REINFOLIB_TILE_ENDPOINTS}
    if endpoint_id not in allowed:
        raise UpstreamError("reinfolib", None, "invalid MLIT endpoint")
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Accept": "application/json",
        "User-Agent": "real-estate-mcp/2.0",
    }
    if endpoint_id == "XCT001":
        raw = _request_bytes("reinfolib", "GET", f"{base}/{endpoint_id}", params=params, headers=headers)
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        try:
            value: Any = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise UpstreamError("reinfolib", None, "MLIT returned invalid JSON") from exc
        if isinstance(value, dict) and isinstance(value.get("data"), list):
            return value["data"]
        if not isinstance(value, list):
            raise UpstreamError("reinfolib", None, "MLIT returned an unexpected appraisal response shape")
        return value
    else:
        value = _request_json(
            "reinfolib",
            "GET",
            f"{base}/{endpoint_id}",
            params=params,
            headers=headers,
        )
    if not isinstance(value, dict):
        raise UpstreamError("reinfolib", None, "MLIT returned an unexpected response shape")
    return value


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_nta_xml(raw: bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise UpstreamError("nta_houjin", None, "NTA returned invalid XML") from exc

    def child_text(name: str, default: str = "") -> str:
        for child in root.iter():
            if child is root:
                continue
            if _xml_local_name(child.tag) == name:
                return child.text or default
        return default

    def integer(name: str) -> int:
        try:
            return int(child_text(name, "0"))
        except ValueError:
            return 0

    corporations: list[dict[str, str]] = []
    for element in root.iter():
        if _xml_local_name(element.tag) != "corporation":
            continue
        row: dict[str, str] = {}
        for child in list(element):
            row[_xml_local_name(child.tag)] = child.text or ""
        corporations.append(row)

    if _xml_local_name(root.tag).lower() == "error":
        message = child_text("message", "NTA returned an API error")
        raise UpstreamError("nta_houjin", None, redact_text(message))

    return {
        "lastUpdateDate": child_text("lastUpdateDate"),
        "count": integer("count"),
        "divideNumber": integer("divideNumber"),
        "divideSize": integer("divideSize"),
        "corporations": corporations,
    }


def nta(path: str, params: dict[str, Any]) -> dict[str, Any]:
    app_id = get("NTA_APP_ID")
    if not app_id:
        raise UpstreamError("nta_houjin", None, "NTA_APP_ID is not configured")
    base = _validate_endpoint(get("NTA_BASE_URL", DEFAULT_NTA_BASE), "nta_houjin")
    endpoint = path.strip().lower()
    if endpoint not in {"name", "num", "diff"}:
        raise UpstreamError("nta_houjin", None, "invalid NTA endpoint")
    query = {"id": app_id, "type": "12"}
    query.update(_clean_params(params))
    # `id` and `type` must always be controlled by the server, not tool input.
    query["id"] = app_id
    query["type"] = "12"
    raw = _request_bytes(
        "nta_houjin",
        "GET",
        f"{base}/{endpoint}",
        params=query,
        headers={"Accept": "application/xml", "User-Agent": "real-estate-mcp/2.0"},
    )
    return _parse_nta_xml(raw)


_token = {"value": "", "expires_at": 0.0, "fingerprint": ""}


def _dobox_token() -> str:
    direct = get("DOBOX_ACCESS_TOKEN")
    if direct:
        return direct

    style = get("DOBOX_TOKEN_STYLE", DEFAULT_DOBOX_TOKEN_STYLE).lower()
    url = _validate_endpoint(get("DOBOX_TOKEN_URL", DEFAULT_DOBOX_TOKEN_URL), "hiroshima_dobox")
    cid = get("DOBOX_CLIENT_ID")
    secret = get("DOBOX_CLIENT_SECRET")
    fingerprint = f"{url}|{cid}|{style}"
    if (
        _token["value"]
        and _token["fingerprint"] == fingerprint
        and time.time() < float(_token["expires_at"]) - 30
    ):
        return str(_token["value"])
    if not (cid and secret):
        raise UpstreamError("hiroshima_dobox", None, "DoboX client credentials are not configured")

    headers = {"Accept": "application/json", "User-Agent": "real-estate-mcp/2.0"}
    form: dict[str, str] | None = None
    json_body: dict[str, str] | None = None
    if style in {"oauth_password", "json_password"}:
        username, password = get("DOBOX_USERNAME"), get("DOBOX_PASSWORD")
        if not (username and password):
            raise UpstreamError("hiroshima_dobox", None, "DoboX username/password are not configured")
        form = {
            "grant_type": "password",
            "client_id": cid,
            "client_secret": secret,
            "username": username,
            "password": password,
        }
        if style == "json_password":
            json_body, form = form, None
    elif style == "oauth_client_credentials":
        form = {"grant_type": "client_credentials", "client_id": cid, "client_secret": secret}
    elif style == "basic_client_credentials":
        form = {"grant_type": "client_credentials"}
        headers["Authorization"] = "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode()
    elif style == "json_client_credentials":
        json_body = {"client_id": cid, "client_secret": secret}
    else:
        raise UpstreamError("hiroshima_dobox", None, f"unsupported DoboX token style: {style}")

    value = _request_json(
        "hiroshima_dobox",
        "POST",
        url,
        headers=headers,
        data=form,
        json_body=json_body,
    )
    if not isinstance(value, dict):
        raise UpstreamError("hiroshima_dobox", None, "DoboX token response was not an object")
    token_field = get("DOBOX_TOKEN_FIELD", "access_token")
    token = value.get(token_field) or value.get("access_token") or value.get("token") or value.get("api_token")
    if not token:
        raise UpstreamError("hiroshima_dobox", None, "DoboX token response did not contain an access token")
    expires_field = get("DOBOX_EXPIRES_FIELD", "expires_in")
    try:
        expires = max(60, int(value.get(expires_field) or value.get("expires_in") or 3600))
    except (TypeError, ValueError):
        expires = 3600
    _token.update(value=str(token), expires_at=time.time() + expires, fingerprint=fingerprint)
    return str(token)


def _dobox_headers() -> dict[str, str]:
    prefix = get("DOBOX_AUTH_PREFIX", "Bearer").strip()
    token = _dobox_token()
    return {
        "Authorization": f"{prefix} {token}".strip() if prefix else token,
        "Accept": "application/json",
        "User-Agent": "real-estate-mcp/2.0",
    }


def dobox_request(
    path: str,
    params: dict[str, Any] | None = None,
    method: str = "GET",
) -> dict[str, Any]:
    base = _validate_endpoint(get("DOBOX_API_BASE", DEFAULT_DOBOX_API_BASE), "hiroshima_dobox")
    method = method.upper()
    if method not in {"GET", "POST"}:
        raise UpstreamError("hiroshima_dobox", None, f"unsupported DoboX method: {method}")
    url = f"{base}/{path.lstrip('/')}"
    clean = _clean_params(params)
    if method == "GET":
        value = _request_json("hiroshima_dobox", method, url, params=clean, headers=_dobox_headers())
    else:
        body_style = get("DOBOX_API_BODY_STYLE", "json").lower()
        if body_style == "form":
            value = _request_json("hiroshima_dobox", method, url, headers=_dobox_headers(), data=clean)
        else:
            value = _request_json("hiroshima_dobox", method, url, headers=_dobox_headers(), json_body=clean)
    if not isinstance(value, dict):
        raise UpstreamError("hiroshima_dobox", None, "DoboX returned an unexpected response shape")
    return value


def dobox(path: str, params: dict[str, Any]) -> dict[str, Any]:
    return dobox_request(path, params, "GET")


def dobox_search(params: dict[str, Any]) -> dict[str, Any]:
    path = get("DOBOX_DATASETS_PATH", "datasets")
    method = get("DOBOX_DATASETS_METHOD", "GET")
    return dobox_request(path, params, method)


def dobox_get_dataset(dataset_id: str | int) -> dict[str, Any]:
    # Confirmed against the authenticated production account: detail is a
    # query-style route, /api/datasets/detail?dataset_id=<id>.
    template = get("DOBOX_DATASET_DETAIL_PATH", "datasets/detail")
    method = get("DOBOX_DETAIL_METHOD", "GET")
    if "{dataset_id}" in template:
        return dobox_request(template.format(dataset_id=dataset_id), {}, method)
    return dobox_request(template, {"dataset_id": dataset_id}, method)


def _reset_dobox_token_for_tests() -> None:
    _token.update(value="", expires_at=0.0, fingerprint="")


# ---------------------------------------------------------------------------
# e-Stat API 3.0
# ---------------------------------------------------------------------------


def _trim_json(value: Any, *, depth: int = 0, max_items: int = 50, max_string: int = 1200) -> Any:
    """Bound provider payloads before they cross the MCP response boundary."""
    if depth >= 7:
        return "[truncated]"
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= max_items:
                result["_truncated"] = True
                break
            result[str(key)] = _trim_json(item, depth=depth + 1, max_items=max_items, max_string=max_string)
        return result
    if isinstance(value, list):
        result = [
            _trim_json(item, depth=depth + 1, max_items=max_items, max_string=max_string)
            for item in value[:max_items]
        ]
        if len(value) > max_items:
            result.append("[truncated]")
        return result
    if isinstance(value, str) and len(value) > max_string:
        return value[:max_string] + "…"
    return value


def _dict_value(value: Any, *names: str) -> Any:
    if not isinstance(value, dict):
        return None
    wanted = {name.lower().lstrip("@") for name in names}
    for key, item in value.items():
        if str(key).lower().lstrip("@") in wanted:
            return item
    return None


def _find_key(value: Any, *names: str) -> Any:
    found = _dict_value(value, *names)
    if found is not None:
        return found
    if isinstance(value, dict):
        for item in value.values():
            found = _find_key(item, *names)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find_key(item, *names)
            if found is not None:
                return found
    return None


def _estat_root(payload: Any, operation: str) -> dict[str, Any]:
    root = payload.get(operation) if isinstance(payload, dict) else None
    if not isinstance(root, dict):
        root = payload if isinstance(payload, dict) else {}
    result = _dict_value(root, "RESULT")
    if isinstance(result, dict):
        api_status = _dict_value(result, "STATUS")
        if str(api_status) not in {"0", "200"}:
            # The e-Stat API can return authentication and parameter errors in
            # an HTTP 200 response.  Keep the provider message out of errors;
            # only the fact of failure is useful to an MCP caller.
            raise UpstreamError("estat", 200, "e-Stat API returned an error")
    return root


def estat_search_stats(
    keyword: str,
    *,
    limit: int = 10,
    start_position: int = 1,
    lang: str = "J",
    timeout: float | None = None,
) -> dict[str, Any]:
    app_id = get("ESTAT_APP_ID")
    if not app_id:
        raise UpstreamError("estat", None, "ESTAT_APP_ID is not configured")
    base = _validate_endpoint(get("ESTAT_BASE_URL", DEFAULT_ESTAT_BASE), "estat")
    payload = _request_json(
        "estat",
        "GET",
        f"{base}/getStatsList",
        params={
            "appId": app_id,
            "searchWord": keyword,
            "limit": limit,
            "startPosition": start_position,
            "lang": lang,
        },
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/3.0"},
        timeout=timeout,
    )
    root = _estat_root(payload, "GET_STATS_LIST")
    tables = _dict_value(_dict_value(root, "DATALIST_INF"), "TABLE_INF")
    if isinstance(tables, dict):
        tables = [tables]
    if not isinstance(tables, list):
        tables = []
    selected: list[dict[str, Any]] = []
    for item in tables[:limit]:
        if not isinstance(item, dict):
            continue
        row: dict[str, Any] = {}
        for key in (
            "id",
            "statsDataId",
            "STAT_NAME",
            "STATISTICS_NAME",
            "TITLE",
            "CYCLE",
            "SURVEY_DATE",
            "OPEN_DATE",
            "UPDATED_DATE",
            "GOV_ORG",
            "DESCRIPTION",
            "MAIN_CATEGORY",
            "SUB_CATEGORY",
        ):
            value = _dict_value(item, key)
            if value is not None:
                row[key.lstrip("@")] = _trim_json(value, max_items=20)
        if not row:
            row = _trim_json(item, max_items=20)
        selected.append(row)
    result = _dict_value(root, "RESULT") or {}
    return {
        "status": "ok",
        "api_status": _dict_value(result, "STATUS"),
        "date": _dict_value(result, "DATE"),
        "count": len(selected),
        "start_position": start_position,
        "next_start_position": start_position + len(selected) if selected else None,
        "tables": selected,
    }


def estat_get_stats(
    stats_code: str,
    *,
    area_code: str | None = None,
    survey_year: int | None = None,
    limit: int = 50,
    start_position: int = 1,
    lang: str = "J",
) -> dict[str, Any]:
    app_id = get("ESTAT_APP_ID")
    if not app_id:
        raise UpstreamError("estat", None, "ESTAT_APP_ID is not configured")
    base = _validate_endpoint(get("ESTAT_BASE_URL", DEFAULT_ESTAT_BASE), "estat")
    payload = _request_json(
        "estat",
        "GET",
        f"{base}/getStatsData",
        params={
            "appId": app_id,
            "statsDataId": stats_code,
            "cdArea": area_code,
            "cdTime": survey_year,
            "limit": limit,
            "startPosition": start_position,
            "lang": lang,
        },
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/3.0"},
    )
    root = _estat_root(payload, "GET_STATS_DATA")
    statistical = _dict_value(root, "STATISTICAL_DATA") or root
    data_inf = _dict_value(statistical, "DATA_INF") or {}
    values = _dict_value(data_inf, "VALUE")
    if isinstance(values, dict):
        values = [values]
    if not isinstance(values, list):
        values = []
    result = _dict_value(root, "RESULT") or {}
    table_inf = _dict_value(statistical, "TABLE_INF")
    return {
        "status": "ok",
        "api_status": _dict_value(result, "STATUS"),
        "stats_data_id": stats_code,
        "area_code": area_code,
        "survey_year": survey_year,
        "count": len(values[:limit]),
        "values": _trim_json(values[:limit], max_items=limit),
        "table": _trim_json(table_inf, max_items=40) if table_inf is not None else None,
    }


# ---------------------------------------------------------------------------
# Japan Post Postal Code / Digital Address API
# ---------------------------------------------------------------------------


_japanpost_token_cache = {"value": "", "expires_at": 0.0, "fingerprint": ""}


def _japanpost_token() -> str:
    client_id = get("JAPANPOST_CLIENT_ID")
    secret_key = get("JAPANPOST_CLIENT_SECRET")
    if not (client_id and secret_key):
        raise UpstreamError("japanpost", None, "Japan Post client credentials are not configured")
    url = _validate_endpoint(get("JAPANPOST_TOKEN_URL", DEFAULT_JAPANPOST_TOKEN_URL), "japanpost")
    fingerprint = f"{url}|{client_id}"
    if (
        _japanpost_token_cache["value"]
        and _japanpost_token_cache["fingerprint"] == fingerprint
        and time.time() < float(_japanpost_token_cache["expires_at"]) - 30
    ):
        return str(_japanpost_token_cache["value"])
    forwarded_for = get("JAPANPOST_FORWARDED_FOR", "0.0.0.0")
    payload = _request_json(
        "japanpost",
        "POST",
        url,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "real-estate-mcp/3.0",
            "x-forwarded-for": forwarded_for,
        },
        json_body={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "secret_key": secret_key,
        },
    )
    if not isinstance(payload, dict):
        raise UpstreamError("japanpost", None, "Japan Post token response was not an object")
    token = payload.get("token") or payload.get("access_token")
    if not token:
        raise UpstreamError("japanpost", 200, "Japan Post token response did not contain a token")
    try:
        expires = max(60, int(payload.get("expires_in") or 3600))
    except (TypeError, ValueError):
        expires = 3600
    _japanpost_token_cache.update(
        value=str(token), expires_at=time.time() + expires, fingerprint=fingerprint
    )
    return str(token)


def _japanpost_request(path: str, *, method: str = "GET", json_body: Any = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
    base = _validate_endpoint(get("JAPANPOST_API_BASE", DEFAULT_JAPANPOST_API_BASE), "japanpost")
    token = _japanpost_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "real-estate-mcp/3.0",
    }
    value = _request_json(
        "japanpost",
        method,
        f"{base}/{path.lstrip('/')}",
        params=params,
        headers=headers,
        json_body=json_body,
    )
    if not isinstance(value, dict):
        raise UpstreamError("japanpost", None, "Japan Post returned an unexpected response shape")
    return value


def japanpost_postal_lookup(search_code: str, *, page: int = 1, limit: int = 20) -> dict[str, Any]:
    safe_code = search_code.strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{3,64}", safe_code):
        raise UpstreamError("japanpost", None, "invalid Japan Post search code")
    value = _japanpost_request(
        f"searchcode/{quote(safe_code, safe='')}",
        params={"page": page, "limit": limit},
    )
    return _trim_json(value, max_items=max(20, limit + 5))


def japanpost_address_search(address: str, *, page: int = 1, limit: int = 20) -> dict[str, Any]:
    value = _japanpost_request(
        "addresszip",
        method="POST",
        json_body={"freeword": address, "page": page, "limit": limit},
    )
    return _trim_json(value, max_items=max(20, limit + 5))


def _reset_japanpost_token_for_tests() -> None:
    _japanpost_token_cache.update(value="", expires_at=0.0, fingerprint="")


# ---------------------------------------------------------------------------
# G空間情報センター CKAN API
# ---------------------------------------------------------------------------


def _gspace_request(action: str, params: dict[str, Any]) -> dict[str, Any]:
    token = get("GSPACE_API_TOKEN")
    if not token or token.startswith("<") or "発行画面" in token:
        raise UpstreamError("gspace", None, "GSPACE_API_TOKEN is not configured")
    base = _validate_endpoint(get("GSPACE_API_BASE", DEFAULT_GSPACE_API_BASE), "gspace")
    value = _request_json(
        "gspace",
        "GET",
        f"{base}/{action.lstrip('/')}",
        params=params,
        headers={
            # The current G空間 documentation specifies the API token in the
            # Authorization header; do not expose it in a response or error.
            "Authorization": token,
            "Accept": "application/json",
            "User-Agent": "real-estate-mcp/3.0",
        },
    )
    if not isinstance(value, dict):
        raise UpstreamError("gspace", None, "G空間 returned an unexpected response shape")
    if value.get("success") is False:
        raise UpstreamError("gspace", 200, "G空間 API returned an error")
    return value


def _gspace_resource_summary(resource: Any) -> Any:
    if not isinstance(resource, dict):
        return _trim_json(resource, max_items=20)
    keys = ("id", "name", "description", "format", "mimetype", "url", "last_modified", "size")
    return {key: _trim_json(resource[key], max_items=10) for key in keys if key in resource}


def _gspace_dataset_summary(dataset: Any) -> Any:
    if not isinstance(dataset, dict):
        return _trim_json(dataset, max_items=30)
    keys = (
        "id",
        "name",
        "title",
        "notes",
        "metadata_created",
        "metadata_modified",
        "organization",
        "groups",
        "tags",
    )
    result = {key: _trim_json(dataset[key], max_items=20) for key in keys if key in dataset}
    if isinstance(dataset.get("resources"), list):
        result["resources"] = [_gspace_resource_summary(item) for item in dataset["resources"][:50]]
    return result


def gspace_search_datasets(query: str, *, rows: int = 10, start: int = 0) -> dict[str, Any]:
    value = _gspace_request("package_search", {"q": query, "rows": rows, "start": start})
    result = value.get("result") if isinstance(value.get("result"), dict) else {}
    datasets = result.get("results") if isinstance(result.get("results"), list) else []
    return {
        "success": bool(value.get("success", True)),
        "count": result.get("count", len(datasets)),
        "start": start,
        "datasets": [_gspace_dataset_summary(item) for item in datasets[:rows]],
    }


def gspace_get_dataset(dataset_id: str) -> dict[str, Any]:
    value = _gspace_request("package_show", {"id": dataset_id})
    return {
        "success": bool(value.get("success", True)),
        "dataset": _gspace_dataset_summary(value.get("result")),
    }


def gspace_get_resource(resource_id: str) -> dict[str, Any]:
    value = _gspace_request("resource_show", {"id": resource_id})
    return {
        "success": bool(value.get("success", True)),
        "resource": _gspace_resource_summary(value.get("result")),
    }


# ---------------------------------------------------------------------------
# Public CKAN, MOJ parcel maps, and National Land Numerical Information
# ---------------------------------------------------------------------------


def _public_ckan_request(base: str, action: str, params: dict[str, Any]) -> dict[str, Any]:
    endpoint = _validate_endpoint(base, "ckan")
    value = _request_json(
        "ckan",
        "GET",
        f"{endpoint}/{action.lstrip('/')}",
        params=params,
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/3.0"},
    )
    if not isinstance(value, dict) or value.get("success") is not True:
        raise UpstreamError("ckan", None, "CKAN returned an unexpected response shape")
    result = value.get("result")
    if not isinstance(result, dict):
        raise UpstreamError("ckan", None, "CKAN response has no result object")
    return result


def ckan_package_show(base: str, package_id: str) -> dict[str, Any]:
    return _public_ckan_request(base, "package_show", {"id": package_id})


def ckan_package_search(base: str, query: str, rows: int) -> dict[str, Any]:
    return _public_ckan_request(base, "package_search", {"q": query, "rows": rows})


def fetch_text(url: str) -> str:
    endpoint = _validate_endpoint(url, "ksj")
    try:
        with httpx.Client(timeout=httpx.Timeout(30.0), follow_redirects=True) as client:
            response = client.get(endpoint, headers={"User-Agent": "real-estate-mcp/3.0"})
        _raise_http_error(response, "ksj")
        return response.text
    except UpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise UpstreamError("ksj", None, "ksj request timed out") from exc
    except httpx.RequestError as exc:
        raise UpstreamError("ksj", None, "ksj network request failed") from exc


def _resource_filename(resource: dict[str, Any]) -> str:
    value = resource.get("name")
    if isinstance(value, str) and value.strip():
        return value.strip()
    url = resource.get("url")
    if isinstance(url, str):
        return url.rsplit("/", 1)[-1]
    return ""


def _resource_year(filename: str) -> int | None:
    match = re.search(r"(?<!\d)(\d{4})(?=(?:\.zip)?[^0-9]*$)", filename)
    return int(match.group(1)) if match else None


def _size_payload(resource: dict[str, Any], filename: str) -> dict[str, Any]:
    raw_size = resource.get("size")
    size = raw_size if isinstance(raw_size, int) and raw_size >= 0 else 0
    return {
        "filename": filename,
        "size_bytes": size,
        "size_mb": round(size / 1000000, 1),
        "url": resource.get("url") if isinstance(resource.get("url"), str) else "",
        "year": _resource_year(filename),
    }


def _package_zip_resources(package: dict[str, Any], *, include_format: bool = False) -> list[dict[str, Any]]:
    resources = package.get("resources") if isinstance(package.get("resources"), list) else []
    output: list[dict[str, Any]] = []
    for resource in resources:
        if not isinstance(resource, dict):
            continue
        filename = _resource_filename(resource)
        if include_format:
            if filename.lower().endswith(".pdf"):
                continue
        elif not filename.lower().endswith(".zip"):
            continue
        item = _size_payload(resource, filename)
        if include_format:
            item["format"] = resource.get("format") if isinstance(resource.get("format"), str) else ""
        output.append(item)
    return output


def _package_year(package: dict[str, Any]) -> int:
    package_name = package.get("name") if isinstance(package.get("name"), str) else ""
    match = re.match(r"houmusyouchizu-(\d{4})(?:-|$)", package_name)
    return int(match.group(1)) if match else 0


def _original_candidates(packages: Any, city_code: str | None) -> list[dict[str, Any]]:
    candidates = [
        package for package in packages
        if isinstance(package, dict) and isinstance(package.get("name"), str)
        and package["name"].startswith("houmusyouchizu-")
    ]
    if city_code:
        matching = []
        for package in candidates:
            resources = package.get("resources") if isinstance(package.get("resources"), list) else []
            if any(
                isinstance(resource, dict)
                and _resource_filename(resource).startswith(city_code)
                and _resource_filename(resource).lower().endswith(".zip")
                for resource in resources
            ):
                matching.append(package)
        candidates = matching
    return candidates


def _converted_title_city_name(package: dict[str, Any] | None) -> str | None:
    if package is None:
        return None
    title = package.get("title")
    if not isinstance(title, str) or "-" not in title:
        return None
    city_name = title.rsplit("-", 1)[-1].strip()
    return city_name or None


def _original_title_city_name(package: dict[str, Any] | None) -> str | None:
    if package is None:
        return None
    title = package.get("title")
    if not isinstance(title, str):
        return None
    city_name = re.split(r"[（(]", title, maxsplit=1)[0].strip()
    return city_name or None


def _format_converted(package: dict[str, Any]) -> dict[str, Any]:
    package_name = package.get("name")
    return {
        "dataset_name": package_name if isinstance(package_name, str) else "",
        "page_url": "https://www.geospatial.jp/ckan/dataset/" + str(package_name or ""),
        "resources": _package_zip_resources(package, include_format=True),
    }


def _fetch_converted(city_code: str) -> dict[str, Any]:
    try:
        return ckan_package_show(
            "https://www.geospatial.jp/ckan/api/3/action",
            f"aigid-moj-{city_code}",
        )
    except UpstreamError as exc:
        if exc.status not in {404, 400}:
            raise
    return {}


def moj_parcel_datasets(city_code: str | None, query: str | None) -> dict[str, Any]:
    converted = None
    city_name = None
    converted_fetched = False
    if city_code:
        converted_package = _fetch_converted(city_code)
        converted_fetched = True
        if converted_package:
            converted = _format_converted(converted_package)
        city_name = _converted_title_city_name(converted_package)
        if city_name:
            search = ckan_package_search(
                "https://www.geospatial.jp/ckan/api/3/action",
                f'"{city_name}" 登記所備付地図',
                10,
            )
        else:
            search = ckan_package_search(
                "https://www.geospatial.jp/ckan/api/3/action",
                "登記所備付地図",
                10,
            )
    else:
        search_query = f'"{query}" 登記所備付地図'
        search = ckan_package_search("https://www.geospatial.jp/ckan/api/3/action", search_query, 10)

    packages = search.get("results") if isinstance(search.get("results"), list) else []
    candidates = _original_candidates(packages, city_code)
    original_package = max(candidates, key=_package_year, default=None)
    original = None
    if original_package is not None:
        original = {
            "dataset_name": original_package.get("name") if isinstance(original_package.get("name"), str) else "",
            "page_url": "https://www.geospatial.jp/ckan/dataset/" + str(original_package.get("name", "")),
            "resources": _package_zip_resources(original_package),
        }

    resolved_city_code = city_code
    if resolved_city_code is None and original_package is not None:
        resources = original_package.get("resources") if isinstance(original_package.get("resources"), list) else []
        for resource in resources:
            if not isinstance(resource, dict):
                continue
            filename = _resource_filename(resource)
            if filename[:5].isdigit() and filename.lower().endswith(".zip"):
                resolved_city_code = filename[:5]
                break

    if resolved_city_code and not converted_fetched:
        converted_package = _fetch_converted(resolved_city_code)
        if converted_package:
            converted = _format_converted(converted_package)
    if city_name is None:
        city_name = _original_title_city_name(original_package)
    return {
        "city_code": resolved_city_code,
        "city_name": city_name,
        "original": original,
        "converted": converted,
        "notes": [
            "原典XMLは全筆を含むが、座標を持たない公図（地図に準ずる図面）も含む",
            "変換版（GeoJSON/SHP）は公共座標を持つ筆のみ",
            "ファイルが大きいため、ダウンロードと解析はPC側で行うこと",
        ],
    }


KSJ_DATASETS: tuple[dict[str, str], ...] = (
    {"code": "N03", "name": "行政区域", "category": "行政・境界", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N03-2026.html", "note": "市区町村界ポリゴン。全国一括と都道府県別ファイルあり"},
    {"code": "N02", "name": "鉄道", "category": "交通", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html", "note": "駅ポイントと鉄道路線ライン。年版の全国一括のみ"},
    {"code": "P11", "name": "バス停留所", "category": "交通", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-P11-2022.html", "note": "バス停ポイント。GML版とSHP版あり、全国一括のみ"},
    {"code": "P12", "name": "観光資源", "category": "地域資源", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-P12-2014.html", "note": "観光資源ポイント。全国一括のみ"},
    {"code": "L03-a", "name": "土地利用細分メッシュ", "category": "土地利用", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L03-a-2021.html", "note": "100mメッシュ単位の土地利用。ファイル数が非常に多い"},
    {"code": "L03-b", "name": "土地利用細分メッシュ（L03-b系）", "category": "土地利用", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-L03-b-2021.html", "note": "メッシュ単位の土地利用（L03-b系）。ファイル数が非常に多い"},
    {"code": "W05", "name": "河川", "category": "水・地形", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-W05.html", "note": "河川ライン。ファイル名の _NN は都道府県ではなく河川コード系の区分"},
    {"code": "W07", "name": "流域メッシュ", "category": "水・地形", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-W07.html", "note": "流域メッシュ。メッシュコード付きファイル名"},
    {"code": "A09", "name": "都市地域", "category": "都市計画", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-A09.html", "note": "都市計画区域・用途地域等の原典データ（reinfolib XKT001/XKT002 と同源）"},
    {"code": "A10", "name": "自然公園地域", "category": "法制・規制", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-A10-2015.html", "note": "自然公園地域（reinfolib XKT019 と同源）"},
    {"code": "C02", "name": "港湾", "category": "交通・インフラ", "datalist_url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-C02-2014.html", "note": "港湾データ。ファイル数は少ない"},
)


def ksj_datasets(category: str | None) -> dict[str, Any]:
    needle = category or ""
    datasets = [item for item in KSJ_DATASETS if needle in item["category"]]
    return {"total": len(datasets), "datasets": datasets}


def ksj_download_links(code: str, pref_code: str | None, year: int | None) -> dict[str, Any]:
    entry = next((item for item in KSJ_DATASETS if item["code"] == code), None)
    if entry is None:
        raise UpstreamError("ksj", None, f"unknown KSJ code: {code}")
    html = fetch_text(entry["datalist_url"])
    matches = re.findall(r"DownLd\('([^']*)',\s*'([^']*)',\s*'([^']*)'\s*[,\)]", html)
    if not matches:
        raise UpstreamError("ksj", 200, "no KSJ download links found")
    all_links = []
    for size_label, filename, path in matches:
        if path.startswith("/ksj/"):
            url = "https://nlftp.mlit.go.jp" + path
        elif path.startswith("../data/"):
            url = "https://nlftp.mlit.go.jp/ksj/gml/data/" + path.removeprefix("../data/")
        elif path.startswith("data/"):
            url = "https://nlftp.mlit.go.jp/ksj/gml/" + path
        else:
            raise UpstreamError("ksj", 200, f"unsupported KSJ download path: {path}")
        all_links.append({"size_label": size_label, "filename": filename, "url": url})
    links = all_links
    if pref_code:
        suffix = f"_{pref_code}_GML.zip"
        links = [item for item in links if f"_{pref_code}_" in item["filename"] or item["filename"].endswith(suffix)]
    if year is not None:
        target = str(year)
        links = [item for item in links if target in item["filename"]]
    truncated = len(links) > 100
    return {
        "code": code,
        "name": entry["name"],
        "total": len(all_links),
        "returned": min(len(links), 100),
        "truncated": truncated,
        "links": links[:100],
    }


# ---------------------------------------------------------------------------
# Yahoo! JAPAN YOLP
# ---------------------------------------------------------------------------


def _yahoo_request(path: str, params: dict[str, Any]) -> dict[str, Any]:
    app_id = get("YAHOO_CLIENT_ID")
    if not app_id:
        raise UpstreamError("yahoo", None, "YAHOO_CLIENT_ID is not configured")
    base = _validate_endpoint(get("YAHOO_API_BASE", DEFAULT_YAHOO_API_BASE), "yahoo")
    query = dict(params)
    query.update({"appid": app_id, "output": "json"})
    value = _request_json(
        "yahoo",
        "GET",
        f"{base}/{path.lstrip('/')}",
        params=query,
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/3.0"},
    )
    if not isinstance(value, dict):
        raise UpstreamError("yahoo", None, "Yahoo! API returned an unexpected response shape")
    if value.get("Error") or value.get("error"):
        raise UpstreamError("yahoo", 200, "Yahoo! API returned an error")
    return value


# ---------------------------------------------------------------------------
# Ekispert
# ---------------------------------------------------------------------------


def _ekispert_error(value: Any) -> None:
    root = value.get("ResultSet") if isinstance(value, dict) and isinstance(value.get("ResultSet"), dict) else value
    error = root.get("Error") if isinstance(root, dict) else None
    if error:
        raise UpstreamError("ekispert", 200, "Ekispert API returned an error")


def ekispert_station(
    name: str | None = None,
    code: str | None = None,
    prefecture_code: str | None = None,
    *,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    api_key = get("EKISPERT_API_KEY")
    if not api_key:
        raise UpstreamError("ekispert", None, "EKISPERT_API_KEY is not configured")
    base = _validate_endpoint(get("EKISPERT_BASE_URL", DEFAULT_EKISPERT_BASE), "ekispert")
    params = {
        "key": api_key,
        "limit": limit,
        "offset": offset + 1,
        "gcs": "wgs84",
    }
    if name is not None:
        params["name"] = name
    if code is not None:
        params["code"] = code
    if prefecture_code is not None:
        params["prefectureCode"] = prefecture_code
    payload = _request_json(
        "ekispert",
        "GET",
        f"{base}/v1/json/station",
        params=params,
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    _ekispert_error(payload)
    result_set = payload.get("ResultSet") if isinstance(payload, dict) else None
    points = result_set.get("Point") if isinstance(result_set, dict) else None
    if isinstance(points, dict):
        points = [points]
    if not isinstance(points, list):
        points = []
    stations: list[dict[str, Any]] = []
    for point in points:
        if not isinstance(point, dict):
            continue
        station = point.get("Station") if isinstance(point.get("Station"), dict) else {}
        prefecture = point.get("Prefecture") if isinstance(point.get("Prefecture"), dict) else {}
        geo_point = point.get("GeoPoint") if isinstance(point.get("GeoPoint"), dict) else {}
        lines = point.get("Line")
        if isinstance(lines, dict):
            lines = [lines]
        if not isinstance(lines, list):
            lines = []
        latitude = geo_point.get("lati_d")
        longitude = geo_point.get("longi_d")
        try:
            latitude = float(latitude) if latitude is not None else None
            longitude = float(longitude) if longitude is not None else None
        except (TypeError, ValueError):
            latitude = None
            longitude = None
        stations.append({
            "code": station.get("code"),
            "name": station.get("Name"),
            "yomi": station.get("Yomi"),
            "type": station.get("Type"),
            "prefecture_code": prefecture.get("code"),
            "prefecture_name": prefecture.get("Name"),
            "lat": latitude,
            "lon": longitude,
            "lines": [line.get("Name") for line in lines if isinstance(line, dict) and line.get("Name") is not None],
        })
    return {
        "status": "ok",
        "count": len(stations),
        "offset": offset,
        "limit": limit,
        "stations": stations,
    }


def _yahoo_normalize(value: dict[str, Any]) -> dict[str, Any]:
    root = value.get("YDF") if isinstance(value.get("YDF"), dict) else value
    info = _dict_value(root, "ResultInfo") or {}
    features = _dict_value(root, "Feature")
    if isinstance(features, dict):
        features = [features]
    if not isinstance(features, list):
        features = []
    return {
        "status": "ok",
        "result_info": _trim_json(info, max_items=20),
        "count": len(features),
        "results": _trim_json(features, max_items=50),
    }


def yahoo_geocode(address: str, *, results: int = 10) -> dict[str, Any]:
    return _yahoo_normalize(
        _yahoo_request(
            "geocode/V1/geoCoder",
            {"query": address, "results": results},
        )
    )


def yahoo_reverse_geocode(latitude: float, longitude: float) -> dict[str, Any]:
    return _yahoo_normalize(
        _yahoo_request(
            "geoapi/V1/reverseGeoCoder",
            {"lat": latitude, "lon": longitude, "datum": "wgs"},
        )
    )


def yahoo_local_search(
    query: str | None = None,
    *,
    area_code: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    distance: int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    return _yahoo_normalize(
        _yahoo_request(
            "search/local/V1/localSearch",
            {
                "query": query,
                "ac": area_code,
                "lat": latitude,
                "lon": longitude,
                "dist": distance,
                "results": limit,
            },
        )
    )


# ---------------------------------------------------------------------------
# e-Gov Law API Version 2
# ---------------------------------------------------------------------------


def _egov_request(path: str, params: dict[str, Any]) -> Any:
    base = _validate_endpoint(get("EGOV_BASE_URL", DEFAULT_EGOV_BASE), "egov")
    return _request_json(
        "egov",
        "GET",
        f"{base}/{path.lstrip('/')}",
        params=params,
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/4.0"},
    )


def _egov_error(value: Any) -> None:
    if not isinstance(value, dict):
        raise UpstreamError("egov", None, "e-Gov returned an unexpected response shape")
    error = value.get("error")
    if error:
        raise UpstreamError("egov", 200, "e-Gov Law API returned an error")


def _egov_law_summary(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"value": _trim_json(value, max_items=20)}
    result: dict[str, Any] = {}
    for key in ("law_info", "revision_info", "current_revision_info"):
        if isinstance(value.get(key), dict):
            result[key] = _trim_json(value[key], max_items=40)
    for key in ("law_id", "law_num", "law_title", "law_type", "promulgation_date", "revision_id"):
        if key in value:
            result[key] = _trim_json(value[key], max_items=10)
    if not result:
        return _trim_json(value, max_items=40)
    return result


def _egov_keyword_summary(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"value": _trim_json(value, max_items=20)}
    result = _egov_law_summary(value)
    sentences = value.get("sentences")
    if isinstance(sentences, list):
        result["sentences"] = _trim_json(sentences, max_items=20, max_string=800)
        result["sentence_count"] = len(sentences)
    return result


def egov_law_search(
    query: str,
    *,
    search_mode: str = "title",
    law_type: str | None = None,
    asof: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> dict[str, Any]:
    mode = search_mode.strip().lower()
    if mode not in {"title", "full_text"}:
        raise UpstreamError("egov", None, "invalid e-Gov search mode")
    params: dict[str, Any] = {
        "limit": limit,
        "offset": offset,
        "response_format": "json",
    }
    if mode == "title":
        params["law_title"] = query
        params["law_type"] = law_type
        params["asof"] = asof
        value = _egov_request("laws", params)
        _egov_error(value)
        laws = value.get("laws") if isinstance(value, dict) else []
        if not isinstance(laws, list):
            laws = []
        return {
            "status": "ok",
            "search_mode": mode,
            "query": query,
            "total_count": value.get("total_count", len(laws)),
            "count": len(laws),
            "offset": offset,
            "laws": [_egov_law_summary(item) for item in laws[:limit]],
        }

    value = _egov_request(
        "keyword",
        {
            "keyword": query,
            "limit": limit,
            "offset": offset,
            "response_format": "json",
        },
    )
    _egov_error(value)
    items = value.get("items") if isinstance(value, dict) else []
    if not isinstance(items, list):
        items = []
    return {
        "status": "ok",
        "search_mode": mode,
        "query": query,
        "total_count": value.get("total_count", len(items)),
        "sentence_count": value.get("sentence_count", len(items)),
        "count": len(items),
        "offset": offset,
        "laws": [_egov_keyword_summary(item) for item in items[:limit]],
    }


def egov_law_get(
    law_id: str,
    *,
    element: str | None = None,
    asof: str | None = None,
    json_format: str = "light",
) -> dict[str, Any]:
    if json_format not in {"light", "full"}:
        raise UpstreamError("egov", None, "invalid e-Gov JSON format")
    value = _egov_request(
        f"law_data/{quote(law_id, safe='')}",
        {
            "response_format": "json",
            "law_full_text_format": "json",
            "json_format": json_format,
            "elm": element,
            "asof": asof,
        },
    )
    _egov_error(value)
    if not isinstance(value, dict):
        raise UpstreamError("egov", None, "e-Gov returned an unexpected law shape")
    result: dict[str, Any] = {"status": "ok", "law_id": law_id}
    for key in ("law_info", "revision_info", "law_full_text"):
        if key in value:
            result[key] = _trim_json(value[key], max_items=60, max_string=1200)
    if "law_full_text" not in result:
        # Keep the client tolerant of a future response wrapper while still
        # returning bounded metadata rather than the unbounded provider body.
        result["data"] = _trim_json(value, max_items=60, max_string=1200)
    return result


def egov_law_revisions(law_id: str) -> dict[str, Any]:
    value = _egov_request(f"law_revisions/{quote(law_id, safe='')}", {"response_format": "json"})
    _egov_error(value)
    if not isinstance(value, dict):
        raise UpstreamError("egov", None, "e-Gov returned an unexpected revisions shape")
    revisions = value.get("revisions")
    if not isinstance(revisions, list):
        revisions = []
    return {
        "status": "ok",
        "law_id": law_id,
        "law_info": _trim_json(value.get("law_info", {}), max_items=40),
        "count": len(revisions),
        "revisions": [_trim_json(item, max_items=40) for item in revisions[:100]],
    }


# ---------------------------------------------------------------------------
# J-SHIS Web API
# ---------------------------------------------------------------------------


def _jshis_feature(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"value": _trim_json(value, max_items=20)}
    result: dict[str, Any] = {}
    for key in ("type", "id"):
        if key in value:
            result[key] = value[key]
    if isinstance(value.get("properties"), dict):
        result["properties"] = _trim_json(value["properties"], max_items=80, max_string=500)
    if isinstance(value.get("geometry"), dict):
        result["geometry"] = _trim_json(value["geometry"], max_items=20, max_string=300)
    return result or _trim_json(value, max_items=40)


def _jshis_geojson(value: Any, *, version: str, epsg: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise UpstreamError("jshis", None, "J-SHIS returned an unexpected response shape")
    if str(value.get("status", "")).lower() in {"error", "ng"}:
        raise UpstreamError("jshis", 200, "J-SHIS API returned an error")
    features = value.get("features")
    if not isinstance(features, list):
        raise UpstreamError("jshis", None, "J-SHIS returned no GeoJSON features")
    return {
        "status": "ok",
        "version": version,
        "epsg": epsg,
        "count": len(features),
        "features": [_jshis_feature(item) for item in features[:20]],
    }


def jshis_hazard(
    latitude: float,
    longitude: float,
    *,
    version: str = "Y2024",
    probability_case: str = "AVR",
    earthquake_code: str = "TTL_MTTL",
    hazard_attribute: str | None = None,
    epsg: str = "4326",
) -> dict[str, Any]:
    base = _validate_endpoint(get("JSHIS_BASE_URL", DEFAULT_JSHIS_BASE), "jshis")
    value = _request_json(
        "jshis",
        "GET",
        f"{base}/pshm/{version}/{probability_case}/{quote(earthquake_code, safe='')}/meshinfo.geojson",
        params={
            "position": f"{longitude},{latitude}",
            "epsg": epsg,
            "attr": hazard_attribute,
        },
        headers={"Accept": "application/geo+json, application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    result = _jshis_geojson(value, version=version, epsg=epsg)
    result.update(
        {
            "latitude": latitude,
            "longitude": longitude,
            "probability_case": probability_case,
            "earthquake_code": earthquake_code,
        }
    )
    if hazard_attribute:
        result["hazard_attribute"] = hazard_attribute
    return result


def jshis_ground_info(
    latitude: float,
    longitude: float,
    *,
    version: str = "V4",
    epsg: str = "4326",
) -> dict[str, Any]:
    base = _validate_endpoint(get("JSHIS_BASE_URL", DEFAULT_JSHIS_BASE), "jshis")
    value = _request_json(
        "jshis",
        "GET",
        f"{base}/sstrct/{version}/meshinfo.geojson",
        params={"position": f"{longitude},{latitude}", "epsg": epsg},
        headers={"Accept": "application/geo+json, application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    result = _jshis_geojson(value, version=version, epsg=epsg)
    result.update({"latitude": latitude, "longitude": longitude})
    return result


# ---------------------------------------------------------------------------
# PLATEAU API (experimental catalog; GraphQL first, REST fallback)
# ---------------------------------------------------------------------------


def _plateau_graphql(query: str) -> dict[str, Any]:
    url = _validate_endpoint(get("PLATEAU_GRAPHQL_URL", DEFAULT_PLATEAU_GRAPHQL), "plateau")
    value = _request_json(
        "plateau",
        "POST",
        url,
        headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "real-estate-mcp/4.0"},
        json_body={"query": query},
    )
    if not isinstance(value, dict):
        raise UpstreamError("plateau", None, "PLATEAU returned an unexpected GraphQL response shape")
    if value.get("errors"):
        raise UpstreamError("plateau", 200, "PLATEAU GraphQL returned an error")
    data = value.get("data")
    if not isinstance(data, dict):
        raise UpstreamError("plateau", None, "PLATEAU GraphQL returned no data")
    return data


def _plateau_item_summary(value: Any) -> Any:
    if not isinstance(value, dict):
        return _trim_json(value, max_items=20)
    return {
        key: _trim_json(value[key], max_items=20)
        for key in ("id", "name", "url", "format", "type", "typeCode")
        if key in value
    }


def _plateau_dataset_summary(value: Any) -> Any:
    if not isinstance(value, dict):
        return _trim_json(value, max_items=30)
    result: dict[str, Any] = {}
    mapping = {
        "id": "id",
        "name": "name",
        "description": "description",
        "year": "year",
        "typeCode": "type_code",
        "type_en": "type_code",
        "cityCode": "city_code",
        "city_code": "city_code",
        "prefectureCode": "prefecture_code",
        "pref_code": "prefecture_code",
        "city": "city",
        "pref": "prefecture",
        "url": "url",
        "format": "format",
    }
    for source, target in mapping.items():
        if source in value and target not in result:
            result[target] = _trim_json(value[source], max_items=30)
    items = value.get("items")
    if isinstance(items, list):
        result["items"] = [_plateau_item_summary(item) for item in items[:50]]
    if isinstance(value.get("layers"), list):
        result["layers"] = _trim_json(value["layers"], max_items=30)
    return result or _trim_json(value, max_items=50)


def _plateau_rest_catalog() -> list[dict[str, Any]]:
    base = _validate_endpoint(get("PLATEAU_BASE_URL", DEFAULT_PLATEAU_BASE), "plateau")
    value = _request_json(
        "plateau",
        "GET",
        f"{base}/datacatalog/plateau-datasets",
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    if not isinstance(value, dict):
        raise UpstreamError("plateau", None, "PLATEAU REST returned an unexpected response shape")
    datasets = value.get("datasets")
    if not isinstance(datasets, list):
        datasets = []
    return [item for item in datasets if isinstance(item, dict)]


def _plateau_search_rest(
    query: str,
    *,
    dataset_type: str | None,
    prefecture_code: str | None,
    city_code: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    needle = query.casefold()
    result: list[dict[str, Any]] = []
    for item in _plateau_rest_catalog():
        haystack = json.dumps(item, ensure_ascii=False).casefold()
        item_type = str(item.get("type_en", item.get("typeCode", "")))
        item_pref = str(item.get("pref_code", item.get("prefectureCode", "")))
        item_city = str(item.get("city_code", item.get("cityCode", "")))
        if needle not in haystack:
            continue
        if dataset_type and item_type != dataset_type:
            continue
        if prefecture_code and item_pref != prefecture_code:
            continue
        if city_code and item_city != city_code:
            continue
        result.append(_plateau_dataset_summary(item))
        if len(result) >= limit:
            break
    return result


def _plateau_types_clause(dataset_type: str | None) -> str:
    if dataset_type:
        return json.dumps([dataset_type], ensure_ascii=False)
    return "[\"bldg\", \"tran\", \"luse\", \"urf\", \"dem\", \"fld\", \"lsld\"]"


def plateau_search(
    query: str,
    *,
    dataset_type: str | None = None,
    prefecture_code: str | None = None,
    city_code: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    inputs = [f"searchTokens: {json.dumps([query], ensure_ascii=False)}"]
    if dataset_type:
        inputs.append(f"includeTypes: {_plateau_types_clause(dataset_type)}")
    if city_code:
        inputs.append(f"areaCodes: {json.dumps([city_code], ensure_ascii=False)}")
    elif prefecture_code:
        inputs.append(f"areaCodes: {json.dumps([prefecture_code], ensure_ascii=False)}")
    query_text = (
        "query { datasets(input: { "
        + " ".join(inputs)
        + " }) { id name description year typeCode cityCode prefectureCode items { id name url format } } }"
    )
    try:
        data = _plateau_graphql(query_text)
        datasets = data.get("datasets")
        if not isinstance(datasets, list):
            datasets = []
        normalized = [_plateau_dataset_summary(item) for item in datasets[:limit]]
        return {"status": "ok", "source": "graphql", "query": query, "count": len(normalized), "datasets": normalized}
    except UpstreamError:
        normalized = _plateau_search_rest(
            query,
            dataset_type=dataset_type,
            prefecture_code=prefecture_code,
            city_code=city_code,
            limit=limit,
        )
        return {"status": "ok", "source": "rest_fallback", "query": query, "count": len(normalized), "datasets": normalized}


def plateau_city_info(city_code: str) -> dict[str, Any]:
    include_types = _plateau_types_clause(None)
    query_text = (
        f'query {{ area(code: {json.dumps(city_code)}) {{ code name '
        f'datasets(input: {{ includeTypes: {include_types} }}) '
        "{ id name description year typeCode cityCode prefectureCode items { id name url format } } } }"
    )
    try:
        data = _plateau_graphql(query_text)
        area = data.get("area")
        if not isinstance(area, dict):
            raise UpstreamError("plateau", 200, "PLATEAU city was not found")
        datasets = area.get("datasets")
        if not isinstance(datasets, list):
            datasets = []
        normalized = [_plateau_dataset_summary(item) for item in datasets[:100]]
        city = {key: area[key] for key in ("code", "name") if key in area}
        return {"status": "ok", "source": "graphql", "city": city, "count": len(normalized), "datasets": normalized}
    except UpstreamError:
        datasets = []
        city_name = ""
        for item in _plateau_rest_catalog():
            item_city = str(item.get("city_code", item.get("cityCode", "")))
            if item_city != city_code:
                continue
            if not city_name:
                city_name = str(item.get("city", ""))
            datasets.append(_plateau_dataset_summary(item))
        return {
            "status": "ok",
            "source": "rest_fallback",
            "city": {"code": city_code, "name": city_name},
            "count": len(datasets),
            "datasets": datasets[:100],
        }


# ---------------------------------------------------------------------------
# Geospatial Information Authority of Japan (GSI)
# ---------------------------------------------------------------------------


def _gsi_output_data(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise UpstreamError("gsi", None, "GSI returned an unexpected response shape")
    output = value.get("OutputData")
    if not isinstance(output, dict):
        output = value
    if any(key in output for key in ("error", "Error", "errorMessage")) and not any(
        key in output for key in ("elevation", "geoLength", "publicX", "latitude")
    ):
        raise UpstreamError("gsi", 200, "GSI API returned an error")
    return output


def gsi_elevation(latitude: float, longitude: float) -> dict[str, Any]:
    url = _validate_endpoint(get("GSI_ELEVATION_URL", DEFAULT_GSI_ELEVATION_BASE), "gsi")
    value = _request_json(
        "gsi",
        "GET",
        url,
        params={"lon": longitude, "lat": latitude, "outtype": "JSON"},
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    if not isinstance(value, dict) or "elevation" not in value:
        raise UpstreamError("gsi", 200, "GSI elevation API returned no elevation")
    return {
        "status": "ok",
        "latitude": latitude,
        "longitude": longitude,
        "elevation_m": value.get("elevation"),
        "height_source": value.get("hsrc"),
    }


def gsi_distance(
    from_latitude: float,
    from_longitude: float,
    to_latitude: float,
    to_longitude: float,
) -> dict[str, Any]:
    base = _validate_endpoint(get("GSI_SURVEY_BASE_URL", DEFAULT_GSI_SURVEY_BASE), "gsi")
    value = _request_json(
        "gsi",
        "GET",
        f"{base}/bl2st_calc.pl",
        params={
            "outputType": "json",
            "ellipsoid": "GRS80",
            "latitude1": from_latitude,
            "longitude1": from_longitude,
            "latitude2": to_latitude,
            "longitude2": to_longitude,
        },
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    output = _gsi_output_data(value)
    if "geoLength" not in output:
        raise UpstreamError("gsi", 200, "GSI distance API returned no distance")
    return {
        "status": "ok",
        "from": {"latitude": from_latitude, "longitude": from_longitude},
        "to": {"latitude": to_latitude, "longitude": to_longitude},
        "distance_m": output.get("geoLength"),
        "azimuth_from": output.get("azimuth1"),
        "azimuth_to": output.get("azimuth2"),
    }


def gsi_coordinate_convert(
    direction: str = "latlon_to_xy",
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    public_x: float | None = None,
    public_y: float | None = None,
    zone: int = 3,
    ref_frame: int = 2,
) -> dict[str, Any]:
    base = _validate_endpoint(get("GSI_SURVEY_BASE_URL", DEFAULT_GSI_SURVEY_BASE), "gsi")
    if direction == "latlon_to_xy":
        if latitude is None or longitude is None:
            raise UpstreamError("gsi", None, "latitude and longitude are required")
        path = "bl2xy.pl"
        params = {
            "outputType": "json",
            "refFrame": ref_frame,
            "zone": zone,
            "latitude": latitude,
            "longitude": longitude,
        }
    elif direction == "xy_to_latlon":
        if public_x is None or public_y is None:
            raise UpstreamError("gsi", None, "public_x and public_y are required")
        path = "xy2bl.pl"
        params = {
            "outputType": "json",
            "refFrame": ref_frame,
            "zone": zone,
            "publicX": public_x,
            "publicY": public_y,
        }
    else:
        raise UpstreamError("gsi", None, "invalid GSI conversion direction")
    value = _request_json(
        "gsi",
        "GET",
        f"{base}/{path}",
        params=params,
        headers={"Accept": "application/json", "User-Agent": "real-estate-mcp/4.0"},
    )
    output = _gsi_output_data(value)
    return {
        "status": "ok",
        "direction": direction,
        "zone": zone,
        "ref_frame": ref_frame,
        "output": _trim_json(output, max_items=30),
    }


# ---------------------------------------------------------------------------
# 官公需情報ポータル検索 API
# ---------------------------------------------------------------------------


def _kkj_child_text(element: ET.Element, *names: str) -> str:
    wanted = set(names)
    for child in list(element):
        if _xml_local_name(child.tag) in wanted:
            return (child.text or "").strip()
    return ""


def _kkj_date_range(start: str | None, end: str | None) -> str | None:
    if start and end:
        return f"{start}/{end}"
    if start:
        return f"{start}/"
    if end:
        return f"/{end}"
    return None


def _parse_kkj_xml(raw: bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise UpstreamError("kkj", None, "官公需情報ポータル returned invalid XML") from exc
    if _xml_local_name(root.tag).lower() == "error" or any(
        _xml_local_name(element.tag).lower() == "error" for element in root.iter()
    ):
        raise UpstreamError("kkj", 200, "官公需情報ポータル API returned an error")
    hits = 0
    for element in root.iter():
        if _xml_local_name(element.tag) == "SearchHits":
            try:
                hits = int((element.text or "0").strip())
            except ValueError:
                hits = 0
            break
    records: list[dict[str, Any]] = []
    fields = (
        ("ResultId", "result_id"),
        ("Key", "key"),
        ("ExternalDocumentURI", "url"),
        ("ProjectName", "title"),
        ("Date", "date"),
        ("FileType", "file_type"),
        ("FileSize", "file_size"),
        ("LgCode", "city_code"),
        ("PrefectureName", "prefecture"),
        ("CityCode", "municipality_code"),
        ("CityName", "municipality"),
        ("OrganizationName", "organization"),
        ("Certification", "certification"),
        ("CftIssueDate", "publication_date"),
        ("PeriodEndTime", "deadline"),
        ("Category", "category"),
        ("ProcedureType", "procedure_type"),
        ("Location", "location"),
        ("TenderSubmissionDeadline", "tender_submission_deadline"),
        ("OpeningTendersEvent", "opening_tenders_event"),
        ("ItemCode", "item_code"),
        ("ProjectDescription", "description"),
    )
    for element in root.iter():
        if _xml_local_name(element.tag) != "SearchResult":
            continue
        row: dict[str, Any] = {}
        for source, target in fields:
            text = _kkj_child_text(element, source)
            if text:
                row[target] = text
        attachments: list[dict[str, str]] = []
        for child in element.iter():
            if _xml_local_name(child.tag) != "Attachment":
                continue
            attachment = {
                "name": _kkj_child_text(child, "Name"),
                "url": _kkj_child_text(child, "Uri", "URI"),
            }
            attachments.append({key: value for key, value in attachment.items() if value})
        if attachments:
            row["attachments"] = attachments[:20]
        records.append(row)
    return {"hits": hits, "records": records}


def kkj_search_procurements(
    keyword: str | None = None,
    *,
    project_name: str | None = None,
    organization_name: str | None = None,
    prefecture_code: str | None = None,
    category: int | None = None,
    procedure_type: int | None = None,
    publication_from: str | None = None,
    publication_to: str | None = None,
    deadline_from: str | None = None,
    deadline_to: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    if not any((keyword, project_name, organization_name, prefecture_code)):
        raise UpstreamError("kkj", None, "one KKJ search selector is required")
    base = _validate_endpoint(get("KKJ_BASE_URL", DEFAULT_KKJ_BASE), "kkj")
    raw = _request_bytes(
        "kkj",
        "GET",
        f"{base}/",
        params={
            "Query": keyword,
            "Project_Name": project_name,
            "Organization_Name": organization_name,
            "Count": limit,
            "LG_Code": prefecture_code,
            "Category": category,
            "Procedure_Type": procedure_type,
            "CFT_Issue_Date": _kkj_date_range(publication_from, publication_to),
            "Tender_Submission_Deadline": _kkj_date_range(deadline_from, deadline_to),
        },
        headers={"Accept": "application/xml, text/xml", "User-Agent": "real-estate-mcp/4.0"},
    )
    parsed = _parse_kkj_xml(raw)
    records = parsed["records"][:limit]
    return {
        "status": "ok",
        "count": len(records),
        "total_count": parsed["hits"],
        "procurements": records,
    }

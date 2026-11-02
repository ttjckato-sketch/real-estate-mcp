from __future__ import annotations

from typing import Any

from .security import public_endpoint
from .secret_store import get_secret


DEFAULT_REINFOLIB_BASE = "https://www.reinfolib.mlit.go.jp/ex-api/external"
DEFAULT_NTA_BASE = "https://api.houjin-bangou.nta.go.jp/4"
DEFAULT_DOBOX_API_BASE = "https://hiroshima-dobox.jp/api"
DEFAULT_DOBOX_TOKEN_URL = "https://hiroshima-dobox.jp/oauth/token"
DEFAULT_DOBOX_TOKEN_STYLE = "oauth_password"
DEFAULT_ESTAT_BASE = "https://api.e-stat.go.jp/rest/3.0/app/json"
DEFAULT_JAPANPOST_API_BASE = "https://api.da.pf.japanpost.jp/api/v2"
DEFAULT_JAPANPOST_TOKEN_URL = "https://api.da.pf.japanpost.jp/api/v2/j/token"
DEFAULT_GSPACE_API_BASE = "https://www.geospatial.jp/ckan/api/3/action"
DEFAULT_YAHOO_API_BASE = "https://map.yahooapis.jp"
DEFAULT_EGOV_BASE = "https://laws.e-gov.go.jp/api/2"
DEFAULT_JSHIS_BASE = "https://www.j-shis.bosai.go.jp/map/api"
DEFAULT_PLATEAU_BASE = "https://api.plateauview.mlit.go.jp"
DEFAULT_PLATEAU_GRAPHQL = "https://api.plateauview.mlit.go.jp/datacatalog/graphql"
DEFAULT_GSI_ELEVATION_BASE = "https://cyberjapandata2.gsi.go.jp/general/dem/scripts/getelevation.php"
DEFAULT_GSI_SURVEY_BASE = "https://vldb.gsi.go.jp/sokuchi/surveycalc/surveycalc"
DEFAULT_KKJ_BASE = "https://www.kkj.go.jp/api"
DEFAULT_EKISPERT_BASE = "https://api.ekispert.jp"


SECRET_ALIASES = {
    "REINFOLIB_API_KEY": ("MLIT_API_KEY",),
    "NTA_APP_ID": ("NTA_APPLICATION_ID",),
}


def get(name: str, default: str = "") -> str:
    # Prefer the names documented for the authenticated-provider deployment while
    # accepting the two legacy names used by the original three-provider app.
    candidates = (*SECRET_ALIASES.get(name, ()), name)
    for candidate in candidates:
        value = get_secret(candidate)
        if value:
            return value.strip()
    return str(default).strip()


def _missing(names: list[str]) -> list[str]:
    return [name for name in names if not get(name)]


def _configured_secret(name: str) -> bool:
    value = get(name)
    if not value:
        return False
    # A documentation placeholder must never count as a production token.
    return not (value.startswith("<") or "発行画面" in value)


def configured_all() -> dict[str, bool]:
    """Return all thirteen production-provider configuration states.

    ``configured`` intentionally retains the original three-key shape for
    callers of the first package version.  The MCP health tool uses this
    thirteen-provider view for its strict all_ok calculation.
    """
    status = configuration_status()
    return {
        "reinfolib": bool(status["reinfolib"].get("configured")),
        "nta": bool(status["nta_houjin"].get("configured")),
        "dobox": bool(status["hiroshima_dobox"].get("configured")),
        "estat": bool(status["estat"].get("configured")),
        "japanpost": bool(status["japanpost"].get("configured")),
        "gspace": bool(status["gspace"].get("configured")),
        "yahoo": bool(status["yahoo"].get("configured")),
        "egov": bool(status["egov"].get("configured")),
        "jshis": bool(status["jshis"].get("configured")),
        "plateau": bool(status["plateau"].get("configured")),
        "gsi": bool(status["gsi"].get("configured")),
        "kkj": bool(status["kkj"].get("configured")),
        "ekispert": bool(status["ekispert"].get("configured")),
    }


def dobox_status() -> dict[str, Any]:
    api_base = get("DOBOX_API_BASE", DEFAULT_DOBOX_API_BASE)
    token_url = get("DOBOX_TOKEN_URL", DEFAULT_DOBOX_TOKEN_URL)
    direct_token = bool(get("DOBOX_ACCESS_TOKEN"))
    style = get("DOBOX_TOKEN_STYLE", DEFAULT_DOBOX_TOKEN_STYLE).lower()

    if direct_token:
        return {
            "configured": True,
            "mode": "access_token",
            "missing": [],
            "api_base": public_endpoint(api_base),
            "token_url": None,
        }

    required = ["DOBOX_CLIENT_ID", "DOBOX_CLIENT_SECRET"]
    if style in {"oauth_password", "json_password"}:
        required += ["DOBOX_USERNAME", "DOBOX_PASSWORD"]
    elif style in {
        "oauth_client_credentials",
        "basic_client_credentials",
        "json_client_credentials",
    }:
        pass
    else:
        return {
            "configured": False,
            "mode": style or "unknown",
            "missing": ["DOBOX_TOKEN_STYLE(valid value required)"],
            "api_base": public_endpoint(api_base),
            "token_url": public_endpoint(token_url),
        }

    missing = _missing(required)
    return {
        "configured": not missing,
        "mode": style,
        "missing": missing,
        "api_base": public_endpoint(api_base),
        "token_url": public_endpoint(token_url),
    }


def configuration_status() -> dict[str, dict[str, Any]]:
    reinfolib_missing = _missing(["REINFOLIB_API_KEY"])
    nta_missing = _missing(["NTA_APP_ID"])
    dobox = dobox_status()
    estat_missing = _missing(["ESTAT_APP_ID"])
    japanpost_missing = _missing(["JAPANPOST_CLIENT_ID", "JAPANPOST_CLIENT_SECRET"])
    gspace_missing = [] if _configured_secret("GSPACE_API_TOKEN") else ["GSPACE_API_TOKEN"]
    yahoo_missing = _missing(["YAHOO_CLIENT_ID"])
    # These services are intentionally represented as configured without a
    # secret: their official endpoints are public, registration-free APIs.
    public = {
        "configured": True,
        "missing": [],
    }
    ekispert_missing = _missing(["EKISPERT_API_KEY"])
    return {
        "reinfolib": {
            "configured": not reinfolib_missing,
            "missing": reinfolib_missing,
            "base_url": public_endpoint(get("REINFOLIB_BASE_URL", DEFAULT_REINFOLIB_BASE)),
        },
        "nta_houjin": {
            "configured": not nta_missing,
            "missing": nta_missing,
            "base_url": public_endpoint(get("NTA_BASE_URL", DEFAULT_NTA_BASE)),
        },
        "hiroshima_dobox": dobox,
        "estat": {
            "configured": not estat_missing,
            "missing": estat_missing,
            "base_url": public_endpoint(get("ESTAT_BASE_URL", DEFAULT_ESTAT_BASE)),
        },
        "japanpost": {
            "configured": not japanpost_missing,
            "missing": japanpost_missing,
            "api_base": public_endpoint(get("JAPANPOST_API_BASE", DEFAULT_JAPANPOST_API_BASE)),
            "token_url": public_endpoint(get("JAPANPOST_TOKEN_URL", DEFAULT_JAPANPOST_TOKEN_URL)),
        },
        "gspace": {
            "configured": not gspace_missing,
            "missing": gspace_missing,
            "base_url": public_endpoint(get("GSPACE_API_BASE", DEFAULT_GSPACE_API_BASE)),
        },
        "yahoo": {
            "configured": not yahoo_missing,
            "missing": yahoo_missing,
            "base_url": public_endpoint(get("YAHOO_API_BASE", DEFAULT_YAHOO_API_BASE)),
        },
        "egov": {
            **public,
            "base_url": public_endpoint(get("EGOV_BASE_URL", DEFAULT_EGOV_BASE)),
        },
        "jshis": {
            **public,
            "base_url": public_endpoint(get("JSHIS_BASE_URL", DEFAULT_JSHIS_BASE)),
        },
        "plateau": {
            **public,
            "base_url": public_endpoint(get("PLATEAU_BASE_URL", DEFAULT_PLATEAU_BASE)),
            "graphql_url": public_endpoint(get("PLATEAU_GRAPHQL_URL", DEFAULT_PLATEAU_GRAPHQL)),
        },
        "gsi": {
            **public,
            "elevation_url": public_endpoint(get("GSI_ELEVATION_URL", DEFAULT_GSI_ELEVATION_BASE)),
            "survey_base_url": public_endpoint(get("GSI_SURVEY_BASE_URL", DEFAULT_GSI_SURVEY_BASE)),
        },
        "kkj": {
            **public,
            "base_url": public_endpoint(get("KKJ_BASE_URL", DEFAULT_KKJ_BASE)),
        },
        "ekispert": {
            "configured": not ekispert_missing,
            "missing": ekispert_missing,
            "base_url": public_endpoint(get("EKISPERT_BASE_URL", DEFAULT_EKISPERT_BASE)),
        },
    }


def configured() -> dict[str, bool]:
    # Preserve the original public shape for existing admin/API callers.
    status = configuration_status()
    return {
        "reinfolib": bool(status["reinfolib"].get("configured")),
        "nta_houjin": bool(status["nta_houjin"].get("configured")),
        "hiroshima_dobox": bool(status["hiroshima_dobox"].get("configured")),
    }

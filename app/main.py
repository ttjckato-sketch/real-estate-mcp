from __future__ import annotations

import json
import os
import secrets
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

from .config import configured, configured_all, configuration_status
from .secret_store import data_dir, ensure_setup_token, save_secrets
from .security import redact_object, safe_error
from .tools import TOOLS, call_tool


SUPPORTED_PROTOCOL_VERSIONS = {
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
}
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
DEFAULT_ALLOWED_ORIGINS = {
    "https://chatgpt.com",
    "https://www.chatgpt.com",
    "https://chat.openai.com",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Never print setup/API credentials. Managed deployments should set
    # REA_MCP_SETUP_TOKEN as a platform secret when admin endpoints are used.
    ensure_setup_token()
    print(f"[real-estate-mcp] encrypted data dir: {data_dir()}", flush=True)
    yield


app = FastAPI(title="Real Estate MCP Connector", version="4.0.0", lifespan=lifespan)
SERVER_INFO = {"name": "real-estate-mcp", "version": "4.0.0"}
INSTRUCTIONS = (
    "Read-only Japanese real-estate research connector. It uses the MLIT Real Estate Information Library, "
    "NTA Corporate Number Web-API Ver.4, authenticated Hiroshima DoboX data, e-Stat, Japan Post postal/digital-address API, "
    "G空間情報センター, Yahoo! JAPAN YOLP, e-Gov Law API V2, J-SHIS, PLATEAU, GSI, 官公需情報ポータル, and Ekispert. "
    "Use health to verify all thirteen live connections; use "
    "real_estate_research for a coordinated read-only investigation (官公需 is intentionally separate)."
)


def _allowed_origins() -> set[str]:
    raw = os.getenv("MCP_ALLOWED_ORIGINS", "").strip()
    if raw:
        return {item.strip() for item in raw.split(",") if item.strip()}
    return set(DEFAULT_ALLOWED_ORIGINS)


@app.middleware("http")
async def origin_guard(request: Request, call_next):
    if request.url.path.rstrip("/").endswith("/mcp"):
        origin = request.headers.get("origin")
        if origin and origin not in _allowed_origins():
            return JSONResponse({"error": "invalid_origin"}, status_code=403)
    return await call_next(request)


def _auth_ok(request: Request) -> bool:
    from .config import get

    required = get("MCP_SHARED_SECRET")
    if not required:
        return True
    value = request.headers.get("authorization", "")
    return value.startswith("Bearer ") and secrets.compare_digest(value[7:], required)


def _setup_auth_ok(request: Request) -> bool:
    supplied = request.headers.get("x-setup-token", "")
    required = ensure_setup_token()
    return bool(supplied) and secrets.compare_digest(supplied, required)


def rpc_error(id_: Any, code: int, message: str, status: int = 200) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}},
        status_code=status,
    )


def _header_validation(request: Request, message: dict[str, Any]) -> JSONResponse | None:
    header_version = request.headers.get("mcp-protocol-version")
    if header_version and header_version not in SUPPORTED_PROTOCOL_VERSIONS:
        return rpc_error(message.get("id"), -32602, "Unsupported MCP protocol version", 400)
    header_method = request.headers.get("mcp-method")
    if header_method and header_method != message.get("method"):
        return rpc_error(message.get("id"), -32602, "Mcp-Method does not match the JSON-RPC method", 400)
    header_name = request.headers.get("mcp-name")
    if header_name:
        params = message.get("params") or {}
        expected = params.get("name") if isinstance(params, dict) else None
        if expected is None or header_name != expected:
            return rpc_error(message.get("id"), -32602, "Mcp-Name does not match the request", 400)
    return None


def _validate_message(message: Any) -> tuple[str, Any, dict[str, Any]] | JSONResponse:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return rpc_error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request", 400)
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return rpc_error(message.get("id"), -32602, "Invalid params", 400)
    return message["method"], message.get("id"), params


@app.get("/")
def root() -> HTMLResponse:
    statuses = configured_all()
    rows = "".join(
        f"<li>{name}: <b>{'configured' if value else 'unconfigured'}</b></li>"
        for name, value in statuses.items()
    )
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'><title>不動産API MCP</title>"
        "<body style='font:16px system-ui;max-width:760px;margin:48px auto'>"
        "<h1>不動産API MCP Connector</h1><p>MCP endpoint: <code>/mcp</code></p>"
        f"<ul>{rows}</ul><p>API認証情報は表示しません。</p></body>"
    )


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    # /healthz is intentionally configuration-only; live checks are exposed by
    # the authenticated/read-only MCP health tool so platform probes stay fast.
    return {"ok": True, "configured": configured_all(), "legacy_configured": configured(), "configuration": configuration_status()}


@app.get("/admin/status")
def admin_status(request: Request):
    if not _setup_auth_ok(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return {
        "configured": configured_all(),
        "legacy_configured": configured(),
        "configuration": configuration_status(),
        "storage": "encrypted_local_store",
    }


@app.post("/admin/configure")
async def admin_configure(request: Request):
    if not _setup_auth_ok(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid_json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid_payload"}, status_code=400)
    allowed = {
        "REINFOLIB_API_KEY",
        "MLIT_API_KEY",
        "REINFOLIB_BASE_URL",
        "NTA_APP_ID",
        "NTA_APPLICATION_ID",
        "NTA_BASE_URL",
        "DOBOX_ACCESS_TOKEN",
        "DOBOX_API_BASE",
        "DOBOX_TOKEN_URL",
        "DOBOX_CLIENT_ID",
        "DOBOX_CLIENT_SECRET",
        "DOBOX_USERNAME",
        "DOBOX_PASSWORD",
        "DOBOX_TOKEN_STYLE",
        "DOBOX_TOKEN_FIELD",
        "DOBOX_EXPIRES_FIELD",
        "DOBOX_AUTH_PREFIX",
        "DOBOX_DATASETS_PATH",
        "DOBOX_DATASETS_METHOD",
        "DOBOX_API_BODY_STYLE",
        "DOBOX_DATASET_DETAIL_PATH",
        "DOBOX_DETAIL_METHOD",
        "ESTAT_APP_ID",
        "ESTAT_BASE_URL",
        "EKISPERT_API_KEY",
        "EKISPERT_BASE_URL",
        "JAPANPOST_CLIENT_ID",
        "JAPANPOST_CLIENT_SECRET",
        "JAPANPOST_API_BASE",
        "JAPANPOST_TOKEN_URL",
        "JAPANPOST_FORWARDED_FOR",
        "GSPACE_API_TOKEN",
        "GSPACE_API_BASE",
        "YAHOO_CLIENT_ID",
        "YAHOO_API_BASE",
        "EGOV_BASE_URL",
        "JSHIS_BASE_URL",
        "PLATEAU_BASE_URL",
        "PLATEAU_GRAPHQL_URL",
        "GSI_ELEVATION_URL",
        "GSI_SURVEY_BASE_URL",
        "KKJ_BASE_URL",
        "MCP_SHARED_SECRET",
    }
    values = {key: str(value) for key, value in body.items() if key in allowed and value is not None and str(value).strip()}
    if not values:
        return JSONResponse({"error": "no_supported_values"}, status_code=400)
    try:
        save_secrets(values)
    except Exception:
        return JSONResponse({"error": "secret_store_unavailable"}, status_code=500)
    return {
        "saved": sorted(values.keys()),
        "configured": configured(),
        "configured_all": configured_all(),
        "secret_values_returned": False,
    }


@app.post("/admin/live-test")
def admin_live_test(request: Request):
    if not _setup_auth_ok(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return call_tool("health", {})


@app.post("/mcp")
async def mcp(request: Request):
    if not _auth_ok(request):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "Unauthorized"}},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        message = await request.json()
    except Exception:
        return rpc_error(None, -32700, "Parse error", 400)
    validated = _validate_message(message)
    if isinstance(validated, JSONResponse):
        return validated
    header_error = _header_validation(request, message)
    if header_error is not None:
        return header_error
    method, id_, params = validated

    if method in {"notifications/initialized", "notifications/cancelled"}:
        return Response(status_code=202)
    if method == "initialize":
        requested = params.get("protocolVersion", DEFAULT_PROTOCOL_VERSION)
        if requested not in SUPPORTED_PROTOCOL_VERSIONS:
            return rpc_error(id_, -32602, "Unsupported MCP protocol version", 400)
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": requested,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in {tool["name"] for tool in TOOLS}:
            return rpc_error(id_, -32602, "Unknown tool", 200)
        try:
            data = redact_object(call_tool(name, params.get("arguments") or {}))
            return {
                "jsonrpc": "2.0",
                "id": id_,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}],
                    "structuredContent": data,
                    "isError": False,
                },
            }
        except Exception as exc:
            message_text = safe_error(exc, default="tool execution failed")
            return {
                "jsonrpc": "2.0",
                "id": id_,
                "result": {
                    "content": [{"type": "text", "text": message_text}],
                    "isError": True,
                },
            }
    return rpc_error(id_, -32601, "Method not found", 200)


@app.get("/mcp")
def mcp_get() -> Response:
    # A stateless server has no server-initiated SSE stream. Streamable HTTP
    # explicitly permits 405 for GET in this case; clients send RPC over POST.
    return Response(status_code=405, headers={"Allow": "POST"})

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
from pathlib import Path
from threading import RLock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


_SECRET_FILE = "secrets.enc.json"
_KEY_FILE = "master.key"
_TOKEN_FILE = "setup-token.txt"
_AAD = b"real-estate-mcp-secrets-v1"
_LOCK = RLock()
_CACHE: dict[str, str] | None = None
_CACHE_DIR: str | None = None

# Configuration values accepted by the optional encrypted local store. On a
# managed host, environment variables are preferred and are never copied here.
STORE_KEYS = frozenset(
    {
        "REINFOLIB_API_KEY",
        "MLIT_API_KEY",
        "REINFOLIB_BASE_URL",
        "NTA_APP_ID",
        "NTA_APPLICATION_ID",
        "NTA_BASE_URL",
        "DOBOX_ACCESS_TOKEN",
        "DOBOX_API_BASE",
        "DOBOX_TOKEN_URL",
        "DOBOX_TOKEN_STYLE",
        "DOBOX_TOKEN_FIELD",
        "DOBOX_EXPIRES_FIELD",
        "DOBOX_CLIENT_ID",
        "DOBOX_CLIENT_SECRET",
        "DOBOX_USERNAME",
        "DOBOX_PASSWORD",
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
        "MCP_SHARED_SECRET",
    }
)


def _restrict_windows_file(path: Path) -> None:
    """Restrict a credential file to the current Windows account."""
    if os.name != "nt":
        return
    try:
        account = subprocess.run(
            ["whoami"], check=True, capture_output=True, text=True, timeout=5
        ).stdout.strip()
        if not account:
            raise OSError("whoami returned no account")
        subprocess.run(
            ["icacls", str(path), "/inheritance:r"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        subprocess.run(
            ["icacls", str(path), "/grant:r", f"{account}:F"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError(f"Could not restrict Windows permissions for {path}") from exc


def data_dir() -> Path:
    raw = os.getenv("REA_MCP_DATA_DIR", "").strip()
    if raw:
        path = Path(raw)
    elif os.getenv("VERCEL", "").strip() or os.getenv("VERCEL_ENV", "").strip():
        # Vercel's deployment filesystem is read-only; this is only a fallback
        # for tests/development because production credentials use Vercel envs.
        path = Path("/tmp/real-estate-mcp")
    elif Path("/data").exists() and os.access("/data", os.W_OK):
        path = Path("/data/real-estate-mcp")
    else:
        path = Path.cwd() / ".data"
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def _private_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    try:
        path.chmod(0o600)
    except OSError:
        pass
    _restrict_windows_file(path)


def _master_key() -> bytes:
    env = os.getenv("REA_MCP_MASTER_KEY", "").strip()
    if env:
        try:
            key = base64.urlsafe_b64decode(env + "=" * (-len(env) % 4))
        except Exception as exc:  # pragma: no cover - defensive
            raise RuntimeError("REA_MCP_MASTER_KEY is invalid base64") from exc
        if len(key) != 32:
            raise RuntimeError("REA_MCP_MASTER_KEY must decode to 32 bytes")
        return key

    path = data_dir() / _KEY_FILE
    if path.exists():
        key = path.read_bytes()
        if len(key) != 32:
            raise RuntimeError("stored master key is invalid")
        return key
    key = AESGCM.generate_key(bit_length=256)
    _private_write(path, key)
    return key


def _load_uncached() -> dict[str, str]:
    path = data_dir() / _SECRET_FILE
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text("utf-8"))
        nonce = base64.b64decode(obj["nonce"])
        ciphertext = base64.b64decode(obj["ciphertext"])
        plain = AESGCM(_master_key()).decrypt(nonce, ciphertext, _AAD)
        data = json.loads(plain.decode("utf-8"))
    except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("encrypted secret store is invalid or unreadable") from exc
    if not isinstance(data, dict):
        raise RuntimeError("encrypted secret store has invalid contents")
    return {str(k): str(v) for k, v in data.items() if v is not None}


def load_secrets() -> dict[str, str]:
    global _CACHE, _CACHE_DIR
    current_dir = str(data_dir().resolve())
    with _LOCK:
        if _CACHE is None or _CACHE_DIR != current_dir:
            _CACHE = _load_uncached()
            _CACHE_DIR = current_dir
        return dict(_CACHE)


def save_secrets(values: dict[str, str], merge: bool = True) -> None:
    global _CACHE, _CACHE_DIR
    clean = {
        str(key): str(value).strip()
        for key, value in values.items()
        if key in STORE_KEYS and value is not None and str(value).strip()
    }
    if not clean:
        raise ValueError("no supported secret values")
    with _LOCK:
        current = _load_uncached() if merge else {}
        current.update(clean)
        plain = json.dumps(current, ensure_ascii=False, sort_keys=True).encode("utf-8")
        nonce = os.urandom(12)
        ciphertext = AESGCM(_master_key()).encrypt(nonce, plain, _AAD)
        payload = {
            "version": 1,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        _private_write(
            data_dir() / _SECRET_FILE,
            json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        )
        _CACHE = dict(current)
        _CACHE_DIR = str(data_dir().resolve())


def get_secret(name: str) -> str:
    env = os.getenv(name, "")
    if env and env.strip():
        return env.strip()
    return load_secrets().get(name, "").strip()


def ensure_setup_token() -> str:
    env = os.getenv("REA_MCP_SETUP_TOKEN", "").strip()
    if env:
        return env
    path = data_dir() / _TOKEN_FILE
    if path.exists():
        token = path.read_text("utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(32)
    _private_write(path, (token + "\n").encode("utf-8"))
    return token


def _reset_cache_for_tests() -> None:
    global _CACHE, _CACHE_DIR
    with _LOCK:
        _CACHE = None
        _CACHE_DIR = None

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import time
from urllib.parse import urlsplit

import gspread
from flask import Flask, jsonify, redirect, render_template, request, send_from_directory
from flask_compress import Compress
from google.oauth2.service_account import Credentials
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config.update(
    COMPRESS_MIMETYPES=["text/html", "text/css", "text/xml", "application/json", "application/javascript", "image/svg+xml"],
    COMPRESS_LEVEL=6,
    SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=1),
    MAX_CONTENT_LENGTH=8 * 1024,
    WAITLIST_RATE_LIMIT=int(os.environ.get("WAITLIST_RATE_LIMIT", "10")),
    ACCESS_RATE_LIMIT=int(os.environ.get("ACCESS_RATE_LIMIT", "60")),
)
Compress(app)

# Render forwards public traffic through its managed edge. Trust only the nearest
# forwarded hop there, not the arbitrary left-most client header. On other
# hosts keep proxy trust disabled unless explicitly configured.
proxy_default = "1" if os.environ.get("RENDER") == "true" else "0"
trusted_hops = int(os.environ.get("TRUST_PROXY_HOPS", proxy_default))
if trusted_hops > 0:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=trusted_hops, x_proto=trusted_hops)

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
TOKEN_RE = re.compile(r"(?:[A-F0-9]{12}|[A-F0-9]{32})")
GOOGLE_SHEET_ID = os.environ.get("GOOGLE_SHEET_ID", "1uch-_b3nIl4cjevg6LCqIIhaxo8Xz4qMMsXQAQjMpTM")
GOOGLE_CREDENTIALS_JSON = os.environ.get("GOOGLE_CREDENTIALS_JSON")
DROP_ID = os.environ.get("DROP_ID", "infinitum_merch_drop_001")
LEGACY_DROP_ID = os.environ.get("LEGACY_DROP_ID", "infinitum_merch_drop_001")
# Local SQLite coordinates all workers on a single instance. For multiple
# instances use a shared transactional database before scaling the application.
STATE_DIR = Path(os.environ.get("WAITLIST_STATE_DIR", str(Path(tempfile.gettempdir()) / "infinitum-waitlist")))
SHEET_KEY = hashlib.sha256(GOOGLE_SHEET_ID.encode()).hexdigest()[:16]
HEADERS = ["Fecha", "Email", "Instagram", "Alias", "Origen", "Token", "Estado", "Wave", "Prioridad", "Expira", "Drop ID"]
WAVE_LIMITS = {"WAVE_01": 50, "WAVE_02": 200, "WAVE_03": 250}
# Fingerprint the CSS and scripts so existing browser caches cannot hide fixes.
_asset_hash = hashlib.sha256()
for _directory in ("css", "js"):
    for _asset in sorted((Path(app.static_folder) / _directory).glob("*")):
        if _asset.is_file():
            _asset_hash.update(_asset.name.encode())
            _asset_hash.update(_asset.read_bytes())
ASSET_VERSION = _asset_hash.hexdigest()[:16]
RELEASE = os.environ.get("RENDER_GIT_COMMIT", "")



def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get_sheet():
    if not GOOGLE_SHEET_ID or not GOOGLE_CREDENTIALS_JSON:
        raise RuntimeError("Google Sheets no está configurado.")
    credentials_info = json.loads(GOOGLE_CREDENTIALS_JSON)
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    credentials = Credentials.from_service_account_info(credentials_info, scopes=scopes)
    return gspread.authorize(credentials).open_by_key(GOOGLE_SHEET_ID).sheet1


@contextmanager
def database(name: str):
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    conn = sqlite3.connect(STATE_DIR / f"{SHEET_KEY}-{name}.sqlite3", timeout=15)
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def rate_allowed(scope: str, limit: int) -> bool:
    if limit <= 0:
        return True  # Explicitly disabled for local tests.
    now = int(time())
    window = now // 60
    key = hashlib.sha256((request.remote_addr or "unknown").encode()).hexdigest()
    with database("rate") as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS limits (scope TEXT, client TEXT, window INTEGER, count INTEGER NOT NULL, PRIMARY KEY (scope, client, window))")
        conn.execute("DELETE FROM limits WHERE window < ?", (window - 1,))
        conn.execute("""INSERT INTO limits VALUES (?, ?, ?, 1)
                        ON CONFLICT(scope, client, window) DO UPDATE SET count = count + 1""", (scope, key, window))
        count = conn.execute("SELECT count FROM limits WHERE scope = ? AND client = ? AND window = ?", (scope, key, window)).fetchone()[0]
        return count <= limit


def ensure_sheet_headers(sheet, values=None) -> list[str]:
    values = sheet.get_all_values() if values is None else values
    if not values:
        sheet.append_row(HEADERS, value_input_option="RAW")
        return list(HEADERS)
    headers = [h.strip() for h in values[0]]
    missing = [header for header in HEADERS if header not in headers]
    if missing:
        headers += missing
        end = gspread.utils.rowcol_to_a1(1, len(headers))
        sheet.update(range_name=f"A1:{end}", values=[headers], raw=True)
    return headers


def row_to_dict(headers: list[str], row: list[str]) -> dict[str, str]:
    return {header: row[i] if i < len(row) else "" for i, header in enumerate(headers)}


def make_token() -> str:
    return secrets.token_hex(16).upper()


def calculate_priority(instagram: str = "", alias: str = "", origin: str = "") -> int:
    score = 100
    if instagram.strip():
        score += 25
    if alias.strip():
        score += 10
    if origin.strip() and origin.strip().lower() not in {"direct", "unknown"}:
        score += 20
    return score


def calculate_wave(position: int, priority: int) -> str:
    effective_position = max(1, position - max(0, priority - 100))
    if effective_position <= 50:
        return "WAVE_01"
    if effective_position <= 250:
        return "WAVE_02"
    if effective_position <= 500:
        return "WAVE_03"
    return "PENDING"


def allocate_wave(position: int, priority: int, records: list[dict[str, str]]) -> str:
    candidate = calculate_wave(position, priority)
    if candidate == "PENDING":
        return candidate
    waves = list(WAVE_LIMITS)
    counts = Counter(record.get("Wave") or calculate_wave(i, safe_int(record.get("Prioridad"), 100))
                     for i, record in enumerate(records, 1))
    for wave in waves[waves.index(candidate):]:
        if counts[wave] < WAVE_LIMITS[wave]:
            return wave
    return "PENDING"


def calculate_state(wave: str) -> str:
    if wave == "WAVE_01":
        return "APPROVED"
    if wave in {"WAVE_02", "WAVE_03"}:
        return "REVIEWING"
    return "PENDING"


def safe_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def current_drop_records(headers, rows):
    records = []
    for row in rows:
        record = row_to_dict(headers, row)
        if not record.get("Email", "").strip():
            continue
        if (record.get("Drop ID", "").strip() or LEGACY_DROP_ID) == DROP_ID:
            records.append(record)
    return records


def append_waitlist_row(email: str, instagram: str = "", alias: str = "", origin: str = "direct") -> dict[str, object]:
    normalized_email = email.strip().lower()
    # One transaction lock across threads and processes on this host. Keep the
    # Sheets read/check/write together; never overwrite existing registrations.
    with database("registration"):
        sheet = get_sheet()
        values = sheet.get_all_values()
        headers = ensure_sheet_headers(sheet, values)
        records = current_drop_records(headers, values[1:])
        for record in records:
            if record.get("Email", "").strip().lower() == normalized_email:
                # Knowledge of an email address is not proof of ownership.
                # Never disclose or regenerate another registration's token.
                return {"already_registered": True}

        position = len(records) + 1
        priority = calculate_priority(instagram, alias, origin)
        wave = allocate_wave(position, priority, records)
        state = calculate_state(wave)
        token = make_token()
        expires_at = iso_z(utc_now() + timedelta(days=7))
        row = dict(zip(HEADERS, [
            iso_z(utc_now()), normalized_email, instagram, alias, origin,
            token, state, wave, priority, expires_at, DROP_ID,
        ]))
        # Honor the existing column order, including additional columns.
        sheet.append_row([row.get(header, "") for header in headers], value_input_option="RAW")
        return {
            "position": position, "token": token, "wave": wave, "state": state,
            "priority": priority, "expires_at": expires_at, "already_registered": False,
        }


def error_response(message: str, status: int):
    return jsonify(status="error", message=message), status


def clean_origin(value: str) -> str:
    value = value.strip()
    if value.startswith(("http://", "https://")):
        try:
            host = urlsplit(value).hostname
            value = host or "direct"
        except ValueError:
            value = "direct"
    return value[:120] or "direct"


def is_expired(value: str) -> bool:
    # Fail closed on missing or invalid timestamps, not just dates in the past.
    try:
        expires = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return expires.tzinfo is None or expires <= utc_now()
    except (ValueError, TypeError, AttributeError):
        return True


@app.before_request
def redirect_www():
    # Pin the redirect to the real domain; preserve the request method for APIs.
    if request.host.lower().split(":", 1)[0] == "www.infinitumtattoostudio.com":
        target = "https://infinitumtattoostudio.com" + (request.full_path if request.query_string else request.path)
        return redirect(target, code=301 if request.method in {"GET", "HEAD"} else 308)


@app.after_request
def add_cache_headers(response):
    path = request.path
    if path.startswith("/static/") and response.status_code in {200, 304}:
        # CSS/JS served with the exact content fingerprint can be cached safely.
        if path.startswith(("/static/css/", "/static/js/")) and request.args.get("v") == ASSET_VERSION:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, max-age=86400"
    elif path == "/waitlist" or path.startswith("/access/"):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Pragma"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.errorhandler(413)
def too_large(_error):
    return error_response("Solicitud demasiado grande.", 413)


@app.route("/")
def home():
    suffix = DROP_ID.rsplit("_", 1)[-1]
    label = f"DROP_{suffix}" if suffix.isdigit() else DROP_ID.upper()
    return render_template("index.html", drop_label=label, asset_version=ASSET_VERSION)


@app.route("/waitlist", methods=["POST"])
def waitlist():
    try:
        if not rate_allowed("waitlist", app.config["WAITLIST_RATE_LIMIT"]):
            return error_response("Demasiadas solicitudes. Probá de nuevo en un minuto.", 429)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error_response("Solicitud inválida.", 400)
        limits = {"email": 254, "instagram": 100, "alias": 100, "ref": 500, "origin": 500}
        normalized = {}
        for field, maximum in limits.items():
            value = data.get(field, "")
            if not isinstance(value, str) or len(value) > maximum or any(ord(char) < 32 for char in value):
                return error_response(f"Campo inválido: {field}.", 400)
            normalized[field] = value.strip()
        email = normalized["email"]
        if not EMAIL_RE.fullmatch(email):
            return error_response("Email inválido.", 400)
        origin = clean_origin(normalized["ref"] or normalized["origin"] or request.args.get("ref", "") or "direct")
        access = append_waitlist_row(email, normalized["instagram"], normalized["alias"], origin)
    except RequestEntityTooLarge:
        raise
    except Exception:
        # Avoid logging user data, tokens or credentials.
        app.logger.error("No se pudo guardar la solicitud de acceso.")
        return error_response("No se pudo guardar la solicitud. Probá de nuevo más tarde.", 503)
    if access["already_registered"]:
        return jsonify(status="ok", message="La solicitud ya fue registrada. Conservá tu código original o contactá al estudio.", already_registered=True)
    return jsonify(status="ok", message="Solicitud recibida.", **access)


@app.route("/access/<token>")
def access_status(token: str):
    try:
        if not rate_allowed("access", app.config["ACCESS_RATE_LIMIT"]):
            return error_response("Demasiadas solicitudes. Probá de nuevo en un minuto.", 429)
        token = token.strip().upper()
        if not TOKEN_RE.fullmatch(token):
            return error_response("Token no encontrado.", 404)
        sheet = get_sheet()
        values = sheet.get_all_values()
        if not values:
            return error_response("Token no encontrado.", 404)
        headers = [h.strip() for h in values[0]]
        for idx, record in enumerate(current_drop_records(headers, values[1:]), 1):
            stored = record.get("Token", "").strip().upper()
            if not TOKEN_RE.fullmatch(stored) or not hmac.compare_digest(stored, token):
                continue
            expires_at = record.get("Expira", "")
            if is_expired(expires_at):
                return jsonify(status="error", state="EXPIRED", message="El token venció. Contactá al estudio."), 410
            priority = safe_int(record.get("Prioridad"), 100)
            wave = record.get("Wave") or calculate_wave(idx, priority)
            return jsonify(status="ok", position=idx, wave=wave,
                           state=record.get("Estado") or calculate_state(wave), expires_at=expires_at)
        return error_response("Token no encontrado.", 404)
    except Exception:
        app.logger.error("No se pudo consultar el acceso.")
        return error_response("No se pudo consultar el acceso. Probá de nuevo más tarde.", 503)


@app.route("/health")
def health():
    return {"status": "ok", **({"commit": RELEASE} if re.fullmatch(r"[0-9a-f]{40}", RELEASE) else {})}


@app.route("/google16ff9b68b9f156ba.html")
def google_verify():
    return send_from_directory(app.root_path, "google16ff9b68b9f156ba.html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=os.environ.get("FLASK_DEBUG") == "1")

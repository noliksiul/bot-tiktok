# ==============================================================================
# BLOQUE 1: CONFIGURACIÓN, AUTH, BD UNIFICADA Y ADSGRAM
# ==============================================================================
import asyncio
import base64
import hashlib
import hmac
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlparse

from flask import Flask, jsonify, request, send_from_directory
from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.constants import ParseMode
from telegram.error import Conflict, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("ComunidadWampiraCW")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEBAPP_DIR = os.path.join(BASE_DIR, "webapp")
UPLOADS_DIR = os.path.join(WEBAPP_DIR, "uploads")
os.makedirs(UPLOADS_DIR, exist_ok=True)

DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "comunidad_wampira.db"))
DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()

BOT_TOKEN: str = (os.getenv("BOT_TOKEN") or os.getenv("TOKEN") or "").strip()
WEBAPP_URL: str = (
    os.getenv("WEBAPP_URL", "https://bot-tiktok-8d3y.onrender.com")
).strip().rstrip("/")
OWNER_TELEGRAM_ID: int = int(
    os.getenv("OWNER_TELEGRAM_ID", "890166032") or "890166032"
)
ALLOW_INSECURE_DEV_AUTH: bool = (
    os.getenv("ALLOW_INSECURE_DEV_AUTH", "0").strip() == "1"
)

# Reset único de base de datos (usar solo 1 vez en Render y luego borrar)
RESET_DB_ONCE: str = (os.getenv("RESET_DB_ONCE") or "").strip()
RESET_DB_KEEP_OWNER: bool = (
    os.getenv("RESET_DB_KEEP_OWNER", "1") or "1"
).strip() == "1"

# Adsgram Configuración Oficial (PlatformID 64007 / BlockID 69414)
ADSGRAM_PLATFORM_ID: str = (
    os.getenv("ADSGRAM_PLATFORM_ID", "64007") or "64007"
).strip()
ADSGRAM_BLOCK_ID: str = (
    os.getenv("ADSGRAM_BLOCK_ID", "69414") or "69414"
).strip()
ADSGRAM_REWARD_LC: int = int(os.getenv("ADSGRAM_REWARD_LC", "5") or "5")

VIP_FREE_GOAL_LC: int = int(os.getenv("VIP_FREE_GOAL_LC", "500") or "500")
VIP_PURCHASE_BONUS_LC: int = int(
    os.getenv("VIP_PURCHASE_BONUS_LC", "300") or "300"
)

COST_VIDEO_FREE_LC: int = 12
COST_VIDEO_VIP_LC: int = 9
COST_FOLLOW_FREE_LC: int = 22
COST_FOLLOW_VIP_LC: int = 16
COST_LIVE_LC: int = 25
COST_ASSIGN_AGENCY_FREE_LC: int = 25
COST_ASSIGN_AGENCY_VIP_LC: int = 0

COMMISSION_FREE_RATE: float = 0.10
COMMISSION_VIP_RATE: float = 0.25
AUTO_APPROVE_SECONDS: int = 24 * 3600
DISAPPROVAL_WARN_THRESHOLD: int = 10
CAPTURE_PENALTY_TASKS: int = 5

VALID_ACCOUNT_TYPES = ("persona", "agencia", "comunidad", "familia")
VALID_THEME_SEASONS = (
    "default",
    "navidad",
    "anio_nuevo",
    "reyes",
    "san_valentin",
    "cumple_nolik",
    "dia_madres",
    "dia_padre",
    "patrio",
    "halloween",
    "buen_fin",
)
SEASON_ALIASES: Dict[str, str] = {
    "estandar": "default",
    "standard": "default",
    "ano_nuevo": "anio_nuevo",
    "anio_nuevo": "anio_nuevo",
    "reyes_magos": "reyes",
    "reyes": "reyes",
    "cumple_nolik": "cumple_nolik",
    "dia_padre": "dia_padre",
    "independencia_mx": "patrio",
    "patrio": "patrio",
    "dia_muertos": "halloween",
    "halloween": "halloween",
    "buen_fin": "buen_fin",
}
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

CHAT_IDS: Dict[str, int] = {
    "sales_shop_ml": -1004474995200,
    "general_feed": -1003468913370,
    "cotorreo_chat": -5060781672,
    "noticias": -1005996967004,
    "vip_group": -5473288922,
}

CHANNEL_URLS: Dict[str, str] = {
    "sales_shop_ml": os.getenv("INVITE_SALES_URL", "https://t.me/ofertastiktokshopymercadolibre").strip(),
    "noticias": os.getenv("INVITE_NEWS_URL", "https://t.me/canalcwylordnolik").strip(),
    "cotorreo_chat": os.getenv("INVITE_CHAT_URL", "https://t.me/comunidadcw1").strip(),
    "general_feed": os.getenv("INVITE_GENERAL_URL", "https://t.me/c/3468913370/1").strip(),
}

CHANNEL_NAMES: Dict[str, str] = {
    "sales_shop_ml": "Canal de Ofertas TikTok Shop y Mercado Libre",
    "general_feed": "Canal General Comunidad CW",
    "cotorreo_chat": "Grupo Amistad, Amor y Chismesito",
    "noticias": "Canal Avisos y Noticias Lord Nolik",
    "vip_group": "Grupo Exclusivo VIP",
}

REQUIRED_VERIFY_CHATS: List[Tuple[str, int, str]] = [
    ("Ventas (Shop / ML)",
     CHAT_IDS["sales_shop_ml"], "Ofertas y cupones diarios"),
    ("Canal General CW", CHAT_IDS["general_feed"],
     "Videos, seguimientos y LIVEs"),
    ("Noticias Lord Nolik", CHAT_IDS["noticias"], "Avisos, eventos y cupones"),
    ("Amistad, Amor y Chismesito",
     CHAT_IDS["cotorreo_chat"], "Amistades, cotorreo, chismesito y memes"),
]

TIKTOK_NO_TG_GROUP_URL: str = os.getenv(
    "TIKTOK_NO_TG_GROUP_URL", "https://tiktok.me/group/ZSGPJcwVL/"
).strip()
LEVEL_10_GROUP_URL: str = os.getenv(
    "LEVEL_10_GROUP_URL", "https://tiktok.me/group/ZSCWehLEj/"
).strip()
VIP_MEMBERSHIP_URL: str = os.getenv(
    "VIP_MEMBERSHIP_URL", "https://vt.tiktok.com/ZS9a6NA4SJEAD-6AsR0/"
).strip()

LORDCOIN_PACKS: List[Dict[str, Any]] = []
HOURLY_ALERT_THRESHOLD: int = 1000
REPORT_ALERT_THRESHOLD: int = 3


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if not s:
        return default
    try:
        return int(s)
    except ValueError:
        digits = re.sub(r"[^0-9-]", "", s)
        if digits and digits not in ("-",):
            try:
                return int(digits)
            except ValueError:
                return default
        return default


def normalize_theme_season(raw_season: Any) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]", "",
                     str(raw_season or "default").strip().lower())
    mapped = SEASON_ALIASES.get(cleaned, cleaned)
    return mapped if mapped in VALID_THEME_SEASONS else "default"


def _web_auth_secret() -> bytes:
    seed = (
        os.getenv("WEB_SESSION_SECRET")
        or BOT_TOKEN
        or f"cw_fallback_{OWNER_TELEGRAM_ID}"
    )
    return hashlib.sha256(f"cw_web_session:{seed}".encode("utf-8")).digest()


def _pin_salt() -> str:
    return (
        os.getenv("WEB_PIN_SALT")
        or (BOT_TOKEN[:16] if BOT_TOKEN else "")
        or f"cw_pin_salt_{OWNER_TELEGRAM_ID}"
    )


def issue_web_session_token(tg_id: int) -> str:
    exp = int(time.time()) + 86400 * 7
    payload_raw = json.dumps(
        {"uid": int(tg_id), "exp": exp}, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(
        payload_raw).decode("ascii").rstrip("=")
    sig = hmac.new(_web_auth_secret(), payload_b64.encode(
        "ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_web_session_token(token: str) -> Optional[int]:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.strip().split(".", 1)
        expected_sig = hmac.new(_web_auth_secret(), payload_b64.encode(
            "ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, sig):
            return None
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(
            padded.encode("ascii")).decode("utf-8"))
        if int(data.get("exp") or 0) < int(time.time()):
            return None
        uid = int(data.get("uid") or 0)
        return uid or None
    except Exception:
        return None


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if row is None:
        return default
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def is_owner(tg_id: int) -> bool:
    return int(tg_id) == OWNER_TELEGRAM_ID


def is_owner_or_admin(row: Any) -> bool:
    role = str(_row_get(row, "role", "") or "").lower()
    return role in ("admin", "dueno") or int(_row_get(row, "tg_id", 0) or 0) == OWNER_TELEGRAM_ID


def has_vip_active(row: Any) -> bool:
    role = str(_row_get(row, "role", "") or "").lower()
    return bool(_row_get(row, "vip_active", 0)) or role in ("vip", "admin", "dueno")


def build_role_modules(row: Any) -> Dict[str, Any]:
    tg_id = int(_row_get(row, "tg_id", 0) or 0)
    role = str(_row_get(row, "role", "gratis") or "gratis").lower()
    acc_type = str(_row_get(row, "account_type", "persona")
                   or "persona").lower()
    owner_flag = is_owner(tg_id) or role == "dueno"
    admin_flag = owner_flag or role == "admin"
    vip_flag = owner_flag or admin_flag or bool(
        _row_get(row, "vip_active", 0)) or role == "vip"
    agency_flag = acc_type in ("agencia", "comunidad", "familia")

    tier = (
        "dueno"
        if owner_flag
        else ("admin" if admin_flag else ("vip" if vip_flag else ("agencia" if agency_flag else "gratis")))
    )
    return {
        "tier": tier,
        "charts": True,
        "notifications_in_app": True,
        "vip_auto_approve": vip_flag,
        "vip_chat": vip_flag,
        "agency_tools": agency_flag or admin_flag or owner_flag,
        "admin_panel": admin_flag,
        "owner_panel": owner_flag,
    }


def resolve_user_avatar_url(row: Any, version: Optional[int] = None) -> str:
    acc_type = str(_row_get(row, "account_type", "persona")
                   or "persona").lower()
    custom_avatar = str(_row_get(row, "custom_avatar", "") or "").strip()
    group_image = str(_row_get(row, "group_image", "") or "").strip()
    base = (custom_avatar or group_image or "/lordcito.png") if acc_type == "persona" else (
        group_image or custom_avatar or "/lordcito.png"
    )
    if base.startswith("/uploads/"):
        v = version if version is not None else int(
            _row_get(row, "updated_at", 0) or 0)
        if v:
            sep = "&" if "?" in base else "?"
            base = f"{base}{sep}v={v}"
    return base


def resolve_asset_file(filename: str) -> Optional[str]:
    clean = os.path.basename(filename.lstrip("/"))
    candidates = [
        os.path.join(WEBAPP_DIR, clean),
        os.path.join(UPLOADS_DIR, clean),
        os.path.join(WEBAPP_DIR, "assets", clean),
        os.path.join(BASE_DIR, clean),
        os.path.join(BASE_DIR, "assets", clean),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def verify_telegram_init_data(init_data: str) -> Optional[int]:
    if not init_data or not BOT_TOKEN:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash", "")
        if not received_hash:
            return None
        data_check_string = "\n".join(
            f"{k}={v}" for k, v in sorted(pairs.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(
            "utf-8"), hashlib.sha256).digest()
        computed_hash = hmac.new(secret_key, data_check_string.encode(
            "utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(computed_hash, received_hash):
            return None
        auth_date = int(pairs.get("auth_date", "0") or "0")
        if auth_date and (int(time.time()) - auth_date) > 86400:
            return None
        user_raw = pairs.get("user", "")
        if user_raw:
            user_obj = json.loads(user_raw)
            uid = int(user_obj.get("id") or 0)
            return uid or None
    except Exception:
        return None
    return None


def resolve_request_actor_id(payload: Optional[Dict[str, Any]] = None) -> int:
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    verified_uid = verify_telegram_init_data(init_data)
    if verified_uid:
        return verified_uid

    auth_header = (request.headers.get("Authorization") or "").strip()
    bearer = auth_header[7:].strip(
    ) if auth_header.lower().startswith("bearer ") else ""
    web_token = (
        request.headers.get("X-Web-Session")
        or bearer
        or request.cookies.get("cw_web_token")
        or ""
    ).strip()
    token_uid = verify_web_session_token(web_token)
    if token_uid:
        return token_uid

    if ALLOW_INSECURE_DEV_AUTH:
        body = payload or {}
        for key in ("tg_id", "operator_tg_id", "sender_tg_id", "actor_tg_id"):
            val = body.get(key)
            if val is not None and str(val).isdigit():
                return int(val)
        q_uid = (request.args.get("uid") or "").strip()
        if q_uid.isdigit():
            return int(q_uid)
    return 0


def _resolve_operator_id(data: Dict[str, Any]) -> int:
    verified = resolve_request_actor_id(data)
    if verified:
        return verified
    if ALLOW_INSECURE_DEV_AUTH:
        raw = data.get("operator_tg_id") or data.get("tg_id") or 0
        return int(raw) if str(raw).isdigit() else 0
    return 0


def hash_web_pin(pin: str) -> str:
    clean = "".join(ch for ch in str(pin or "") if ch.isdigit())[:4]
    return hashlib.sha256(f"{_pin_salt()}:{clean}".encode("utf-8")).hexdigest()


def normalize_pin_4(raw_pin: Any) -> Optional[str]:
    digits = "".join(ch for ch in str(raw_pin or "") if ch.isdigit())
    return digits if len(digits) == 4 else None


def is_safe_http_url(raw_url: str) -> bool:
    val = (raw_url or "").strip()
    if not val:
        return True
    try:
        parsed = urlparse(val)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

RETURNING_TABLES = {
    "uploads",
    "promo_assets",
    "ad_banners",
    "referral_messages",
    "vip_chat_messages",
    "admin_requests",
    "notifications",
    "alerts",
    "activity_logs",
}

_RESET_TABLES_IN_ORDER: Tuple[str, ...] = (
    "alerts",
    "notifications",
    "admin_requests",
    "vip_chat_messages",
    "referral_messages",
    "activity_logs",
    "uploads",
    "completed_tasks",
    "coupon_redemptions",
    "coupons",
    "ad_banners",
    "users",
)


class UnifiedDBWrapper:
    def __init__(self) -> None:
        self.use_pg = bool(DATABASE_URL and psycopg2 is not None)
        if self.use_pg:
            pg_url = DATABASE_URL
            if pg_url.startswith("postgres://"):
                pg_url = "postgresql://" + pg_url[len("postgres://"):]
            if "sslmode=" not in pg_url and "localhost" not in pg_url and "127.0.0.1" not in pg_url:
                sep = "&" if "?" in pg_url else "?"
                pg_url = f"{pg_url}{sep}sslmode=require"
            self.conn = psycopg2.connect(pg_url, cursor_factory=RealDictCursor)
            self.conn.autocommit = False
        else:
            self.conn = sqlite3.connect(
                DB_PATH, timeout=15.0, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row

    def _adapt_sql(self, sql: str) -> str:
        if not self.use_pg:
            return sql
        adapted = sql.replace("?", "%s")
        adapted = adapted.replace(
            "INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
        return adapted

    def execute(self, sql: str, params: Tuple[Any, ...] = ()) -> Any:
        q = self._adapt_sql(sql)
        cur = self.conn.cursor()
        if self.use_pg and q.strip().upper().startswith("INSERT INTO") and "RETURNING" not in q.upper():
            tbl_match = re.search(
                r"INSERT INTO\s+([a-zA-Z0-9_]+)", q, re.IGNORECASE)
            tbl = tbl_match.group(1).lower() if tbl_match else ""
            if tbl in RETURNING_TABLES:
                q_ret = q.rstrip().rstrip(";") + " RETURNING id"
                cur.execute(q_ret, params)
                row = cur.fetchone()
                cur._inserted_id = row.get("id") if isinstance(
                    row, dict) else (row["id"] if row else None)
                return cur
        try:
            cur.execute(q, params)
            return cur
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass
            raise

    def commit(self) -> None:
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "UnifiedDBWrapper":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type:
            try:
                self.conn.rollback()
            except Exception:
                pass
        else:
            self.conn.commit()
        self.close()


def get_conn() -> UnifiedDBWrapper:
    return UnifiedDBWrapper()


def sql_not_banned(conn: UnifiedDBWrapper) -> str:
    if conn.use_pg:
        return "COALESCE(is_banned::text, '0') IN ('0', 'false', 'f')"
    return "COALESCE(is_banned, 0) = 0"


def _column_exists(conn: UnifiedDBWrapper, table: str, col: str) -> bool:
    if conn.use_pg:
        cur = conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ? AND column_name = ?",
            (table, col),
        )
        return cur.fetchone() is not None
    cols = [r[1]
            for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    return col in cols


def _ensure_pg_users_tg_id(conn: UnifiedDBWrapper) -> None:
    if not conn.use_pg:
        return
    if not _column_exists(conn, "users", "tg_id"):
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tg_id BIGINT")
        cols_rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'users'"
        ).fetchall()
        existing_cols = {str(r["column_name"]).lower() for r in cols_rows}
        for candidate in ("user_id", "telegram_id", "uid", "id"):
            if candidate in existing_cols and candidate != "tg_id":
                conn.execute(
                    f"UPDATE users SET tg_id = CAST({candidate} AS BIGINT) WHERE tg_id IS NULL AND {candidate} IS NOT NULL"
                )
                break
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tg_id_unique ON users (tg_id) WHERE tg_id IS NOT NULL"
            )
        except Exception as exc:
            logger.warning(
                "No se pudo crear índice único en users.tg_id: %s", exc)


def reset_database_to_zero(conn: UnifiedDBWrapper, keep_owner: bool = True) -> None:
    """Vacía las tablas operativas y reinicia secuencias; opcionalmente deja al dueño en 0."""
    with conn.conn.cursor() as cur:
        for table in _RESET_TABLES_IN_ORDER:
            if conn.use_pg:
                cur.execute(
                    f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE;")
            else:
                cur.execute(f"DELETE FROM {table};")
                try:
                    cur.execute(
                        "DELETE FROM sqlite_sequence WHERE name = ?;", (table,))
                except Exception:
                    pass

        if keep_owner:
            now_ts = int(time.time())
            if conn.use_pg:
                cur.execute(
                    """
                    INSERT INTO users (
                        tg_id, tg_username, tiktok_handle, tiktok_official_id,
                        account_type, role, vip_active, agency_name, display_name, updated_at
                    )
                    VALUES (%s, '', NULL, '', 'persona', 'dueno', 1, 'Comunidad CW', 'Dueño CW', %s)
                    ON CONFLICT (tg_id) DO NOTHING;
                    """,
                    (OWNER_TELEGRAM_ID, now_ts),
                )
            else:
                cur.execute(
                    """
                    INSERT OR IGNORE INTO users (
                        tg_id, tg_username, tiktok_handle, tiktok_official_id,
                        account_type, role, vip_active, agency_name, display_name, updated_at
                    )
                    VALUES (?, '', NULL, '', 'persona', 'dueno', 1, 'Comunidad CW', 'Dueño CW', ?);
                    """,
                    (OWNER_TELEGRAM_ID, now_ts),
                )
    conn.commit()
    logger.warning(
        "Base de datos reiniciada a ceros (keep_owner=%s).", keep_owner)


def run_startup_reset_if_requested() -> None:
    if RESET_DB_ONCE != "CONFIRM_ZERO":
        return
    with get_conn() as conn:
        reset_database_to_zero(conn, keep_owner=RESET_DB_KEEP_OWNER)


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id BIGINT PRIMARY KEY,
                tg_username TEXT DEFAULT '',
                tiktok_handle TEXT UNIQUE,
                tiktok_official_id TEXT DEFAULT '',
                account_type TEXT DEFAULT 'persona',
                role TEXT DEFAULT 'gratis',
                vip_active INTEGER DEFAULT 0,
                agency_name TEXT DEFAULT 'Comunidad CW',
                display_name TEXT DEFAULT '',
                group_image TEXT DEFAULT '',
                custom_avatar TEXT DEFAULT '',
                referred_by BIGINT DEFAULT 0,
                split_mode TEXT DEFAULT 'rendimiento',
                balance_main INTEGER DEFAULT 0,
                balance_ref INTEGER DEFAULT 0,
                balance_ads INTEGER DEFAULT 0,
                daily_done INTEGER DEFAULT 0,
                reports_against INTEGER DEFAULT 0,
                disapprovals_count INTEGER DEFAULT 0,
                capture_required_left INTEGER DEFAULT 0,
                lc_last_hour INTEGER DEFAULT 0,
                hour_window_start BIGINT DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                no_telegram INTEGER DEFAULT 0,
                access_code TEXT DEFAULT '',
                web_pin_hash TEXT DEFAULT '',
                vip_expires_at BIGINT DEFAULT 0,
                updated_at BIGINT DEFAULT 0
            )
            """
        )
        _ensure_pg_users_tg_id(conn)
        for col_name, col_sql in [
            ("tg_username", "ALTER TABLE users ADD COLUMN tg_username TEXT DEFAULT ''"),
            ("tiktok_handle", "ALTER TABLE users ADD COLUMN tiktok_handle TEXT"),
            ("tiktok_official_id",
             "ALTER TABLE users ADD COLUMN tiktok_official_id TEXT DEFAULT ''"),
            ("account_type", "ALTER TABLE users ADD COLUMN account_type TEXT DEFAULT 'persona'"),
            ("role", "ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'gratis'"),
            ("vip_active", "ALTER TABLE users ADD COLUMN vip_active INTEGER DEFAULT 0"),
            ("agency_name", "ALTER TABLE users ADD COLUMN agency_name TEXT DEFAULT 'Comunidad CW'"),
            ("display_name", "ALTER TABLE users ADD COLUMN display_name TEXT DEFAULT ''"),
            ("group_image", "ALTER TABLE users ADD COLUMN group_image TEXT DEFAULT ''"),
            ("custom_avatar", "ALTER TABLE users ADD COLUMN custom_avatar TEXT DEFAULT ''"),
            ("referred_by", "ALTER TABLE users ADD COLUMN referred_by BIGINT DEFAULT 0"),
            ("split_mode", "ALTER TABLE users ADD COLUMN split_mode TEXT DEFAULT 'rendimiento'"),
            ("balance_main", "ALTER TABLE users ADD COLUMN balance_main INTEGER DEFAULT 0"),
            ("balance_ref", "ALTER TABLE users ADD COLUMN balance_ref INTEGER DEFAULT 0"),
            ("balance_ads", "ALTER TABLE users ADD COLUMN balance_ads INTEGER DEFAULT 0"),
            ("daily_done", "ALTER TABLE users ADD COLUMN daily_done INTEGER DEFAULT 0"),
            ("reports_against",
             "ALTER TABLE users ADD COLUMN reports_against INTEGER DEFAULT 0"),
            ("disapprovals_count",
             "ALTER TABLE users ADD COLUMN disapprovals_count INTEGER DEFAULT 0"),
            ("capture_required_left",
             "ALTER TABLE users ADD COLUMN capture_required_left INTEGER DEFAULT 0"),
            ("lc_last_hour", "ALTER TABLE users ADD COLUMN lc_last_hour INTEGER DEFAULT 0"),
            ("hour_window_start",
             "ALTER TABLE users ADD COLUMN hour_window_start BIGINT DEFAULT 0"),
            ("is_banned", "ALTER TABLE users ADD COLUMN is_banned INTEGER DEFAULT 0"),
            ("no_telegram", "ALTER TABLE users ADD COLUMN no_telegram INTEGER DEFAULT 0"),
            ("access_code", "ALTER TABLE users ADD COLUMN access_code TEXT DEFAULT ''"),
            ("web_pin_hash", "ALTER TABLE users ADD COLUMN web_pin_hash TEXT DEFAULT ''"),
            ("vip_expires_at",
             "ALTER TABLE users ADD COLUMN vip_expires_at BIGINT DEFAULT 0"),
            ("updated_at", "ALTER TABLE users ADD COLUMN updated_at BIGINT DEFAULT 0"),
        ]:
            if not _column_exists(conn, "users", col_name):
                conn.execute(col_sql)

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS completed_tasks (
                tg_id BIGINT,
                task_id TEXT,
                completed_at BIGINT,
                PRIMARY KEY (tg_id, task_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id BIGINT,
                tiktok_handle TEXT,
                kind TEXT,
                subtype TEXT,
                title TEXT DEFAULT '',
                description TEXT DEFAULT '',
                thumbnail_url TEXT DEFAULT '',
                url TEXT,
                target_id TEXT,
                notes TEXT,
                expires_at BIGINT DEFAULT 0,
                vip_announced INTEGER DEFAULT 0,
                channel_sent INTEGER DEFAULT 0,
                target_channel_name TEXT DEFAULT '',
                cost_lc INTEGER DEFAULT 0,
                created_at BIGINT
            )
            """
        )
        for up_col, up_sql in [
            ("title", "ALTER TABLE uploads ADD COLUMN title TEXT DEFAULT ''"),
            ("description", "ALTER TABLE uploads ADD COLUMN description TEXT DEFAULT ''"),
            ("thumbnail_url", "ALTER TABLE uploads ADD COLUMN thumbnail_url TEXT DEFAULT ''"),
            ("expires_at", "ALTER TABLE uploads ADD COLUMN expires_at BIGINT DEFAULT 0"),
            ("vip_announced",
             "ALTER TABLE uploads ADD COLUMN vip_announced INTEGER DEFAULT 0"),
            ("target_channel_name",
             "ALTER TABLE uploads ADD COLUMN target_channel_name TEXT DEFAULT ''"),
            ("cost_lc", "ALTER TABLE uploads ADD COLUMN cost_lc INTEGER DEFAULT 0"),
        ]:
            if not _column_exists(conn, "uploads", up_col):
                conn.execute(up_sql)

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id BIGINT,
                actor_label TEXT DEFAULT '',
                action_type TEXT DEFAULT '',
                detail TEXT DEFAULT '',
                lc_delta INTEGER DEFAULT 0,
                created_at BIGINT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS promo_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT DEFAULT 'Promo Comunidad Wampira CW',
                media_type TEXT DEFAULT 'image',
                media_url TEXT DEFAULT '/lordcito.png',
                caption TEXT DEFAULT '',
                updated_at BIGINT DEFAULT 0
            )
            """
        )
        if _row_get(conn.execute("SELECT COUNT(*) AS c FROM promo_assets").fetchone(), "c", 0) == 0:
            conn.execute(
                """
                INSERT INTO promo_assets (title, media_type, media_url, caption, updated_at)
                VALUES (?, 'image', '/lordcito.png', ?, ?)
                """,
                (
                    "Promo Lordcito • Comunidad CW",
                    "Únete a Comunidad Wampira CW: avisos, amistad y amor, chismesito, memes y VIP.",
                    int(time.time()),
                ),
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ad_banners (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT DEFAULT 'Banner CW',
                media_url TEXT DEFAULT '/lordcito.png',
                target_url TEXT DEFAULT '',
                placement TEXT DEFAULT 'both',
                active INTEGER DEFAULT 1,
                created_at BIGINT DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS mon_config (
                id INTEGER PRIMARY KEY,
                adsgram_block_id TEXT DEFAULT '69414',
                adgram_url TEXT DEFAULT '',
                other_monet_url TEXT DEFAULT '',
                promo_catalog_title TEXT DEFAULT 'Ofertas Destacadas Estilo Catálogo',
                promo_catalog_items TEXT DEFAULT 'Audífonos TWS • Lámpara LED • Soporte Celular • Cupón ML',
                video_ad_url TEXT DEFAULT '',
                theme_season TEXT DEFAULT 'navidad',
                updated_at BIGINT DEFAULT 0
            )
            """
        )
        for m_col, m_sql in [
            ("adsgram_block_id",
             f"ALTER TABLE mon_config ADD COLUMN adsgram_block_id TEXT DEFAULT '{ADSGRAM_BLOCK_ID}'"),
            ("other_monet_url",
             "ALTER TABLE mon_config ADD COLUMN other_monet_url TEXT DEFAULT ''"),
            ("theme_season", "ALTER TABLE mon_config ADD COLUMN theme_season TEXT DEFAULT 'navidad'"),
        ]:
            if not _column_exists(conn, "mon_config", m_col):
                conn.execute(m_sql)
        if _row_get(conn.execute("SELECT COUNT(*) AS c FROM mon_config WHERE id = 1").fetchone(), "c", 0) == 0:
            conn.execute(
                """
                INSERT INTO mon_config (id, adsgram_block_id, adgram_url, other_monet_url, promo_catalog_title, promo_catalog_items, video_ad_url, theme_season, updated_at)
                VALUES (1, ?, '', '', 'Ofertas Destacadas Estilo Catálogo', 'Audífonos TWS • Lámpara LED • Soporte Celular • Cupón ML', '', 'navidad', ?)
                """,
                (ADSGRAM_BLOCK_ID, int(time.time())),
            )
        conn.execute(
            """
            UPDATE mon_config
            SET adsgram_block_id = ?
            WHERE id = 1
              AND (adsgram_block_id IS NULL OR adsgram_block_id = '' OR adsgram_block_id IN ('66186', '64007'))
            """,
            (ADSGRAM_BLOCK_ID,),
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS referral_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_tg_id BIGINT,
                target_tg_id BIGINT DEFAULT 0,
                sender_label TEXT,
                message TEXT,
                created_at BIGINT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS vip_chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_tg_id BIGINT,
                sender_label TEXT,
                message TEXT,
                created_at BIGINT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_tg_id BIGINT,
                admin_tiktok TEXT,
                target_user TEXT,
                action_type TEXT,
                credits_delta INTEGER DEFAULT 0,
                reason TEXT,
                status TEXT DEFAULT 'pending',
                created_at BIGINT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_tg_id BIGINT DEFAULT 0,
                actor_tg_id BIGINT DEFAULT 0,
                text TEXT,
                notif_type TEXT,
                reward_lc INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                created_at BIGINT
            )
            """
        )
        for n_col, n_sql in [
            ("target_tg_id", "ALTER TABLE notifications ADD COLUMN target_tg_id BIGINT DEFAULT 0"),
            ("actor_tg_id", "ALTER TABLE notifications ADD COLUMN actor_tg_id BIGINT DEFAULT 0"),
            ("reward_lc", "ALTER TABLE notifications ADD COLUMN reward_lc INTEGER DEFAULT 0"),
        ]:
            if not _column_exists(conn, "notifications", n_col):
                conn.execute(n_sql)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id BIGINT,
                alert_type TEXT,
                detail TEXT,
                created_at BIGINT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS coupons (
                code TEXT PRIMARY KEY,
                creator_tg_id BIGINT,
                coupon_type TEXT DEFAULT 'lc',
                uses_total INTEGER DEFAULT 1,
                uses_left INTEGER DEFAULT 1,
                total_lc INTEGER DEFAULT 0,
                per_winner_lc INTEGER DEFAULT 0,
                expires_at BIGINT DEFAULT 0,
                created_at BIGINT DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS coupon_redemptions (
                code TEXT,
                tg_id BIGINT,
                redeemed_at BIGINT,
                PRIMARY KEY (code, tg_id)
            )
            """
        )
        conn.commit()
        run_startup_reset_if_requested()

# ------------------------------------------------------------------------------
# COMANDO OCULTO SOLO PARA EL DUEÑO: /vaciarbd
# ------------------------------------------------------------------------------


async def cmd_vaciar_bd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_owner(user.id) or not update.message:
        return
    try:
        with get_conn() as conn:
            reset_database_to_zero(conn, keep_owner=True)
        await update.message.reply_text(
            "✅ *Contenido de la base de datos vaciado a cero.*\n"
            "• Las tablas y la estructura siguen intactas.\n"
            "• Tu cuenta de Dueño quedó registrada en 0 LC.\n"
            "• Ahora recarga la Mini Web App (o limpia caché local).",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        logger.exception("Error en /vaciarbd: %s", exc)
        await update.message.reply_text(f"⚠️ Error al vaciar la BD: {exc}")


# ==============================================================================
# BLOQUE 2: REGLAS DE NEGOCIO, REFERIDOS, ADSGRAM Y FEED DE EXPLORAR
# ==============================================================================
def log_activity(
    conn: UnifiedDBWrapper,
    tg_id: int,
    actor_label: str,
    action_type: str,
    detail: str,
    lc_delta: int = 0,
    now: Optional[int] = None,
) -> None:
    ts = now or int(time.time())
    conn.execute(
        """
        INSERT INTO activity_logs (tg_id, actor_label, action_type, detail, lc_delta, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (tg_id, actor_label, action_type, detail, lc_delta, ts),
    )


def _format_explore_feed_item(row: Dict[str, Any]) -> Dict[str, Any]:
    actor = str(row.get("actor_label")
                or f"ID:{row.get('tg_id') or 0}").strip()
    action = str(row.get("action_type") or "").lower()
    detail = str(row.get("detail") or "").strip()
    delta = int(row.get("lc_delta") or 0)
    abs_delta = abs(delta)

    if action == "adsgram_reward":
        summary = f"{actor} ha ganado {abs_delta or ADSGRAM_REWARD_LC} LordCoins por Adsgram"
        badge = "adsgram"
    elif action == "subida_videos":
        summary = f"{actor} ha ocupado {abs_delta} LordCoins para subir un video"
        badge = "video"
    elif action == "subida_seguimiento":
        summary = f"{actor} ha puesto un video de seguimiento ({abs_delta} LordCoins)"
        badge = "follow"
    elif action == "subida_live":
        summary = f"{actor} ha puesto un ver LIVE ({abs_delta} LordCoins)"
        badge = "live"
    elif action in ("subida_ventas", "subida_cupon", "subida_producto"):
        summary = f"{actor} ha publicado una oferta/cupón en Tienda"
        badge = "shop"
    elif action == "aprobacion_lc":
        summary = f"{actor} ha recibido +{abs_delta} LordCoins por notificación aprobada"
        badge = "reward"
    elif action == "cupon_lc":
        summary = f"{actor} ha canjeado un cupón (+{abs_delta} LordCoins)"
        badge = "coupon"
    elif action == "cupon_creado":
        summary = f"{actor} ha gastado {abs_delta} LordCoins creando un cupón"
        badge = "coupon"
    elif action == "ajuste_admin":
        sign = "+" if delta >= 0 else "-"
        summary = f"{actor} tuvo un ajuste de {sign}{abs_delta} LordCoins"
        badge = "admin"
    else:
        summary = f"{actor}: {detail or action}"
        badge = "activity"

    return {
        "id": row.get("id"),
        "tg_id": row.get("tg_id"),
        "actor": actor,
        "action_type": action,
        "badge": badge,
        "lc_delta": delta,
        "summary": summary,
        "detail": detail,
        "created_at": row.get("created_at"),
    }


def _insert_notification_dedup(
    conn: UnifiedDBWrapper,
    target_tg_id: int,
    actor_tg_id: int,
    text: str,
    notif_type: str,
    reward_lc: int,
    now: int,
    window_sec: int = 45,
) -> Tuple[Optional[int], bool]:
    existing = conn.execute(
        """
        SELECT id FROM notifications
        WHERE status = 'pending'
          AND target_tg_id = ?
          AND actor_tg_id = ?
          AND notif_type = ?
          AND text = ?
          AND created_at >= ?
        ORDER BY id DESC LIMIT 1
        """,
        (target_tg_id, actor_tg_id, notif_type, text, now - window_sec),
    ).fetchone()
    if existing:
        return int(_row_get(existing, "id", 0)), True
    cur = conn.execute(
        """
        INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
        VALUES (?, ?, ?, ?, ?, 'pending', ?)
        """,
        (target_tg_id, actor_tg_id, text, notif_type, reward_lc, now),
    )
    nid = getattr(cur, "_inserted_id", None) or getattr(cur, "lastrowid", None)
    return (int(nid) if nid is not None else None), False


def normalize_tiktok_handle(raw_text: str) -> Optional[str]:
    cleaned = (raw_text or "").strip()
    if not cleaned.startswith("@"):
        return None
    handle = "@" + re.sub(r"[^A-Za-z0-9._]", "", cleaned[1:]).lower()
    if len(handle) < 3 or len(handle) > 26:
        return None
    return handle


def _strip_handle(val: str) -> str:
    return re.sub(r"^@+", "", (val or "").strip().lower())


def clean_tiktok_official_id(raw_text: str) -> str:
    return re.sub(r"[^A-Za-z0-9@._-]", "", (raw_text or "").strip())


def _is_own_upload(user_row: Any, upload_row: Dict[str, Any]) -> bool:
    uid = int(_row_get(user_row, "tg_id", 0) or 0)
    up_uid = int(upload_row.get("tg_id") or 0)
    if uid and up_uid and uid == up_uid:
        return True

    user_handle = _strip_handle(_row_get(user_row, "tiktok_handle", "") or "")
    up_handle = _strip_handle(upload_row.get("tiktok_handle") or "")
    if user_handle and up_handle and user_handle == up_handle:
        return True

    user_official = _strip_handle(
        _row_get(user_row, "tiktok_official_id", "") or "")
    up_target = _strip_handle(str(upload_row.get("target_id") or ""))
    if user_official and up_target and user_official == up_target:
        return True
    if uid and up_target == str(uid):
        return True

    return False


def send_telegram_channel_message(chat_id: int, text: str) -> bool:
    if not BOT_TOKEN or not chat_id:
        return False
    result = {"ok": False}

    async def _do_send() -> None:
        bot = Bot(token=BOT_TOKEN)
        async with bot:
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=False,
            )
        result["ok"] = True

    def _runner() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_do_send())
        except Exception as exc:
            logger.warning("No se pudo enviar al canal %s: %s", chat_id, exc)
        finally:
            loop.close()

    try:
        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        t.join(timeout=12)
        return bool(result["ok"])
    except Exception as exc:
        logger.warning("Error en hilo de envío al canal %s: %s", chat_id, exc)
        return False


def _pick_no_referrer_assignee(conn: UnifiedDBWrapper, owner_flag: bool) -> int:
    if owner_flag:
        return OWNER_TELEGRAM_ID
    admins = conn.execute(
        f"SELECT tg_id FROM users WHERE role = 'admin' AND {sql_not_banned(conn)} AND tg_id != ? ORDER BY tg_id ASC",
        (OWNER_TELEGRAM_ID,),
    ).fetchall()
    admin_ids = [int(_row_get(r, "tg_id", 0)) for r in admins]
    if not admin_ids:
        return OWNER_TELEGRAM_ID
    cycle_len = 2 + len(admin_ids)
    total_count = int(_row_get(conn.execute(
        "SELECT COUNT(*) AS c FROM users").fetchone(), "c", 0) or 0)
    pos = total_count % cycle_len
    if pos < 2:
        return OWNER_TELEGRAM_ID
    return admin_ids[pos - 2]


def _check_1000_milestone(conn: UnifiedDBWrapper, total_users: int, now: int) -> None:
    if total_users >= 1000:
        exists = conn.execute(
            "SELECT 1 FROM alerts WHERE alert_type = 'MILESTONE_1000'").fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'MILESTONE_1000', ?, ?)",
                (OWNER_TELEGRAM_ID,
                 f"¡Ya llegamos a {total_users} registrados en la comunidad y grupos!", now),
            )
            _insert_notification_dedup(
                conn,
                OWNER_TELEGRAM_ID,
                0,
                f"🎉 ¡Ya llegamos a los 1,000 registrados ({total_users} usuarios) en la comunidad!",
                "milestone_1000",
                0,
                now,
                window_sec=3600,
            )


def ensure_user(tg_id: int, tg_username: str = "", referrer_id: int = 0) -> Any:
    now = int(time.time())
    owner_flag = is_owner(tg_id)
    default_role = "dueno" if owner_flag else "gratis"
    default_vip = 1 if owner_flag else 0
    default_agency = "Agencia Nolik / CW" if owner_flag else "Comunidad CW"
    default_display = "Dueño CW" if owner_flag else (tg_username or "")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not row:
            ref_val = (
                referrer_id
                if (referrer_id and referrer_id != tg_id)
                else _pick_no_referrer_assignee(conn, owner_flag)
            )
            conn.execute(
                """
                INSERT INTO users (
                    tg_id, tg_username, role, vip_active, agency_name, display_name, referred_by, hour_window_start, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tg_id, tg_username or "", default_role, default_vip,
                 default_agency, default_display, ref_val, now, now),
            )
            log_activity(
                conn, tg_id, tg_username or f"ID:{tg_id}", "registro", "Nuevo ingreso registrado en sistema", 0, now)
            total_u = _row_get(conn.execute(
                "SELECT COUNT(*) AS c FROM users").fetchone(), "c", 0)
            _check_1000_milestone(conn, int(total_u), now)
            conn.commit()
            row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        else:
            updates = []
            params: List[Any] = []
            if owner_flag and _row_get(row, "role") != "dueno":
                updates.append("role = 'dueno'")
            if tg_username and _row_get(row, "tg_username") != tg_username:
                updates.append("tg_username = ?")
                params.append(tg_username)
            if referrer_id and not _row_get(row, "referred_by") and referrer_id != tg_id:
                updates.append("referred_by = ?")
                params.append(referrer_id)
            vip_exp = int(_row_get(row, "vip_expires_at", 0) or 0)
            if vip_exp > 0 and now >= vip_exp and not owner_flag and str(_row_get(row, "role", "")).lower() == "vip":
                updates.append("vip_active = 0")
                updates.append("role = 'gratis'")
                updates.append("vip_expires_at = 0")
            if updates:
                updates.append("updated_at = ?")
                params.append(now)
                params.append(tg_id)
                conn.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE tg_id = ?", tuple(params))
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
    return row


def process_24h_auto_approvals(conn: UnifiedDBWrapper, now: int) -> None:
    cutoff = now - AUTO_APPROVE_SECONDS
    stale = conn.execute(
        "SELECT * FROM notifications WHERE status = 'pending' AND created_at <= ?",
        (cutoff,),
    ).fetchall()
    for notif in stale:
        nid = int(_row_get(notif, "id", 0))
        upd = conn.execute(
            "UPDATE notifications SET status = 'accepted' WHERE id = ? AND status = 'pending'",
            (nid,),
        )
        if getattr(upd, "rowcount", 1) == 0:
            continue
        actor_id = int(_row_get(notif, "actor_tg_id", 0) or 0)
        reward = int(_row_get(notif, "reward_lc", 0) or 0)
        if actor_id and reward > 0:
            conn.execute(
                """
                UPDATE users
                SET balance_main = balance_main + ?,
                    daily_done = daily_done + 1,
                    updated_at = ?
                WHERE tg_id = ?
                """,
                (reward, now, actor_id),
            )
            _apply_referral_commission_split(conn, actor_id, reward, now)
            log_activity(
                conn,
                actor_id,
                f"ID:{actor_id}",
                "autoaprobacion_24h",
                f"Autoaprobada tras 24h: {_row_get(notif, 'text', '')}",
                reward,
                now,
            )
            _insert_notification_dedup(
                conn,
                actor_id,
                actor_id,
                f"Has recibido una notificación: has recibido {reward} LordCoins (autoaprobada 24h).",
                "reward_received",
                reward,
                now,
                window_sec=10,
            )


def _apply_referral_commission_split(conn: UnifiedDBWrapper, actor_id: int, earned_lc: int, now: int) -> None:
    if earned_lc <= 0:
        return
    actor = conn.execute(
        "SELECT referred_by FROM users WHERE tg_id = ?", (actor_id,)).fetchone()
    if not actor or not _row_get(actor, "referred_by"):
        return
    ref_owner_id = int(_row_get(actor, "referred_by", 0))
    if ref_owner_id == actor_id:
        return
    ref_owner = conn.execute(
        "SELECT * FROM users WHERE tg_id = ?", (ref_owner_id,)).fetchone()
    if not ref_owner:
        return

    rate = COMMISSION_VIP_RATE if has_vip_active(
        ref_owner) else COMMISSION_FREE_RATE
    half_rate = rate / 2.0
    referrer_share = int(round(earned_lc * half_rate))
    members_pool = int(round(earned_lc * half_rate))

    if referrer_share > 0:
        conn.execute(
            "UPDATE users SET balance_ref = balance_ref + ?, updated_at = ? WHERE tg_id = ?",
            (referrer_share, now, ref_owner_id),
        )

    if members_pool > 0:
        mode = (_row_get(ref_owner, "split_mode", "rendimiento")
                or "rendimiento").lower()
        refs = conn.execute(
            f"SELECT tg_id, daily_done FROM users WHERE referred_by = ? AND {sql_not_banned(conn)}",
            (ref_owner_id,),
        ).fetchall()
        active_refs = [r for r in refs if int(
            _row_get(r, "daily_done", 0) or 0) > 0]
        if not active_refs:
            return

        if mode == "igual":
            base_share = members_pool // len(active_refs)
            remainder = members_pool % len(active_refs)
            for idx, r in enumerate(active_refs):
                share = base_share + (1 if idx < remainder else 0)
                if share > 0:
                    conn.execute(
                        "UPDATE users SET balance_ref = balance_ref + ? WHERE tg_id = ?",
                        (share, int(_row_get(r, "tg_id", 0))),
                    )
        else:
            total_act = sum(int(_row_get(r, "daily_done", 0) or 0)
                            for r in active_refs)
            if total_act <= 0:
                return
            distributed = 0
            for idx, r in enumerate(active_refs):
                weight = int(_row_get(r, "daily_done", 0) or 0)
                if idx == len(active_refs) - 1:
                    share = max(0, members_pool - distributed)
                else:
                    share = int(round(members_pool * (weight / total_act)))
                    distributed += share
                if share > 0:
                    conn.execute(
                        "UPDATE users SET balance_ref = balance_ref + ? WHERE tg_id = ?",
                        (share, int(_row_get(r, "tg_id", 0))),
                    )


def get_active_adsgram_block_id(conn: Optional[UnifiedDBWrapper] = None) -> str:
    try:
        if conn is not None:
            row = conn.execute(
                "SELECT adsgram_block_id FROM mon_config WHERE id = 1").fetchone()
            if row and str(_row_get(row, "adsgram_block_id", "") or "").strip():
                return str(_row_get(row, "adsgram_block_id")).strip()
        with get_conn() as c:
            row = c.execute(
                "SELECT adsgram_block_id FROM mon_config WHERE id = 1").fetchone()
            if row and str(_row_get(row, "adsgram_block_id", "") or "").strip():
                return str(_row_get(row, "adsgram_block_id")).strip()
    except Exception:
        pass
    return ADSGRAM_BLOCK_ID


def credit_adsgram_reward(userid_raw: str, tx_id: str = "") -> Tuple[bool, str, int]:
    clean_uid = re.sub(r"[^0-9]", "", str(userid_raw or "").strip())
    if not clean_uid:
        return False, "Parámetro userid inválido o vacío.", 0
    tg_id = int(clean_uid)
    user = ensure_user(tg_id)
    now = int(time.time())
    reward = ADSGRAM_REWARD_LC

    with get_conn() as conn:
        block_id = get_active_adsgram_block_id(conn)
        clean_tx = re.sub(r"[^A-Za-z0-9_-]", "", tx_id)[:48]
        dedup_key = f"adsgram_tx_{clean_tx}" if clean_tx else f"adsgram_req_{uuid.uuid4().hex[:12]}"
        if clean_tx and conn.execute(
            "SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?",
            (tg_id, dedup_key),
        ).fetchone():
            return True, f"Recompensa ya acreditada para tx {clean_tx} (+{reward} LC).", 0

        if not clean_tx and conn.execute(
            "SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id LIKE 'adsgram_req_%' AND completed_at >= ?",
            (tg_id, now - 15),
        ).fetchone():
            return True, "Recompensa ya procesada recientemente.", 0

        win_start = int(_row_get(user, "hour_window_start", now) or now)
        lc_hour = int(_row_get(user, "lc_last_hour", 0) or 0)
        if now - win_start >= 3600:
            win_start = now
            lc_hour = 0
        lc_hour += reward

        conn.execute(
            "INSERT INTO completed_tasks (tg_id, task_id, completed_at) VALUES (?, ?, ?)",
            (tg_id, dedup_key, now),
        )
        conn.execute(
            """
            UPDATE users
            SET balance_ads = balance_ads + ?,
                daily_done = daily_done + 1,
                lc_last_hour = ?,
                hour_window_start = ?,
                updated_at = ?
            WHERE tg_id = ?
            """,
            (reward, lc_hour, win_start, now, tg_id),
        )
        _apply_referral_commission_split(conn, tg_id, reward, now)
        handle = _row_get(user, "tiktok_handle", "") or f"ID:{tg_id}"
        log_activity(
            conn,
            tg_id,
            handle,
            "adsgram_reward",
            f"Anuncio Adsgram (Block {block_id}) completado (+{reward} LC)",
            reward,
            now,
        )
        conn.execute(
            """
            INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
            VALUES (?, ?, ?, 'adsgram_reward', ?, 'accepted', ?)
            """,
            (
                tg_id,
                tg_id,
                f"Has recibido una notificación: has recibido {reward} LordCoins por Adsgram (Block {block_id}).",
                reward,
                now,
            ),
        )
        conn.commit()
    return True, f"Has recibido una notificación: has recibido {reward} LordCoins por Adsgram.", reward


def bind_tiktok_handle(tg_id: int, handle: str, official_id: str = "") -> Tuple[bool, str]:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT tg_id FROM users WHERE tiktok_handle = ? AND tg_id != ?",
            (handle, tg_id),
        ).fetchone()
        if existing:
            return False, f"El usuario {handle} ya está vinculado a otra cuenta de Telegram."
        final_id = clean_tiktok_official_id(official_id) or handle
        conn.execute(
            "UPDATE users SET tiktok_handle = ?, tiktok_official_id = ?, updated_at = ? WHERE tg_id = ?",
            (handle, final_id, int(time.time()), tg_id),
        )
        conn.commit()
    return True, f"Perfil {handle} (ID oficial: {final_id}) vinculado correctamente."


def save_account_onboarding(
    tg_id: int,
    account_type: str,
    tiktok_official_id: str,
    tiktok_handle: str = "",
    agency_name: str = "",
    image_url: str = "",
    pin: str = "",
    display_name: str = "",
    referred_by: int = 0,
) -> Tuple[bool, str]:
    acc_type = (account_type or "persona").strip().lower()
    if acc_type not in VALID_ACCOUNT_TYPES:
        acc_type = "persona"

    clean_id = clean_tiktok_official_id(tiktok_official_id)
    if not clean_id:
        return False, "Debes indicar tu ID o @usuario oficial de TikTok."

    pin_norm: Optional[str] = None
    if str(pin or "").strip():
        pin_norm = normalize_pin_4(pin)
        if not pin_norm:
            return False, "El NIP debe tener exactamente 4 dígitos."

    handle_norm = normalize_tiktok_handle(
        tiktok_handle) if tiktok_handle else None
    if not handle_norm and clean_id.startswith("@"):
        handle_norm = normalize_tiktok_handle(clean_id)
    if not handle_norm:
        handle_norm = f"@id_{re.sub(r'[^a-zA-Z0-9]', '', clean_id)[:18].lower()}"

    now = int(time.time())
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT tg_id FROM users WHERE tiktok_handle = ? AND tg_id != ?",
            (handle_norm, tg_id),
        ).fetchone()
        if existing:
            return False, f"El @usuario {handle_norm} ya está vinculado a otra cuenta."

        clean_display = (display_name or agency_name or "").strip() or (
            "Agencia Nolik / CW"
            if is_owner(tg_id)
            else ("Comunidad CW" if acc_type == "persona" else f"Mi {acc_type.capitalize()}")
        )
        clean_agency = (agency_name or clean_display).strip()
        img_clean = (image_url or "").strip()
        if "?" in img_clean:
            img_clean = img_clean.split("?", 1)[0]
        avatar_val = img_clean if acc_type == "persona" else ""
        group_img_val = img_clean if acc_type in (
            "agencia", "comunidad", "familia") else ""
        pin_hash_val = hash_web_pin(pin_norm) if pin_norm else ""

        ref_clause = ""
        ref_params: List[Any] = []
        if referred_by and referred_by != tg_id:
            ref_clause = ", referred_by = CASE WHEN COALESCE(referred_by, 0) = 0 THEN ? ELSE referred_by END"
            ref_params.append(int(referred_by))

        conn.execute(
            f"""
            UPDATE users
            SET account_type = ?,
                tiktok_official_id = ?,
                tiktok_handle = ?,
                agency_name = ?,
                display_name = CASE WHEN ? != '' THEN ? ELSE display_name END,
                custom_avatar = CASE WHEN ? != '' THEN ? ELSE custom_avatar END,
                group_image = CASE WHEN ? != '' THEN ? ELSE group_image END,
                web_pin_hash = CASE WHEN ? != '' THEN ? ELSE web_pin_hash END
                {ref_clause},
                updated_at = ?
            WHERE tg_id = ?
            """,
            (
                acc_type,
                clean_id,
                handle_norm,
                clean_agency,
                clean_display,
                clean_display,
                avatar_val,
                avatar_val,
                group_img_val,
                group_img_val,
                pin_hash_val,
                pin_hash_val,
                *ref_params,
                now,
                tg_id,
            ),
        )
        log_activity(conn, tg_id, handle_norm, "perfil_actualizado",
                     f"Registro {acc_type}: {clean_display} ({clean_id})", 0, now)
        conn.commit()
    return True, f"Se subió con éxito tu registro de {acc_type} (ID oficial: {clean_id})."


def export_database_json() -> str:
    with get_conn() as conn:
        users = []
        for r in conn.execute("SELECT * FROM users").fetchall():
            d = dict(r)
            d.pop("web_pin_hash", None)
            users.append(d)
        uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads").fetchall()]
        promos = [dict(r) for r in conn.execute(
            "SELECT * FROM promo_assets").fetchall()]
        banners = [dict(r) for r in conn.execute(
            "SELECT * FROM ad_banners").fetchall()]
        reqs = [dict(r) for r in conn.execute(
            "SELECT * FROM admin_requests").fetchall()]
        notifs = [dict(r) for r in conn.execute(
            "SELECT * FROM notifications").fetchall()]
        alerts = [dict(r) for r in conn.execute(
            "SELECT * FROM alerts").fetchall()]
        coupons = [dict(r) for r in conn.execute(
            "SELECT * FROM coupons").fetchall()]
    return json.dumps(
        {
            "exported_at": int(time.time()),
            "users": users,
            "uploads": uploads,
            "promo_assets": promos,
            "ad_banners": banners,
            "admin_requests": reqs,
            "notifications": notifs,
            "alerts": alerts,
            "coupons": coupons,
        },
        indent=2,
        ensure_ascii=False,
    )


def restore_database_json(raw_json: str) -> Tuple[bool, str]:
    try:
        payload = json.loads(raw_json)
        if not isinstance(payload, dict):
            return False, "Estructura JSON inválida para restaurar."
        users = payload.get("users", [])
        uploads = payload.get("uploads", [])
        reqs = payload.get("admin_requests", [])
        notifs = payload.get("notifications", [])
        alerts = payload.get("alerts", [])
        coupons = payload.get("coupons", [])
        promos_data = payload.get("promo_assets")
        banners_data = payload.get("ad_banners")
        if not all(isinstance(x, list) for x in (users, uploads, reqs, notifs, alerts)):
            return False, "Estructura JSON inválida para restaurar."
        with get_conn() as conn:
            conn.execute("DELETE FROM coupon_redemptions")
            conn.execute("DELETE FROM coupons")
            conn.execute("DELETE FROM alerts")
            conn.execute("DELETE FROM notifications")
            conn.execute("DELETE FROM admin_requests")
            conn.execute("DELETE FROM uploads")
            conn.execute("DELETE FROM users")
            for u in users:
                conn.execute(
                    """
                    INSERT INTO users (
                        tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                        role, vip_active, agency_name, display_name, group_image, custom_avatar,
                        referred_by, split_mode, balance_main, balance_ref, balance_ads,
                        daily_done, reports_against, disapprovals_count, capture_required_left,
                        lc_last_hour, hour_window_start, is_banned, no_telegram, access_code,
                        web_pin_hash, vip_expires_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(u["tg_id"]),
                        str(u.get("tg_username", "")),
                        u.get("tiktok_handle"),
                        str(u.get("tiktok_official_id", "")),
                        str(u.get("account_type", "persona")),
                        str(u.get("role", "gratis")),
                        int(u.get("vip_active", 0)),
                        str(u.get("agency_name", "Comunidad CW")),
                        str(u.get("display_name", u.get("agency_name", ""))),
                        str(u.get("group_image", "")),
                        str(u.get("custom_avatar", "")),
                        int(u.get("referred_by", 0)),
                        str(u.get("split_mode", "rendimiento")),
                        int(u.get("balance_main", 0)),
                        int(u.get("balance_ref", 0)),
                        int(u.get("balance_ads", 0)),
                        int(u.get("daily_done", 0)),
                        int(u.get("reports_against", 0)),
                        int(u.get("disapprovals_count", 0)),
                        int(u.get("capture_required_left", 0)),
                        int(u.get("lc_last_hour", 0)),
                        int(u.get("hour_window_start", int(time.time()))),
                        int(u.get("is_banned", 0)),
                        int(u.get("no_telegram", 0)),
                        str(u.get("access_code", "")),
                        str(u.get("web_pin_hash", "")),
                        int(u.get("vip_expires_at", 0)),
                        int(u.get("updated_at", int(time.time()))),
                    ),
                )
            for up in uploads:
                conn.execute(
                    """
                    INSERT INTO uploads (
                        tg_id, tiktok_handle, kind, subtype, title, description, thumbnail_url,
                        url, target_id, notes, expires_at, vip_announced, channel_sent,
                        target_channel_name, cost_lc, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(up.get("tg_id", 0)),
                        str(up.get("tiktok_handle", "")),
                        str(up.get("kind", "videos")),
                        str(up.get("subtype", "")),
                        str(up.get("title", "")),
                        str(up.get("description", "")),
                        str(up.get("thumbnail_url", "")),
                        str(up.get("url", "")),
                        str(up.get("target_id", "")),
                        str(up.get("notes", "")),
                        int(up.get("expires_at", 0)),
                        int(up.get("vip_announced", 0)),
                        int(up.get("channel_sent", 0)),
                        str(up.get("target_channel_name", "")),
                        int(up.get("cost_lc", 0)),
                        int(up.get("created_at", int(time.time()))),
                    ),
                )
            for rq in reqs:
                conn.execute(
                    """
                    INSERT INTO admin_requests (
                        admin_tg_id, admin_tiktok, target_user, action_type, credits_delta, reason, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(rq.get("admin_tg_id", 0)),
                        str(rq.get("admin_tiktok", "")),
                        str(rq.get("target_user", "")),
                        str(rq.get("action_type", "")),
                        int(rq.get("credits_delta", 0)),
                        str(rq.get("reason", "")),
                        str(rq.get("status", "pending")),
                        int(rq.get("created_at", int(time.time()))),
                    ),
                )
            for nf in notifs:
                conn.execute(
                    """
                    INSERT INTO notifications (
                        target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(nf.get("target_tg_id", 0)),
                        int(nf.get("actor_tg_id", 0)),
                        str(nf.get("text", "")),
                        str(nf.get("notif_type", "general")),
                        int(nf.get("reward_lc", 0)),
                        str(nf.get("status", "pending")),
                        int(nf.get("created_at", int(time.time()))),
                    ),
                )
            for al in alerts:
                conn.execute(
                    "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, ?, ?, ?)",
                    (int(al.get("tg_id", 0)), str(al.get("alert_type", "")), str(
                        al.get("detail", "")), int(al.get("created_at", int(time.time())))),
                )
            for cp in coupons:
                conn.execute(
                    """
                    INSERT INTO coupons (
                        code, creator_tg_id, coupon_type, uses_total, uses_left,
                        total_lc, per_winner_lc, expires_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(cp.get("code", "")).upper(),
                        int(cp.get("creator_tg_id", 0)),
                        str(cp.get("coupon_type", "lc")),
                        int(cp.get("uses_total", 1)),
                        int(cp.get("uses_left", 1)),
                        int(cp.get("total_lc", 0)),
                        int(cp.get("per_winner_lc", 0)),
                        int(cp.get("expires_at", 0)),
                        int(cp.get("created_at", int(time.time()))),
                    ),
                )
            if isinstance(promos_data, list) and promos_data:
                conn.execute("DELETE FROM promo_assets")
                for p in promos_data:
                    conn.execute(
                        "INSERT INTO promo_assets (title, media_type, media_url, caption, updated_at) VALUES (?, ?, ?, ?, ?)",
                        (str(p.get("title", "Promo Comunidad Wampira CW")), str(p.get("media_type", "image")), str(p.get(
                            "media_url", "/lordcito.png")), str(p.get("caption", "")), int(p.get("updated_at", int(time.time())))),
                    )
            if isinstance(banners_data, list) and banners_data:
                conn.execute("DELETE FROM ad_banners")
                for b in banners_data:
                    conn.execute(
                        "INSERT INTO ad_banners (title, media_url, target_url, placement, active, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (str(b.get("title", "Banner CW")), str(b.get("media_url", "/lordcito.png")), str(b.get("target_url", "")),
                         str(b.get("placement", "both")), int(b.get("active", 1)), int(b.get("created_at", int(time.time())))),
                    )
            conn.commit()
        return True, f"Base de datos restaurada ({len(users)} usuarios)."
    except Exception as exc:
        logger.exception("Error al restaurar base de datos")
        return False, f"No se pudo restaurar el respaldo: {exc}"


# ==============================================================================
# BLOQUE 3: SERVIDOR FLASK, SUBIDA DE FOTOS, NOTIFICACIONES Y API MINI APP
# ==============================================================================
flask_app = Flask(__name__, static_folder=WEBAPP_DIR, static_url_path="")


@flask_app.after_request
def add_cors_and_cache_headers(response):
    allowed_origin = WEBAPP_URL if WEBAPP_URL.startswith("http") else "*"
    response.headers["Access-Control-Allow-Origin"] = allowed_origin
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Telegram-Init-Data, X-Web-Session"
    if request.path.startswith("/api/") or request.path.startswith("/uploads/") or request.path in ("/health", "/reward"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@flask_app.before_request
def handle_options_preflight():
    if request.method == "OPTIONS":
        return ("", 204)
    return None


def _find_static_file(filename: str) -> Optional[Tuple[str, str]]:
    clean = os.path.basename(filename.lstrip("/"))
    if not clean or clean in (".", ".."):
        return None
    candidates = [
        (WEBAPP_DIR, clean),
        (UPLOADS_DIR, clean),
        (os.path.join(WEBAPP_DIR, "assets"), clean),
        (BASE_DIR, clean),
        (os.path.join(BASE_DIR, "assets"), clean),
    ]
    for folder, rel_name in candidates:
        full_path = os.path.abspath(os.path.join(folder, rel_name))
        folder_abs = os.path.abspath(folder)
        if full_path.startswith(folder_abs + os.sep) and os.path.isfile(full_path):
            return folder, rel_name
    return None


@flask_app.route("/", methods=["GET", "HEAD"])
def web_index():
    if request.method == "HEAD":
        return ("", 200)
    found = _find_static_file("index.html")
    if found:
        return send_from_directory(found[0], found[1])
    return jsonify({"ok": True, "message": "Comunidad Wampira CW activa"})


@flask_app.route("/health", methods=["GET", "HEAD"])
def root_health():
    if request.method == "HEAD":
        return ("", 200)
    return jsonify({
        "ok": True,
        "status": "awake",
        "timestamp": int(time.time()),
        "adsgram_block_id": get_active_adsgram_block_id(),
    }), 200


@flask_app.route("/<path:filename>")
def web_static(filename: str):
    found = _find_static_file(filename)
    if found:
        return send_from_directory(found[0], found[1])
    return jsonify({"ok": False, "error": "No encontrado"}), 404


_DB_READY = False
_DB_READY_LOCK = threading.Lock()


def ensure_db_ready() -> None:
    global _DB_READY
    if _DB_READY:
        return
    with _DB_READY_LOCK:
        if not _DB_READY:
            init_db()
            _DB_READY = True


def _cookie_secure_flag() -> bool:
    return WEBAPP_URL.startswith("https://") or request.is_secure


@flask_app.route("/reward", methods=["GET", "POST"])
def adsgram_reward_webhook():
    ensure_db_ready()
    body = request.get_json(silent=True) or {}
    userid = (
        request.args.get("userid")
        or request.args.get("userId")
        or body.get("userid")
        or body.get("userId")
        or ""
    )
    tx_id = str(request.args.get("tx") or body.get("tx") or "").strip()
    block_id = get_active_adsgram_block_id()
    ok, msg, reward_lc = credit_adsgram_reward(str(userid), tx_id=tx_id)
    if not ok:
        return jsonify({
            "ok": False,
            "stage": "webhook_validation",
            "platform_id": ADSGRAM_PLATFORM_ID,
            "block_id": block_id,
            "error": msg,
        }), 400
    return jsonify({
        "ok": True,
        "stage": "reward_credited",
        "platform_id": ADSGRAM_PLATFORM_ID,
        "block_id": block_id,
        "userid": str(userid),
        "reward_lc": reward_lc,
        "message": msg,
    }), 200


@flask_app.route("/api/health")
def web_health():
    db_ok = True
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1").fetchone()
    except Exception:
        db_ok = False
    block_id = get_active_adsgram_block_id()
    return jsonify(
        {
            "ok": db_ok,
            "db_ok": db_ok,
            "timestamp": int(time.time()),
            "db_engine": "postgresql" if (DATABASE_URL and psycopg2 is not None) else "sqlite",
            "adsgram": {
                "platform_id": ADSGRAM_PLATFORM_ID,
                "block_id": block_id,
                "reward_lc": ADSGRAM_REWARD_LC,
                "reward_webhook_ready": True,
                "reward_url_template": f"{WEBAPP_URL}/reward?userid=[userId]",
            },
            "channels": CHAT_IDS,
            "channel_urls": CHANNEL_URLS,
            "owner_id": OWNER_TELEGRAM_ID,
        }
    ), (200 if db_ok else 503)


@flask_app.route("/api/upload/image", methods=["POST"])
def web_upload_image():
    ensure_db_ready()
    file = request.files.get("file") or request.files.get("image")
    if not file or not file.filename:
        return jsonify({"ok": False, "error": "No se seleccionó ninguna imagen."}), 400

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        return jsonify({"ok": False, "error": "Formato no permitido. Usa PNG, JPG, JPEG, WEBP o GIF."}), 400

    data = file.read()
    if not data:
        return jsonify({"ok": False, "error": "El archivo de imagen está vacío."}), 400
    if len(data) > MAX_IMAGE_BYTES:
        return jsonify({"ok": False, "error": "La imagen supera el límite de 5 MB."}), 400

    actor_id = resolve_request_actor_id()
    form_tg_id = _safe_int(request.form.get("tg_id"))
    if actor_id and form_tg_id and actor_id != form_tg_id:
        if not is_owner_or_admin(ensure_user(actor_id)):
            return jsonify({"ok": False, "error": "No autorizado para modificar otro perfil."}), 403
    tg_id = form_tg_id or actor_id

    safe_name = f"{uuid.uuid4().hex[:12]}{ext}"
    out_path = os.path.join(UPLOADS_DIR, safe_name)
    try:
        with open(out_path, "wb") as fh:
            fh.write(data)
    except Exception as exc:
        logger.warning("Error guardando imagen: %s", exc)
        return jsonify({"ok": False, "error": f"Error al guardar la imagen: {exc}"}), 500

    ver = int(time.time())
    slot = str(request.form.get("slot") or "avatar").strip().lower()
    image_url = f"/uploads/{safe_name}"

    if tg_id:
        user = ensure_user(tg_id)
        acc_type = str(_row_get(user, "account_type", "persona")
                       or "persona").lower()
        with get_conn() as conn:
            if slot == "group":
                conn.execute(
                    "UPDATE users SET group_image = ?, updated_at = ? WHERE tg_id = ?", (image_url, ver, tg_id))
            elif slot == "avatar":
                conn.execute(
                    "UPDATE users SET custom_avatar = ?, updated_at = ? WHERE tg_id = ?", (image_url, ver, tg_id))
            elif slot in ("thumb", "banner"):
                pass
            else:
                col = "custom_avatar" if acc_type == "persona" else "group_image"
                conn.execute(
                    f"UPDATE users SET {col} = ?, updated_at = ? WHERE tg_id = ?", (image_url, ver, tg_id))
            log_activity(conn, tg_id, _row_get(user, "tiktok_handle", "")
                         or f"ID:{tg_id}", "foto_guardada", f"Guardó foto ({slot}): {image_url}", 0, ver)
            conn.commit()

    return jsonify({
        "ok": True,
        "url": image_url,
        "versioned_url": f"{image_url}?v={ver}",
        "message": "Se subió y guardó con éxito la imagen.",
    }), 200


@flask_app.route("/api/onboarding/save", methods=["POST"])
def web_onboarding_save():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    if not tg_id:
        return jsonify({"ok": False, "error": "Falta tg_id del usuario"}), 400
    ensure_user(tg_id)
    acc_type = str(data.get("account_type") or "persona").strip().lower()
    if acc_type not in VALID_ACCOUNT_TYPES:
        return jsonify({"ok": False, "error": "Tipo de cuenta inválido."}), 400

    display_name = str(data.get("display_name")
                       or data.get("agency_name") or "").strip()
    ref_raw = str(data.get("referred_by") or data.get("ref") or "").strip()
    ref_id = int(ref_raw) if ref_raw.isdigit() else 0
    ok, msg = save_account_onboarding(
        tg_id=tg_id,
        account_type=acc_type,
        tiktok_official_id=str(data.get("tiktok_official_id") or "").strip(),
        tiktok_handle=str(data.get("tiktok_handle") or "").strip(),
        agency_name=display_name,
        display_name=display_name,
        image_url=str(data.get("image_url") or "").strip(),
        pin=str(data.get("pin") or "").strip(),
        referred_by=ref_id,
    )
    if not ok:
        return jsonify({"ok": False, "error": msg}), 400
    updated_user = ensure_user(tg_id)
    return jsonify({
        "ok": True,
        "onboarding_completed": True,
        "avatar_url": resolve_user_avatar_url(updated_user, version=int(time.time())),
        "message": msg,
    })


@flask_app.route("/api/profile/update", methods=["POST"])
def web_profile_update():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    if not tg_id:
        return jsonify({"ok": False, "error": "Falta tg_id del usuario"}), 400
    user = ensure_user(tg_id)
    new_name = str(data.get("display_name") or "").strip()
    new_handle_raw = str(data.get("tiktok_handle") or "").strip()
    new_img = str(data.get("image_url") or "").strip()
    pin_raw = str(data.get("pin") or "").strip()
    pin_hash_val = ""
    if pin_raw:
        pin_norm = normalize_pin_4(pin_raw)
        if not pin_norm:
            return jsonify({"ok": False, "error": "El NIP debe tener exactamente 4 dígitos."}), 400
        pin_hash_val = hash_web_pin(pin_norm)
    if "?" in new_img:
        new_img = new_img.split("?", 1)[0]
    now = int(time.time())

    with get_conn() as conn:
        handle_final = _row_get(user, "tiktok_handle") or f"tg:{tg_id}"
        if new_handle_raw:
            norm = normalize_tiktok_handle(new_handle_raw)
            if not norm:
                return jsonify({"ok": False, "error": "El @usuario de TikTok debe empezar con @."}), 400
            dup = conn.execute(
                "SELECT tg_id FROM users WHERE tiktok_handle = ? AND tg_id != ?",
                (norm, tg_id),
            ).fetchone()
            if dup:
                return jsonify({"ok": False, "error": f"{norm} ya está en uso por otra cuenta."}), 409
            handle_final = norm

        acc_type = (_row_get(user, "account_type", "persona")
                    or "persona").lower()
        if new_img:
            conn.execute(
                """
                UPDATE users
                SET tiktok_handle = ?,
                    display_name = CASE WHEN ? != '' THEN ? ELSE display_name END,
                    agency_name = CASE WHEN ? != '' THEN ? ELSE agency_name END,
                    custom_avatar = ?,
                    group_image = ?,
                    web_pin_hash = CASE WHEN ? != '' THEN ? ELSE web_pin_hash END,
                    updated_at = ?
                WHERE tg_id = ?
                """,
                (
                    handle_final,
                    new_name,
                    new_name,
                    new_name,
                    new_name,
                    new_img if acc_type == "persona" else (
                        _row_get(user, "custom_avatar") or new_img),
                    new_img if acc_type != "persona" else (
                        _row_get(user, "group_image") or ""),
                    pin_hash_val,
                    pin_hash_val,
                    now,
                    tg_id,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE users
                SET tiktok_handle = ?,
                    display_name = CASE WHEN ? != '' THEN ? ELSE display_name END,
                    agency_name = CASE WHEN ? != '' THEN ? ELSE agency_name END,
                    web_pin_hash = CASE WHEN ? != '' THEN ? ELSE web_pin_hash END,
                    updated_at = ?
                WHERE tg_id = ?
                """,
                (handle_final, new_name, new_name, new_name,
                 new_name, pin_hash_val, pin_hash_val, now, tg_id),
            )
        log_activity(conn, tg_id, handle_final, "perfil_editado",
                     "Actualizó su nombre o imagen en la Mini App", 0, now)
        conn.commit()

    updated_user = ensure_user(tg_id)
    return jsonify({
        "ok": True,
        "avatar_url": resolve_user_avatar_url(updated_user, version=now),
        "message": "Nombre e imagen actualizados y visibles en tu perfil.",
    })


@flask_app.route("/api/no-tg/create", methods=["POST"])
def web_create_no_telegram_user():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    operator_id = _resolve_operator_id(data)
    if not operator_id:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    op = ensure_user(operator_id)
    if not is_owner_or_admin(op):
        return jsonify({"ok": False, "error": "Solo el dueño o admin puede generar códigos Sin Telegram."}), 403

    tiktok_uid_raw = clean_tiktok_official_id(
        str(data.get("tiktok_user_id") or ""))
    display_name = str(data.get("display_name")
                       or "").strip() or "Invitado TikTok"
    if not tiktok_uid_raw:
        return jsonify({"ok": False, "error": "Ingresa el ID de usuario de TikTok."}), 400

    digits_only = re.sub(r"\D", "", tiktok_uid_raw)
    synthetic_id = int(digits_only[-12:]) if digits_only else (
        abs(hash(tiktok_uid_raw)) % 899999999 + 100000000)
    if synthetic_id == OWNER_TELEGRAM_ID:
        synthetic_id += 77

    code = f"CW-TT-{str(synthetic_id)[-6:]}"
    handle_norm = normalize_tiktok_handle(
        tiktok_uid_raw) or f"@tt_{re.sub(r'[^a-zA-Z0-9]', '', tiktok_uid_raw)[:15].lower()}"
    now = int(time.time())

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (synthetic_id,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE users
                SET no_telegram = 1, access_code = ?, tiktok_official_id = ?, agency_name = ?, display_name = ?, updated_at = ?
                WHERE tg_id = ?
                """,
                (code, tiktok_uid_raw, display_name,
                 display_name, now, synthetic_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO users (
                    tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                    role, vip_active, agency_name, display_name, no_telegram, access_code, hour_window_start, updated_at
                ) VALUES (?, '', ?, ?, 'persona', 'gratis', 0, ?, ?, 1, ?, ?, ?)
                """,
                (synthetic_id, handle_norm, tiktok_uid_raw,
                 display_name, display_name, code, now, now),
            )
        log_activity(conn, synthetic_id, handle_norm,
                     "acceso_sin_tg", f"Código generado ({code})", 0, now)
        conn.commit()

    sep = "&" if "?" in WEBAPP_URL else "?"
    direct_link = f"{WEBAPP_URL}{sep}uid={synthetic_id}&code={code}&notg=1"
    return jsonify({
        "ok": True,
        "synthetic_id": synthetic_id,
        "tiktok_user_id": tiktok_uid_raw,
        "access_code": code,
        "direct_link": direct_link,
        "allowed_groups": [
            {"name": "Grupo Nivel 10 (TikTok)", "url": LEVEL_10_GROUP_URL},
            {"name": "Grupo Comunidad TikTok (Sin TG)",
             "url": TIKTOK_NO_TG_GROUP_URL},
        ],
        "message": f"Código {code} generado para {tiktok_uid_raw}.",
    })


@flask_app.route("/api/admin/users")
def web_admin_users():
    ensure_db_ready()
    actor = resolve_request_actor_id()
    if not actor and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if actor and not is_owner_or_admin(ensure_user(actor)) and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "Solo admin o dueño puede ver el directorio."}), 403
    q = (request.args.get("q") or "").strip().lower()
    with get_conn() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                       role, vip_active, agency_name, display_name, group_image, custom_avatar,
                       balance_main, balance_ref, balance_ads, daily_done,
                       reports_against, disapprovals_count, capture_required_left,
                       is_banned, no_telegram, access_code, updated_at
                FROM users ORDER BY updated_at DESC LIMIT 120
                """
            ).fetchall()
        ]
    if q:
        rows = [
            u for u in rows
            if q in str(u.get("tg_id") or "").lower()
            or q in str(u.get("tiktok_handle") or "").lower()
            or q in str(u.get("tiktok_official_id") or "").lower()
            or q in str(u.get("display_name") or "").lower()
        ]
    return jsonify({"ok": True, "users": rows})


@flask_app.route("/api/admin/user-history/<string:query_val>")
@flask_app.route("/api/owner/user-history/<string:query_val>")
def web_owner_user_history(query_val: str):
    ensure_db_ready()
    actor = resolve_request_actor_id()
    if not actor and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if actor and not is_owner_or_admin(ensure_user(actor)) and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "Solo admin o dueño puede consultar historiales."}), 403
    q = query_val.strip()
    with get_conn() as conn:
        user_row = None
        if q.isdigit():
            user_row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (int(q),)).fetchone()
        if not user_row:
            norm = normalize_tiktok_handle(q if q.startswith("@") else f"@{q}")
            if norm:
                user_row = conn.execute(
                    "SELECT * FROM users WHERE tiktok_handle = ?", (norm,)).fetchone()
        if not user_row:
            user_row = conn.execute(
                "SELECT * FROM users WHERE tiktok_official_id = ? OR access_code = ?",
                (q, q),
            ).fetchone()
        if not user_row:
            return jsonify({"ok": False, "error": "Usuario no encontrado"}), 404
        uid = int(_row_get(user_row, "tg_id", 0))
        logs = [dict(r) for r in conn.execute(
            "SELECT * FROM activity_logs WHERE tg_id = ? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()]
        user_uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads WHERE tg_id = ? ORDER BY id DESC LIMIT 15", (uid,)).fetchall()]
    safe_user = dict(user_row)
    safe_user.pop("web_pin_hash", None)
    return jsonify({"ok": True, "user": safe_user, "history": logs, "uploads": user_uploads})


@flask_app.route("/api/banners/list")
def web_banners_list():
    ensure_db_ready()
    with get_conn() as conn:
        banners = [dict(r) for r in conn.execute(
            "SELECT * FROM ad_banners WHERE active = 1 ORDER BY id DESC LIMIT 20").fetchall()]
    return jsonify({"ok": True, "banners": banners})


@flask_app.route("/api/banners/save", methods=["POST"])
def web_banners_save():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    actor = _resolve_operator_id(data)
    if not actor:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if not is_owner_or_admin(ensure_user(actor)):
        return jsonify({"ok": False, "error": "Solo admin o dueño puede gestionar banners."}), 403
    title = str(data.get("title") or "Banner CW").strip()
    media_url = str(data.get("media_url") or "/lordcito.png").strip()
    target_url = str(data.get("target_url") or "").strip()
    placement = str(data.get("placement") or "both").strip().lower()
    if placement not in ("home", "explore", "both"):
        placement = "both"
    if not is_safe_http_url(target_url):
        return jsonify({"ok": False, "error": "Enlace del banner inválido."}), 400
    now = int(time.time())
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO ad_banners (title, media_url, target_url, placement, active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (title, media_url, target_url, placement, now),
        )
        bid = getattr(cur, "_inserted_id", None) or getattr(
            cur, "lastrowid", None)
        conn.commit()
    return jsonify({"ok": True, "id": bid, "message": "Banner guardado."})


@flask_app.route("/api/promo/update", methods=["POST"])
def web_promo_update():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    actor = resolve_request_actor_id(data)
    if not actor and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if actor and not is_owner_or_admin(ensure_user(actor)) and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "Solo admin o dueño puede actualizar la promo."}), 403
    title = str(data.get("title") or "Promo Comunidad Wampira CW").strip()
    media_type = str(data.get("media_type") or "image").strip()
    media_url = str(data.get("media_url") or "/lordcito.png").strip()
    caption = str(data.get("caption") or "").strip()
    now = int(time.time())
    with get_conn() as conn:
        conn.execute("DELETE FROM promo_assets")
        conn.execute(
            "INSERT INTO promo_assets (title, media_type, media_url, caption, updated_at) VALUES (?, ?, ?, ?, ?)",
            (title, media_type, media_url, caption, now),
        )
        conn.commit()
    return jsonify({"ok": True, "title": title, "media_type": media_type, "media_url": media_url, "caption": caption})


@flask_app.route("/api/monetization/save", methods=["POST"])
def web_monetization_save():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    actor = resolve_request_actor_id(data)
    if not actor and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if actor and not is_owner_or_admin(ensure_user(actor)) and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "Solo admin o dueño puede guardar monetización."}), 403
    adsgram_block_id = re.sub(
        r"[^0-9]", "", str(data.get("adsgram_block_id") or ADSGRAM_BLOCK_ID)) or ADSGRAM_BLOCK_ID
    adgram_url = str(data.get("adgram_url") or "").strip()
    other_monet_url = str(data.get("other_monet_url") or "").strip()
    promo_catalog_title = str(data.get(
        "promo_catalog_title") or "Ofertas Destacadas Estilo Catálogo").strip()
    promo_catalog_items = str(data.get("promo_catalog_items") or "").strip()
    video_ad_url = str(data.get("video_ad_url") or "").strip()
    now = int(time.time())
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE mon_config
            SET adsgram_block_id = ?, adgram_url = ?, other_monet_url = ?, promo_catalog_title = ?,
                promo_catalog_items = ?, video_ad_url = ?, updated_at = ?
            WHERE id = 1
            """,
            (adsgram_block_id, adgram_url, other_monet_url,
             promo_catalog_title, promo_catalog_items, video_ad_url, now),
        )
        conn.commit()
    return jsonify({"ok": True, "adsgram_block_id": adsgram_block_id, "message": "Configuración de monetización guardada."})


@flask_app.route("/api/vip/chat/send", methods=["POST"])
def web_vip_chat_send():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    message = str(data.get("message") or "").strip()
    if not tg_id or not message:
        return jsonify({"ok": False, "error": "Mensaje vacío"}), 400
    user = ensure_user(tg_id)
    if not has_vip_active(user) and not is_owner(tg_id):
        return jsonify({"ok": False, "error": "El chat VIP es exclusivo para miembros VIP y Dueño."}), 403
    now = int(time.time())
    label = _row_get(user, "tiktok_handle") or f"ID:{tg_id}"
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO vip_chat_messages (sender_tg_id, sender_label, message, created_at) VALUES (?, ?, ?, ?)",
            (tg_id, label, message, now),
        )
        conn.commit()
    return jsonify({"ok": True, "message": "Mensaje enviado al chat VIP."})


@flask_app.route("/api/referrals/config", methods=["POST"])
def web_referrals_config():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    if not tg_id:
        return jsonify({"ok": False, "error": "Falta tg_id del usuario"}), 400
    split_mode = str(data.get("split_mode") or "rendimiento").strip()
    if split_mode not in ("rendimiento", "igual"):
        split_mode = "rendimiento"
    ensure_user(tg_id)
    with get_conn() as conn:
        conn.execute("UPDATE users SET split_mode = ?, updated_at = ? WHERE tg_id = ?",
                     (split_mode, int(time.time()), tg_id))
        conn.commit()
    return jsonify({"ok": True, "split_mode": split_mode})


@flask_app.route("/api/referrals/message", methods=["POST"])
def web_referrals_message():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    sender_id = _safe_int(data.get("sender_tg_id")
                          ) or resolve_request_actor_id(data)
    target_id = _safe_int(data.get("target_tg_id"))
    message = str(data.get("message") or "").strip()
    if not sender_id or not message:
        return jsonify({"ok": False, "error": "Mensaje vacío"}), 400
    sender = ensure_user(sender_id)
    now = int(time.time())
    label = _row_get(sender, "tiktok_handle") or f"ID:{sender_id}"
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO referral_messages (sender_tg_id, target_tg_id, sender_label, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (sender_id, target_id, label, message, now),
        )
        _insert_notification_dedup(
            conn, target_id, sender_id, f"💬 Mensaje de {label}: {message}", "ref_msg", 0, now)
        conn.commit()
    return jsonify({"ok": True, "message": "Mensaje enviado."})


@flask_app.route("/api/vip/claim-free", methods=["POST"])
def web_vip_claim_free():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    if not tg_id:
        return jsonify({"ok": False, "error": "ID inválido"}), 400
    user = ensure_user(tg_id)
    total_lc = int(_row_get(user, "balance_main", 0) or 0) + \
        int(_row_get(user, "balance_ads", 0) or 0)
    if total_lc < VIP_FREE_GOAL_LC:
        return jsonify({"ok": False, "error": f"Necesitas juntar {VIP_FREE_GOAL_LC} LC (llevas {total_lc} LC) para canjear el VIP."}), 400
    now = int(time.time())
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE users
            SET vip_active = 1, role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END, updated_at = ?
            WHERE tg_id = ?
            """,
            (now, tg_id),
        )
        log_activity(conn, tg_id, _row_get(user, "tiktok_handle")
                     or f"ID:{tg_id}", "vip_canje", "Canjeó membresía VIP al alcanzar 500 LC", 0, now)
        conn.commit()
    return jsonify({"ok": True, "message": "¡Membresía VIP activada al alcanzar los 500 LordCoins!"})


@flask_app.route("/api/state/<int:tg_id>")
def web_state(tg_id: int):
    ensure_db_ready()
    user = ensure_user(tg_id)
    now = int(time.time())
    with get_conn() as conn:
        process_24h_auto_approvals(conn, now)
        total_users = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM users").fetchone(), "c", 0)
        vip_users = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE vip_active = 1 OR role = 'vip'").fetchone(), "c", 0)
        no_tg_users = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE no_telegram = 1").fetchone(), "c", 0)
        agencies_count = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE account_type IN ('agencia', 'comunidad', 'familia')").fetchone(), "c", 0)
        total_uploads_count = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM uploads").fetchone(), "c", 0)
        sales_channel_count = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM uploads WHERE kind IN ('ventas', 'cupon', 'producto')").fetchone(), "c", 0)
        general_channel_count = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM uploads WHERE kind NOT IN ('ventas', 'cupon', 'producto')").fetchone(), "c", 0)
        alerts_count = _row_get(conn.execute(
            "SELECT COUNT(*) AS c FROM alerts").fetchone(), "c", 0)
        sum_main = _row_get(conn.execute(
            "SELECT COALESCE(SUM(balance_main), 0) AS s FROM users").fetchone(), "s", 0)
        sum_ref = _row_get(conn.execute(
            "SELECT COALESCE(SUM(balance_ref), 0) AS s FROM users").fetchone(), "s", 0)
        sum_ads = _row_get(conn.execute(
            "SELECT COALESCE(SUM(balance_ads), 0) AS s FROM users").fetchone(), "s", 0)

        my_referrals = [
            dict(r)
            for r in conn.execute(
                "SELECT tg_id, tiktok_handle, display_name, account_type, agency_name, daily_done, balance_main, balance_ref FROM users WHERE referred_by = ?",
                (tg_id,),
            ).fetchall()
        ]
        ref_messages = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM referral_messages WHERE sender_tg_id = ? OR target_tg_id = ? OR target_tg_id = 0 ORDER BY id DESC LIMIT 15",
                (tg_id, tg_id),
            ).fetchall()
        ]
        vip_chat = [dict(r) for r in conn.execute(
            "SELECT * FROM vip_chat_messages ORDER BY id DESC LIMIT 20").fetchall()]
        mon_row = conn.execute(
            "SELECT * FROM mon_config WHERE id = 1").fetchone()
        banners = [dict(r) for r in conn.execute(
            "SELECT * FROM ad_banners WHERE active = 1 ORDER BY id DESC LIMIT 20").fetchall()]

        if is_owner(tg_id):
            notifs = [dict(r) for r in conn.execute(
                "SELECT * FROM notifications WHERE status = 'pending' ORDER BY id DESC LIMIT 30").fetchall()]
            recent_alerts_notifs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM notifications WHERE status = 'accepted' AND notif_type IN ('reward_received', 'adsgram_reward') ORDER BY id DESC LIMIT 10"
                ).fetchall()
            ]
        else:
            notifs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM notifications WHERE status = 'pending' AND target_tg_id = ? ORDER BY id DESC LIMIT 30",
                    (tg_id,),
                ).fetchall()
            ]
            recent_alerts_notifs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM notifications WHERE status = 'accepted' AND target_tg_id = ? AND notif_type IN ('reward_received', 'adsgram_reward') ORDER BY id DESC LIMIT 10",
                    (tg_id,),
                ).fetchall()
            ]

        raw_carousel_uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads WHERE tg_id != ? ORDER BY id DESC LIMIT 45", (tg_id,)).fetchall()]
        carousel_uploads = [
            u for u in raw_carousel_uploads if not _is_own_upload(user, u)][:30]
        all_uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads ORDER BY id DESC LIMIT 35").fetchall()]
        raw_active_lives = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM uploads WHERE kind = 'live' AND expires_at > ? AND tg_id != ? ORDER BY id DESC LIMIT 20",
                (now, tg_id),
            ).fetchall()
        ]
        active_lives = [
            lv for lv in raw_active_lives if not _is_own_upload(user, lv)][:10]
        promo_row = conn.execute(
            "SELECT * FROM promo_assets ORDER BY id DESC LIMIT 1").fetchone()
        sales_uploads_count = _row_get(
            conn.execute(
                "SELECT COUNT(*) AS c FROM uploads WHERE tg_id = ? AND kind IN ('ventas', 'cupon', 'producto')",
                (tg_id,),
            ).fetchone(),
            "c",
            0,
        )
        recent_logs = [dict(r) for r in conn.execute(
            "SELECT * FROM activity_logs ORDER BY id DESC LIMIT 40").fetchall()]
        money_logs = [r for r in recent_logs if int(
            r.get("lc_delta") or 0) != 0]
        profile_logs = [
            r for r in recent_logs
            if int(r.get("lc_delta") or 0) == 0 and int(r.get("tg_id") or 0) == tg_id
        ][:15]
        explore_feed = [_format_explore_feed_item(r) for r in money_logs[:30]]
        all_users = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                       role, vip_active, agency_name, display_name, group_image, custom_avatar,
                       balance_main, balance_ref, balance_ads, daily_done,
                       reports_against, disapprovals_count, capture_required_left,
                       is_banned, no_telegram, access_code, updated_at
                FROM users ORDER BY updated_at DESC LIMIT 100
                """
            ).fetchall()
        ]

    user_dict = dict(user)
    user_dict.pop("web_pin_hash", None)
    user_dict["has_pin"] = bool(
        (_row_get(user, "web_pin_hash", "") or "").strip())
    user_dict["is_owner"] = is_owner(tg_id)
    user_dict["is_admin"] = is_owner_or_admin(user)
    user_dict["has_vip"] = has_vip_active(user)
    user_dict["avatar_url"] = resolve_user_avatar_url(user)
    user_dict["tiktok_display_name"] = (_row_get(
        user, "display_name", "") or _row_get(user, "agency_name", "") or "").strip()
    onboarding_completed = bool(
        (_row_get(user, "tiktok_official_id", "") or "").strip())
    mon_dict = dict(mon_row) if mon_row else {}
    active_block_id = str(mon_dict.get("adsgram_block_id")
                          or ADSGRAM_BLOCK_ID).strip() or ADSGRAM_BLOCK_ID

    main_lc = int(_row_get(user, "balance_main", 0) or 0)
    ads_lc = int(_row_get(user, "balance_ads", 0) or 0)
    ref_lc = int(_row_get(user, "balance_ref", 0) or 0)

    return jsonify(
        {
            "ok": True,
            "theme_season": normalize_theme_season(mon_dict.get("theme_season") or "navidad"),
            "valid_theme_seasons": list(VALID_THEME_SEASONS),
            "onboarding_completed": onboarding_completed,
            "account_types": list(VALID_ACCOUNT_TYPES),
            "role_modules": build_role_modules(user),
            "balances_view": {"saldo": main_lc, "acumulado": main_lc + ads_lc, "saldo_referidos": ref_lc},
            "user": user_dict,
            "total_users": total_users,
            "vip_users": vip_users,
            "no_tg_users": no_tg_users,
            "agencies_count": agencies_count,
            "total_uploads_count": total_uploads_count,
            "sales_channel_count": sales_channel_count,
            "general_channel_count": general_channel_count,
            "alerts_count": alerts_count,
            "adsgram": {
                "platform_id": ADSGRAM_PLATFORM_ID,
                "block_id": active_block_id,
                "reward_lc": ADSGRAM_REWARD_LC,
                "reward_webhook_ready": True,
                "reward_url_template": f"{WEBAPP_URL}/reward?userid=[userId]",
            },
            "tiktok_groups": {"no_tg": TIKTOK_NO_TG_GROUP_URL, "level_10": LEVEL_10_GROUP_URL},
            "store": {
                "vip_membership_url": VIP_MEMBERSHIP_URL,
                "vip_purchase_bonus_lc": VIP_PURCHASE_BONUS_LC,
                "vip_commission_pct": int(COMMISSION_VIP_RATE * 100),
                "lordcoin_packs": LORDCOIN_PACKS,
            },
            "economy": {
                "total_main_lc": int(sum_main),
                "total_ref_lc": int(sum_ref),
                "total_ads_lc": int(sum_ads),
                "circulating_lc": int(sum_main) + int(sum_ref) + int(sum_ads),
                "vip_free_goal_lc": VIP_FREE_GOAL_LC,
                "vip_purchase_bonus_lc": VIP_PURCHASE_BONUS_LC,
                "vip_commission_pct": int(COMMISSION_VIP_RATE * 100),
                "standard_commission_pct": int(COMMISSION_FREE_RATE * 100),
                "referral_split_free": {"direct_pct": 5, "pool_pct": 5, "total_pct": 10},
                "referral_split_vip": {"direct_pct": 12.5, "pool_pct": 12.5, "total_pct": 25},
                "cost_video_free_lc": COST_VIDEO_FREE_LC,
                "cost_video_vip_lc": COST_VIDEO_VIP_LC,
                "cost_follow_free_lc": COST_FOLLOW_FREE_LC,
                "cost_follow_vip_lc": COST_FOLLOW_VIP_LC,
                "cost_live_lc": COST_LIVE_LC,
                "cost_assign_agency_free_lc": COST_ASSIGN_AGENCY_FREE_LC,
                "cost_assign_agency_vip_lc": COST_ASSIGN_AGENCY_VIP_LC,
            },
            "referrals": {
                "list": my_referrals,
                "count": len(my_referrals),
                "messages": ref_messages,
                "split_mode": _row_get(user, "split_mode", "rendimiento") or "rendimiento",
            },
            "vip_chat": vip_chat,
            "monetization": mon_dict,
            "promo": dict(promo_row) if promo_row else {},
            "ad_banners": banners,
            "notifications": notifs,
            "profile_notifications": profile_logs,
            "recent_reward_notifications": recent_alerts_notifs,
            "uploads": carousel_uploads,
            "all_uploads": all_uploads,
            "active_lives": active_lives,
            "carousel_empty_reason": None if (carousel_uploads or active_lives) else "no_other_users_uploads",
            "recent_logs": recent_logs,
            "explore_feed": explore_feed,
            "sales_uploads_count": sales_uploads_count,
            "users_directory": all_users,
            "channels": CHAT_IDS,
            "channel_urls": CHANNEL_URLS,
        }
    )


@flask_app.route("/api/theme/season", methods=["POST"])
def web_theme_season_save():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _resolve_operator_id(data)
    if not is_owner(tg_id):
        return jsonify({"ok": False, "error": "Solo el Dueño puede cambiar la temporada global."}), 403
    raw_season = str(data.get("theme_season") or "default").strip().lower()
    cleaned_raw = re.sub(r"[^a-z0-9_-]", "", raw_season)
    if cleaned_raw not in VALID_THEME_SEASONS and cleaned_raw not in SEASON_ALIASES:
        return jsonify({
            "ok": False,
            "error": f"Temporada no válida. Usa una de: {', '.join(VALID_THEME_SEASONS)}.",
        }), 400
    season = normalize_theme_season(cleaned_raw)
    now = int(time.time())
    with get_conn() as conn:
        conn.execute(
            "UPDATE mon_config SET theme_season = ?, updated_at = ? WHERE id = 1", (season, now))
        conn.commit()
    return jsonify({"ok": True, "theme_season": season, "message": f"Temporada global actualizada a: {season}."})


@flask_app.route("/api/profile/pin", methods=["POST"])
def web_profile_pin_save():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    pin = normalize_pin_4(data.get("pin"))
    if not tg_id or not pin:
        return jsonify({"ok": False, "error": "El NIP debe tener exactamente 4 dígitos."}), 400
    ensure_user(tg_id)
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET web_pin_hash = ?, updated_at = ? WHERE tg_id = ?",
            (hash_web_pin(pin), int(time.time()), tg_id),
        )
        conn.commit()
    return jsonify({"ok": True, "message": "NIP de 4 dígitos guardado con éxito."})


@flask_app.route("/api/auth/register-web", methods=["POST"])
def web_auth_register_web():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("identifier") or "").strip()
    pin = normalize_pin_4(data.get("pin"))
    account_type = str(data.get("account_type") or "persona").strip().lower()
    display_name = str(data.get("display_name") or "").strip()
    ref_raw = str(data.get("referred_by") or data.get("ref") or "").strip()
    ref_id = int(ref_raw) if ref_raw.isdigit() else 0
    if account_type not in VALID_ACCOUNT_TYPES:
        account_type = "persona"
    if not identifier or not pin:
        return jsonify({"ok": False, "error": "Indica tu @usuario o ID y un NIP de 4 dígitos."}), 400

    handle_norm = normalize_tiktok_handle(
        identifier if identifier.startswith("@") else f"@{identifier}")
    clean_id = clean_tiktok_official_id(identifier)
    now = int(time.time())

    with get_conn() as conn:
        existing = conn.execute(
            """
            SELECT tg_id FROM users
            WHERE LOWER(COALESCE(tiktok_handle, '')) = LOWER(?)
               OR LOWER(COALESCE(tiktok_official_id, '')) = LOWER(?)
            LIMIT 1
            """,
            (handle_norm or "", clean_id),
        ).fetchone()
        if existing:
            return jsonify({"ok": False, "error": "Esa cuenta ya existe; inicia sesión con tu NIP."}), 409

        digits_only = re.sub(r"\D", "", clean_id)
        synthetic_id = int(
            digits_only[-12:]) if digits_only else (abs(hash(clean_id)) % 899999999 + 100000000)
        if synthetic_id == OWNER_TELEGRAM_ID:
            synthetic_id += 77
        while conn.execute("SELECT 1 FROM users WHERE tg_id = ?", (synthetic_id,)).fetchone():
            synthetic_id += 1

        final_handle = handle_norm or f"@web_{synthetic_id}"
        ref_val = ref_id if (
            ref_id and ref_id != synthetic_id) else _pick_no_referrer_assignee(conn, False)
        conn.execute(
            """
            INSERT INTO users (
                tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                role, vip_active, agency_name, display_name, referred_by, no_telegram, web_pin_hash,
                hour_window_start, updated_at
            ) VALUES (?, '', ?, ?, ?, 'gratis', 0, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                synthetic_id,
                final_handle,
                clean_id,
                account_type,
                display_name or "Comunidad CW",
                display_name or "Comunidad CW",
                ref_val,
                hash_web_pin(pin),
                now,
                now,
            ),
        )
        log_activity(conn, synthetic_id, final_handle, "registro_web",
                     "Registro desde navegador con NIP", 0, now)
        conn.commit()

    token = issue_web_session_token(synthetic_id)
    resp = jsonify({"ok": True, "tg_id": synthetic_id,
                   "tiktok_handle": final_handle, "session_token": token})
    resp.set_cookie(
        "cw_web_token",
        token,
        httponly=True,
        secure=_cookie_secure_flag(),
        samesite="Lax",
        max_age=86400 * 7,
    )
    return resp


@flask_app.route("/api/auth/login-pin", methods=["POST"])
@flask_app.route("/api/auth/pin-login", methods=["POST"])
def web_auth_login_pin():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("identifier")
                     or data.get("tiktok_id") or "").strip()
    pin = normalize_pin_4(data.get("pin"))
    if not identifier or not pin:
        return jsonify({"ok": False, "error": "Ingresa tu ID y tu NIP de 4 dígitos."}), 400
    with get_conn() as conn:
        row = None
        if identifier.isdigit():
            row = conn.execute(
                "SELECT tg_id, tiktok_handle, web_pin_hash FROM users WHERE tg_id = ? LIMIT 1",
                (int(identifier),),
            ).fetchone()
        if not row:
            norm = normalize_tiktok_handle(
                identifier if identifier.startswith("@") else f"@{identifier}")
            row = conn.execute(
                """
                SELECT tg_id, tiktok_handle, web_pin_hash FROM users
                WHERE LOWER(COALESCE(tiktok_official_id, '')) = LOWER(?)
                   OR LOWER(COALESCE(tiktok_handle, '')) = LOWER(?)
                LIMIT 1
                """,
                (identifier, norm or identifier),
            ).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "No se encontró esa cuenta."}), 404
    stored_hash = str(_row_get(row, "web_pin_hash", "") or "").strip()
    if not stored_hash:
        return jsonify({
            "ok": False,
            "needs_pin_setup": True,
            "tg_id": int(_row_get(row, "tg_id", 0)),
            "error": "Esta cuenta aún no tiene NIP de 4 dígitos; configúralo en tu perfil o en Telegram.",
        }), 428
    if not hmac.compare_digest(stored_hash, hash_web_pin(pin)):
        return jsonify({"ok": False, "error": "NIP incorrecto."}), 401
    uid = int(_row_get(row, "tg_id", 0))
    token = issue_web_session_token(uid)
    resp = jsonify({
        "ok": True,
        "tg_id": uid,
        "tiktok_handle": _row_get(row, "tiktok_handle", "") or "",
        "session_token": token,
    })
    resp.set_cookie(
        "cw_web_token",
        token,
        httponly=True,
        secure=_cookie_secure_flag(),
        samesite="Lax",
        max_age=86400 * 7,
    )
    return resp


@flask_app.route("/api/coupons/create", methods=["POST"])
def web_coupons_create():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    if not tg_id:
        return jsonify({"ok": False, "error": "Falta tg_id del usuario."}), 400
    user = ensure_user(tg_id)
    ctype = str(data.get("coupon_type") or "lc").strip().lower()
    uses = max(1, int(data.get("uses") or 1))
    total_lc = int(data.get("total_lc") or 0)
    now = int(time.time())
    expires_at = now + 86400

    if ctype == "vip5":
        if not (has_vip_active(user) or is_owner_or_admin(user)):
            return jsonify({"ok": False, "error": "Solo los usuarios VIP pueden crear cupones de VIP por 5 días."}), 403
        per_winner = 0
        total_lc = 0
    else:
        ctype = "lc"
        if total_lc < uses:
            return jsonify({"ok": False, "error": f"Debes repartir mínimo {uses} LC (1 LC por cada ganador)."}), 400
        if not is_owner(tg_id) and int(_row_get(user, "balance_main", 0) or 0) < total_lc:
            return jsonify({"ok": False, "error": f"No tienes suficientes LC (necesitas {total_lc} LC)."}), 402
        per_winner = total_lc // uses

    code = f"CW-{uuid.uuid4().hex[:6].upper()}".upper()
    with get_conn() as conn:
        if ctype == "lc" and not is_owner(tg_id):
            conn.execute(
                "UPDATE users SET balance_main = balance_main - ?, updated_at = ? WHERE tg_id = ?",
                (total_lc, now, tg_id),
            )
        conn.execute(
            """
            INSERT INTO coupons (code, creator_tg_id, coupon_type, uses_total, uses_left, total_lc, per_winner_lc, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (code, tg_id, ctype, uses, uses, total_lc, per_winner, expires_at, now),
        )
        log_activity(conn, tg_id, _row_get(user, "tiktok_handle")
                     or f"ID:{tg_id}", "cupon_creado", f"Creó cupón {code} ({ctype})", -total_lc, now)
        conn.commit()
    return jsonify({"ok": True, "code": code, "coupon_type": ctype, "uses": uses, "per_winner_lc": per_winner})


@flask_app.route("/api/coupons/redeem", methods=["POST"])
def web_coupons_redeem():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    code = re.sub(r"[^A-Za-z0-9_-]", "",
                  str(data.get("code") or "").strip()).upper()
    if not tg_id or not code:
        return jsonify({"ok": False, "error": "Indica tu usuario y el código del cupón."}), 400
    user = ensure_user(tg_id)
    now = int(time.time())

    with get_conn() as conn:
        coupon = conn.execute(
            "SELECT * FROM coupons WHERE UPPER(code) = ? LIMIT 1", (code,)).fetchone()
        if not coupon:
            return jsonify({"ok": False, "error": "El cupón no existe."}), 404
        stored_code = str(_row_get(coupon, "code", code) or code).upper()
        expires_at = int(_row_get(coupon, "expires_at", 0) or 0)
        if expires_at and now > expires_at:
            return jsonify({"ok": False, "error": "Este cupón ya expiró."}), 410
        uses_left = int(_row_get(coupon, "uses_left", 0) or 0)
        if uses_left <= 0:
            return jsonify({"ok": False, "error": "Este cupón ya agotó todos sus usos."}), 409
        already = conn.execute(
            "SELECT 1 FROM coupon_redemptions WHERE UPPER(code) = ? AND tg_id = ?",
            (stored_code, tg_id),
        ).fetchone()
        if already:
            return jsonify({"ok": False, "error": "Ya canjeaste este cupón anteriormente."}), 409

        upd = conn.execute(
            "UPDATE coupons SET uses_left = uses_left - 1 WHERE UPPER(code) = ? AND uses_left > 0",
            (stored_code,),
        )
        if getattr(upd, "rowcount", 1) == 0:
            return jsonify({"ok": False, "error": "No se pudo reservar el cupón."}), 409

        conn.execute(
            "INSERT INTO coupon_redemptions (code, tg_id, redeemed_at) VALUES (?, ?, ?)",
            (stored_code, tg_id, now),
        )

        ctype = str(_row_get(coupon, "coupon_type", "lc") or "lc").lower()
        reward_lc = int(_row_get(coupon, "per_winner_lc", 0) or 0)
        handle = _row_get(user, "tiktok_handle") or f"ID:{tg_id}"

        if ctype == "vip5":
            cur_exp = int(_row_get(user, "vip_expires_at", 0) or 0)
            base_ts = cur_exp if cur_exp > now else now
            new_exp = base_ts + (5 * 86400)
            conn.execute(
                """
                UPDATE users
                SET vip_active = 1,
                    role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END,
                    vip_expires_at = ?,
                    updated_at = ?
                WHERE tg_id = ?
                """,
                (new_exp, now, tg_id),
            )
            log_activity(conn, tg_id, handle, "cupon_vip5",
                         f"Canjeó cupón VIP 5 días ({stored_code})", 0, now)
            msg = f"¡Cupón {stored_code} canjeado! VIP activado por 5 días."
        else:
            conn.execute(
                "UPDATE users SET balance_main = balance_main + ?, updated_at = ? WHERE tg_id = ?",
                (reward_lc, now, tg_id),
            )
            log_activity(conn, tg_id, handle, "cupon_lc",
                         f"Canjeó cupón {stored_code} (+{reward_lc} LC)", reward_lc, now)
            msg = f"¡Cupón {stored_code} canjeado! Recibiste +{reward_lc} LordCoins."

        conn.commit()
    return jsonify({
        "ok": True,
        "code": stored_code,
        "coupon_type": ctype,
        "reward_lc": reward_lc if ctype != "vip5" else 0,
        "message": msg,
    })


@flask_app.route("/api/uploads/create", methods=["POST"])
def web_uploads_create():
    ensure_db_ready()
    data: Dict[str, Any] = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    if not tg_id:
        return jsonify({"ok": False, "error": "Falta tg_id del usuario"}), 400
    user = ensure_user(tg_id)
    if _row_get(user, "is_banned", 0) and not is_owner(tg_id):
        return jsonify({"ok": False, "error": "Cuenta restringida"}), 403

    kind = str(data.get("kind") or "videos").strip().lower()
    subtype = str(data.get("subtype") or "").strip()
    live_mode = str(data.get("live_mode") or subtype or "").strip().lower()
    external_creator = bool(data.get("external_creator", False))
    title = str(data.get("title") or "").strip()
    description = str(data.get("description") or "").strip()
    thumbnail_url = str(data.get("thumbnail_url") or "").strip()
    url = str(data.get("url") or "").strip()
    target_id = str(data.get("target_id") or "").strip()
    notes = str(data.get("notes") or description or title or "").strip()
    vip_broadcast_once = bool(data.get("vip_broadcast_once", False))

    if kind not in ("videos", "ventas", "seguimiento", "live", "cupon", "producto"):
        return jsonify({"ok": False, "error": "Categoría de subida no válida"}), 400
    if not url and not notes and not title:
        return jsonify({"ok": False, "error": "Ingresa un enlace, título o texto/cupón"}), 400
    if not is_safe_http_url(url):
        return jsonify({"ok": False, "error": "El enlace debe comenzar con http:// o https://"}), 400

    now = int(time.time())
    expires_at = now + 3600 if kind == "live" else 0
    is_vip = has_vip_active(user) or is_owner(tg_id)

    if kind == "live" and live_mode in ("vip_dual_1", "vip_dual_2", "vip_once") and not is_vip:
        return jsonify({"ok": False, "error": "Las modalidades VIP/Premium de LIVE requieren membresía VIP o Dueño."}), 403

    if is_owner(tg_id):
        cost_lc = 0
    elif kind == "live":
        cost_lc = COST_LIVE_LC
    elif kind == "seguimiento":
        cost_lc = COST_FOLLOW_VIP_LC if is_vip else COST_FOLLOW_FREE_LC
    elif kind == "videos":
        cost_lc = COST_VIDEO_VIP_LC if is_vip else COST_VIDEO_FREE_LC
    else:
        cost_lc = 0

    is_shop_or_ml = kind in ("ventas", "cupon", "producto")
    channel_key = "sales_shop_ml" if is_shop_or_ml else "general_feed"
    target_chat_id = CHAT_IDS[channel_key]
    target_channel_name = CHANNEL_NAMES[channel_key]
    target_channel_url = CHANNEL_URLS[channel_key]

    with get_conn() as conn:
        if is_shop_or_ml and not is_owner(tg_id) and not is_vip:
            used_sales = _row_get(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM uploads WHERE tg_id = ? AND kind IN ('ventas', 'cupon', 'producto')",
                    (tg_id,),
                ).fetchone(),
                "c",
                0,
            )
            if used_sales >= 3:
                return jsonify({"ok": False, "error": "Usuarios Gratis tienen límite de hasta 3 publicaciones de ventas/cupones."}), 403

        if cost_lc > 0 and int(_row_get(user, "balance_main", 0) or 0) < cost_lc:
            return jsonify({"ok": False, "error": f"Necesitas {cost_lc} LC para realizar esta publicación."}), 402

        vip_announced_flag = 0
        if kind == "live" and (vip_broadcast_once or live_mode == "vip_once"):
            if url:
                already = conn.execute(
                    "SELECT 1 FROM uploads WHERE tg_id = ? AND kind = 'live' AND vip_announced = 1 AND url = ?",
                    (tg_id, url),
                ).fetchone()
                if already:
                    return jsonify({"ok": False, "error": "El aviso VIP de este LIVE ya se envió una sola vez."}), 409
            vip_announced_flag = 1

        if cost_lc > 0:
            conn.execute(
                "UPDATE users SET balance_main = balance_main - ?, updated_at = ? WHERE tg_id = ?",
                (cost_lc, now, tg_id),
            )

        handle = _row_get(user, "tiktok_handle") or f"tg:{tg_id}"
        target_owner_id = int(target_id) if target_id.isdigit() else tg_id
        creator_in_system = 0 if external_creator else 1
        meta_notes = f"{notes} | sys:{creator_in_system} | mode:{live_mode or subtype}".strip(
            " |")

        if is_shop_or_ml:
            etiqueta_tipo = "CUPÓN DEL DÍA" if kind == "cupon" else "OFERTA TIKTOK SHOP / MERCADO LIBRE"
            tg_channel_msg = f"🛍️ <b>{etiqueta_tipo}</b>\n👤 Publicado por: <b>{handle}</b>\n📌 <b>{title or 'Oferta destacada'}</b>\n📝 {description or notes}\n🔗 {url}"
            notif_label = f"🛍️ [{etiqueta_tipo}] {title or 'Sin título'} — {description or notes} | {url}"
        elif kind == "live":
            tg_channel_msg = f"🔴 <b>¡LIVE ACTIVO EN COMUNIDAD CW!</b>\n👤 Creador: <b>{handle}</b>\n📝 {notes or 'Apoyo en vivo por 1 hora'}\n🔗 {url}"
            notif_label = f"🔴 LIVE de {handle}: {url or notes}"
        elif kind == "seguimiento":
            tg_channel_msg = f"➕ <b>NUEVO SEGUIMIENTO ORGÁNICO</b>\n👤 Perfil: <b>{handle}</b>\n📝 {description or notes}\n🔗 {url}"
            notif_label = f"➕ Seguimiento de {handle}: {url or notes}"
        else:
            tg_channel_msg = f"🎬 <b>NUEVO VIDEO EN COMUNIDAD CW</b> ({subtype or 'general'})\n👤 Creador: <b>{handle}</b>\n📌 <b>{title or 'Video de apoyo'}</b>\n📝 {description or notes}\n🔗 {url}"
            notif_label = f"🎬 Video [{title or 'Sin título'}] de {handle}: {url or notes}"

        sent_ok = send_telegram_channel_message(target_chat_id, tg_channel_msg)

        cur = conn.execute(
            """
            INSERT INTO uploads (
                tg_id, tiktok_handle, kind, subtype, title, description, thumbnail_url,
                url, target_id, notes, expires_at, vip_announced, channel_sent,
                target_channel_name, cost_lc, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tg_id,
                handle,
                kind,
                live_mode or subtype,
                title,
                description,
                thumbnail_url,
                url,
                str(target_owner_id),
                meta_notes,
                expires_at,
                vip_announced_flag,
                1 if sent_ok else 0,
                target_channel_name,
                cost_lc,
                now,
            ),
        )
        upload_id = getattr(cur, "_inserted_id", None) or getattr(
            cur, "lastrowid", None)
        log_activity(conn, tg_id, handle,
                     f"subida_{kind}", f"Subió {kind} -> {target_channel_name} (costo: {cost_lc} LC)", -cost_lc, now)
        _insert_notification_dedup(
            conn,
            target_owner_id if target_id.isdigit() else 0,
            tg_id,
            notif_label,
            f"upload_{kind}",
            0,
            now,
        )
        conn.commit()

    costo_texto = f"Se te descontaron {cost_lc} LC." if cost_lc > 0 else "No se descontaron puntos (0 LC)."
    return jsonify({
        "ok": True,
        "id": upload_id,
        "kind": kind,
        "cost_lc": cost_lc,
        "channel_sent": sent_ok,
        "target_channel_name": target_channel_name,
        "channel_url": target_channel_url,
        "expires_at": expires_at,
        "message": f"Subido con éxito; puedes revisar en {target_channel_name}. {costo_texto}",
    })


@flask_app.route("/api/task/complete", methods=["POST"])
def web_task_complete():
    ensure_db_ready()
    data: Dict[str, Any] = request.get_json(silent=True) or {}
    tg_id = _safe_int(data.get("tg_id")) or resolve_request_actor_id(data)
    task_id = str(data.get("task_id") or "").strip()
    owner_tg_id = _safe_int(data.get("owner_tg_id"))
    reward_lc = _safe_int(data.get("reward_lc"))
    require_approval = bool(data.get("require_approval", False))
    notify_owner_flag = bool(data.get("notify_owner", require_approval))
    action_type = str(data.get("action_type") or "solo_vi").strip().lower()
    video_title = str(data.get("video_title") or "").strip()
    video_thumb = str(data.get("video_thumb") or "").strip()
    source_channel = str(data.get("source") or "task").strip()
    event_type = str(data.get("event_type") or "support").strip()

    if not tg_id or not task_id or reward_lc < 0 or reward_lc > 50:
        return jsonify({"ok": False, "error": "Datos de tarea inválidos"}), 400
    if owner_tg_id and owner_tg_id == tg_id:
        return jsonify({"ok": False, "error": "No se suman puntos por contenido propio"}), 403

    now = int(time.time())
    lc_hour = 0
    with get_conn() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not user:
            return jsonify({"ok": False, "error": "Usuario no registrado"}), 404
        if _row_get(user, "is_banned", 0):
            return jsonify({"ok": False, "error": "Usuario restringido"}), 403

        up_match = re.search(r"(\d+)$", task_id)
        if up_match:
            up_row = conn.execute(
                "SELECT tg_id, tiktok_handle, target_id, title, thumbnail_url, notes FROM uploads WHERE id = ?",
                (int(up_match.group(1)),),
            ).fetchone()
            if up_row:
                if _is_own_upload(user, dict(up_row)):
                    return jsonify({"ok": False, "error": "No puedes participar en tu propio contenido"}), 403
                if not video_title:
                    video_title = str(_row_get(up_row, "title", "") or _row_get(
                        up_row, "notes", "") or "").strip()
                if not video_thumb:
                    video_thumb = str(
                        _row_get(up_row, "thumbnail_url", "") or "").strip()

        handle = _row_get(user, "tiktok_handle") or f"tg:{tg_id}"
        tt_id = _row_get(user, "tiktok_official_id") or handle

        if event_type == "live_entry":
            dest_id = owner_tg_id or OWNER_TELEGRAM_ID
            info_txt = f"👀 Usuario {handle} ({tt_id}) ha entrado al LIVE"
            nid, deduped = _insert_notification_dedup(
                conn, dest_id, tg_id, info_txt, "live_entry", 0, now)
            conn.commit()
            return jsonify({
                "ok": True,
                "informational": True,
                "notification_id": nid,
                "deduplicated": deduped,
                "message": "Notificación registrada en la campanita de la Mini App.",
            })

        is_only_seen = action_type.startswith("solo_")
        if require_approval and notify_owner_flag and not is_only_seen and action_type != "solo_vip":
            action_label = {
                "di_like": "dio like a tu video",
                "la_segui": "siguió tu cuenta",
                "di_quiereme": "pidió 'quiéreme' en tu LIVE",
            }.get(action_type, f"realizó {action_type}")
            title_part = f" • Video: {video_title[:40]}" if video_title else ""
            thumb_part = f" • thumb:{video_thumb}" if video_thumb else ""
            notif_text = f"{handle} (ID TikTok: {tt_id}) dice que {action_label}{title_part} (+{reward_lc} LC){thumb_part}"
            dest_id = owner_tg_id or OWNER_TELEGRAM_ID
            nid, deduped = _insert_notification_dedup(
                conn, dest_id, tg_id, notif_text, "support_check", reward_lc, now)
            conn.commit()
            return jsonify({
                "ok": True,
                "pending": True,
                "notification_id": nid,
                "deduplicated": deduped,
                "reward_lc": reward_lc,
                "message": "Enviado a revisión del creador para aprobar o rechazar.",
            })

        if conn.execute("SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?", (tg_id, task_id)).fetchone():
            return jsonify({"ok": False, "error": "Esta tarea ya fue completada una vez"}), 409

        win_start = int(_row_get(user, "hour_window_start", now) or now)
        lc_hour = int(_row_get(user, "lc_last_hour", 0) or 0)
        if now - win_start >= 3600:
            win_start = now
            lc_hour = 0
        lc_hour += reward_lc

        ads_add = reward_lc if source_channel == "adgram" else 0
        main_add = 0 if source_channel == "adgram" else reward_lc

        conn.execute(
            "INSERT INTO completed_tasks (tg_id, task_id, completed_at) VALUES (?, ?, ?)", (tg_id, task_id, now))
        conn.execute(
            """
            UPDATE users
            SET balance_main = balance_main + ?, balance_ads = balance_ads + ?,
                daily_done = daily_done + 1, lc_last_hour = ?, hour_window_start = ?, updated_at = ?
            WHERE tg_id = ?
            """,
            (main_add, ads_add, lc_hour, win_start, now, tg_id),
        )
        _apply_referral_commission_split(conn, tg_id, reward_lc, now)
        log_activity(conn, tg_id, _row_get(user, "tiktok_handle")
                     or f"ID:{tg_id}", f"tarea_{source_channel}", f"Completó {action_type}", reward_lc, now)

        if lc_hour > HOURLY_ALERT_THRESHOLD and not has_vip_active(user):
            detail_txt = f"{handle} sumó {lc_hour} LC en 1 hora sin tener VIP."
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'HOURLY_1000_NO_VIP', ?, ?)",
                (tg_id, detail_txt, now),
            )
            _insert_notification_dedup(
                conn, OWNER_TELEGRAM_ID, tg_id, f"⚠️ Alerta: {detail_txt}", "alert_hourly", 0, now, window_sec=600)
        conn.commit()
    return jsonify({
        "ok": True,
        "reward_lc": reward_lc,
        "lc_last_hour": lc_hour,
        "message": f"Has recibido una notificación: has recibido {reward_lc} LordCoins.",
    })


@flask_app.route("/api/notifications/create", methods=["POST"])
def web_notif_create():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    actor_tg_id = _safe_int(data.get("actor_tg_id")
                            ) or resolve_request_actor_id(data)
    if not actor_tg_id and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    text = str(data.get("text") or "").strip()
    notif_type = str(data.get("notif_type") or "general").strip()
    target_tg_id = _safe_int(data.get("target_tg_id"))
    reward_lc = _safe_int(data.get("reward_lc"))
    if not text:
        return jsonify({"ok": False, "error": "Texto requerido"}), 400
    now = int(time.time())
    with get_conn() as conn:
        nid, deduped = _insert_notification_dedup(
            conn, target_tg_id, actor_tg_id, text, notif_type, reward_lc, now)
        conn.commit()
    return jsonify({"ok": True, "id": nid, "deduplicated": deduped})


@flask_app.route("/api/notifications/resolve", methods=["POST"])
def web_notif_resolve():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    nid = _safe_int(data.get("id"))
    accepted = bool(data.get("accepted"))
    actor_req = _safe_int(data.get("actor_tg_id")
                          ) or resolve_request_actor_id(data)
    new_status = "accepted" if accepted else "rejected"
    now = int(time.time())

    if not nid:
        return jsonify({"ok": False, "error": "ID de notificación inválido"}), 400

    with get_conn() as conn:
        notif = conn.execute(
            "SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone()
        if not notif:
            return jsonify({"ok": False, "error": "Notificación no encontrada"}), 404

        target_id = int(_row_get(notif, "target_tg_id", 0) or 0)
        if actor_req and target_id and actor_req != target_id and not is_owner(actor_req):
            op_row = conn.execute(
                "SELECT role, vip_active FROM users WHERE tg_id = ?", (actor_req,)).fetchone()
            if not op_row or not is_owner_or_admin(op_row):
                return jsonify({"ok": False, "error": "Sin permiso para resolver esta notificación"}), 403

        cur_status = _row_get(notif, "status", "pending") or "pending"
        if cur_status != "pending":
            return jsonify({"ok": True, "id": nid, "status": cur_status, "already_resolved": True})

        upd = conn.execute(
            "UPDATE notifications SET status = ? WHERE id = ? AND status = 'pending'", (new_status, nid))
        if getattr(upd, "rowcount", 1) == 0:
            return jsonify({"ok": True, "id": nid, "status": cur_status, "already_resolved": True})

        actor_id = int(_row_get(notif, "actor_tg_id", 0) or 0)
        credited_lc = 0
        alert_msg = "Notificación rechazada."

        if accepted:
            reward = int(_row_get(notif, "reward_lc", 0) or 0)
            if actor_id and reward > 0:
                conn.execute(
                    "UPDATE users SET balance_main = balance_main + ?, daily_done = daily_done + 1, updated_at = ? WHERE tg_id = ?",
                    (reward, now, actor_id),
                )
                _apply_referral_commission_split(conn, actor_id, reward, now)
                log_activity(conn, actor_id, f"ID:{actor_id}", "aprobacion_lc", _row_get(
                    notif, "text", ""), reward, now)
                credited_lc += reward
            if _row_get(notif, "notif_type") == "vip_proposal" and actor_id:
                conn.execute(
                    "UPDATE users SET vip_active = 1, role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END WHERE tg_id = ?",
                    (actor_id,),
                )
            elif _row_get(notif, "notif_type") == "vip_proof" and actor_id:
                conn.execute(
                    "UPDATE users SET vip_active = 1, role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END, balance_main = balance_main + ?, updated_at = ? WHERE tg_id = ?",
                    (VIP_PURCHASE_BONUS_LC, now, actor_id),
                )
                credited_lc += VIP_PURCHASE_BONUS_LC
            if actor_id and credited_lc > 0:
                alert_msg = f"Has recibido una notificación: has recibido {credited_lc} LordCoins."
                conn.execute(
                    """
                    INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
                    VALUES (?, ?, ?, 'reward_received', ?, 'accepted', ?)
                    """,
                    (actor_id, actor_id, alert_msg, credited_lc, now),
                )
            else:
                alert_msg = "Notificación aceptada."
        else:
            if actor_id:
                actor_row = conn.execute(
                    "SELECT * FROM users WHERE tg_id = ?", (actor_id,)).fetchone()
                if actor_row:
                    prev_dis = int(
                        _row_get(actor_row, "disapprovals_count", 0) or 0)
                    cap_left = int(
                        _row_get(actor_row, "capture_required_left", 0) or 0)
                    new_dis = prev_dis + 1
                    if new_dis >= DISAPPROVAL_WARN_THRESHOLD:
                        if cap_left <= 0 and new_dis > DISAPPROVAL_WARN_THRESHOLD:
                            cap_left = CAPTURE_PENALTY_TASKS
                        warn_txt = (
                            f"⚠️ Advertencia de Lordcito: has acumulado {new_dis} desaprobaciones por mal uso o reportes."
                            if new_dis == DISAPPROVAL_WARN_THRESHOLD
                            else f"📸 Reincidencia ({new_dis} desaprobaciones): deberás subir captura en tus próximos {cap_left or CAPTURE_PENALTY_TASKS} reportes."
                        )
                        _insert_notification_dedup(
                            conn, actor_id, actor_id, warn_txt, "penalty_warning", 0, now, window_sec=120)
                    conn.execute(
                        "UPDATE users SET disapprovals_count = ?, capture_required_left = ?, updated_at = ? WHERE tg_id = ?",
                        (new_dis, cap_left, now, actor_id),
                    )
                    log_activity(
                        conn, actor_id, f"ID:{actor_id}", "desaprobacion", f"Reporte rechazado (total: {new_dis})", 0, now)
        conn.commit()
    return jsonify({
        "ok": True,
        "id": nid,
        "status": new_status,
        "credited_lc": credited_lc,
        "actor_tg_id": actor_id,
        "alert_message": alert_msg,
    })


@flask_app.route("/api/admin/manage", methods=["POST"])
def web_admin_manage():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    operator_id = _resolve_operator_id(data)
    if not operator_id:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    op_user = ensure_user(operator_id)
    if not is_owner_or_admin(op_user):
        return jsonify({"ok": False, "error": "Sin permisos de gestión"}), 403

    target_raw = str(data.get("target") or "").strip()
    operation = str(data.get("operation") or "").strip()
    value_raw = str(data.get("value") or "").strip()
    agency_target_raw = str(data.get("agency_target") or "").strip()
    now = int(time.time())

    with get_conn() as conn:
        target_row = None
        if target_raw.startswith("@"):
            norm = normalize_tiktok_handle(target_raw)
            if norm:
                target_row = conn.execute(
                    "SELECT * FROM users WHERE tiktok_handle = ?", (norm,)).fetchone()
        elif target_raw.isdigit():
            target_row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (int(target_raw),)).fetchone()
        if not target_row and target_raw:
            target_row = conn.execute(
                "SELECT * FROM users WHERE tiktok_official_id = ?", (target_raw,)).fetchone()
        if not target_row and operation not in ("proponer_vip",):
            return jsonify({"ok": False, "error": "Usuario no encontrado"}), 404
        target_id = int(_row_get(target_row, "tg_id", 0)) if target_row else 0

        if not is_owner(operator_id) and operation in ("dar_puntos", "cambiar_tiktok", "toggle_ban", "asignar_agencia", "set_admin"):
            try:
                delta_val = int(value_raw) if operation == "dar_puntos" else 0
            except (TypeError, ValueError):
                return jsonify({"ok": False, "error": "Cantidad de LC inválida"}), 400
            conn.execute(
                "INSERT INTO admin_requests (admin_tg_id, admin_tiktok, target_user, action_type, credits_delta, reason, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (
                    operator_id,
                    _row_get(op_user, "tiktok_handle") or f"ID:{operator_id}",
                    f"{target_raw} -> {agency_target_raw}".strip(" ->"),
                    operation,
                    delta_val,
                    value_raw or "Solicitud de administrador",
                    now,
                ),
            )
            _insert_notification_dedup(
                conn,
                OWNER_TELEGRAM_ID,
                operator_id,
                f"📋 Solicitud de admin {_row_get(op_user, 'tiktok_handle') or operator_id}: {operation} sobre {target_raw}",
                "admin_req",
                0,
                now,
            )
            conn.commit()
            return jsonify({"ok": True, "pending_owner": True, "message": "Solicitud enviada al Dueño para aprobación."})

        if operation == "dar_puntos":
            try:
                pts = int(value_raw)
            except (TypeError, ValueError):
                return jsonify({"ok": False, "error": "Cantidad de LC inválida"}), 400
            conn.execute(
                "UPDATE users SET balance_main = balance_main + ?, updated_at = ? WHERE tg_id = ?", (pts, now, target_id))
            log_activity(conn, target_id, _row_get(target_row, "tiktok_handle")
                         or f"ID:{target_id}", "ajuste_admin", f"Ajuste manual de {pts} LC", pts, now)
            if pts > 0:
                conn.execute(
                    """
                    INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
                    VALUES (?, ?, ?, 'reward_received', ?, 'accepted', ?)
                    """,
                    (target_id, operator_id,
                     f"Has recibido una notificación: has recibido {pts} LordCoins.", pts, now),
                )
        elif operation == "cambiar_tiktok":
            new_handle = normalize_tiktok_handle(value_raw)
            if not new_handle:
                return jsonify({"ok": False, "error": "@usuario inválido"}), 400
            conn.execute(
                "UPDATE users SET tiktok_handle = ?, updated_at = ? WHERE tg_id = ?", (new_handle, now, target_id))
        elif operation == "toggle_ban":
            ban_val = 1 if value_raw == "1" else 0
            conn.execute(
                "UPDATE users SET is_banned = ?, updated_at = ? WHERE tg_id = ?", (ban_val, now, target_id))
        elif operation == "asignar_agencia":
            dest_raw = agency_target_raw or value_raw
            dest_row = None
            if dest_raw.isdigit():
                dest_row = conn.execute(
                    "SELECT * FROM users WHERE tg_id = ?", (int(dest_raw),)).fetchone()
            if not dest_row and dest_raw:
                dest_row = conn.execute(
                    "SELECT * FROM users WHERE tiktok_official_id = ?", (dest_raw,)).fetchone()
            if not dest_row:
                return jsonify({"ok": False, "error": "ID de agencia/destino no encontrado"}), 404
            dest_id = int(_row_get(dest_row, "tg_id", 0))
            assign_cost = COST_ASSIGN_AGENCY_VIP_LC if has_vip_active(
                target_row) else COST_ASSIGN_AGENCY_FREE_LC
            if assign_cost > 0 and int(_row_get(op_user, "balance_main", 0) or 0) < assign_cost:
                return jsonify({"ok": False, "error": f"Se requieren {assign_cost} LC para vincular usuario normal a agencia."}), 402
            if assign_cost > 0:
                conn.execute(
                    "UPDATE users SET balance_main = balance_main - ?, updated_at = ? WHERE tg_id = ?", (assign_cost, now, operator_id))
            conn.execute(
                "UPDATE users SET referred_by = ?, agency_name = ?, updated_at = ? WHERE tg_id = ?",
                (dest_id, _row_get(dest_row, "agency_name")
                 or f"Agencia {dest_id}", now, target_id),
            )
            log_activity(conn, target_id, _row_get(target_row, "tiktok_handle")
                         or f"ID:{target_id}", "vinculo_agencia", f"Vinculado a agencia ID:{dest_id}", -assign_cost, now)
        elif operation == "proponer_vip":
            _insert_notification_dedup(
                conn,
                OWNER_TELEGRAM_ID,
                target_id,
                f"Propuesta VIP para {target_raw} por {_row_get(op_user, 'tiktok_handle') or operator_id}",
                "vip_proposal",
                0,
                now,
            )
        elif operation == "set_vip_direct" and is_owner(operator_id):
            vip_flag = 1 if value_raw == "1" else 0
            conn.execute(
                "UPDATE users SET vip_active = ?, updated_at = ? WHERE tg_id = ?", (vip_flag, now, target_id))
        elif operation == "set_admin" and is_owner(operator_id):
            make_adm = value_raw in ("1", "true", "yes", "admin")
            new_role = "admin" if make_adm else ("vip" if bool(
                _row_get(target_row, "vip_active", 0)) else "gratis")
            conn.execute(
                "UPDATE users SET role = ?, vip_active = CASE WHEN ? = 1 THEN 1 ELSE vip_active END, updated_at = ? WHERE tg_id = ?",
                (new_role, 1 if make_adm else 0, now, target_id),
            )
            log_activity(conn, target_id, _row_get(target_row, "tiktok_handle")
                         or f"ID:{target_id}", "rol_admin", f"Rol cambiado a {new_role}", 0, now)
        else:
            return jsonify({"ok": False, "error": "Operación no permitida"}), 400
        conn.commit()

    return jsonify({"ok": True, "message": f"Operación {operation} aplicada."})


@flask_app.route("/api/backup/export")
def web_backup_export():
    ensure_db_ready()
    actor = resolve_request_actor_id()
    if not actor and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if actor and not is_owner(actor) and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "Solo el dueño puede exportar respaldos."}), 403
    return jsonify({"ok": True, "raw_json": export_database_json()})


@flask_app.route("/api/backup/restore", methods=["POST"])
def web_backup_restore():
    ensure_db_ready()
    data = request.get_json(silent=True) or {}
    actor = resolve_request_actor_id(data)
    if not actor and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "No autorizado"}), 401
    if actor and not is_owner(actor) and not ALLOW_INSECURE_DEV_AUTH:
        return jsonify({"ok": False, "error": "Solo el dueño puede restaurar respaldos."}), 403
    raw_json = data.get("raw_json") if isinstance(
        data.get("raw_json"), str) else json.dumps(data)
    ok, msg = restore_database_json(raw_json)
    return jsonify({"ok": ok, "message": msg})


def start_web_server_thread() -> None:
    port = int(os.getenv("PORT", "10000"))
    thread = threading.Thread(
        target=lambda: flask_app.run(
            host="0.0.0.0", port=port, use_reloader=False),
        daemon=True,
    )
    thread.start()


# ==============================================================================
# BLOQUE 4: FLUJO DE LORDCITO (1.PNG 5S -> BORRA -> 2.PNG + VERIFICAR -> BORRA -> 3.PNG + WEBAPP)
# ==============================================================================
START_SPLASH_SECONDS: float = float(
    os.getenv("START_SPLASH_SECONDS", "5") or "5")


def build_welcome_keyboard() -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("🛒 Ventas (Shop / ML)",
                                 url=CHANNEL_URLS["sales_shop_ml"]),
            InlineKeyboardButton("📢 Avisos y Noticias CW",
                                 url=CHANNEL_URLS["noticias"]),
        ],
        [
            InlineKeyboardButton("💬 Amistad, Amor y Chismesito",
                                 url=CHANNEL_URLS["cotorreo_chat"]),
            InlineKeyboardButton(
                "📺 Canal General", url=CHANNEL_URLS["general_feed"]),
        ],
        [
            InlineKeyboardButton(
                "✅ Ya me uní a todos los grupos para verificar que no soy un robot e ir al siguiente paso",
                callback_data="verify_joins",
            )
        ],
    ]
    return InlineKeyboardMarkup(rows)


def build_webapp_keyboard(user_id: int, tiktok_handle: str = "") -> InlineKeyboardMarkup:
    sep = "&" if "?" in WEBAPP_URL else "?"
    handle_q = f"&handle={tiktok_handle.lstrip('@')}" if tiktok_handle else ""
    launch_url = f"{WEBAPP_URL}{sep}uid={user_id}{handle_q}"
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(
            "🚀 Abrir Mini Web App Comunidad CW", web_app=WebAppInfo(url=launch_url))]]
    )


async def check_user_memberships(bot, user_id: int) -> List[str]:
    missing: List[str] = []
    for label, chat_id, _desc in REQUIRED_VERIFY_CHATS:
        try:
            member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
            if member.status in ("left", "kicked"):
                missing.append(label)
        except TelegramError as exc:
            err_text = str(exc).lower()
            logger.warning(
                "No se pudo verificar membresía en %s (%s): %s", label, chat_id, exc)
            if "user not found" in err_text or "member list is inaccessible" in err_text:
                missing.append(label)
    return missing


async def _safe_delete_message(bot, chat_id: int, message_id: Optional[int]) -> None:
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except TelegramError:
        pass


def _track_retry_message(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_id: Optional[int]) -> None:
    if not message_id:
        return
    cleanup = context.user_data.setdefault(
        "start_cleanup", {"chat_id": chat_id})
    cleanup["chat_id"] = chat_id
    retry_ids: List[int] = cleanup.setdefault("retry_msg_ids", [])
    if message_id not in retry_ids:
        retry_ids.append(message_id)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.effective_chat:
        return
    ref_id = 0
    if context.args:
        arg0 = context.args[0].strip()
        if arg0.startswith("ref_") and arg0[4:].isdigit():
            ref_id = int(arg0[4:])
        elif arg0.isdigit():
            ref_id = int(arg0)

    user = ensure_user(update.effective_user.id,
                       update.effective_user.username or "", referrer_id=ref_id)
    if _row_get(user, "is_banned", 0) and not is_owner(update.effective_user.id):
        await update.message.reply_text("Tu cuenta está restringida por incumplir las normas de convivencia.")
        return

    chat_id = update.effective_chat.id
    prev_cleanup = context.user_data.pop("start_cleanup", None) or {}
    prev_ids = {
        prev_cleanup.get("msg1_id"),
        prev_cleanup.get("msg2_id"),
        prev_cleanup.get("step_msg_id"),
        *(prev_cleanup.get("retry_msg_ids") or []),
    }
    for mid in prev_ids:
        await _safe_delete_message(context.bot, chat_id, mid)

    img1_path = resolve_asset_file(
        "1.png") or resolve_asset_file("lordcito.png")
    img2_path = resolve_asset_file("2.png")

    msg1_id: Optional[int] = None
    msg2_id: Optional[int] = None
    step_msg_id: Optional[int] = None

    if img1_path:
        with open(img1_path, "rb") as f1:
            m1 = await update.message.reply_photo(
                photo=f1,
                caption="🦇👑 Soy <b>Lordcito</b>, tu asistente personal en <b>Comunidad Wampira CW</b>.",
                parse_mode=ParseMode.HTML,
            )
            msg1_id = m1.message_id

        if START_SPLASH_SECONDS > 0:
            await asyncio.sleep(START_SPLASH_SECONDS)
            await _safe_delete_message(context.bot, chat_id, msg1_id)
            msg1_id = None

    steps_caption = (
        "📌 <b>Estás a un paso — sigue estos pasos:</b>\n"
        "1. Únete a todos los canales y grupos oficiales de la comunidad.\n"
        "2. Presiona el botón <b>Ya me uní a todos los grupos para verificar que no soy un robot e ir al siguiente paso</b>."
    )

    if img2_path:
        with open(img2_path, "rb") as f2:
            m2 = await update.message.reply_photo(
                photo=f2,
                caption=steps_caption,
                parse_mode=ParseMode.HTML,
                reply_markup=build_welcome_keyboard(),
            )
            msg2_id = m2.message_id
            step_msg_id = m2.message_id
    else:
        m2 = await update.message.reply_text(
            steps_caption,
            parse_mode=ParseMode.HTML,
            reply_markup=build_welcome_keyboard(),
        )
        step_msg_id = m2.message_id

    context.user_data["start_cleanup"] = {
        "chat_id": chat_id,
        "msg1_id": msg1_id,
        "msg2_id": msg2_id,
        "step_msg_id": step_msg_id,
        "retry_msg_ids": [],
    }


async def on_verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user or not query.message:
        return
    await query.answer()

    uid = int(query.from_user.id)
    chat_id = query.message.chat_id
    missing = [] if is_owner(uid) else await check_user_memberships(context.bot, uid)

    if missing:
        faltantes = "\n• ".join(missing)
        retry_msg = await query.message.reply_text(
            f"⚠️ Por favor sigue todos los canales y grupos antes de continuar. Te faltan:\n• {faltantes}\n\n"
            "1. Únete a los que falten.\n"
            "2. Vuelve a presionar <b>Ya me uní a todos los grupos para verificar que no soy un robot e ir al siguiente paso</b>.",
            parse_mode=ParseMode.HTML,
            reply_markup=build_welcome_keyboard(),
        )
        _track_retry_message(context, chat_id, retry_msg.message_id)
        return

    cleanup = context.user_data.pop("start_cleanup", None) or {}
    to_delete = {
        cleanup.get("msg1_id"),
        cleanup.get("msg2_id"),
        cleanup.get("step_msg_id"),
        *(cleanup.get("retry_msg_ids") or []),
        query.message.message_id,
    }
    for mid in to_delete:
        await _safe_delete_message(context.bot, chat_id, mid)

    user = ensure_user(uid, query.from_user.username or "")
    img3_path = resolve_asset_file("3.png")
    final_caption = (
        "🦇👑 <b>¡Bienvenido! Ya estás a un paso de ser parte de la comunidad — Comunidad Wampira CW</b>\n"
        "Canales verificados. Toca el botón de abajo para entrar a la Mini Web App."
    )
    kb = build_webapp_keyboard(uid, _row_get(user, "tiktok_handle") or "")

    if img3_path:
        with open(img3_path, "rb") as f3:
            await context.bot.send_photo(
                chat_id=chat_id,
                photo=f3,
                caption=final_caption,
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )
    else:
        await context.bot.send_message(
            chat_id=chat_id,
            text=final_caption,
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )


# ==============================================================================
# BLOQUE 5: COMANDOS DEL BOT Y MENSAJES
# ==============================================================================
async def on_telegram_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, Conflict):
        logger.warning(
            "Conflicto getUpdates en Telegram: otra instancia del bot está activa.")
        return
    logger.exception("Error controlado en Telegram: %s", context.error)


async def cmd_tarea(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    uid = update.effective_user.id
    user = ensure_user(uid, update.effective_user.username or "")
    if _row_get(user, "is_banned", 0) and not is_owner(uid):
        return

    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text("Uso: <code>/tarea id_tarea puntos [id_dueno]</code>", parse_mode=ParseMode.HTML)
        return

    task_id = args[0].strip()
    try:
        reward_lc = int(args[1])
    except ValueError:
        reward_lc = 0
    owner_content_id = int(args[2]) if len(
        args) >= 3 and args[2].isdigit() else 0

    if reward_lc <= 0 or reward_lc > 50:
        await update.message.reply_text("Puntos fuera de rango permitido (1 a 50 LC).")
        return
    if owner_content_id and owner_content_id == uid:
        await update.message.reply_text("⚠️ No se suman puntos por contenido propio.")
        return

    now = int(time.time())
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?", (uid, task_id)).fetchone():
            await update.message.reply_text("⚠️ Esta tarea ya fue completada una vez.")
            return

        win_start = int(_row_get(user, "hour_window_start", now) or now)
        lc_hour = int(_row_get(user, "lc_last_hour", 0) or 0)
        if now - win_start >= 3600:
            win_start = now
            lc_hour = 0
        lc_hour += reward_lc

        conn.execute(
            "INSERT INTO completed_tasks (tg_id, task_id, completed_at) VALUES (?, ?, ?)", (uid, task_id, now))
        conn.execute(
            """
            UPDATE users
            SET balance_main = balance_main + ?, daily_done = daily_done + 1,
                lc_last_hour = ?, hour_window_start = ?, updated_at = ?
            WHERE tg_id = ?
            """,
            (reward_lc, lc_hour, win_start, now, uid),
        )
        _apply_referral_commission_split(conn, uid, reward_lc, now)
        conn.commit()

    await update.message.reply_text(f"✅ Tarea acreditada: <b>+{reward_lc} LC</b>.", parse_mode=ParseMode.HTML)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    row = ensure_user(update.effective_user.id,
                      update.effective_user.username or "")
    vip_label = "VIP ACTIVO" if has_vip_active(row) else "SIN VIP"
    main_lc = int(_row_get(row, "balance_main", 0) or 0)
    ads_lc = int(_row_get(row, "balance_ads", 0) or 0)
    ref_lc = int(_row_get(row, "balance_ref", 0) or 0)
    base_msg = (
        f"📊 <b>Estadísticas — Comunidad Wampira CW</b>\n"
        f"• Tipo: <b>{(_row_get(row, 'account_type', 'persona') or 'persona').upper()}</b> ({_row_get(row, 'display_name') or _row_get(row, 'agency_name') or 'Comunidad CW'})\n"
        f"• ID oficial: <code>{_row_get(row, 'tiktok_official_id') or _row_get(row, 'tiktok_handle') or 'No vinculado'}</code>\n"
        f"• Rol: <b>{str(_row_get(row, 'role', 'gratis')).upper()}</b> ({vip_label})\n"
        f"• Saldo: <b>{main_lc} LC</b>\n"
        f"• Acumulado: <b>{main_lc + ads_lc} LC</b>\n"
        f"• Saldo para referidos: <b>{ref_lc} LC</b>\n"
        f"• Tareas completadas hoy: <b>{_row_get(row, 'daily_done', 0)}</b>"
    )
    await update.message.reply_text(base_msg, parse_mode=ParseMode.HTML)


async def cmd_reportar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    reporter = ensure_user(update.effective_user.id,
                           update.effective_user.username or "")
    if _row_get(reporter, "is_banned", 0) and not is_owner(update.effective_user.id):
        return
    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text("Uso: <code>/reportar @usuario motivo</code>", parse_mode=ParseMode.HTML)
        return

    handle = normalize_tiktok_handle(args[0])
    if not handle:
        await update.message.reply_text("Indica un @usuario válido.")
        return
    reason = " ".join(args[1:])
    now = int(time.time())

    with get_conn() as conn:
        target = conn.execute(
            "SELECT * FROM users WHERE tiktok_handle = ?", (handle,)).fetchone()
        if target:
            new_rep = int(_row_get(target, "reports_against", 0) or 0) + 1
            conn.execute("UPDATE users SET reports_against = ? WHERE tg_id = ?",
                         (new_rep, _row_get(target, "tg_id")))
            if new_rep >= REPORT_ALERT_THRESHOLD:
                detail_txt = f"{handle} acumula {new_rep} reportes: {reason}"
                conn.execute(
                    "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'REPORTS_3PLUS', ?, ?)",
                    (_row_get(target, "tg_id"), detail_txt, now),
                )
            conn.commit()
    await update.message.reply_text("✅ Reporte enviado a revisión.")


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not is_owner(update.effective_user.id):
        return
    dump_text = export_database_json()
    stamp = time.strftime("%Y-%m-%d")
    buf = io.BytesIO(dump_text.encode("utf-8"))
    buf.name = f"respaldo_comunidad_cw_{stamp}.json"
    await update.message.reply_document(
        document=buf,
        caption=f"💾 Respaldo mensual generado ({stamp}).",
    )


async def cmd_restore(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not is_owner(update.effective_user.id):
        return
    raw_json = ""
    doc = update.message.document or (
        update.message.reply_to_message.document if update.message.reply_to_message else None
    )
    if doc:
        if doc.file_size and doc.file_size > 10 * 1024 * 1024:
            await update.message.reply_text("⚠️ El archivo excede el límite de 10 MB.")
            return
        tg_file = await doc.get_file()
        content = await tg_file.download_as_bytearray()
        raw_json = bytes(content).decode("utf-8", errors="replace")
    else:
        raw_json = (update.message.text or "").partition("/restore")[2].strip()

    if not raw_json:
        await update.message.reply_text(
            "Adjunta el archivo <code>.json</code> del respaldo con <code>/restore</code>.",
            parse_mode=ParseMode.HTML,
        )
        return
    ok, msg = restore_database_json(raw_json)
    await update.message.reply_text(("✅ " if ok else "⚠️ ") + msg)


async def on_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.message.text:
        return
    uid = update.effective_user.id
    user = ensure_user(uid, update.effective_user.username or "")
    if _row_get(user, "is_banned", 0) and not is_owner(uid):
        return

    text = update.message.text.strip()
    if text.startswith("@") and not _row_get(user, "tiktok_handle"):
        handle = normalize_tiktok_handle(text)
        if handle:
            ok, msg = bind_tiktok_handle(uid, handle, official_id=handle)
            if ok:
                await update.message.reply_text(
                    f"🔥 {msg}\nYa puedes entrar a la Mini Web App:",
                    reply_markup=build_webapp_keyboard(uid, handle),
                )


# ==============================================================================
# BLOQUE 6: ARRANQUE INTEGRADO DEL SERVIDOR WEB Y DEL BOT EN BOT.PY
# ==============================================================================
def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Falta BOT_TOKEN en variables de entorno.")
    init_db()
    start_web_server_thread()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_error_handler(on_telegram_error)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("tarea", cmd_tarea))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("reportar", cmd_reportar))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("restore", cmd_restore))
    app.add_handler(CommandHandler("vaciarbd", cmd_vaciar_bd))
    app.add_handler(CallbackQueryHandler(
        on_verify_callback, pattern="^verify_joins$"))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, on_text_message))

    logger.info(
        "Iniciando Comunidad Wampira CW (bot + servidor web + Adsgram %s)...", ADSGRAM_BLOCK_ID)
    app.run_polling(drop_pending_updates=True,
                    allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

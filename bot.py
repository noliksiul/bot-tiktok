# ==============================================================================
# PARTE 1/3 — BLOQUES 1 Y 2: CONFIGURACIÓN, AUTH, BD UNIFICADA Y ADSGRAM
# ==============================================================================
import asyncio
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
from urllib.parse import parse_qsl

from flask import Flask, jsonify, request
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


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEBAPP_DIR = os.path.join(BASE_DIR, "webapp")
UPLOADS_DIR = os.path.join(WEBAPP_DIR, "uploads")
os.makedirs(UPLOADS_DIR, exist_ok=True)

DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "comunidad_wampira.db"))
DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()

BOT_TOKEN: str = (os.getenv("BOT_TOKEN") or os.getenv("TOKEN") or "").strip()
WEBAPP_URL: str = (
    os.getenv("WEBAPP_URL", "https://bot-tiktok-8d3y.onrender.com")).strip()
OWNER_TELEGRAM_ID: int = _env_int("OWNER_TELEGRAM_ID", 890166032)
ALLOW_INSECURE_DEV_AUTH: bool = (
    os.getenv("ALLOW_INSECURE_DEV_AUTH", "0").strip() == "1")

# Adsgram Configuración Oficial (PlatformID 61534 / BlockID base 66186)
# En pausa/revisión por defecto hasta cerrar cláusula 5; se reactiva con ADSGRAM_ENABLED=1
ADSGRAM_ENABLED: bool = (
    os.getenv("ADSGRAM_ENABLED", "0").strip() == "1")
ADSGRAM_PLATFORM_ID: str = (
    os.getenv("ADSGRAM_PLATFORM_ID", "61534") or "61534").strip()
ADSGRAM_BLOCK_ID: str = (
    os.getenv("ADSGRAM_BLOCK_ID", "66186") or "66186").strip()
ADSGRAM_REWARD_LC: int = _env_int("ADSGRAM_REWARD_LC", 5)

VIP_FREE_GOAL_LC: int = _env_int("VIP_FREE_GOAL_LC", 500)
VIP_PURCHASE_BONUS_LC: int = _env_int("VIP_PURCHASE_BONUS_LC", 300)

COST_VIDEO_FREE_LC: int = 12
COST_VIDEO_VIP_LC: int = 9
COST_FOLLOW_FREE_LC: int = 22
COST_FOLLOW_VIP_LC: int = 16
COST_LIVE_LC: int = 25
COST_ASSIGN_AGENCY_FREE_LC: int = 25
COST_ASSIGN_AGENCY_VIP_LC: int = 0

COMMISSION_FREE_RATE: float = 0.15
COMMISSION_VIP_RATE: float = 0.25
AUTO_APPROVE_SECONDS: int = 24 * 3600
DISAPPROVAL_WARN_THRESHOLD: int = 10
CAPTURE_PENALTY_TASKS: int = 5

VALID_ACCOUNT_TYPES = ("persona", "agencia", "comunidad", "familia")
ALLOWED_THEMES = (
    "normal",
    "navidad",
    "reyes",
    "san_valentin",
    "abril_cumple",
    "patrio",
    "dia_muertos",
    "buen_fin",
)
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
    "TIKTOK_NO_TG_GROUP_URL", "https://tiktok.me/group/ZSGPJcwVL/").strip()
LEVEL_10_GROUP_URL: str = os.getenv(
    "LEVEL_10_GROUP_URL", "https://tiktok.me/group/ZSCWehLEj/").strip()
VIP_MEMBERSHIP_URL: str = os.getenv(
    "VIP_MEMBERSHIP_URL", "https://vt.tiktok.com/ZS9a6NA4SJEAD-6AsR0/").strip()

LORDCOIN_PACKS: List[Dict[str, Any]] = []
HOURLY_ALERT_THRESHOLD: int = 1000
REPORT_ALERT_THRESHOLD: int = 3

_INIT_DB_LOCK = threading.Lock()
_DB_INITIALIZED = False


def is_owner(tg_id: int) -> bool:
    return int(tg_id) == OWNER_TELEGRAM_ID


def is_owner_or_admin(row: Any) -> bool:
    role = (row["role"] or "").lower()
    return role in ("admin", "dueno") or int(row["tg_id"]) == OWNER_TELEGRAM_ID


def has_vip_active(row: Any) -> bool:
    role = (row["role"] or "").lower()
    return bool(row["vip_active"]) or role in ("vip", "admin", "dueno")


def build_role_modules(row: Any) -> Dict[str, Any]:
    tg_id = int(row["tg_id"] or 0)
    role = (row["role"] or "gratis").lower()
    acc_type = (row["account_type"] or "persona").lower()
    owner_flag = is_owner(tg_id) or role == "dueno"
    admin_flag = owner_flag or role == "admin"
    vip_flag = owner_flag or admin_flag or bool(
        row["vip_active"]) or role == "vip"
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
        "can_view_revenue": owner_flag,
        "can_view_milestone_1000": admin_flag,
    }


def resolve_user_avatar_url(row: Any, version: Optional[int] = None) -> str:
    acc_type = (row["account_type"] or "persona").lower()
    custom_avatar = (row["custom_avatar"] or "").strip()
    group_image = (row["group_image"] or "").strip()
    if acc_type == "persona":
        base = custom_avatar or group_image or "/lordcito.png"
    else:
        base = group_image or custom_avatar or "/lordcito.png"
    if base.startswith("/uploads/"):
        v = version if version is not None else int(row["updated_at"] or 0)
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


try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

RETURNING_TABLES = {
    "uploads",
    "promo_assets",
    "referral_messages",
    "vip_chat_messages",
    "admin_requests",
    "notifications",
    "alerts",
    "activity_logs",
}

_ALLOWED_PRAGMA_TABLES = frozenset({
    "users",
    "completed_tasks",
    "uploads",
    "activity_logs",
    "promo_assets",
    "mon_config",
    "referral_messages",
    "vip_chat_messages",
    "admin_requests",
    "notifications",
    "alerts",
})


class UnifiedDBWrapper:
    def __init__(self) -> None:
        self.use_pg = bool(DATABASE_URL and psycopg2 is not None)
        self.conn = None
        try:
            if self.use_pg:
                pg_url = DATABASE_URL
                if pg_url.startswith("postgres://"):
                    pg_url = "postgresql://" + pg_url[len("postgres://"):]
                if "sslmode=" not in pg_url and "localhost" not in pg_url and "127.0.0.1" not in pg_url:
                    sep = "&" if "?" in pg_url else "?"
                    pg_url = f"{pg_url}{sep}sslmode=require"
                self.conn = psycopg2.connect(
                    pg_url, cursor_factory=RealDictCursor)
                self.conn.autocommit = False
            else:
                self.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
                self.conn.row_factory = sqlite3.Row
        except Exception:
            if self.conn is not None:
                try:
                    self.conn.close()
                except Exception:
                    pass
                self.conn = None
            raise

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
                cur._inserted_id = row["id"] if row and "id" in row else None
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
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def __enter__(self) -> "UnifiedDBWrapper":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.conn is not None:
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
    if table not in _ALLOWED_PRAGMA_TABLES:
        return False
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
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tg_id_unique ON users (tg_id) WHERE tg_id IS NOT NULL")
        except Exception as exc:
            logger.warning(
                "No se pudo crear índice único en users.tg_id: %s", exc)


def init_db(force: bool = False) -> None:
    global _DB_INITIALIZED
    with _INIT_DB_LOCK:
        if _DB_INITIALIZED and not force:
            return
        with get_conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    tg_id BIGINT PRIMARY KEY,
                    manual_uid TEXT DEFAULT '',
                    tg_username TEXT DEFAULT '',
                    tiktok_handle TEXT UNIQUE,
                    tiktok_official_id TEXT DEFAULT '',
                    account_type TEXT DEFAULT 'persona',
                    role TEXT DEFAULT 'gratis',
                    vip_active INTEGER DEFAULT 0,
                    agency_name TEXT DEFAULT 'Comunidad CW',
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
                    updated_at BIGINT DEFAULT 0
                )
                """
            )
            _ensure_pg_users_tg_id(conn)
            for col_name, col_sql in [
                ("manual_uid", "ALTER TABLE users ADD COLUMN manual_uid TEXT DEFAULT ''"),
                ("tg_username", "ALTER TABLE users ADD COLUMN tg_username TEXT DEFAULT ''"),
                ("tiktok_handle", "ALTER TABLE users ADD COLUMN tiktok_handle TEXT"),
                ("tiktok_official_id",
                 "ALTER TABLE users ADD COLUMN tiktok_official_id TEXT DEFAULT ''"),
                ("account_type", "ALTER TABLE users ADD COLUMN account_type TEXT DEFAULT 'persona'"),
                ("role", "ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'gratis'"),
                ("vip_active", "ALTER TABLE users ADD COLUMN vip_active INTEGER DEFAULT 0"),
                ("agency_name", "ALTER TABLE users ADD COLUMN agency_name TEXT DEFAULT 'Comunidad CW'"),
                ("group_image", "ALTER TABLE users ADD COLUMN group_image TEXT DEFAULT ''"),
                ("custom_avatar",
                 "ALTER TABLE users ADD COLUMN custom_avatar TEXT DEFAULT ''"),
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
            if conn.execute("SELECT COUNT(*) AS c FROM promo_assets").fetchone()["c"] == 0:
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
                CREATE TABLE IF NOT EXISTS mon_config (
                    id INTEGER PRIMARY KEY,
                    adsgram_enabled INTEGER DEFAULT 0,
                    adsgram_block_id TEXT DEFAULT '66186',
                    adgram_url TEXT DEFAULT '',
                    other_monet_url TEXT DEFAULT '',
                    promo_catalog_title TEXT DEFAULT 'Ofertas Destacadas Estilo Catálogo',
                    promo_catalog_items TEXT DEFAULT 'Audífonos TWS • Lámpara LED • Soporte Celular • Cupón ML',
                    video_ad_url TEXT DEFAULT '',
                    active_theme TEXT DEFAULT 'navidad',
                    theme_mode TEXT DEFAULT 'auto',
                    updated_at BIGINT DEFAULT 0
                )
                """
            )
            for m_col, m_sql in [
                ("adsgram_enabled",
                 f"ALTER TABLE mon_config ADD COLUMN adsgram_enabled INTEGER DEFAULT {1 if ADSGRAM_ENABLED else 0}"),
                ("adsgram_block_id",
                 f"ALTER TABLE mon_config ADD COLUMN adsgram_block_id TEXT DEFAULT '{ADSGRAM_BLOCK_ID}'"),
                ("other_monet_url",
                 "ALTER TABLE mon_config ADD COLUMN other_monet_url TEXT DEFAULT ''"),
                ("active_theme",
                 "ALTER TABLE mon_config ADD COLUMN active_theme TEXT DEFAULT 'navidad'"),
                ("theme_mode",
                 "ALTER TABLE mon_config ADD COLUMN theme_mode TEXT DEFAULT 'auto'"),
            ]:
                if not _column_exists(conn, "mon_config", m_col):
                    conn.execute(m_sql)
            if conn.execute("SELECT COUNT(*) AS c FROM mon_config WHERE id = 1").fetchone()["c"] == 0:
                conn.execute(
                    """
                    INSERT INTO mon_config (id, adsgram_enabled, adsgram_block_id, adgram_url, other_monet_url, promo_catalog_title, promo_catalog_items, video_ad_url, active_theme, theme_mode, updated_at)
                    VALUES (1, ?, ?, '', '', 'Ofertas Destacadas Estilo Catálogo', 'Audífonos TWS • Lámpara LED • Soporte Celular • Cupón ML', '', 'navidad', 'auto', ?)
                    """,
                    (1 if ADSGRAM_ENABLED else 0,
                     ADSGRAM_BLOCK_ID, int(time.time())),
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
                    proof_url TEXT DEFAULT '',
                    proof_status TEXT DEFAULT 'none',
                    expires_at BIGINT DEFAULT 0,
                    status TEXT DEFAULT 'pending',
                    created_at BIGINT
                )
                """
            )
            for n_col, n_sql in [
                ("target_tg_id", "ALTER TABLE notifications ADD COLUMN target_tg_id BIGINT DEFAULT 0"),
                ("actor_tg_id", "ALTER TABLE notifications ADD COLUMN actor_tg_id BIGINT DEFAULT 0"),
                ("reward_lc", "ALTER TABLE notifications ADD COLUMN reward_lc INTEGER DEFAULT 0"),
                ("proof_url", "ALTER TABLE notifications ADD COLUMN proof_url TEXT DEFAULT ''"),
                ("proof_status", "ALTER TABLE notifications ADD COLUMN proof_status TEXT DEFAULT 'none'"),
                ("expires_at", "ALTER TABLE notifications ADD COLUMN expires_at BIGINT DEFAULT 0"),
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
            conn.commit()
        _DB_INITIALIZED = True

# ==============================================================================
# PARTE 2/3  — BLOQUES 3, 4,
# ==============================================================================


flask_app = Flask(__name__)

_WEB_SERVER_LOCK = threading.Lock()
_WEB_SERVER_STARTED = False
WEBAPP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp")


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if row is None:
        return default
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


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


def _insert_notification_dedup(
    conn: UnifiedDBWrapper,
    target_tg_id: int,
    actor_tg_id: int,
    text: str,
    notif_type: str,
    reward_lc: int,
    now: int,
    window_sec: int = 45,
    proof_url: str = "",
    proof_status: str = "none",
    expires_at: Optional[int] = None,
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
        return int(existing["id"]), True
    exp_ts = expires_at if expires_at is not None else (
        now + AUTO_APPROVE_SECONDS)
    cur = conn.execute(
        """
        INSERT INTO notifications (
            target_tg_id, actor_tg_id, text, notif_type, reward_lc,
            proof_url, proof_status, expires_at, status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (
            target_tg_id,
            actor_tg_id,
            text,
            notif_type,
            reward_lc,
            proof_url or "",
            proof_status or "none",
            exp_ts,
            now,
        ),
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
        t.join(timeout=10)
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
    admin_ids = [int(r["tg_id"]) for r in admins]
    if not admin_ids:
        return OWNER_TELEGRAM_ID
    cycle_len = 2 + len(admin_ids)
    total_count = int(conn.execute(
        "SELECT COUNT(*) AS c FROM users").fetchone()["c"] or 0)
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
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not row:
            ref_val = referrer_id if (
                referrer_id and referrer_id != tg_id) else _pick_no_referrer_assignee(conn, owner_flag)
            conn.execute(
                """
                INSERT INTO users (
                    tg_id, tg_username, role, vip_active, agency_name, referred_by, hour_window_start, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tg_id, tg_username or "", default_role,
                 default_vip, default_agency, ref_val, now, now),
            )
            log_activity(
                conn, tg_id, tg_username or f"ID:{tg_id}", "registro", "Nuevo ingreso registrado en sistema", 0, now)
            total_u = conn.execute(
                "SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            _check_1000_milestone(conn, int(total_u), now)
            conn.commit()
            row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        else:
            updates = []
            params: List[Any] = []
            if owner_flag and row["role"] != "dueno":
                updates.append("role = 'dueno'")
            if tg_username and row["tg_username"] != tg_username:
                updates.append("tg_username = ?")
                params.append(tg_username)
            if referrer_id and not row["referred_by"] and referrer_id != tg_id:
                updates.append("referred_by = ?")
                params.append(referrer_id)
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
        nid = int(notif["id"])
        upd = conn.execute(
            "UPDATE notifications SET status = 'accepted' WHERE id = ? AND status = 'pending'",
            (nid,),
        )
        if getattr(upd, "rowcount", 1) == 0:
            continue
        actor_id = int(notif["actor_tg_id"] or 0)
        reward = int(notif["reward_lc"] or 0)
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
            log_activity(conn, actor_id, f"ID:{actor_id}", "autoaprobacion_24h",
                         f"Autoaprobada tras 24h: {notif['text']}", reward, now)


def _apply_referral_commission_split(conn: UnifiedDBWrapper, actor_id: int, earned_lc: int, now: int) -> None:
    if earned_lc <= 0:
        return
    actor = conn.execute(
        "SELECT referred_by FROM users WHERE tg_id = ?", (actor_id,)).fetchone()
    if not actor or not actor["referred_by"]:
        return
    ref_owner_id = int(actor["referred_by"])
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
        mode = (ref_owner["split_mode"] or "rendimiento").lower()
        refs = conn.execute(
            f"SELECT tg_id, daily_done FROM users WHERE referred_by = ? AND {sql_not_banned(conn)}",
            (ref_owner_id,),
        ).fetchall()
        active_refs = [r for r in refs if int(r["daily_done"] or 0) > 0]
        if not active_refs:
            return

        if mode == "igual":
            base_share = members_pool // len(active_refs)
            remainder = members_pool % len(active_refs)
            for idx, r in enumerate(active_refs):
                share = base_share + (1 if idx < remainder else 0)
                if share > 0:
                    conn.execute(
                        "UPDATE users SET balance_ref = balance_ref + ? WHERE tg_id = ?", (share, int(r["tg_id"])))
        else:
            total_act = sum(int(r["daily_done"] or 0) for r in active_refs)
            if total_act <= 0:
                return
            distributed = 0
            for idx, r in enumerate(active_refs):
                weight = int(r["daily_done"] or 0)
                if idx == len(active_refs) - 1:
                    share = max(0, members_pool - distributed)
                else:
                    share = int(round(members_pool * (weight / total_act)))
                    distributed += share
                if share > 0:
                    conn.execute(
                        "UPDATE users SET balance_ref = balance_ref + ? WHERE tg_id = ?", (share, int(r["tg_id"])))


def get_active_adsgram_block_id(conn: Optional[UnifiedDBWrapper] = None) -> str:
    try:
        if conn is not None:
            row = conn.execute(
                "SELECT adsgram_block_id FROM mon_config WHERE id = 1").fetchone()
            if row and str(row["adsgram_block_id"] or "").strip():
                return str(row["adsgram_block_id"]).strip()
        with get_conn() as c:
            row = c.execute(
                "SELECT adsgram_block_id FROM mon_config WHERE id = 1").fetchone()
            if row and str(row["adsgram_block_id"] or "").strip():
                return str(row["adsgram_block_id"]).strip()
    except Exception:
        pass
    return ADSGRAM_BLOCK_ID


def is_adsgram_enabled(conn: Optional[UnifiedDBWrapper] = None) -> bool:
    try:
        row = None
        if conn is not None:
            row = conn.execute(
                "SELECT adsgram_enabled FROM mon_config WHERE id = 1").fetchone()
        else:
            with get_conn() as c:
                row = c.execute(
                    "SELECT adsgram_enabled FROM mon_config WHERE id = 1").fetchone()
        if row and row["adsgram_enabled"] is not None:
            return bool(int(row["adsgram_enabled"]))
    except Exception:
        pass
    return ADSGRAM_ENABLED


def credit_adsgram_reward(userid_raw: str, tx_id: str = "") -> Tuple[bool, str, int]:
    clean_uid = re.sub(r"[^0-9]", "", str(userid_raw or "").strip())
    if not clean_uid:
        return False, "Parámetro userid inválido o vacío.", 0
    tg_id = int(clean_uid)
    user = ensure_user(tg_id)
    now = int(time.time())
    reward = int(ADSGRAM_REWARD_LC)

    with get_conn() as conn:
        block_id = get_active_adsgram_block_id(conn)
        clean_tx = re.sub(r"[^A-Za-z0-9_-]", "", tx_id)[:48]
        dedup_key = f"adsgram_tx_{clean_tx}" if clean_tx else f"adsgram_req_{uuid.uuid4().hex[:12]}"
        if clean_tx and conn.execute(
            "SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?",
            (tg_id, dedup_key),
        ).fetchone():
            return True, f"Recompensa ya acreditada para tx {clean_tx} (+{reward} LC).", 0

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
        log_activity(conn, tg_id, handle, "adsgram_reward",
                     f"Anuncio Adsgram (Block {block_id}) completado (+{reward} LC)", reward, now)
        conn.execute(
            """
            INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
            VALUES (?, ?, ?, 'adsgram_reward', ?, 'accepted', ?)
            """,
            (tg_id, tg_id,
             f"🎬 +{reward} LC acreditados por ver anuncio Adsgram (Block {block_id})", reward, now),
        )
        conn.commit()
    return True, f"+{reward} LC acreditados correctamente por Adsgram.", reward


@flask_app.route("/api/no-tg/create", methods=["POST"])
def web_create_no_telegram_user():
    init_db()
    data = request.get_json(silent=True) or {}
    raw_op = data.get("operator_tg_id")
    try:
        if raw_op is not None and str(raw_op).strip().isdigit():
            operator_id = int(str(raw_op).strip())
        else:
            actor = resolve_request_actor_id(data)
            operator_id = int(actor) if actor is not None and str(
                actor).strip().isdigit() else 0
    except (ValueError, TypeError):
        operator_id = 0
    op = ensure_user(operator_id)
    if not is_owner_or_admin(op):
        return jsonify({"ok": False, "error": "Solo el dueño o admin puede generar códigos Sin Telegram."}), 403

    tiktok_uid_raw = clean_tiktok_official_id(
        str(data.get("tiktok_user_id") or ""))
    display_name = str(data.get("display_name")
                       or "").strip() or "Invitado TikTok"
    account_type = str(data.get("account_type") or "persona").strip().lower()
    if account_type not in VALID_ACCOUNT_TYPES:
        account_type = "persona"
    if not tiktok_uid_raw:
        return jsonify({"ok": False, "error": "Ingresa el ID de usuario de TikTok."}), 400

    digits_only = re.sub(r"\D", "", tiktok_uid_raw)
    if digits_only:
        synthetic_id = int(digits_only[-12:])
    else:
        digest_int = int(hashlib.sha256(
            tiktok_uid_raw.encode("utf-8")).hexdigest(), 16)
        synthetic_id = (digest_int % 899999999) + 100000000
    if synthetic_id == OWNER_TELEGRAM_ID:
        synthetic_id += 77

    manual_uid = f"web_{re.sub(r'[^a-zA-Z0-9_]', '', tiktok_uid_raw.lstrip('@')).lower()[:16] or 'user'}_{uuid.uuid4().hex[:6]}"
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
                SET manual_uid = CASE WHEN COALESCE(manual_uid, '') = '' THEN ? ELSE manual_uid END,
                    no_telegram = 1, access_code = ?, tiktok_official_id = ?, account_type = ?,
                    agency_name = ?, updated_at = ?
                WHERE tg_id = ?
                """,
                (manual_uid, code, tiktok_uid_raw,
                 account_type, display_name, now, synthetic_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO users (
                    tg_id, manual_uid, tg_username, tiktok_handle, tiktok_official_id, account_type,
                    role, vip_active, agency_name, no_telegram, access_code, hour_window_start, updated_at
                ) VALUES (?, ?, '', ?, ?, ?, 'gratis', 0, ?, 1, ?, ?, ?)
                """,
                (synthetic_id, manual_uid, handle_norm, tiktok_uid_raw,
                 account_type, display_name, code, now, now),
            )
        log_activity(conn, synthetic_id, handle_norm,
                     "acceso_sin_tg", f"Código generado ({code})", 0, now)
        conn.commit()

    sep = "&" if "?" in WEBAPP_URL else "?"
    direct_link = f"{WEBAPP_URL}{sep}uid={synthetic_id}&muid={manual_uid}&code={code}&notg=1"
    return jsonify({
        "ok": True,
        "synthetic_id": synthetic_id,
        "manual_uid": manual_uid,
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


@flask_app.route("/api/state/<int:tg_id>")
def web_state(tg_id: int):
    init_db()
    user = ensure_user(tg_id)
    now = int(time.time())
    with get_conn() as conn:
        process_24h_auto_approvals(conn, now)
        total_users = conn.execute(
            "SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        vip_users = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE vip_active = 1 OR role = 'vip'").fetchone()["c"]
        no_tg_users = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE no_telegram = 1").fetchone()["c"]
        agencies_count = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE account_type IN ('agencia', 'comunidad', 'familia')").fetchone()["c"]
        total_uploads_count = conn.execute(
            "SELECT COUNT(*) AS c FROM uploads").fetchone()["c"]
        sales_channel_count = conn.execute(
            "SELECT COUNT(*) AS c FROM uploads WHERE kind IN ('ventas', 'cupon', 'producto')").fetchone()["c"]
        general_channel_count = conn.execute(
            "SELECT COUNT(*) AS c FROM uploads WHERE kind NOT IN ('ventas', 'cupon', 'producto')").fetchone()["c"]
        alerts_count = conn.execute(
            "SELECT COUNT(*) AS c FROM alerts").fetchone()["c"]
        sum_main = conn.execute(
            "SELECT COALESCE(SUM(balance_main), 0) AS s FROM users").fetchone()["s"]
        sum_ref = conn.execute(
            "SELECT COALESCE(SUM(balance_ref), 0) AS s FROM users").fetchone()["s"]
        sum_ads = conn.execute(
            "SELECT COALESCE(SUM(balance_ads), 0) AS s FROM users").fetchone()["s"]

        my_referrals = [dict(r) for r in conn.execute(
            "SELECT tg_id, tiktok_handle, account_type, agency_name, daily_done, balance_main, balance_ref FROM users WHERE referred_by = ?",
            (tg_id,),
        ).fetchall()]
        ref_messages = [dict(r) for r in conn.execute(
            "SELECT * FROM referral_messages WHERE sender_tg_id = ? OR target_tg_id = ? OR target_tg_id = 0 ORDER BY id DESC LIMIT 15",
            (tg_id, tg_id),
        ).fetchall()]
        vip_chat = [dict(r) for r in conn.execute(
            "SELECT * FROM vip_chat_messages ORDER BY id DESC LIMIT 20").fetchall()]
        mon_row = conn.execute(
            "SELECT * FROM mon_config WHERE id = 1").fetchone()

        if is_owner(tg_id):
            notifs = [dict(r) for r in conn.execute(
                "SELECT * FROM notifications WHERE status = 'pending' ORDER BY id DESC LIMIT 30").fetchall()]
        else:
            notifs = [dict(r) for r in conn.execute(
                "SELECT * FROM notifications WHERE status = 'pending' AND target_tg_id = ? ORDER BY id DESC LIMIT 30",
                (tg_id,),
            ).fetchall()]

        raw_carousel_uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads WHERE tg_id != ? ORDER BY id DESC LIMIT 45",
            (tg_id,),
        ).fetchall()]
        carousel_uploads = [
            u for u in raw_carousel_uploads if not _is_own_upload(user, u)][:30]
        all_uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads ORDER BY id DESC LIMIT 35").fetchall()]
        raw_active_lives = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads WHERE kind = 'live' AND expires_at > ? AND tg_id != ? ORDER BY id DESC LIMIT 20",
            (now, tg_id),
        ).fetchall()]
        active_lives = [
            lv for lv in raw_active_lives if not _is_own_upload(user, lv)][:10]
        promo_row = conn.execute(
            "SELECT * FROM promo_assets ORDER BY id DESC LIMIT 1").fetchone()
        sales_uploads_count = conn.execute(
            "SELECT COUNT(*) AS c FROM uploads WHERE tg_id = ? AND kind IN ('ventas', 'cupon', 'producto')",
            (tg_id,),
        ).fetchone()["c"]
        recent_logs = [dict(r) for r in conn.execute(
            "SELECT * FROM activity_logs ORDER BY id DESC LIMIT 30").fetchall()]
        all_users = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tg_id, manual_uid, tg_username, tiktok_handle, tiktok_official_id, account_type,
                       role, vip_active, agency_name, group_image, custom_avatar,
                       balance_main, balance_ref, balance_ads, daily_done,
                       reports_against, disapprovals_count, capture_required_left,
                       is_banned, no_telegram, access_code, updated_at
                FROM users ORDER BY updated_at DESC LIMIT 60
                """
            ).fetchall()
        ]
        ads_enabled = is_adsgram_enabled(conn)

    user_dict = dict(user)
    user_dict["is_owner"] = is_owner(tg_id)
    user_dict["is_admin"] = is_owner_or_admin(user)
    user_dict["has_vip"] = has_vip_active(user)
    user_dict["avatar_url"] = resolve_user_avatar_url(user)
    agency_val = str(_row_get(user, "agency_name", "") or "").strip()
    official_id_val = str(
        _row_get(user, "tiktok_official_id", "") or "").strip()
    user_dict["tiktok_display_name"] = agency_val
    onboarding_completed = bool(official_id_val)
    mon_dict = dict(mon_row) if mon_row else {}
    active_block_id = str(mon_dict.get("adsgram_block_id")
                          or ADSGRAM_BLOCK_ID).strip() or ADSGRAM_BLOCK_ID

    main_lc = int(_row_get(user, "balance_main", 0) or 0)
    ads_lc = int(_row_get(user, "balance_ads", 0) or 0)
    ref_lc = int(_row_get(user, "balance_ref", 0) or 0)

    free_pct = COMMISSION_FREE_RATE * 100.0
    vip_pct = COMMISSION_VIP_RATE * 100.0

    return jsonify(
        {
            "ok": True,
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
            "theme": {
                "active": mon_dict.get("active_theme") or "navidad",
                "mode": mon_dict.get("theme_mode") or "auto",
                "available": list(ALLOWED_THEMES),
            },
            "adsgram": {
                "enabled": ads_enabled,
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
                "vip_commission_pct": vip_pct,
                "lordcoin_packs": LORDCOIN_PACKS,
            },
            "economy": {
                "total_main_lc": int(sum_main),
                "total_ref_lc": int(sum_ref),
                "total_ads_lc": int(sum_ads),
                "circulating_lc": int(sum_main) + int(sum_ref) + int(sum_ads),
                "vip_free_goal_lc": VIP_FREE_GOAL_LC,
                "vip_purchase_bonus_lc": VIP_PURCHASE_BONUS_LC,
                "vip_commission_pct": vip_pct,
                "standard_commission_pct": free_pct,
                "referral_split_free": {"direct_pct": free_pct / 2.0, "pool_pct": free_pct / 2.0, "total_pct": free_pct},
                "referral_split_vip": {"direct_pct": vip_pct / 2.0, "pool_pct": vip_pct / 2.0, "total_pct": vip_pct},
                "cost_video_free_lc": COST_VIDEO_FREE_LC,
                "cost_video_vip_lc": COST_VIDEO_VIP_LC,
                "cost_follow_free_lc": COST_FOLLOW_FREE_LC,
                "cost_follow_vip_lc": COST_FOLLOW_VIP_LC,
                "cost_live_lc": COST_LIVE_LC,
                "cost_assign_agency_free_lc": COST_ASSIGN_AGENCY_FREE_LC,
                "cost_assign_agency_vip_lc": COST_ASSIGN_AGENCY_VIP_LC,
            },
            "referrals": {"list": my_referrals, "count": len(my_referrals), "messages": ref_messages, "split_mode": _row_get(user, "split_mode", "rendimiento") or "rendimiento"},
            "vip_chat": vip_chat,
            "monetization": mon_dict,
            "promo": dict(promo_row) if promo_row else {},
            "notifications": notifs,
            "uploads": carousel_uploads,
            "all_uploads": all_uploads,
            "active_lives": active_lives,
            "carousel_empty_reason": None if (carousel_uploads or active_lives) else "no_other_users_uploads",
            "recent_logs": recent_logs,
            "sales_uploads_count": sales_uploads_count,
            "users_directory": all_users,
            "channels": CHAT_IDS,
            "channel_urls": CHANNEL_URLS,
        }
    )


# ==============================================================================
# BLOQUE 4B — ENLACE WEB / ADSGRAM / FUNCIONES AUXILIARES DEL BOT
# ==============================================================================

@flask_app.route("/", methods=["GET", "HEAD"])
def web_index():
    init_db()
    index_path = os.path.join(WEBAPP_DIR, "index.html")
    if os.path.exists(index_path):
        return send_from_directory(WEBAPP_DIR, "index.html")
    return send_from_directory(".", "index.html")


@flask_app.route("/webapp/<path:filename>")
def web_assets(filename: str):
    return send_from_directory(WEBAPP_DIR, filename)


@flask_app.route("/favicon.ico")
def web_favicon():
    logo_path = os.path.join(WEBAPP_DIR, "logo.png")
    if os.path.exists(logo_path):
        return send_from_directory(WEBAPP_DIR, "logo.png")
    if os.path.exists("logo.png"):
        return send_from_directory(".", "logo.png")
    return ("", 204)


@flask_app.route("/health")
def web_health():
    init_db()
    return jsonify({"ok": True, "service": "ComunidadWampiraCW", "adsgram_enabled": is_adsgram_enabled()})


@flask_app.route("/reward", methods=["GET", "POST"])
def web_adsgram_reward():
    init_db()
    payload = request.get_json(silent=True) or {}
    userid = (
        request.args.get("userid")
        or request.args.get("userId")
        or payload.get("userid")
        or payload.get("userId")
        or ""
    )
    tx_id = (
        request.args.get("tx")
        or request.args.get("transaction_id")
        or payload.get("tx")
        or payload.get("transaction_id")
        or ""
    )
    ok, msg, credited = credit_adsgram_reward(str(userid), str(tx_id))
    status_code = 200 if ok else 400
    return jsonify({"ok": ok, "message": msg, "credited_lc": credited}), status_code


def build_webapp_keyboard(tg_id: int, handle: str = "") -> InlineKeyboardMarkup:
    sep = "&" if "?" in WEBAPP_URL else "?"
    url = f"{WEBAPP_URL}{sep}uid={int(tg_id)}"
    if handle:
        url += f"&handle={handle.lstrip('@')}"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Abrir Comunidad Wampira CW",
                              web_app=WebAppInfo(url=url))],
        [InlineKeyboardButton("✅ Verificar canales",
                              callback_data="verify_joins")],
    ])


def bind_tiktok_handle(tg_id: int, handle: str, official_id: str = "") -> Tuple[bool, str]:
    norm_handle = normalize_tiktok_handle(handle)
    if not norm_handle:
        return False, "El usuario de TikTok no es válido."
    clean_official = clean_tiktok_official_id(official_id or norm_handle)
    now = int(time.time())
    ensure_user(tg_id)
    with get_conn() as conn:
        owner_row = conn.execute(
            "SELECT tg_id FROM users WHERE tiktok_handle = ? AND tg_id != ?",
            (norm_handle, tg_id),
        ).fetchone()
        if owner_row:
            return False, f"{norm_handle} ya está vinculado a otra cuenta."
        conn.execute(
            """
            UPDATE users
            SET tiktok_handle = ?, tiktok_official_id = ?, updated_at = ?
            WHERE tg_id = ?
            """,
            (norm_handle, clean_official, now, tg_id),
        )
        log_activity(conn, tg_id, norm_handle, "vincular_tiktok",
                     f"Vinculado {norm_handle}", 0, now)
        conn.commit()
    return True, f"Cuenta vinculada: {norm_handle}"


def export_database_json() -> str:
    init_db()
    tables = [
        "users", "completed_tasks", "uploads", "activity_logs",
        "promo_assets", "mon_config", "referral_messages",
        "vip_chat_messages", "admin_requests", "notifications", "alerts",
    ]
    payload: Dict[str, Any] = {"exported_at": int(time.time()), "tables": {}}
    with get_conn() as conn:
        for tbl in tables:
            if tbl not in _ALLOWED_PRAGMA_TABLES:
                continue
            rows = conn.execute(f"SELECT * FROM {tbl}").fetchall()
            payload["tables"][tbl] = [dict(r) for r in rows]
    return json.dumps(payload, ensure_ascii=False, default=str)


def restore_database_json(raw_json: str) -> Tuple[bool, str]:
    try:
        data = json.loads(raw_json)
    except Exception as exc:
        return False, f"JSON inválido: {exc}"
    tables = data.get("tables") if isinstance(data, dict) else None
    if not isinstance(tables, dict):
        return False, "Formato de respaldo sin clave 'tables'."
    init_db()
    restored_rows = 0
    now = int(time.time())
    with get_conn() as conn:
        for u in tables.get("users") or []:
            if not isinstance(u, dict):
                continue
            try:
                tg_id = int(u.get("tg_id") or 0)
            except (ValueError, TypeError):
                continue
            if not tg_id:
                continue
            handle = u.get("tiktok_handle") or None
            existing = conn.execute(
                "SELECT tg_id FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE users
                    SET manual_uid = ?, tg_username = ?, tiktok_official_id = ?, account_type = ?,
                        role = ?, vip_active = ?, agency_name = ?, balance_main = ?,
                        balance_ref = ?, balance_ads = ?, daily_done = ?, is_banned = ?, updated_at = ?
                    WHERE tg_id = ?
                    """,
                    (
                        u.get("manual_uid", ""), u.get("tg_username", ""),
                        u.get("tiktok_official_id", ""), u.get(
                            "account_type", "persona"),
                        u.get("role", "gratis"), int(u.get("vip_active") or 0),
                        u.get("agency_name", "Comunidad CW"), int(
                            u.get("balance_main") or 0),
                        int(u.get("balance_ref") or 0), int(
                            u.get("balance_ads") or 0),
                        int(u.get("daily_done") or 0), int(
                            u.get("is_banned") or 0),
                        now, tg_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO users (
                        tg_id, manual_uid, tg_username, tiktok_handle, tiktok_official_id,
                        account_type, role, vip_active, agency_name, balance_main,
                        balance_ref, balance_ads, daily_done, is_banned, hour_window_start, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tg_id, u.get("manual_uid", ""), u.get(
                            "tg_username", ""),
                        handle, u.get("tiktok_official_id", ""),
                        u.get("account_type", "persona"), u.get(
                            "role", "gratis"),
                        int(u.get("vip_active") or 0), u.get(
                            "agency_name", "Comunidad CW"),
                        int(u.get("balance_main") or 0), int(
                            u.get("balance_ref") or 0),
                        int(u.get("balance_ads") or 0), int(
                            u.get("daily_done") or 0),
                        int(u.get("is_banned") or 0), now, now,
                    ),
                )
            restored_rows += 1
        conn.commit()
    return True, f"Respaldo restaurado ({restored_rows} usuarios procesados)."


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    uid = update.effective_user.id
    ref_id = 0
    if context.args:
        raw_ref = re.sub(r"\D", "", context.args[0])
        if raw_ref.isdigit():
            ref_id = int(raw_ref)
    user = ensure_user(
        uid, update.effective_user.username or "", referrer_id=ref_id)
    if _row_get(user, "is_banned", 0) and not is_owner(uid):
        return
    handle = _row_get(user, "tiktok_handle", "") or ""
    await update.message.reply_text(
        "🦇 Bienvenido a <b>Comunidad Wampira CW</b>.\n"
        "Verifica los canales obligatorios o abre la Mini Web App:",
        parse_mode=ParseMode.HTML,
        reply_markup=build_webapp_keyboard(uid, handle),
    )


async def on_verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()
    uid = query.from_user.id
    missing: List[str] = []
    for label, chat_id, _desc in REQUIRED_VERIFY_CHATS:
        try:
            member = await context.bot.get_chat_member(chat_id=chat_id, user_id=uid)
            if member.status in ("left", "kicked"):
                missing.append(label)
        except Exception:
            missing.append(label)
    if missing:
        await query.message.reply_text(
            "⚠️ Aún te falta unirte a: " + ", ".join(missing),
        )
        return
    await query.message.reply_text(
        "✅ Verificación completa. Ya puedes usar la Mini Web App:",
        reply_markup=build_webapp_keyboard(uid),
    )


def start_web_server_thread() -> None:
    global _WEB_SERVER_STARTED
    if _WEB_SERVER_STARTED:
        return
    with _WEB_SERVER_LOCK:
        if _WEB_SERVER_STARTED:
            return
        port = _env_int("PORT", 10000)

        def _run_flask() -> None:
            flask_app.run(host="0.0.0.0", port=port,
                          debug=False, use_reloader=False)

        threading.Thread(target=_run_flask, daemon=True).start()
        _WEB_SERVER_STARTED = True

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
    if user["is_banned"] and not is_owner(uid):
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

        win_start = int(user["hour_window_start"] or now)
        lc_hour = int(user["lc_last_hour"] or 0)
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
        log_activity(conn, uid, user["tiktok_handle"] or f"ID:{uid}",
                     "comando_tarea", f"Tarea {task_id}", reward_lc, now)
        conn.commit()

    await update.message.reply_text(f"✅ Tarea acreditada: <b>+{reward_lc} LC</b>.", parse_mode=ParseMode.HTML)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    row = ensure_user(update.effective_user.id,
                      update.effective_user.username or "")
    vip_label = "VIP ACTIVO" if has_vip_active(row) else "SIN VIP"
    main_lc = int(row["balance_main"] or 0)
    ads_lc = int(row["balance_ads"] or 0)
    ref_lc = int(row["balance_ref"] or 0)
    base_msg = (
        f"📊 <b>Estadísticas — Comunidad Wampira CW</b>\n"
        f"• Tipo: <b>{(row['account_type'] or 'persona').upper()}</b> ({row['agency_name'] or 'Comunidad CW'})\n"
        f"• ID oficial: <code>{row['tiktok_official_id'] or row['tiktok_handle'] or 'No vinculado'}</code>\n"
        f"• Rol: <b>{row['role'].upper()}</b> ({vip_label})\n"
        f"• Saldo: <b>{main_lc} LC</b>\n"
        f"• Acumulado: <b>{main_lc + ads_lc} LC</b>\n"
        f"• Saldo para referidos: <b>{ref_lc} LC</b>\n"
        f"• Tareas completadas hoy: <b>{row['daily_done']}</b>"
    )
    await update.message.reply_text(base_msg, parse_mode=ParseMode.HTML)


async def cmd_reportar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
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
    actor_id = update.effective_user.id

    with get_conn() as conn:
        target = conn.execute(
            "SELECT * FROM users WHERE tiktok_handle = ?", (handle,)).fetchone()
        if target:
            new_rep = int(target["reports_against"] or 0) + 1
            conn.execute(
                "UPDATE users SET reports_against = ? WHERE tg_id = ?", (new_rep, target["tg_id"]))
            if new_rep >= REPORT_ALERT_THRESHOLD:
                detail_txt = f"{handle} acumula {new_rep} reportes: {reason}"
                conn.execute(
                    "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'REPORTS_3PLUS', ?, ?)",
                    (target["tg_id"], detail_txt, now),
                )
                _insert_notification_dedup(
                    conn,
                    OWNER_TELEGRAM_ID,
                    actor_id,
                    f"🚨 Alerta de reportes: {detail_txt}",
                    "alert_reports",
                    0,
                    now,
                    window_sec=300,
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
    if user["is_banned"] and not is_owner(uid):
        return

    text = update.message.text.strip()
    current_handle = user["tiktok_handle"] if "tiktok_handle" in user.keys(
    ) else ""
    if text.startswith("@") and not current_handle:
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
    app.add_handler(CallbackQueryHandler(
        on_verify_callback, pattern="^verify_joins$"))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, on_text_message))

    ads_status = "ACTIVO" if is_adsgram_enabled() else "PAUSA/REVISION"
    logger.info(
        "Iniciando Comunidad Wampira CW (bot + servidor web + Adsgram %s [%s])...",
        ADSGRAM_BLOCK_ID,
        ads_status,
    )
    app.run_polling(drop_pending_updates=True,
                    allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

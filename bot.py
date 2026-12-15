# ==============================================================================
# BLOQUE 1: CONFIGURACIÓN, CREDENCIALES, CANALES, ENLACES Y SERVIDOR WEB
# ==============================================================================
import json
import logging
import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, jsonify, request, send_from_directory
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.constants import ParseMode
from telegram.error import TelegramError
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
DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "comunidad_wampira.db"))

BOT_TOKEN: str = (
    os.getenv("BOT_TOKEN")
    or os.getenv("TOKEN")
    or "6564290496:AAGzMIx9HCPov0KAaPrqfgqpRv51x_Q_JK0"
).strip()

WEBAPP_URL: str = os.getenv(
    "WEBAPP_URL", "https://bot-tiktok-8d3y.onrender.com"
).strip()

OWNER_TELEGRAM_ID: int = int(
    os.getenv("OWNER_TELEGRAM_ID", "890166032") or "890166032"
)

VIP_FREE_GOAL_LC: int = int(os.getenv("VIP_FREE_GOAL_LC", "500") or "500")
VIP_PURCHASE_BONUS_LC: int = int(
    os.getenv("VIP_PURCHASE_BONUS_LC", "300") or "300")

CHAT_IDS: Dict[str, int] = {
    "sales_shop_ml": -1004474995200,
    "general_feed": -1003468913370,
    "cotorreo_chat": -5060781672,
    "noticias": -1005996967004,
    "vip_group": -5473288922,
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

HOURLY_ALERT_THRESHOLD: int = 1000
REPORT_ALERT_THRESHOLD: int = 3


def is_owner(tg_id: int) -> bool:
    return int(tg_id) == OWNER_TELEGRAM_ID


def is_owner_or_admin(row: sqlite3.Row) -> bool:
    role = (row["role"] or "").lower()
    return role in ("admin", "dueno") or int(row["tg_id"]) == OWNER_TELEGRAM_ID


def has_vip_active(row: sqlite3.Row) -> bool:
    role = (row["role"] or "").lower()
    return bool(row["vip_active"]) or role in ("vip", "admin", "dueno")


# ==============================================================================
# BLOQUE 2: BASE DE DATOS SQLITE, REGISTRO, COMISIONES (10% / 25% VIP) Y RESPALDO
# ==============================================================================
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _column_exists(conn: sqlite3.Connection, table: str, col: str) -> bool:
    cols = [r[1]
            for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    return col in cols


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                tg_username TEXT DEFAULT '',
                tiktok_handle TEXT UNIQUE,
                tiktok_official_id TEXT DEFAULT '',
                account_type TEXT DEFAULT 'persona',
                role TEXT DEFAULT 'gratis',
                vip_active INTEGER DEFAULT 0,
                agency_name TEXT DEFAULT 'Agencia Nolik / CW',
                group_image TEXT DEFAULT '',
                custom_avatar TEXT DEFAULT '',
                referred_by INTEGER DEFAULT 0,
                split_mode TEXT DEFAULT 'rendimiento',
                balance_main INTEGER DEFAULT 0,
                balance_ref INTEGER DEFAULT 0,
                balance_ads INTEGER DEFAULT 0,
                daily_done INTEGER DEFAULT 0,
                reports_against INTEGER DEFAULT 0,
                lc_last_hour INTEGER DEFAULT 0,
                hour_window_start INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                updated_at INTEGER DEFAULT 0
            )
            """
        )
        for col_sql in [
            ("tiktok_official_id",
             "ALTER TABLE users ADD COLUMN tiktok_official_id TEXT DEFAULT ''"),
            ("account_type", "ALTER TABLE users ADD COLUMN account_type TEXT DEFAULT 'persona'"),
            ("vip_active", "ALTER TABLE users ADD COLUMN vip_active INTEGER DEFAULT 0"),
            ("agency_name", "ALTER TABLE users ADD COLUMN agency_name TEXT DEFAULT 'Agencia Nolik / CW'"),
            ("group_image", "ALTER TABLE users ADD COLUMN group_image TEXT DEFAULT ''"),
            ("custom_avatar", "ALTER TABLE users ADD COLUMN custom_avatar TEXT DEFAULT ''"),
            ("referred_by", "ALTER TABLE users ADD COLUMN referred_by INTEGER DEFAULT 0"),
            ("split_mode", "ALTER TABLE users ADD COLUMN split_mode TEXT DEFAULT 'rendimiento'"),
            ("balance_ads", "ALTER TABLE users ADD COLUMN balance_ads INTEGER DEFAULT 0"),
        ]:
            if not _column_exists(conn, "users", col_sql[0]):
                conn.execute(col_sql[1])

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS completed_tasks (
                tg_id INTEGER,
                task_id TEXT,
                completed_at INTEGER,
                PRIMARY KEY (tg_id, task_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER,
                tiktok_handle TEXT,
                kind TEXT,
                subtype TEXT,
                title TEXT DEFAULT '',
                description TEXT DEFAULT '',
                url TEXT,
                target_id TEXT,
                notes TEXT,
                expires_at INTEGER DEFAULT 0,
                vip_announced INTEGER DEFAULT 0,
                channel_sent INTEGER DEFAULT 0,
                created_at INTEGER
            )
            """
        )
        for up_col in [
            ("title", "ALTER TABLE uploads ADD COLUMN title TEXT DEFAULT ''"),
            ("description", "ALTER TABLE uploads ADD COLUMN description TEXT DEFAULT ''"),
            ("expires_at", "ALTER TABLE uploads ADD COLUMN expires_at INTEGER DEFAULT 0"),
            ("vip_announced",
             "ALTER TABLE uploads ADD COLUMN vip_announced INTEGER DEFAULT 0"),
        ]:
            if not _column_exists(conn, "uploads", up_col[0]):
                conn.execute(up_col[1])

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS promo_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT DEFAULT 'Promo Comunidad Wampira CW',
                media_type TEXT DEFAULT 'image',
                media_url TEXT DEFAULT 'avatar_lorcito.jpg',
                caption TEXT DEFAULT '',
                updated_at INTEGER DEFAULT 0
            )
            """
        )
        if conn.execute("SELECT COUNT(*) AS c FROM promo_assets").fetchone()["c"] == 0:
            conn.execute(
                """
                INSERT INTO promo_assets (title, media_type, media_url, caption, updated_at)
                VALUES (?, 'image', 'avatar_lorcito.jpg', ?, ?)
                """,
                (
                    "Promo Lorcito • Comunidad CW",
                    "Únete a Comunidad Wampira CW: avisos, amistad y amor, chismesito, memes y VIP (6 TikTok + 6 ML diarios, +300 LC al comprar VIP).",
                    int(time.time()),
                ),
            )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS mon_config (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                adgram_url TEXT DEFAULT '',
                other_monet_url TEXT DEFAULT '',
                promo_catalog_title TEXT DEFAULT 'Ofertas Destacadas Estilo Catálogo',
                promo_catalog_items TEXT DEFAULT 'Audífonos TWS • Lámpara LED • Soporte Celular • Cupón ML',
                video_ad_url TEXT DEFAULT '',
                updated_at INTEGER DEFAULT 0
            )
            """
        )
        if not _column_exists(conn, "mon_config", "other_monet_url"):
            conn.execute(
                "ALTER TABLE mon_config ADD COLUMN other_monet_url TEXT DEFAULT ''")
        if conn.execute("SELECT COUNT(*) AS c FROM mon_config WHERE id = 1").fetchone()["c"] == 0:
            conn.execute(
                """
                INSERT INTO mon_config (id, adgram_url, other_monet_url, promo_catalog_title, promo_catalog_items, video_ad_url, updated_at)
                VALUES (1, '', '', 'Ofertas Destacadas Estilo Catálogo', 'Audífonos TWS • Lámpara LED • Soporte Celular • Cupón ML', '', ?)
                """,
                (int(time.time()),),
            )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS referral_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_tg_id INTEGER,
                target_tg_id INTEGER DEFAULT 0,
                sender_label TEXT,
                message TEXT,
                created_at INTEGER
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS vip_chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_tg_id INTEGER,
                sender_label TEXT,
                message TEXT,
                created_at INTEGER
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_tg_id INTEGER,
                admin_tiktok TEXT,
                target_user TEXT,
                action_type TEXT,
                credits_delta INTEGER DEFAULT 0,
                reason TEXT,
                status TEXT DEFAULT 'pending',
                created_at INTEGER
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_tg_id INTEGER DEFAULT 0,
                actor_tg_id INTEGER DEFAULT 0,
                text TEXT,
                notif_type TEXT,
                reward_lc INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                created_at INTEGER
            )
            """
        )
        for n_col in [
            ("target_tg_id", "ALTER TABLE notifications ADD COLUMN target_tg_id INTEGER DEFAULT 0"),
            ("actor_tg_id", "ALTER TABLE notifications ADD COLUMN actor_tg_id INTEGER DEFAULT 0"),
            ("reward_lc", "ALTER TABLE notifications ADD COLUMN reward_lc INTEGER DEFAULT 0"),
        ]:
            if not _column_exists(conn, "notifications", n_col[0]):
                conn.execute(n_col[1])

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER,
                alert_type TEXT,
                detail TEXT,
                created_at INTEGER
            )
            """
        )
        conn.commit()


def normalize_tiktok_handle(raw_text: str) -> Optional[str]:
    cleaned = raw_text.strip()
    if not cleaned.startswith("@"):
        return None
    handle = "@" + re.sub(r"[^A-Za-z0-9._]", "", cleaned[1:]).lower()
    if len(handle) < 3 or len(handle) > 26:
        return None
    return handle


def clean_tiktok_official_id(raw_text: str) -> str:
    return re.sub(r"[^A-Za-z0-9@._-]", "", (raw_text or "").strip())


def _check_1000_milestone(conn: sqlite3.Connection, total_users: int, now: int) -> None:
    if total_users >= 1000:
        exists = conn.execute(
            "SELECT 1 FROM alerts WHERE alert_type = 'MILESTONE_1000'"
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'MILESTONE_1000', ?, ?)",
                (OWNER_TELEGRAM_ID,
                 f"¡Ya llegamos a {total_users} registrados en la comunidad y grupos!", now),
            )
            conn.execute(
                """
                INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
                VALUES (?, 0, ?, 'milestone_1000', 0, 'pending', ?)
                """,
                (
                    OWNER_TELEGRAM_ID,
                    f"🎉 ¡Ya llegamos a los 1,000 registrados ({total_users} usuarios) en la comunidad!",
                    now,
                ),
            )


def ensure_user(tg_id: int, tg_username: str = "", referrer_id: int = 0) -> sqlite3.Row:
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
                referrer_id and referrer_id != tg_id) else 0
            conn.execute(
                """
                INSERT INTO users (
                    tg_id, tg_username, role, vip_active, agency_name, referred_by, hour_window_start, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tg_id, tg_username or "", default_role,
                 default_vip, default_agency, ref_val, now, now),
            )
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
                    f"UPDATE users SET {', '.join(updates)} WHERE tg_id = ?",
                    params,
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM users WHERE tg_id = ?", (tg_id,)
                ).fetchone()
    return row


def _apply_referral_commission_split(conn: sqlite3.Connection, actor_id: int, earned_lc: int, now: int) -> None:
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

    rate = 0.25 if has_vip_active(ref_owner) else 0.10
    total_commission = max(1, round(earned_lc * rate))
    referrer_share = max(1, total_commission // 2)
    members_pool = max(0, total_commission - referrer_share)

    conn.execute(
        "UPDATE users SET balance_ref = balance_ref + ?, updated_at = ? WHERE tg_id = ?",
        (referrer_share, now, ref_owner_id),
    )

    if members_pool > 0:
        mode = (ref_owner["split_mode"] or "rendimiento")
        refs = conn.execute(
            "SELECT tg_id, daily_done FROM users WHERE referred_by = ? AND is_banned = 0",
            (ref_owner_id,),
        ).fetchall()
        if refs:
            if mode == "igual":
                per_member = max(1, members_pool // len(refs))
                for r in refs:
                    conn.execute(
                        "UPDATE users SET balance_ref = balance_ref + ? WHERE tg_id = ?",
                        (per_member, int(r["tg_id"])),
                    )
            else:
                total_act = sum(
                    max(1, int(r["daily_done"] or 0)) for r in refs)
                for r in refs:
                    weight = max(1, int(r["daily_done"] or 0))
                    share = max(1, round(members_pool * (weight / total_act)))
                    conn.execute(
                        "UPDATE users SET balance_ref = balance_ref + ? WHERE tg_id = ?",
                        (share, int(r["tg_id"])),
                    )


def bind_tiktok_handle(tg_id: int, handle: str, official_id: str = "") -> Tuple[bool, str]:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT tg_id FROM users WHERE tiktok_handle = ? AND tg_id != ?",
            (handle, tg_id),
        ).fetchone()
        if existing:
            return (
                False,
                f"El usuario {handle} ya está vinculado a otra cuenta de Telegram (1 cuenta por @usuario).",
            )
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
) -> Tuple[bool, str]:
    acc_type = account_type if account_type in (
        "persona", "agencia", "familia") else "persona"
    clean_id = clean_tiktok_official_id(tiktok_official_id)
    if not clean_id:
        return False, "Debes indicar tu ID o @usuario oficial de TikTok."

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

        clean_agency = (agency_name or "").strip() or (
            "Agencia Nolik / CW" if is_owner(tg_id) else (
                "Comunidad CW" if acc_type == "persona" else f"Mi {acc_type.capitalize()}"
            )
        )
        avatar_val = (image_url or "").strip() if acc_type == "persona" else ""
        group_img_val = (image_url or "").strip() if acc_type in (
            "agencia", "familia") else ""

        conn.execute(
            """
            UPDATE users
            SET account_type = ?,
                tiktok_official_id = ?,
                tiktok_handle = ?,
                agency_name = ?,
                custom_avatar = CASE WHEN ? != '' THEN ? ELSE custom_avatar END,
                group_image = CASE WHEN ? != '' THEN ? ELSE group_image END,
                updated_at = ?
            WHERE tg_id = ?
            """,
            (
                acc_type,
                clean_id,
                handle_norm,
                clean_agency,
                avatar_val,
                avatar_val,
                group_img_val,
                group_img_val,
                now,
                tg_id,
            ),
        )
        conn.commit()
    return True, f"Registro de {acc_type} guardado (ID oficial TikTok: {clean_id})."


def export_database_json() -> str:
    with get_conn() as conn:
        users = [dict(r) for r in conn.execute(
            "SELECT * FROM users").fetchall()]
        uploads = [dict(r) for r in conn.execute(
            "SELECT * FROM uploads").fetchall()]
        promos = [dict(r) for r in conn.execute(
            "SELECT * FROM promo_assets").fetchall()]
        reqs = [dict(r) for r in conn.execute(
            "SELECT * FROM admin_requests").fetchall()]
        notifs = [dict(r) for r in conn.execute(
            "SELECT * FROM notifications").fetchall()]
        alerts = [dict(r) for r in conn.execute(
            "SELECT * FROM alerts").fetchall()]
    return json.dumps(
        {
            "exported_at": int(time.time()),
            "users": users,
            "uploads": uploads,
            "promo_assets": promos,
            "admin_requests": reqs,
            "notifications": notifs,
            "alerts": alerts,
        },
        indent=2,
        ensure_ascii=False,
    )


def restore_database_json(raw_json: str) -> Tuple[bool, str]:
    try:
        payload = json.loads(raw_json)
        users = payload.get("users", [])
        uploads = payload.get("uploads", [])
        reqs = payload.get("admin_requests", [])
        notifs = payload.get("notifications", [])
        alerts = payload.get("alerts", [])
        if not all(isinstance(x, list) for x in (users, uploads, reqs, notifs, alerts)):
            return False, "Estructura JSON inválida para restaurar."
        with get_conn() as conn:
            conn.execute("DELETE FROM users")
            conn.execute("DELETE FROM uploads")
            conn.execute("DELETE FROM admin_requests")
            conn.execute("DELETE FROM notifications")
            conn.execute("DELETE FROM alerts")
            for u in users:
                conn.execute(
                    """
                    INSERT INTO users (
                        tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                        role, vip_active, agency_name, group_image, custom_avatar,
                        referred_by, split_mode, balance_main, balance_ref, balance_ads,
                        daily_done, reports_against, lc_last_hour, hour_window_start,
                        is_banned, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        str(u.get("group_image", "")),
                        str(u.get("custom_avatar", "")),
                        int(u.get("referred_by", 0)),
                        str(u.get("split_mode", "rendimiento")),
                        int(u.get("balance_main", 0)),
                        int(u.get("balance_ref", 0)),
                        int(u.get("balance_ads", 0)),
                        int(u.get("daily_done", 0)),
                        int(u.get("reports_against", 0)),
                        int(u.get("lc_last_hour", 0)),
                        int(u.get("hour_window_start", int(time.time()))),
                        int(u.get("is_banned", 0)),
                        int(u.get("updated_at", int(time.time()))),
                    ),
                )
            for up in uploads:
                conn.execute(
                    """
                    INSERT INTO uploads (
                        id, tg_id, tiktok_handle, kind, subtype, title, description,
                        url, target_id, notes, expires_at, vip_announced, channel_sent, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        up.get("id"),
                        int(up.get("tg_id", 0)),
                        str(up.get("tiktok_handle", "")),
                        str(up.get("kind", "videos")),
                        str(up.get("subtype", "")),
                        str(up.get("title", "")),
                        str(up.get("description", "")),
                        str(up.get("url", "")),
                        str(up.get("target_id", "")),
                        str(up.get("notes", "")),
                        int(up.get("expires_at", 0)),
                        int(up.get("vip_announced", 0)),
                        int(up.get("channel_sent", 0)),
                        int(up.get("created_at", int(time.time()))),
                    ),
                )
            for r in reqs:
                conn.execute(
                    """
                    INSERT INTO admin_requests (
                        id, admin_tg_id, admin_tiktok, target_user, action_type,
                        credits_delta, reason, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r.get("id"),
                        int(r.get("admin_tg_id", 0)),
                        str(r.get("admin_tiktok", "")),
                        str(r.get("target_user", "")),
                        str(r.get("action_type", "")),
                        int(r.get("credits_delta", 0)),
                        str(r.get("reason", "")),
                        str(r.get("status", "pending")),
                        int(r.get("created_at", int(time.time()))),
                    ),
                )
            for n in notifs:
                conn.execute(
                    """
                    INSERT INTO notifications (
                        id, target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        n.get("id"),
                        int(n.get("target_tg_id", 0)),
                        int(n.get("actor_tg_id", 0)),
                        str(n.get("text", "")),
                        str(n.get("notif_type", "general")),
                        int(n.get("reward_lc", 0)),
                        str(n.get("status", "pending")),
                        int(n.get("created_at", int(time.time()))),
                    ),
                )
            for a in alerts:
                conn.execute(
                    """
                    INSERT INTO alerts (id, tg_id, alert_type, detail, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        a.get("id"),
                        int(a.get("tg_id", 0)),
                        str(a.get("alert_type", "")),
                        str(a.get("detail", "")),
                        int(a.get("created_at", int(time.time()))),
                    ),
                )
            conn.commit()
        return True, f"Base de datos restaurada ({len(users)} usuarios)."
    except Exception as exc:
        logger.exception("Error al restaurar base de datos")
        return False, f"No se pudo restaurar el respaldo: {exc}"


# ==============================================================================
# BLOQUE 3: SERVIDOR FLASK INTEGRADO EN BOT.PY PARA INDEX.HTML Y API
# ==============================================================================
flask_app = Flask(__name__, static_folder=WEBAPP_DIR, static_url_path="")


def _find_static_file(filename: str) -> Optional[Tuple[str, str]]:
    clean = filename.lstrip("/")
    candidates = [
        (WEBAPP_DIR, clean),
        (os.path.join(WEBAPP_DIR, "assets"), os.path.basename(clean)),
        (BASE_DIR, clean),
        (os.path.join(BASE_DIR, "assets"), os.path.basename(clean)),
    ]
    for folder, rel_name in candidates:
        full_path = os.path.join(folder, rel_name)
        if os.path.isfile(full_path):
            return folder, rel_name
    return None


@flask_app.route("/")
def web_index():
    found = _find_static_file("index.html")
    if found:
        return send_from_directory(found[0], found[1])
    return jsonify({"ok": True, "message": "Comunidad Wampira CW activa"})


@flask_app.route("/<path:filename>")
def web_static(filename: str):
    found = _find_static_file(filename)
    if found:
        return send_from_directory(found[0], found[1])
    return jsonify({"ok": False, "error": "No encontrado"}), 404


@flask_app.route("/api/health")
def web_health():
    return jsonify(
        {
            "ok": True,
            "channels": CHAT_IDS,
            "owner_id": OWNER_TELEGRAM_ID,
            "vip_free_goal_lc": VIP_FREE_GOAL_LC,
            "vip_purchase_bonus_lc": VIP_PURCHASE_BONUS_LC,
        }
    )


@flask_app.route("/api/onboarding/save", methods=["POST"])
def web_onboarding_save():
    init_db()
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or OWNER_TELEGRAM_ID)
    ensure_user(tg_id)
    ok, msg = save_account_onboarding(
        tg_id=tg_id,
        account_type=str(data.get("account_type")
                         or "persona").strip().lower(),
        tiktok_official_id=str(data.get("tiktok_official_id") or "").strip(),
        tiktok_handle=str(data.get("tiktok_handle") or "").strip(),
        agency_name=str(data.get("agency_name") or "").strip(),
        image_url=str(data.get("image_url") or "").strip(),
    )
    if not ok:
        return jsonify({"ok": False, "error": msg}), 400
    return jsonify({"ok": True, "message": msg})


@flask_app.route("/api/profile/avatar", methods=["POST"])
def web_profile_avatar():
    init_db()
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or OWNER_TELEGRAM_ID)
    avatar_url = str(data.get("avatar_url") or "").strip()
    ensure_user(tg_id)
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET custom_avatar = ?, updated_at = ? WHERE tg_id = ?",
            (avatar_url, int(time.time()), tg_id),
        )
        conn.commit()
    return jsonify({"ok": True, "custom_avatar": avatar_url})


@flask_app.route("/api/promo/update", methods=["POST"])
def web_promo_update():
    init_db()
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "Promo Comunidad Wampira CW").strip()
    media_type = str(data.get("media_type") or "image").strip()
    media_url = str(data.get("media_url") or "avatar_lorcito.jpg").strip()
    caption = str(data.get("caption") or "").strip()
    now = int(time.time())
    with get_conn() as conn:
        conn.execute("DELETE FROM promo_assets")
        conn.execute(
            """
            INSERT INTO promo_assets (title, media_type, media_url, caption, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (title, media_type, media_url, caption, now),
        )
        conn.commit()
    return jsonify({"ok": True, "title": title, "media_type": media_type, "media_url": media_url, "caption": caption})


@flask_app.route("/api/monetization/save", methods=["POST"])
def web_monetization_save():
    init_db()
    data = request.get_json(silent=True) or {}
    # Comentario guía: aquí se guarda el enlace que arroje Adgram u otra plataforma de monetización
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
            SET adgram_url = ?, other_monet_url = ?, promo_catalog_title = ?,
                promo_catalog_items = ?, video_ad_url = ?, updated_at = ?
            WHERE id = 1
            """,
            (adgram_url, other_monet_url, promo_catalog_title,
             promo_catalog_items, video_ad_url, now),
        )
        conn.commit()
    return jsonify({"ok": True, "message": "Configuración de monetización guardada."})


@flask_app.route("/api/vip/chat/send", methods=["POST"])
def web_vip_chat_send():
    init_db()
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    message = str(data.get("message") or "").strip()
    if not tg_id or not message:
        return jsonify({"ok": False, "error": "Mensaje vacío"}), 400
    user = ensure_user(tg_id)
    if not has_vip_active(user) and not is_owner(tg_id):
        return jsonify({"ok": False, "error": "El chat VIP es exclusivo para miembros VIP y Dueño."}), 403
    now = int(time.time())
    label = user["tiktok_handle"] or f"ID:{tg_id}"
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO vip_chat_messages (sender_tg_id, sender_label, message, created_at) VALUES (?, ?, ?, ?)",
            (tg_id, label, message, now),
        )
        conn.commit()
    return jsonify({"ok": True, "message": "Mensaje enviado al chat VIP."})


@flask_app.route("/api/referrals/config", methods=["POST"])
def web_referrals_config():
    init_db()
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    split_mode = str(data.get("split_mode") or "rendimiento").strip()
    if split_mode not in ("rendimiento", "igual"):
        split_mode = "rendimiento"
    ensure_user(tg_id)
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET split_mode = ?, updated_at = ? WHERE tg_id = ?",
            (split_mode, int(time.time()), tg_id),
        )
        conn.commit()
    return jsonify({"ok": True, "split_mode": split_mode})


@flask_app.route("/api/referrals/message", methods=["POST"])
def web_referrals_message():
    init_db()
    data = request.get_json(silent=True) or {}
    sender_id = int(data.get("sender_tg_id") or 0)
    target_id = int(data.get("target_tg_id") or 0)
    message = str(data.get("message") or "").strip()
    if not sender_id or not message:
        return jsonify({"ok": False, "error": "Mensaje vacío"}), 400
    sender = ensure_user(sender_id)
    now = int(time.time())
    label = sender["tiktok_handle"] or f"ID:{sender_id}"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO referral_messages (sender_tg_id, target_tg_id, sender_label, message, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (sender_id, target_id, label, message, now),
        )
        conn.execute(
            """
            INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
            VALUES (?, ?, ?, 'ref_msg', 0, 'pending', ?)
            """,
            (target_id, sender_id, f"💬 Mensaje de {label}: {message}", now),
        )
        conn.commit()
    return jsonify({"ok": True, "message": "Mensaje enviado."})


@flask_app.route("/api/vip/claim-free", methods=["POST"])
def web_vip_claim_free():
    init_db()
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    if not tg_id:
        return jsonify({"ok": False, "error": "ID inválido"}), 400
    user = ensure_user(tg_id)
    total_lc = int(user["balance_main"] or 0) + int(user["balance_ads"] or 0)
    if total_lc < VIP_FREE_GOAL_LC:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"Necesitas juntar {VIP_FREE_GOAL_LC} LC (llevas {total_lc} LC) para canjear el VIP.",
                }
            ),
            400,
        )
    now = int(time.time())
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE users
            SET vip_active = 1,
                role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END,
                updated_at = ?
            WHERE tg_id = ?
            """,
            (now, tg_id),
        )
        conn.commit()
    return jsonify({"ok": True, "message": "¡Membresía VIP activada al alcanzar los 500 Lordcoins!"})


@flask_app.route("/api/state/<int:tg_id>")
def web_state(tg_id: int):
    init_db()
    user = ensure_user(tg_id)
    now = int(time.time())
    with get_conn() as conn:
        total_users = conn.execute(
            "SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        vip_users = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE vip_active = 1 OR role = 'vip'"
        ).fetchone()["c"]
        alerts_count = conn.execute(
            "SELECT COUNT(*) AS c FROM alerts").fetchone()["c"]
        sum_main = conn.execute(
            "SELECT COALESCE(SUM(balance_main), 0) AS s FROM users").fetchone()["s"]
        sum_ref = conn.execute(
            "SELECT COALESCE(SUM(balance_ref), 0) AS s FROM users").fetchone()["s"]
        sum_ads = conn.execute(
            "SELECT COALESCE(SUM(balance_ads), 0) AS s FROM users").fetchone()["s"]

        my_referrals = [
            dict(r)
            for r in conn.execute(
                "SELECT tg_id, tiktok_handle, account_type, agency_name, daily_done, balance_main, balance_ref FROM users WHERE referred_by = ?",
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
        vip_chat = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM vip_chat_messages ORDER BY id DESC LIMIT 20"
            ).fetchall()
        ]
        mon_row = conn.execute(
            "SELECT * FROM mon_config WHERE id = 1").fetchone()
        notifs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM notifications WHERE status = 'pending' ORDER BY id DESC LIMIT 30"
            ).fetchall()
        ]
        carousel_uploads = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM uploads WHERE tg_id != ? ORDER BY id DESC LIMIT 30",
                (tg_id,),
            ).fetchall()
        ]
        all_uploads = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM uploads ORDER BY id DESC LIMIT 30"
            ).fetchall()
        ]
        active_lives = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM uploads WHERE kind = 'live' AND expires_at > ? AND tg_id != ? ORDER BY id DESC LIMIT 10",
                (now, tg_id),
            ).fetchall()
        ]
        promo_row = conn.execute(
            "SELECT * FROM promo_assets ORDER BY id DESC LIMIT 1"
        ).fetchone()
        sales_uploads_count = conn.execute(
            "SELECT COUNT(*) AS c FROM uploads WHERE tg_id = ? AND kind IN ('ventas', 'cupon', 'producto')",
            (tg_id,),
        ).fetchone()["c"]
        all_users = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tg_id, tg_username, tiktok_handle, tiktok_official_id, account_type,
                       role, vip_active, agency_name, group_image, custom_avatar,
                       balance_main, balance_ref, balance_ads, daily_done,
                       reports_against, is_banned
                FROM users ORDER BY updated_at DESC LIMIT 40
                """
            ).fetchall()
        ]

    user_dict = dict(user)
    user_dict["is_owner"] = is_owner(tg_id)
    user_dict["is_admin"] = is_owner_or_admin(user)
    user_dict["has_vip"] = has_vip_active(user)

    return jsonify(
        {
            "ok": True,
            "user": user_dict,
            "total_users": total_users,
            "vip_users": vip_users,
            "alerts_count": alerts_count,
            "economy": {
                "total_main_lc": int(sum_main),
                "total_ref_lc": int(sum_ref),
                "total_ads_lc": int(sum_ads),
                "circulating_lc": int(sum_main) + int(sum_ref) + int(sum_ads),
                "vip_free_goal_lc": VIP_FREE_GOAL_LC,
                "vip_purchase_bonus_lc": VIP_PURCHASE_BONUS_LC,
                "vip_commission_pct": 25,
                "standard_commission_pct": 10,
            },
            "referrals": {
                "list": my_referrals,
                "count": len(my_referrals),
                "messages": ref_messages,
                "split_mode": user["split_mode"] or "rendimiento",
            },
            "vip_chat": vip_chat,
            "monetization": dict(mon_row) if mon_row else {},
            "promo": dict(promo_row) if promo_row else {},
            "notifications": notifs,
            "uploads": carousel_uploads,
            "all_uploads": all_uploads,
            "active_lives": active_lives,
            "sales_uploads_count": sales_uploads_count,
            "users_directory": all_users,
            "channels": CHAT_IDS,
        }
    )


@flask_app.route("/api/uploads/create", methods=["POST"])
def web_uploads_create():
    init_db()
    data: Dict[str, Any] = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or OWNER_TELEGRAM_ID)
    user = ensure_user(tg_id)
    if user["is_banned"] and not is_owner(tg_id):
        return jsonify({"ok": False, "error": "Cuenta restringida"}), 403

    kind = str(data.get("kind") or "videos").strip().lower()
    subtype = str(data.get("subtype") or "").strip()
    title = str(data.get("title") or "").strip()
    description = str(data.get("description") or "").strip()
    url = str(data.get("url") or "").strip()
    target_id = str(data.get("target_id") or "").strip()
    notes = str(data.get("notes") or description or title or "").strip()
    vip_broadcast_once = bool(data.get("vip_broadcast_once", False))

    if kind not in ("videos", "ventas", "seguimiento", "live", "cupon", "producto"):
        return jsonify({"ok": False, "error": "Categoría de subida no válida"}), 400
    if not url and not notes and not title:
        return jsonify({"ok": False, "error": "Ingresa un enlace, título o texto/cupón"}), 400

    now = int(time.time())
    expires_at = now + 3600 if kind == "live" else 0
    cost_lc = 10 if (kind == "live" and not is_owner(
        tg_id) and not vip_broadcast_once) else 0

    with get_conn() as conn:
        if kind in ("ventas", "cupon", "producto") and not is_owner(tg_id) and not has_vip_active(user):
            used_sales = conn.execute(
                "SELECT COUNT(*) AS c FROM uploads WHERE tg_id = ? AND kind IN ('ventas', 'cupon', 'producto')",
                (tg_id,),
            ).fetchone()["c"]
            if used_sales >= 3:
                return (
                    jsonify(
                        {
                            "ok": False,
                            "error": "Usuarios Gratis tienen límite de hasta 3 publicaciones de ventas/cupones.",
                        }
                    ),
                    403,
                )

        if cost_lc > 0 and int(user["balance_main"] or 0) < cost_lc:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": f"Necesitas {cost_lc} LC para activar el LIVE de 1 hora en Explorar.",
                    }
                ),
                402,
            )

        vip_announced_flag = 0
        if kind == "live" and vip_broadcast_once:
            if not has_vip_active(user) and not is_owner(tg_id):
                return (
                    jsonify(
                        {
                            "ok": False,
                            "error": "El aviso único para usuarios conectados requiere membresía VIP o Dueño.",
                        }
                    ),
                    403,
                )
            already = conn.execute(
                "SELECT 1 FROM uploads WHERE tg_id = ? AND kind = 'live' AND vip_announced = 1 AND url = ?",
                (tg_id, url),
            ).fetchone()
            if already:
                return (
                    jsonify(
                        {
                            "ok": False,
                            "error": "El aviso VIP de este LIVE ya se envió una sola vez.",
                        }
                    ),
                    409,
                )
            vip_announced_flag = 1

        if cost_lc > 0:
            conn.execute(
                "UPDATE users SET balance_main = balance_main - ?, updated_at = ? WHERE tg_id = ?",
                (cost_lc, now, tg_id),
            )

        handle = user["tiktok_handle"] or f"tg:{tg_id}"
        cur = conn.execute(
            """
            INSERT INTO uploads (
                tg_id, tiktok_handle, kind, subtype, title, description,
                url, target_id, notes, expires_at, vip_announced, channel_sent, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                tg_id,
                handle,
                kind,
                subtype,
                title,
                description,
                url,
                target_id,
                notes,
                expires_at,
                vip_announced_flag,
                now,
            ),
        )
        upload_id = cur.lastrowid

        if kind in ("cupon", "producto"):
            etiqueta_tipo = "CUPÓN DEL DÍA" if kind == "cupon" else "PRODUCTO (SHOP / ML)"
            notif_label = f"🛍️ [{etiqueta_tipo}] {title or 'Sin título'} — {description or notes} | {url}"
        elif kind == "live" and vip_announced_flag == 1:
            notif_label = f"🔴 ¡EN VIVO (Aviso único VIP)! {handle} inició LIVE: {url or notes}"
        elif kind == "live" and target_id:
            notif_label = f"Apoyo LIVE para ID {target_id} por {handle}: {url}"
        else:
            label_title = f" [{title}]" if title else ""
            notif_label = f"Nueva subida ({kind.upper()}){label_title} de {handle}: {url or notes}"

        conn.execute(
            """
            INSERT INTO notifications (
                target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
            ) VALUES (?, ?, ?, ?, 0, 'pending', ?)
            """,
            (
                int(target_id) if target_id.isdigit() else 0,
                tg_id,
                notif_label,
                f"upload_{kind}",
                now,
            ),
        )
        conn.commit()

    return jsonify(
        {
            "ok": True,
            "id": upload_id,
            "kind": kind,
            "cost_lc": cost_lc,
            "expires_at": expires_at,
            "message": "Guardado y reflejado en la comunidad.",
        }
    )


@flask_app.route("/api/task/complete", methods=["POST"])
def web_task_complete():
    init_db()
    data: Dict[str, Any] = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    task_id = str(data.get("task_id") or "").strip()
    owner_tg_id = int(data.get("owner_tg_id") or 0)
    reward_lc = int(data.get("reward_lc") or 0)
    require_approval = bool(data.get("require_approval", False))
    action_type = str(data.get("action_type") or "solo_vi").strip()
    source_channel = str(data.get("source") or "task").strip()

    if not tg_id or not task_id or reward_lc < 0 or reward_lc > 50:
        return jsonify({"ok": False, "error": "Datos de tarea inválidos"}), 400
    if owner_tg_id and owner_tg_id == tg_id:
        return jsonify({"ok": False, "error": "No se suman puntos por contenido propio"}), 403

    now = int(time.time())
    with get_conn() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not user:
            return jsonify({"ok": False, "error": "Usuario no registrado"}), 404
        if user["is_banned"]:
            return jsonify({"ok": False, "error": "Usuario restringido"}), 403

        if require_approval:
            handle = user["tiktok_handle"] or f"tg:{tg_id}"
            action_label = "Quiéreme (+10 LC)" if action_type == "quiereme" else f"{action_type} (+{reward_lc} LC)"
            conn.execute(
                """
                INSERT INTO notifications (
                    target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
                ) VALUES (?, ?, ?, 'support_check', ?, 'pending', ?)
                """,
                (
                    owner_tg_id or OWNER_TELEGRAM_ID,
                    tg_id,
                    f"Revisión {action_label} de {handle} ({task_id})",
                    reward_lc,
                    now,
                ),
            )
            conn.commit()
            return jsonify(
                {
                    "ok": True,
                    "pending": True,
                    "reward_lc": reward_lc,
                    "message": "Enviado a la campanita para aceptar o rechazar.",
                }
            )

        if conn.execute(
            "SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?",
            (tg_id, task_id),
        ).fetchone():
            return jsonify({"ok": False, "error": "Esta tarea ya fue completada una vez"}), 409

        win_start = int(user["hour_window_start"] or now)
        lc_hour = int(user["lc_last_hour"] or 0)
        if now - win_start >= 3600:
            win_start = now
            lc_hour = 0
        lc_hour += reward_lc

        ads_add = reward_lc if source_channel == "adgram" else 0
        main_add = 0 if source_channel == "adgram" else reward_lc

        conn.execute(
            "INSERT INTO completed_tasks (tg_id, task_id, completed_at) VALUES (?, ?, ?)",
            (tg_id, task_id, now),
        )
        conn.execute(
            """
            UPDATE users
            SET balance_main = balance_main + ?,
                balance_ads = balance_ads + ?,
                daily_done = daily_done + 1,
                lc_last_hour = ?,
                hour_window_start = ?,
                updated_at = ?
            WHERE tg_id = ?
            """,
            (main_add, ads_add, lc_hour, win_start, now, tg_id),
        )
        _apply_referral_commission_split(conn, tg_id, reward_lc, now)

        if lc_hour > HOURLY_ALERT_THRESHOLD and not has_vip_active(user):
            handle = user["tiktok_handle"] or f"ID:{tg_id}"
            detail_txt = f"{handle} sumó {lc_hour} LC en 1 hora sin tener VIP."
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'HOURLY_1000_NO_VIP', ?, ?)",
                (tg_id, detail_txt, now),
            )
            conn.execute(
                """
                INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
                VALUES (?, ?, ?, 'alert_hourly', 0, 'pending', ?)
                """,
                (OWNER_TELEGRAM_ID, tg_id, f"⚠️ Alerta: {detail_txt}", now),
            )
        conn.commit()
    return jsonify({"ok": True, "reward_lc": reward_lc, "lc_last_hour": lc_hour})


@flask_app.route("/api/notifications/create", methods=["POST"])
def web_notif_create():
    init_db()
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    notif_type = str(data.get("notif_type") or "general").strip()
    target_tg_id = int(data.get("target_tg_id") or 0)
    actor_tg_id = int(data.get("actor_tg_id") or 0)
    reward_lc = int(data.get("reward_lc") or 0)
    if not text:
        return jsonify({"ok": False, "error": "Texto requerido"}), 400
    now = int(time.time())
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO notifications (
                target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
            ) VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (target_tg_id, actor_tg_id, text, notif_type, reward_lc, now),
        )
        conn.commit()
        nid = cur.lastrowid
    return jsonify({"ok": True, "id": nid})


@flask_app.route("/api/notifications/resolve", methods=["POST"])
def web_notif_resolve():
    init_db()
    data = request.get_json(silent=True) or {}
    nid = int(data.get("id") or 0)
    accepted = bool(data.get("accepted"))
    new_status = "accepted" if accepted else "rejected"
    now = int(time.time())

    with get_conn() as conn:
        notif = conn.execute(
            "SELECT * FROM notifications WHERE id = ?", (nid,)
        ).fetchone()
        conn.execute(
            "UPDATE notifications SET status = ? WHERE id = ?", (
                new_status, nid)
        )
        if accepted and notif:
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
            if notif["notif_type"] == "vip_proposal" and actor_id:
                conn.execute(
                    "UPDATE users SET vip_active = 1, role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END WHERE tg_id = ?",
                    (actor_id,),
                )
            elif notif["notif_type"] == "vip_proof" and actor_id:
                conn.execute(
                    """
                    UPDATE users
                    SET vip_active = 1,
                        role = CASE WHEN role = 'gratis' THEN 'vip' ELSE role END,
                        balance_main = balance_main + ?,
                        updated_at = ?
                    WHERE tg_id = ?
                    """,
                    (VIP_PURCHASE_BONUS_LC, now, actor_id),
                )
        conn.commit()
    return jsonify({"ok": True, "id": nid, "status": new_status})


@flask_app.route("/api/admin/manage", methods=["POST"])
def web_admin_manage():
    init_db()
    data = request.get_json(silent=True) or {}
    operator_id = int(data.get("operator_tg_id") or OWNER_TELEGRAM_ID)
    op_user = ensure_user(operator_id)
    if not is_owner_or_admin(op_user):
        return jsonify({"ok": False, "error": "Sin permisos de gestión"}), 403

    target_raw = str(data.get("target") or "").strip()
    operation = str(data.get("operation") or "").strip()
    value_raw = str(data.get("value") or "").strip()
    now = int(time.time())

    with get_conn() as conn:
        target_row = None
        if target_raw.startswith("@"):
            norm = normalize_tiktok_handle(target_raw)
            if norm:
                target_row = conn.execute(
                    "SELECT * FROM users WHERE tiktok_handle = ?", (norm,)
                ).fetchone()
        elif target_raw.isdigit():
            target_row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (int(target_raw),)
            ).fetchone()

        if not target_row and operation not in ("proponer_vip",):
            return jsonify({"ok": False, "error": "Usuario no encontrado"}), 404

        target_id = int(target_row["tg_id"]) if target_row else 0

        if operation == "dar_puntos":
            pts = int(value_raw or 0)
            conn.execute(
                "UPDATE users SET balance_main = balance_main + ?, updated_at = ? WHERE tg_id = ?",
                (pts, now, target_id),
            )
        elif operation == "cambiar_tiktok":
            new_handle = normalize_tiktok_handle(value_raw)
            if not new_handle:
                return jsonify({"ok": False, "error": "@usuario inválido"}), 400
            conn.execute(
                "UPDATE users SET tiktok_handle = ?, updated_at = ? WHERE tg_id = ?",
                (new_handle, now, target_id),
            )
        elif operation == "toggle_ban":
            ban_val = 1 if value_raw == "1" else 0
            conn.execute(
                "UPDATE users SET is_banned = ?, updated_at = ? WHERE tg_id = ?",
                (ban_val, now, target_id),
            )
        elif operation == "proponer_vip":
            conn.execute(
                """
                INSERT INTO notifications (
                    target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
                ) VALUES (?, ?, ?, 'vip_proposal', 0, 'pending', ?)
                """,
                (
                    OWNER_TELEGRAM_ID,
                    target_id,
                    f"Propuesta VIP para {target_raw} por {op_user['tiktok_handle'] or operator_id}: {value_raw or 'Aprobación del Dueño'}",
                    now,
                ),
            )
        elif operation == "set_vip_direct" and is_owner(operator_id):
            vip_flag = 1 if value_raw == "1" else 0
            conn.execute(
                "UPDATE users SET vip_active = ?, updated_at = ? WHERE tg_id = ?",
                (vip_flag, now, target_id),
            )
        else:
            return jsonify({"ok": False, "error": "Operación no permitida"}), 400
        conn.commit()

    return jsonify({"ok": True, "message": f"Operación {operation} aplicada."})


@flask_app.route("/api/backup/export")
def web_backup_export():
    init_db()
    return jsonify({"ok": True, "raw_json": export_database_json()})


@flask_app.route("/api/backup/restore", methods=["POST"])
def web_backup_restore():
    init_db()
    data = request.get_json(silent=True) or {}
    raw_json = json.dumps(data)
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
# BLOQUE 4: FLUJO DE LORCITO, TIPO DE CUENTA (PERSONA/AGENCIA/FAMILIA) E ID TIKTOK
# ==============================================================================
def build_account_type_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🙋 Persona / Cuenta normal", callback_data="acc_type_persona"),
            ],
            [
                InlineKeyboardButton(
                    "🏢 Agencia", callback_data="acc_type_agencia"),
                InlineKeyboardButton(
                    "👨‍👩‍👧‍👦 Familia", callback_data="acc_type_familia"),
            ],
        ]
    )


def build_welcome_keyboard() -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                "🛒 Ventas (Shop / ML)", url="https://t.me/c/4474995200/1"
            ),
            InlineKeyboardButton("📢 Avisos y Noticias CW",
                                 url="https://t.me/c/5996967004/1"),
        ],
        [
            InlineKeyboardButton(
                "💬 Amistad, Amor y Chismesito", url="https://t.me/c/5060781672/1"
            ),
            InlineKeyboardButton(
                "📺 Canal General", url="https://t.me/c/3468913370/1"),
        ],
    ]
    extra_row: List[InlineKeyboardButton] = []
    if TIKTOK_NO_TG_GROUP_URL:
        extra_row.append(
            InlineKeyboardButton("🎵 Sin TG (TikTok)",
                                 url=TIKTOK_NO_TG_GROUP_URL)
        )
    if LEVEL_10_GROUP_URL:
        extra_row.append(
            InlineKeyboardButton("⭐ Nivel 10", url=LEVEL_10_GROUP_URL)
        )
    if extra_row:
        rows.append(extra_row)
    if VIP_MEMBERSHIP_URL:
        rows.append(
            [InlineKeyboardButton(
                "👑 VIP (6 TikTok + 6 ML diarios • +300 LC)", url=VIP_MEMBERSHIP_URL)]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "✅ Ya me uní a todos (Verificar)", callback_data="verify_joins"
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def build_webapp_keyboard(tiktok_handle: str) -> InlineKeyboardMarkup:
    sep = "&" if "?" in WEBAPP_URL else "?"
    launch_url = f"{WEBAPP_URL}{sep}handle={tiktok_handle.lstrip('@')}"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🚀 Abrir Mini Web App Comunidad CW",
                    web_app=WebAppInfo(url=launch_url),
                )
            ]
        ]
    )


async def check_user_memberships(bot, user_id: int) -> List[str]:
    missing: List[str] = []
    for label, chat_id, _desc in REQUIRED_VERIFY_CHATS:
        try:
            member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
            if member.status in ("left", "kicked"):
                missing.append(label)
        except TelegramError:
            logger.warning(
                "No se pudo verificar membresía en %s (%s)", label, chat_id)
    return missing


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    ref_id = 0
    if context.args:
        arg0 = context.args[0].strip()
        if arg0.startswith("ref_") and arg0[4:].isdigit():
            ref_id = int(arg0[4:])
        elif arg0.isdigit():
            ref_id = int(arg0)

    user = ensure_user(
        update.effective_user.id,
        update.effective_user.username or "",
        referrer_id=ref_id,
    )
    if user["is_banned"] and not is_owner(update.effective_user.id):
        await update.message.reply_text(
            "Tu cuenta está restringida por incumplir las normas de convivencia."
        )
        return

    welcome_text = (
        "🦇✨ <b>¡Hola! Bienvenido a Comunidad Wampira CW</b>\n"
        "Soy <b>Lorcito</b>, tu asistente de apoyo orgánico.\n\n"
        "🌱 Aquí tenemos grupos de <b>avisos y noticias</b>, <b>amistad y amor</b> para conocer gente "
        "y hacer amistades, <b>cotorreo, chismesito y memes</b>, y el beneficio VIP con "
        "<b>6 de TikTok + 6 de Mercado Libre diarios</b> (más <b>+300 LC</b> al comprar VIP o <b>500 LC</b> para VIP).\n\n"
        "📌 <b>Pasos para activar tu acceso:</b>\n"
        "1️⃣ Únete a los canales y grupos oficiales de la comunidad.\n"
        "2️⃣ Presiona <b>✅ Ya me uní a todos (Verificar)</b>.\n"
        "3️⃣ Elige si eres <b>Persona / Cuenta normal</b>, <b>Agencia</b> o <b>Familia</b> y registra tu <b>ID oficial de TikTok</b>.\n"
        "4️⃣ Abre la Mini Web App."
    )
    reply_kb = ReplyKeyboardMarkup(
        [[KeyboardButton("🚀 Abrir Mini Web App",
                         web_app=WebAppInfo(url=WEBAPP_URL))]],
        resize_keyboard=True,
    )
    await update.message.reply_text(
        welcome_text,
        parse_mode=ParseMode.HTML,
        reply_markup=build_welcome_keyboard(),
    )
    await update.message.reply_text("Acceso rápido desde el menú:", reply_markup=reply_kb)


async def on_verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()

    missing = await check_user_memberships(context.bot, query.from_user.id)
    if missing:
        faltantes = "\n• ".join(missing)
        await query.message.reply_text(
            f"⚠️ Aún te falta unirte a:\n• {faltantes}\n\nÚnete y vuelve a presionar Verificar."
        )
        return

    await query.message.reply_text(
        "✅ ¡Canales verificados!\n\n"
        "Ahora dime: ¿vas a entrar como <b>Persona / Cuenta normal</b>, como <b>Agencia</b> o como <b>Familia</b>?",
        parse_mode=ParseMode.HTML,
        reply_markup=build_account_type_keyboard(),
    )


async def on_account_type_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()
    data = query.data or ""
    acc_type = data.replace("acc_type_", "").strip()
    if acc_type not in ("persona", "agencia", "familia"):
        acc_type = "persona"

    context.user_data["onboard_type"] = acc_type
    context.user_data["onboard_step"] = "tiktok_id"

    if acc_type == "persona":
        await query.message.reply_text(
            "🙋 Elegiste <b>Persona / Cuenta normal</b>.\n"
            "Escribe tu <b>ID o @usuario oficial de TikTok</b> (ejemplo: <code>@lordnolik</code> o tu ID):",
            parse_mode=ParseMode.HTML,
        )
    else:
        etiqueta = "Agencia" if acc_type == "agencia" else "Familia"
        await query.message.reply_text(
            f"✨ Elegiste <b>{etiqueta}</b>.\n"
            f"1/3 — Escribe primero tu <b>ID o @usuario oficial de TikTok</b>:",
            parse_mode=ParseMode.HTML,
        )


# ==============================================================================
# BLOQUE 5: TAREAS, REPORTES, ADMIN, ESTADÍSTICAS, ALERTAS Y RESPALDOS
# ==============================================================================
async def on_telegram_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.warning("Error controlado en Telegram: %s", context.error)


async def cmd_tarea(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    uid = update.effective_user.id
    user = ensure_user(uid, update.effective_user.username or "")
    if user["is_banned"] and not is_owner(uid):
        return

    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text(
            "Uso: <code>/tarea id_tarea puntos [id_dueno]</code>",
            parse_mode=ParseMode.HTML,
        )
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
        if conn.execute(
            "SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?",
            (uid, task_id),
        ).fetchone():
            await update.message.reply_text("⚠️ Esta tarea ya fue completada una vez.")
            return

        win_start = int(user["hour_window_start"] or now)
        lc_hour = int(user["lc_last_hour"] or 0)
        if now - win_start >= 3600:
            win_start = now
            lc_hour = 0
        lc_hour += reward_lc

        conn.execute(
            "INSERT INTO completed_tasks (tg_id, task_id, completed_at) VALUES (?, ?, ?)",
            (uid, task_id, now),
        )
        conn.execute(
            """
            UPDATE users
            SET balance_main = balance_main + ?,
                daily_done = daily_done + 1,
                lc_last_hour = ?,
                hour_window_start = ?,
                updated_at = ?
            WHERE tg_id = ?
            """,
            (reward_lc, lc_hour, win_start, now, uid),
        )
        _apply_referral_commission_split(conn, uid, reward_lc, now)

        if lc_hour > HOURLY_ALERT_THRESHOLD and not has_vip_active(user):
            handle = user["tiktok_handle"] or f"ID:{uid}"
            detail_txt = f"{handle} sumó {lc_hour} LC en 1 hora sin tener VIP."
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'HOURLY_1000_NO_VIP', ?, ?)",
                (uid, detail_txt, now),
            )
            conn.execute(
                """
                INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
                VALUES (?, ?, ?, 'alert_hourly', 0, 'pending', ?)
                """,
                (OWNER_TELEGRAM_ID, uid, f"⚠️ Alerta: {detail_txt}", now),
            )
        conn.commit()

    await update.message.reply_text(
        f"✅ Tarea acreditada: <b>+{reward_lc} LC</b>.", parse_mode=ParseMode.HTML
    )


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    row = ensure_user(update.effective_user.id,
                      update.effective_user.username or "")
    vip_label = "VIP ACTIVO" if has_vip_active(row) else "SIN VIP"
    base_msg = (
        f"📊 <b>Estadísticas — Comunidad Wampira CW</b>\n"
        f"• Tipo: <b>{(row['account_type'] or 'persona').upper()}</b> ({row['agency_name'] or 'Comunidad CW'})\n"
        f"• ID oficial TikTok: <code>{row['tiktok_official_id'] or row['tiktok_handle'] or 'No vinculado'}</code>\n"
        f"• Usuario TikTok: <code>{row['tiktok_handle'] or 'No vinculado'}</code>\n"
        f"• Rol: <b>{row['role'].upper()}</b> ({vip_label})\n"
        f"• Saldo principal: <b>{row['balance_main']} LC</b>\n"
        f"• Saldo referidos: <b>{row['balance_ref']} LC</b>\n"
        f"• Saldo publicidad/Adgram: <b>{row['balance_ads']} LC</b>\n"
        f"• Tareas completadas hoy: <b>{row['daily_done']}</b>"
    )
    if is_owner_or_admin(row):
        with get_conn() as conn:
            total_u = conn.execute(
                "SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            total_vip = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE vip_active = 1 OR role = 'vip'"
            ).fetchone()["c"]
            total_alerts = conn.execute(
                "SELECT COUNT(*) AS c FROM alerts").fetchone()["c"]
            pending_reqs = conn.execute(
                "SELECT COUNT(*) AS c FROM admin_requests WHERE status = 'pending'"
            ).fetchone()["c"]
        base_msg += (
            f"\n\n🛡️ <b>Métricas de gestión (Admin / Dueño):</b>\n"
            f"• Usuarios registrados: <b>{total_u}</b>\n"
            f"• Miembros VIP: <b>{total_vip}</b>\n"
            f"• Solicitudes admin pendientes: <b>{pending_reqs}</b>\n"
            f"• Alertas registradas: <b>{total_alerts}</b>"
        )
    await update.message.reply_text(base_msg, parse_mode=ParseMode.HTML)


async def cmd_solicitud_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    admin_row = ensure_user(
        update.effective_user.id, update.effective_user.username or ""
    )
    if not is_owner_or_admin(admin_row):
        await update.message.reply_text(
            "Solo administradores o el dueño pueden enviar solicitudes."
        )
        return

    args = context.args or []
    if len(args) < 4:
        await update.message.reply_text(
            "Uso: <code>/solicitud @usuario_o_id accion lc motivo</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target_user = args[0]
    action_type = args[1]
    try:
        credits_delta = int(args[2])
    except ValueError:
        credits_delta = 0
    reason = " ".join(args[3:])
    now = int(time.time())

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO admin_requests (
                admin_tg_id, admin_tiktok, target_user, action_type,
                credits_delta, reason, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                update.effective_user.id,
                admin_row["tiktok_handle"] or f"tg:{update.effective_user.id}",
                target_user,
                action_type,
                credits_delta,
                reason,
                now,
            ),
        )
        req_id = cur.lastrowid
        conn.execute(
            """
            INSERT INTO notifications (
                target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at
            ) VALUES (?, ?, ?, 'admin_req', ?, 'pending', ?)
            """,
            (
                OWNER_TELEGRAM_ID,
                update.effective_user.id,
                f"Solicitud admin #{req_id} ({action_type} {credits_delta} LC para {target_user}): {reason}",
                credits_delta,
                now,
            ),
        )
        conn.commit()

    if OWNER_TELEGRAM_ID and update.effective_user.id != OWNER_TELEGRAM_ID:
        try:
            await context.bot.send_message(
                chat_id=OWNER_TELEGRAM_ID,
                text=(
                    f"📩 <b>Nueva solicitud de admin #{req_id}</b>\n"
                    f"• Objetivo: <code>{target_user}</code>\n"
                    f"• Acción: <b>{action_type}</b> ({credits_delta} LC)\n"
                    f"• Motivo: {reason}"
                ),
                parse_mode=ParseMode.HTML,
            )
        except TelegramError:
            logger.warning("No se pudo avisar al dueño %s", OWNER_TELEGRAM_ID)

    await update.message.reply_text(
        f"📩 Solicitud #{req_id} registrada para revisión del dueño."
    )


async def cmd_reportar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text(
            "Uso: <code>/reportar @usuario motivo</code>", parse_mode=ParseMode.HTML
        )
        return

    handle = normalize_tiktok_handle(args[0])
    if not handle:
        await update.message.reply_text("Indica un @usuario válido.")
        return
    reason = " ".join(args[1:])
    now = int(time.time())

    with get_conn() as conn:
        target = conn.execute(
            "SELECT * FROM users WHERE tiktok_handle = ?", (handle,)
        ).fetchone()
        if target:
            new_rep = int(target["reports_against"] or 0) + 1
            conn.execute(
                "UPDATE users SET reports_against = ? WHERE tg_id = ?",
                (new_rep, target["tg_id"]),
            )
            if new_rep >= REPORT_ALERT_THRESHOLD:
                detail_txt = f"{handle} acumula {new_rep} reportes: {reason}"
                conn.execute(
                    "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, 'REPORTS_3PLUS', ?, ?)",
                    (target["tg_id"], detail_txt, now),
                )
                conn.execute(
                    """
                    INSERT INTO notifications (target_tg_id, actor_tg_id, text, notif_type, reward_lc, status, created_at)
                    VALUES (?, ?, ?, 'alert_reports', 0, 'pending', ?)
                    """,
                    (OWNER_TELEGRAM_ID,
                     target["tg_id"], f"🚨 Alerta reportes: {detail_txt}", now),
                )
            conn.commit()
    await update.message.reply_text(
        "✅ Reporte enviado a revisión de moderación y administración."
    )


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("Comando reservado para el dueño.")
        return
    dump_text = export_database_json()
    if len(dump_text) > 3800:
        dump_text = dump_text[:3800] + "\n... (truncado para mensaje)"
    await update.message.reply_text(
        f"💾 <b>Respaldo JSON:</b>\n<pre>{dump_text}</pre>",
        parse_mode=ParseMode.HTML,
    )


async def cmd_restore(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("Comando reservado para el dueño.")
        return
    raw_json = update.message.text.partition("/restore")[2].strip()
    if not raw_json:
        await update.message.reply_text(
            "Pega el JSON después de <code>/restore</code>.", parse_mode=ParseMode.HTML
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
    step = context.user_data.get("onboard_step")
    acc_type = context.user_data.get("onboard_type") or "persona"

    if step == "tiktok_id":
        clean_id = clean_tiktok_official_id(text)
        if not clean_id:
            await update.message.reply_text("Escribe un ID o @usuario oficial de TikTok válido.")
            return
        context.user_data["onboard_tiktok_id"] = clean_id
        if acc_type == "persona":
            context.user_data["onboard_step"] = "persona_image"
            await update.message.reply_text(
                "2/2 — Escribe el enlace o nombre de tu <b>imagen de perfil</b> (o escribe <code>omitir</code> para usar la de Lorcito):",
                parse_mode=ParseMode.HTML,
            )
        else:
            etiqueta = "agencia" if acc_type == "agencia" else "familia"
            context.user_data["onboard_step"] = "group_name"
            await update.message.reply_text(
                f"2/3 — Ahora escribe el <b>nombre de tu {etiqueta}</b>:",
                parse_mode=ParseMode.HTML,
            )
        return

    if step == "persona_image":
        img_val = "" if text.lower() == "omitir" else text
        ok, msg = save_account_onboarding(
            tg_id=uid,
            account_type="persona",
            tiktok_official_id=context.user_data.get("onboard_tiktok_id", ""),
            image_url=img_val,
        )
        context.user_data.pop("onboard_step", None)
        context.user_data.pop("onboard_type", None)
        if ok:
            updated = ensure_user(uid)
            await update.message.reply_text(
                f"🔥 {msg}\nYa puedes entrar a la Mini Web App:",
                reply_markup=build_webapp_keyboard(
                    updated["tiktok_handle"] or "@lordnolik"),
            )
        else:
            await update.message.reply_text(f"⚠️ {msg}")
        return

    if step == "group_name":
        context.user_data["onboard_group_name"] = text
        context.user_data["onboard_step"] = "group_image"
        etiqueta = "agencia" if acc_type == "agencia" else "familia"
        await update.message.reply_text(
            f"3/3 — Escribe el enlace o nombre de la <b>imagen de tu {etiqueta}</b> (o escribe <code>omitir</code>):",
            parse_mode=ParseMode.HTML,
        )
        return

    if step == "group_image":
        img_val = "" if text.lower() == "omitir" else text
        ok, msg = save_account_onboarding(
            tg_id=uid,
            account_type=acc_type,
            tiktok_official_id=context.user_data.get("onboard_tiktok_id", ""),
            agency_name=context.user_data.get("onboard_group_name", ""),
            image_url=img_val,
        )
        context.user_data.pop("onboard_step", None)
        context.user_data.pop("onboard_type", None)
        context.user_data.pop("onboard_group_name", None)
        if ok:
            updated = ensure_user(uid)
            await update.message.reply_text(
                f"🔥 {msg}\nYa puedes entrar a la Mini Web App:",
                reply_markup=build_webapp_keyboard(
                    updated["tiktok_handle"] or "@lordnolik"),
            )
        else:
            await update.message.reply_text(f"⚠️ {msg}")
        return

    if text.startswith("@") and not user["tiktok_handle"]:
        handle = normalize_tiktok_handle(text)
        if handle:
            ok, msg = bind_tiktok_handle(uid, handle, official_id=handle)
            if ok:
                await update.message.reply_text(
                    f"🔥 {msg}\nYa puedes entrar a la Mini Web App:",
                    reply_markup=build_webapp_keyboard(handle),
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
    app.add_handler(CommandHandler("solicitud", cmd_solicitud_admin))
    app.add_handler(CommandHandler("reportar", cmd_reportar))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("restore", cmd_restore))
    app.add_handler(
        CallbackQueryHandler(on_verify_callback, pattern="^verify_joins$")
    )
    app.add_handler(
        CallbackQueryHandler(on_account_type_callback, pattern="^acc_type_")
    )
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, on_text_message))

    logger.info("Iniciando Comunidad Wampira CW (bot + servidor web)...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

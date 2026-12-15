# ==============================================================================
# BLOQUE 1: CONFIGURACIÓN, CREDENCIALES, CANALES, ENLACES Y SERVIDOR WEB
# Centraliza token, URL de Render (https://bot-tiktok-8d3y.onrender.com),
# ID del dueño (890166032), enlaces oficiales, 5 IDs de Comunidad CW y el
# servidor Flask en segundo plano para servir index.html desde bot.py.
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

BOT_TOKEN: str = os.getenv(
    "BOT_TOKEN", "6564290496:AAEACWlfb2KF3tshs_taWHJ6oHbRRXrfwtk"
).strip()

WEBAPP_URL: str = os.getenv(
    "WEBAPP_URL", "https://bot-tiktok-8d3y.onrender.com"
).strip()

OWNER_TELEGRAM_ID: int = int(
    os.getenv("OWNER_TELEGRAM_ID", "890166032") or "890166032")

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
    ("Amistad y Chismesito",
     CHAT_IDS["cotorreo_chat"], "Comunidad abierta CW"),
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


# ==============================================================================
# BLOQUE 2: BASE DE DATOS SQLITE, SEGURIDAD 1:1 (@USUARIO) Y RESPALDO JSON
# Crea las tablas, garantiza 1 cuenta de Telegram por @usuario de TikTok,
# registra tareas de 1 sola vez (sin puntos propios), alertas y JSON.
# ==============================================================================
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                tg_username TEXT DEFAULT '',
                tiktok_handle TEXT UNIQUE,
                role TEXT DEFAULT 'gratis',
                balance_main INTEGER DEFAULT 0,
                balance_ref INTEGER DEFAULT 0,
                daily_done INTEGER DEFAULT 0,
                reports_against INTEGER DEFAULT 0,
                lc_last_hour INTEGER DEFAULT 0,
                hour_window_start INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                updated_at INTEGER DEFAULT 0
            )
            """
        )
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
                text TEXT,
                notif_type TEXT,
                status TEXT DEFAULT 'pending',
                created_at INTEGER
            )
            """
        )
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


def ensure_user(tg_id: int, tg_username: str = "") -> sqlite3.Row:
    now = int(time.time())
    default_role = "dueno" if tg_id == OWNER_TELEGRAM_ID else "gratis"
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO users (tg_id, tg_username, role, hour_window_start, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (tg_id, tg_username or "", default_role, now, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        else:
            if tg_id == OWNER_TELEGRAM_ID and row["role"] != "dueno":
                conn.execute(
                    "UPDATE users SET role = 'dueno' WHERE tg_id = ?", (tg_id,))
            if tg_username and row["tg_username"] != tg_username:
                conn.execute(
                    "UPDATE users SET tg_username = ?, updated_at = ? WHERE tg_id = ?",
                    (tg_username, now, tg_id),
                )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
    return row


def bind_tiktok_handle(tg_id: int, handle: str) -> Tuple[bool, str]:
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
        conn.execute(
            "UPDATE users SET tiktok_handle = ?, updated_at = ? WHERE tg_id = ?",
            (handle, int(time.time()), tg_id),
        )
        conn.commit()
    return True, f"Perfil {handle} vinculado correctamente a tu cuenta."


def export_database_json() -> str:
    with get_conn() as conn:
        users = [dict(r) for r in conn.execute(
            "SELECT * FROM users").fetchall()]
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
        reqs = payload.get("admin_requests", [])
        notifs = payload.get("notifications", [])
        alerts = payload.get("alerts", [])
        if not all(isinstance(x, list) for x in (users, reqs, notifs, alerts)):
            return False, "Estructura JSON inválida para restaurar."
        with get_conn() as conn:
            conn.execute("DELETE FROM users")
            conn.execute("DELETE FROM admin_requests")
            conn.execute("DELETE FROM notifications")
            conn.execute("DELETE FROM alerts")
            for u in users:
                conn.execute(
                    """
                    INSERT INTO users (
                        tg_id, tg_username, tiktok_handle, role, balance_main,
                        balance_ref, daily_done, reports_against, lc_last_hour,
                        hour_window_start, is_banned, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(u["tg_id"]),
                        str(u.get("tg_username", "")),
                        u.get("tiktok_handle"),
                        str(u.get("role", "gratis")),
                        int(u.get("balance_main", 0)),
                        int(u.get("balance_ref", 0)),
                        int(u.get("daily_done", 0)),
                        int(u.get("reports_against", 0)),
                        int(u.get("lc_last_hour", 0)),
                        int(u.get("hour_window_start", int(time.time()))),
                        int(u.get("is_banned", 0)),
                        int(u.get("updated_at", int(time.time()))),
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
                    INSERT INTO notifications (id, text, notif_type, status, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        n.get("id"),
                        str(n.get("text", "")),
                        str(n.get("notif_type", "general")),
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
# Sirve index.html (desde webapp/ o raíz) y los endpoints de estado, tareas,
# notificaciones y respaldos sin necesitar editar otro archivo Python.
# ==============================================================================
flask_app = Flask(__name__, static_folder=WEBAPP_DIR, static_url_path="")


@flask_app.route("/")
def web_index():
    if os.path.isfile(os.path.join(WEBAPP_DIR, "index.html")):
        return send_from_directory(WEBAPP_DIR, "index.html")
    if os.path.isfile(os.path.join(BASE_DIR, "index.html")):
        return send_from_directory(BASE_DIR, "index.html")
    return jsonify({"ok": True, "message": "Comunidad Wampira CW activa"})


@flask_app.route("/<path:filename>")
def web_static(filename: str):
    if os.path.isfile(os.path.join(WEBAPP_DIR, filename)):
        return send_from_directory(WEBAPP_DIR, filename)
    if os.path.isfile(os.path.join(BASE_DIR, filename)):
        return send_from_directory(BASE_DIR, filename)
    return jsonify({"ok": False, "error": "No encontrado"}), 404


@flask_app.route("/api/health")
def web_health():
    return jsonify({"ok": True, "channels": CHAT_IDS, "owner_id": OWNER_TELEGRAM_ID})


@flask_app.route("/api/state/<int:tg_id>")
def web_state(tg_id: int):
    init_db()
    with get_conn() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        total_users = conn.execute(
            "SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        alerts_count = conn.execute(
            "SELECT COUNT(*) AS c FROM alerts").fetchone()["c"]
        notifs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM notifications WHERE status = 'pending' ORDER BY id DESC"
            ).fetchall()
        ]
    return jsonify(
        {
            "ok": True,
            "user": dict(user) if user else None,
            "total_users": total_users,
            "alerts_count": alerts_count,
            "notifications": notifs,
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

    if not tg_id or not task_id or reward_lc < 0 or reward_lc > 50:
        return jsonify({"ok": False, "error": "Datos de tarea inválidos"}), 400
    if owner_tg_id and owner_tg_id == tg_id:
        return jsonify({"ok": False, "error": "No se suman puntos por contenido propio"}), 403

    now = int(time.time())
    with get_conn() as conn:
        if conn.execute(
            "SELECT 1 FROM completed_tasks WHERE tg_id = ? AND task_id = ?",
            (tg_id, task_id),
        ).fetchone():
            return jsonify({"ok": False, "error": "Esta tarea ya fue completada una vez"}), 409

        user = conn.execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not user:
            return jsonify({"ok": False, "error": "Usuario no registrado"}), 404
        if user["is_banned"]:
            return jsonify({"ok": False, "error": "Usuario restringido"}), 403

        win_start = int(user["hour_window_start"] or now)
        lc_hour = int(user["lc_last_hour"] or 0)
        if now - win_start >= 3600:
            win_start = now
            lc_hour = 0
        lc_hour += reward_lc

        conn.execute(
            "INSERT INTO completed_tasks (tg_id, task_id, completed_at) VALUES (?, ?, ?)",
            (tg_id, task_id, now),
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
            (reward_lc, lc_hour, win_start, now, tg_id),
        )
        if lc_hour > HOURLY_ALERT_THRESHOLD:
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, ?, ?, ?)",
                (tg_id, "HOURLY_1000",
                 f"Superó 1,000 LC en 1 hora ({lc_hour} LC)", now),
            )
        conn.commit()
    return jsonify({"ok": True, "reward_lc": reward_lc, "lc_last_hour": lc_hour})


@flask_app.route("/api/notifications/create", methods=["POST"])
def web_notif_create():
    init_db()
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    notif_type = str(data.get("notif_type") or "general").strip()
    if not text:
        return jsonify({"ok": False, "error": "Texto requerido"}), 400
    now = int(time.time())
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO notifications (text, notif_type, status, created_at) VALUES (?, ?, 'pending', ?)",
            (text, notif_type, now),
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
    with get_conn() as conn:
        conn.execute(
            "UPDATE notifications SET status = ? WHERE id = ?", (new_status, nid))
        conn.commit()
    return jsonify({"ok": True, "id": nid, "status": new_status})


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
# BLOQUE 4: FLUJO DE LORCITO, VERIFICACIÓN DE CANALES Y VINCULACIÓN @USUARIO
# ==============================================================================
def build_welcome_keyboard() -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("🛒 Ventas (Shop / ML)",
                                 url="https://t.me/c/4474995200/1"),
            InlineKeyboardButton(
                "📢 Noticias CW", url="https://t.me/c/5996967004/1"),
        ],
        [
            InlineKeyboardButton("💬 Amistad y Chismesito",
                                 url="https://t.me/c/5060781672/1"),
            InlineKeyboardButton(
                "📺 Canal General", url="https://t.me/c/3468913370/1"),
        ],
    ]
    extra_row: List[InlineKeyboardButton] = []
    if TIKTOK_NO_TG_GROUP_URL:
        extra_row.append(InlineKeyboardButton(
            "🎵 Sin TG (TikTok)", url=TIKTOK_NO_TG_GROUP_URL))
    if LEVEL_10_GROUP_URL:
        extra_row.append(InlineKeyboardButton(
            "⭐ Nivel 10", url=LEVEL_10_GROUP_URL))
    if extra_row:
        rows.append(extra_row)
    if VIP_MEMBERSHIP_URL:
        rows.append([InlineKeyboardButton(
            "👑 Suscripción VIP", url=VIP_MEMBERSHIP_URL)])
    rows.append(
        [InlineKeyboardButton(
            "✅ Ya me uní a todos (Verificar)", callback_data="verify_joins")]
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
    user = ensure_user(update.effective_user.id,
                       update.effective_user.username or "")
    if user["is_banned"]:
        await update.message.reply_text("Tu cuenta está restringida por incumplir las normas de convivencia.")
        return

    welcome_text = (
        "🦇✨ <b>¡Hola! Bienvenido a Comunidad Wampira CW</b>\n"
        "Soy <b>Lorcito</b>, tu asistente de apoyo orgánico.\n\n"
        "🌱 <b>Apoyo orgánico real:</b> Este espacio impulsa emprendimientos, "
        "nuevos talentos y creadores que ya existen de forma orgánica. "
        "Apoya solo lo que realmente te guste o consideres bueno.\n\n"
        "📌 <b>Pasos para activar tu acceso:</b>\n"
        "1️⃣ Únete a los canales y grupos oficiales de la comunidad.\n"
        "2️⃣ Presiona <b>✅ Ya me uní a todos (Verificar)</b>.\n"
        "3️⃣ Escribe tu <b>@usuario</b> de TikTok (1 cuenta de Telegram por @usuario).\n"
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

    context.user_data["awaiting_tiktok_handle"] = True
    await query.message.reply_text(
        "✅ ¡Canales verificados!\n"
        "Ahora escribe aquí tu <b>@usuario</b> de TikTok (ejemplo: <code>@lordnolik</code>) para vincularlo.",
        parse_mode=ParseMode.HTML,
    )


# ==============================================================================
# BLOQUE 5: TAREAS, REPORTES, ADMIN, ESTADÍSTICAS, ALERTAS Y RESPALDOS
# ==============================================================================
def is_owner_or_admin(row: sqlite3.Row) -> bool:
    return (row["role"] or "").lower() in ("admin", "dueno") or row["tg_id"] == OWNER_TELEGRAM_ID


def is_owner(tg_id: int) -> bool:
    return tg_id == OWNER_TELEGRAM_ID


async def cmd_tarea(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    uid = update.effective_user.id
    user = ensure_user(uid, update.effective_user.username or "")
    if user["is_banned"]:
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
        if lc_hour > HOURLY_ALERT_THRESHOLD:
            conn.execute(
                "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, ?, ?, ?)",
                (uid, "HOURLY_1000",
                 f"Superó 1,000 LC en 1 hora ({lc_hour} LC)", now),
            )
        conn.commit()

    await update.message.reply_text(f"✅ Tarea acreditada: <b>+{reward_lc} LC</b>.", parse_mode=ParseMode.HTML)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    row = ensure_user(update.effective_user.id,
                      update.effective_user.username or "")
    base_msg = (
        f"📊 <b>Estadísticas — Comunidad Wampira CW</b>\n"
        f"• Usuario TikTok: <code>{row['tiktok_handle'] or 'No vinculado'}</code>\n"
        f"• Rol: <b>{row['role'].upper()}</b>\n"
        f"• Saldo principal: <b>{row['balance_main']} LC</b>\n"
        f"• Saldo referidos: <b>{row['balance_ref']} LC</b>\n"
        f"• Tareas completadas hoy: <b>{row['daily_done']}</b>"
    )
    if is_owner_or_admin(row):
        with get_conn() as conn:
            total_u = conn.execute(
                "SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            total_vip = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE role='vip'").fetchone()["c"]
            total_alerts = conn.execute(
                "SELECT COUNT(*) AS c FROM alerts").fetchone()["c"]
            pending_reqs = conn.execute(
                "SELECT COUNT(*) AS c FROM admin_requests WHERE status='pending'").fetchone()["c"]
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
    admin_row = ensure_user(update.effective_user.id,
                            update.effective_user.username or "")
    if not is_owner_or_admin(admin_row):
        await update.message.reply_text("Solo administradores o el dueño pueden enviar solicitudes.")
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
            "INSERT INTO notifications (text, notif_type, status, created_at) VALUES (?, 'admin_req', 'pending', ?)",
            (f"Solicitud admin #{req_id} ({action_type} {credits_delta} LC): {reason}", now),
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

    await update.message.reply_text(f"📩 Solicitud #{req_id} registrada para revisión del dueño.")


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

    with get_conn() as conn:
        target = conn.execute(
            "SELECT * FROM users WHERE tiktok_handle = ?", (handle,)).fetchone()
        if target:
            new_rep = int(target["reports_against"] or 0) + 1
            conn.execute(
                "UPDATE users SET reports_against = ? WHERE tg_id = ?", (new_rep, target["tg_id"]))
            if new_rep >= REPORT_ALERT_THRESHOLD:
                conn.execute(
                    "INSERT INTO alerts (tg_id, alert_type, detail, created_at) VALUES (?, ?, ?, ?)",
                    (target["tg_id"], "REPORTS_3PLUS",
                     f"{handle} acumula {new_rep} reportes: {reason}", now),
                )
            conn.commit()
    await update.message.reply_text("✅ Reporte enviado a revisión de moderación y administración.")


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
        await update.message.reply_text("Pega el JSON después de <code>/restore</code>.", parse_mode=ParseMode.HTML)
        return
    ok, msg = restore_database_json(raw_json)
    await update.message.reply_text(("✅ " if ok else "⚠️ ") + msg)


async def on_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.message.text:
        return
    user = ensure_user(update.effective_user.id,
                       update.effective_user.username or "")
    if user["is_banned"]:
        return

    text = update.message.text.strip()
    if context.user_data.get("awaiting_tiktok_handle") or (
        text.startswith("@") and not user["tiktok_handle"]
    ):
        handle = normalize_tiktok_handle(text)
        if not handle:
            await update.message.reply_text("Escribe un @usuario de TikTok válido (ej. @lordnolik).")
            return
        ok, msg = bind_tiktok_handle(update.effective_user.id, handle)
        if ok:
            context.user_data["awaiting_tiktok_handle"] = False
            await update.message.reply_text(
                f"🔥 {msg}\nYa puedes entrar a la Mini Web App:",
                reply_markup=build_webapp_keyboard(handle),
            )
        else:
            await update.message.reply_text(f"⚠️ {msg}")


# ==============================================================================
# BLOQUE 6: ARRANQUE INTEGRADO DEL SERVIDOR WEB Y DEL BOT EN BOT.PY
# ==============================================================================
def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Falta BOT_TOKEN en variables de entorno.")
    init_db()
    start_web_server_thread()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("tarea", cmd_tarea))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("solicitud", cmd_solicitud_admin))
    app.add_handler(CommandHandler("reportar", cmd_reportar))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("restore", cmd_restore))
    app.add_handler(CallbackQueryHandler(
        on_verify_callback, pattern="^verify_joins$"))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, on_text_message))

    logger.info("Iniciando Comunidad Wampira CW (bot + servidor web)...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

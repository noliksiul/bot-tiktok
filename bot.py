import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl

import psycopg2
from psycopg2.extras import RealDictCursor
from aiohttp import web
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("comunidad_wampira_cw")

BOT_TOKEN = (
    os.environ.get("BOT_TOKEN", "").strip()
    or "6564290496:AAEACWlfb2KF3tshs_taWHJ6oHbRRXrfwtk"
)
DATABASE_URL = (
    os.environ.get("DATABASE_URL", "").strip()
    or os.environ.get("EXTERNAL_DATABASE_URL", "").strip()
)
WEBAPP_URL = (
    os.environ.get("WEBAPP_URL", "").strip()
    or "https://bot-tiktok-8d3y.onrender.com"
)
PORT = int(os.environ.get("PORT", "10000"))

BASE_DIR = Path(__file__).resolve().parent
WEBAPP_FILE = BASE_DIR / "webapp" / "index.html"


def get_db():
    if not DATABASE_URL:
        raise RuntimeError(
            "Falta DATABASE_URL o EXTERNAL_DATABASE_URL en el entorno.")
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    tg_id BIGINT UNIQUE,
                    user_key TEXT UNIQUE NOT NULL,
                    username TEXT DEFAULT '',
                    first_name TEXT DEFAULT '',
                    tiktok_user TEXT DEFAULT '',
                    tiktok_display TEXT DEFAULT '',
                    role TEXT DEFAULT 'member',
                    is_vip BOOLEAN DEFAULT FALSE,
                    lc_balance INTEGER DEFAULT 0,
                    daily_supports INTEGER DEFAULT 0,
                    weekly_supports INTEGER DEFAULT 0,
                    referred_by TEXT DEFAULT '',
                    created_at BIGINT DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS submissions (
                    id SERIAL PRIMARY KEY,
                    owner_key TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    url TEXT NOT NULL,
                    extra_info TEXT DEFAULT '',
                    created_at BIGINT DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS interactions (
                    id SERIAL PRIMARY KEY,
                    submission_id INTEGER NOT NULL,
                    supporter_key TEXT NOT NULL,
                    owner_key TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    reward_lc INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'approved',
                    created_at BIGINT DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS coupons (
                    code TEXT PRIMARY KEY,
                    amount_lc INTEGER NOT NULL,
                    uses_left INTEGER DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS web_access_codes (
                    code TEXT PRIMARY KEY,
                    tiktok_user TEXT NOT NULL,
                    tiktok_display TEXT NOT NULL,
                    created_at BIGINT DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS sponsors (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    banner_url TEXT DEFAULT '',
                    target_url TEXT DEFAULT ''
                );
                """
            )
        conn.commit()
    finally:
        conn.close()


def verify_init_data(init_data: str) -> dict | None:
    if not init_data:
        return None
    vals = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = vals.pop("hash", None)
    if not received_hash:
        return None
    data_check_arr = [f"{k}={vals[k]}" for k in sorted(vals.keys())]
    data_check_string = "\n".join(data_check_arr)
    secret_key = hmac.new(
        b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    computed_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(computed_hash, received_hash):
        return None
    user_raw = vals.get("user")
    if not user_raw:
        return None
    return json.loads(user_raw)


def resolve_user(request_data: dict, headers) -> dict | None:
    init_data = headers.get(
        "X-Telegram-Init-Data") or request_data.get("init_data") or ""
    tg_user = verify_init_data(init_data)
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if tg_user and tg_user.get("id"):
                tg_id = int(tg_user["id"])
                cur.execute("SELECT * FROM users WHERE tg_id = %s", (tg_id,))
                row = cur.fetchone()
                if row:
                    return dict(row)
                return {
                    "registered": False,
                    "tg_id": tg_id,
                    "user_key": f"tg_{tg_id}",
                    "username": tg_user.get("username", ""),
                    "first_name": tg_user.get("first_name", ""),
                }

            access_code = (
                headers.get("X-Access-Code")
                or request_data.get("access_code")
                or ""
            ).strip()
            if access_code:
                cur.execute(
                    "SELECT * FROM web_access_codes WHERE code = %s", (access_code,))
                acc = cur.fetchone()
                if acc:
                    key = f"web_{acc['code']}"
                    cur.execute(
                        "SELECT * FROM users WHERE user_key = %s", (key,))
                    row = cur.fetchone()
                    if row:
                        return dict(row)
                    now = int(time.time())
                    cur.execute(
                        """
                        INSERT INTO users (user_key, tiktok_user, tiktok_display, role, created_at)
                        VALUES (%s, %s, %s, 'member', %s)
                        ON CONFLICT (user_key) DO NOTHING
                        RETURNING *
                        """,
                        (key, acc["tiktok_user"], acc["tiktok_display"], now),
                    )
                    conn.commit()
                    created = cur.fetchone()
                    if created:
                        return dict(created)
        return None
    finally:
        conn.close()


async def serve_index(request: web.Request) -> web.Response:
    if WEBAPP_FILE.exists():
        return web.FileResponse(WEBAPP_FILE)
    return web.Response(text="Comunidad Wampira CW activa", status=200)


async def api_boot(request: web.Request) -> web.Response:
    try:
        body = await request.json() if request.can_read_body else {}
    except Exception:
        body = {}
    user = resolve_user(body, request.headers)
    if not user:
        return web.json_response({"ok": False, "error": "Sesión no detectada"})
    if user.get("registered") is False:
        return web.json_response({"ok": True, "registered": False})

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.*, u.tiktok_user, u.tiktok_display
                FROM submissions s
                LEFT JOIN users u ON u.user_key = s.owner_key
                WHERE s.owner_key <> %s
                ORDER BY s.id DESC LIMIT 20
                """,
                (user["user_key"],),
            )
            feed = [dict(r) for r in cur.fetchall()]

            cur.execute(
                """
                SELECT i.id, i.action_type, u.tiktok_user AS supporter_tiktok, u.tiktok_display AS supporter_name
                FROM interactions i
                LEFT JOIN users u ON u.user_key = i.supporter_key
                WHERE i.owner_key = %s AND i.status = 'pending'
                ORDER BY i.id DESC
                """,
                (user["user_key"],),
            )
            pending = [dict(r) for r in cur.fetchall()]

            cur.execute("SELECT COUNT(*) AS cnt FROM users")
            total_users = cur.fetchone()["cnt"]
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE is_vip = TRUE")
            total_vips = cur.fetchone()["cnt"]
            cur.execute(
                "SELECT id, name, banner_url, target_url FROM sponsors ORDER BY id DESC LIMIT 3")
            sponsors = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return web.json_response(
        {
            "ok": True,
            "registered": True,
            "user": user,
            "feed": feed,
            "pending_confirms": pending,
            "sponsors": sponsors,
            "radar": {
                "total_users": total_users,
                "active_users": total_users,
                "total_vips": total_vips,
            },
        }
    )


async def api_register(request: web.Request) -> web.Response:
    body = await request.json()
    tt_user = (body.get("tiktok_user") or "").strip()
    tt_display = (body.get("tiktok_display") or "").strip()
    ref = (body.get("ref") or "").strip()
    if not tt_user or not tt_display:
        return web.json_response({"ok": False, "error": "Completa @usuario y nombre visible"})
    if not tt_user.startswith("@"):
        tt_user = "@" + tt_user

    init_data = request.headers.get("X-Telegram-Init-Data") or ""
    tg_user = verify_init_data(init_data)
    if not tg_user or not tg_user.get("id"):
        return web.json_response({"ok": False, "error": "Abre la app desde Telegram para registrar tu cuenta"})

    tg_id = int(tg_user["id"])
    user_key = f"tg_{tg_id}"
    now = int(time.time())
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (tg_id, user_key, username, first_name, tiktok_user, tiktok_display, referred_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_key) DO UPDATE
                SET tiktok_user = EXCLUDED.tiktok_user, tiktok_display = EXCLUDED.tiktok_display
                """,
                (tg_id, user_key, tg_user.get("username", ""), tg_user.get(
                    "first_name", ""), tt_user, tt_display, ref, now),
            )
        conn.commit()
    finally:
        conn.close()
    return web.json_response({"ok": True})


async def api_submit(request: web.Request) -> web.Response:
    body = await request.json()
    user = resolve_user(body, request.headers)
    if not user or user.get("registered") is False:
        return web.json_response({"ok": False, "error": "Usuario no registrado"})

    url = (body.get("url") or "").strip()
    kind = (body.get("kind") or "video").strip()
    category = (body.get("category") or "normal").strip()
    extra_info = (body.get("extra_info") or "").strip()
    if not url:
        return web.json_response({"ok": False, "error": "Ingresa un enlace válido"})

    title = extra_info or f"{kind.upper()} · {category}"
    now = int(time.time())
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO submissions (owner_key, kind, category, title, url, extra_info, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (user["user_key"], kind, category,
                 title, url, extra_info, now),
            )
        conn.commit()
    finally:
        conn.close()
    return web.json_response({"ok": True})


async def api_support(request: web.Request) -> web.Response:
    body = await request.json()
    user = resolve_user(body, request.headers)
    if not user or user.get("registered") is False:
        return web.json_response({"ok": False, "error": "Usuario no registrado"})

    sub_id = int(body.get("submission_id") or 0)
    action_type = (body.get("action_type") or "view").strip()
    rewards = {"view": 1, "like": 2, "share": 5}
    reward = rewards.get(action_type, 1)
    now = int(time.time())

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM submissions WHERE id = %s", (sub_id,))
            sub = cur.fetchone()
            if not sub:
                return web.json_response({"ok": False, "error": "Publicación no encontrada"})

            cur.execute(
                """
                INSERT INTO interactions (submission_id, supporter_key, owner_key, action_type, reward_lc, status, created_at)
                VALUES (%s, %s, %s, %s, %s, 'approved', %s)
                """,
                (sub_id, user["user_key"], sub["owner_key"],
                 action_type, reward, now),
            )
            cur.execute(
                """
                UPDATE users
                SET lc_balance = lc_balance + %s,
                    daily_supports = daily_supports + 1,
                    weekly_supports = weekly_supports + 1
                WHERE user_key = %s
                """,
                (reward, user["user_key"]),
            )
        conn.commit()
    finally:
        conn.close()
    return web.json_response({"ok": True, "instant": True, "reward": reward})


async def api_confirm(request: web.Request) -> web.Response:
    body = await request.json()
    user = resolve_user(body, request.headers)
    if not user or user.get("registered") is False:
        return web.json_response({"ok": False, "error": "Usuario no registrado"})

    inter_id = int(body.get("interaction_id") or 0)
    approve = bool(body.get("approve"))
    new_status = "approved" if approve else "rejected"

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM interactions WHERE id = %s AND owner_key = %s",
                        (inter_id, user["user_key"]))
            inter = cur.fetchone()
            if not inter:
                return web.json_response({"ok": False, "error": "Interacción no encontrada"})
            cur.execute(
                "UPDATE interactions SET status = %s WHERE id = %s", (new_status, inter_id))
            if approve and inter["reward_lc"] > 0:
                cur.execute("UPDATE users SET lc_balance = lc_balance + %s WHERE user_key = %s",
                            (inter["reward_lc"], inter["supporter_key"]))
        conn.commit()
    finally:
        conn.close()
    return web.json_response({"ok": True})


async def api_vip_request(request: web.Request) -> web.Response:
    body = await request.json()
    user = resolve_user(body, request.headers)
    if not user or user.get("registered") is False:
        return web.json_response({"ok": False, "error": "Usuario no registrado"})
    return web.json_response({"ok": True})


async def api_coupons(request: web.Request) -> web.Response:
    body = await request.json()
    user = resolve_user(body, request.headers)
    if not user or user.get("registered") is False:
        return web.json_response({"ok": False, "error": "Usuario no registrado"})

    code = (body.get("code") or "").strip().upper()
    if not code:
        return web.json_response({"ok": False, "error": "Ingresa un código"})

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM coupons WHERE code = %s AND uses_left > 0", (code,))
            cp = cur.fetchone()
            if not cp:
                return web.json_response({"ok": False, "error": "Cupón inválido o agotado"})
            amount = int(cp["amount_lc"])
            cur.execute(
                "UPDATE coupons SET uses_left = uses_left - 1 WHERE code = %s", (code,))
            cur.execute(
                "UPDATE users SET lc_balance = lc_balance + %s WHERE user_key = %s", (amount, user["user_key"]))
        conn.commit()
    finally:
        conn.close()
    return web.json_response({"ok": True, "amount_lc": amount})


async def api_admin(request: web.Request) -> web.Response:
    body = await request.json()
    user = resolve_user(body, request.headers)
    if not user or user.get("role") not in ("owner", "admin"):
        return web.json_response({"ok": False, "error": "Sin permisos de administrador"})

    cmd = (body.get("cmd") or "").strip()
    if cmd == "create_web_access":
        tt_user = (body.get("tiktok_user") or "").strip()
        tt_display = (body.get("tiktok_display") or "").strip() or tt_user
        if not tt_user:
            return web.json_response({"ok": False, "error": "Falta @usuario"})
        code = secrets.token_hex(4).upper()
        now = int(time.time())
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO web_access_codes (code, tiktok_user, tiktok_display, created_at) VALUES (%s, %s, %s, %s)",
                    (code, tt_user, tt_display, now),
                )
            conn.commit()
        finally:
            conn.close()
        return web.json_response({"ok": True, "code": code, "magic_link": f"{WEBAPP_URL}/?acceso={code}"})

    return web.json_response({"ok": False, "error": "Comando no soportado"})


async def api_admin_pdf(request: web.Request) -> web.Response:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT tiktok_display, tiktok_user, lc_balance, is_vip FROM users ORDER BY lc_balance DESC LIMIT 50")
            rows = cur.fetchall()
    finally:
        conn.close()
    lines = ["Reporte Comunidad Wampira CW",
             "================================"]
    for r in rows:
        lines.append(
            f"{r['tiktok_display']} ({r['tiktok_user']}) - {r['lc_balance']} LC - VIP: {r['is_vip']}")
    return web.Response(text="\n".join(lines), content_type="text/plain")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    ref = context.args[0] if context.args else ""
    app_url = f"{WEBAPP_URL}/?ref={ref}" if ref else WEBAPP_URL
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton(
            "🦇 Abrir Comunidad Wampira CW", web_app=WebAppInfo(url=app_url))]]
    )
    await update.message.reply_text(
        "¡Bienvenido a *Comunidad Wampira CW*! Toca el botón para abrir la Mini App.",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


async def cmd_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton(
            "📊 Abrir Panel CW", web_app=WebAppInfo(url=WEBAPP_URL))]]
    )
    await update.message.reply_text("Panel de Comunidad Wampira CW:", reply_markup=keyboard)


async def text_fallback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("🦇 Abrir Mini App CW",
                               web_app=WebAppInfo(url=WEBAPP_URL))]]
    )
    await update.message.reply_text(
        "Usa la Mini App de Comunidad Wampira CW con el botón de abajo:",
        reply_markup=keyboard,
    )


async def post_init(application: Application) -> None:
    await application.bot.delete_webhook(drop_pending_updates=True)
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Abrir Comunidad Wampira CW"),
            BotCommand("panel", "Abrir panel de apoyos y LC"),
        ]
    )


async def run_all() -> None:
    init_db()

    ptb_app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    ptb_app.add_handler(CommandHandler("start", cmd_start))
    ptb_app.add_handler(CommandHandler("panel", cmd_panel))
    ptb_app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, text_fallback))

    aio_app = web.Application()
    aio_app.router.add_get("/", serve_index)
    aio_app.router.add_post("/api/boot", api_boot)
    aio_app.router.add_post("/api/register", api_register)
    aio_app.router.add_post("/api/submit", api_submit)
    aio_app.router.add_post("/api/support", api_support)
    aio_app.router.add_post("/api/confirm", api_confirm)
    aio_app.router.add_post("/api/vip/request", api_vip_request)
    aio_app.router.add_post("/api/coupons", api_coupons)
    aio_app.router.add_post("/api/admin", api_admin)
    aio_app.router.add_get("/api/admin/pdf", api_admin_pdf)

    runner = web.AppRunner(aio_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info("Servidor HTTP corriendo en puerto %s", PORT)

    await ptb_app.initialize()
    await ptb_app.start()
    await ptb_app.updater.start_polling(drop_pending_updates=True)

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await ptb_app.updater.stop()
        await ptb_app.stop()
        await ptb_app.shutdown()
        await runner.cleanup()


def main() -> None:
    asyncio.run(run_all())


if __name__ == "__main__":
    main()

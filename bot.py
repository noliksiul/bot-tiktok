# ==============================================================================
# MÓDULO 1: IMPORTACIONES, CONFIGURACIÓN, CANALES Y REGLAS ECONÓMICAS prueba1
# Define librerías, variables de entorno de Render, IDs de canales/grupos de
# Telegram y reglas de Lord Coins (LC), apoyos, VIP y cupones.
# ==============================================================================
import os
import re
import json
import uuid
import hmac
import hashlib
import asyncio
import logging
from urllib.parse import parse_qsl, quote
from datetime import datetime, timedelta, timezone

import aiohttp
import psycopg2
from psycopg2.extras import RealDictCursor
from fpdf import FPDF
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ComunidadWampira")

# Credenciales y entorno del servicio en Render (usa BOT_TOKEN de entorno o respaldo)
BOT_TOKEN = (
    os.environ.get("BOT_TOKEN", "").strip()
    or "6564290496:AAFfyjhNUHMQaryJgMxK-gBNGkJX41Cay0A"
)
DATABASE_URL = (
    os.environ.get("DATABASE_URL", "").strip()
    or os.environ.get("EXTERNAL_DATABASE_URL", "").strip()
)
WEBAPP_URL = os.environ.get(
    "WEBAPP_URL", "https://bot-tiktok-8d3y.onrender.com").strip().rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))

# ID de Telegram del dueño del sistema (Comunidad Wampira CW)
OWNER_ID = 890166032

# IDs de canales y grupos oficiales de Telegram
CH_SHOP_ML = -1004474995200
CH_GENERAL = -1003468913370
CH_NOTICIAS = -1005996967004
GRP_AMISTAD = -5060781672
GRP_VIP = -5473288922

# Canales/grupos obligatorios para verificar membresía antes de entrar a la Mini App
REQUIRED_CHATS = [
    {"id": CH_SHOP_ML, "name": "TikTok Shop y Mercado Libre",
        "url": "https://t.me/+reemplazar_shop"},
    {"id": CH_GENERAL, "name": "Registro Videos y Lives CW",
        "url": "https://t.me/+reemplazar_general"},
    {"id": CH_NOTICIAS, "name": "Noticias Comunidad Wampira",
        "url": "https://t.me/+reemplazar_noticias"},
    {"id": GRP_AMISTAD, "name": "Grupo Amor y Amistad CW",
        "url": "https://t.me/+reemplazar_amistad"},
]

# Parámetros de economía VIP, promociones de LIVE, cupones y recompensas de video
VIP_WEEKLY_DROPS = [38, 37, 38, 37]
VIP_DAILY_GOAL = 10
COST_LIVE_NORMAL = 5
COST_LIVE_MASSIVE = 15
COST_PROFILE_FOLLOW = 3
ADMIN_MONTHLY_COUPON_LIMIT = 500

VIDEO_REWARDS = {
    "view": 1,
    "like": 2,
    "share": 5,
    "combo": 8
}


# ==============================================================================
# MÓDULO 2: BASE DE DATOS POSTGRESQL Y FUNCIONES AUXILIARES
# Abre conexiones a PostgreSQL, crea tablas, consulta oEmbed de TikTok, valida
# init_data de Telegram WebApp, notifica al dueño, revisa canales y refresca VIP.
# ==============================================================================

# Abre y devuelve una conexión activa a PostgreSQL con filas tipo diccionario
def get_db():
    if not DATABASE_URL or not (DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")):
        raise RuntimeError(
            "DATABASE_URL no está configurada o no empieza con postgresql://")
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    conn.autocommit = True
    return conn


# Crea todas las tablas necesarias en PostgreSQL si todavía no existen
def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_key TEXT PRIMARY KEY,
        tg_id BIGINT UNIQUE,
        tiktok_user TEXT UNIQUE NOT NULL,
        tiktok_display TEXT NOT NULL,
        role TEXT DEFAULT 'user',
        lc_balance NUMERIC(10,2) DEFAULT 10,
        referral_personal_lc NUMERIC(10,2) DEFAULT 0,
        referral_pool_lc NUMERIC(10,2) DEFAULT 0,
        referred_by TEXT,
        family_id INTEGER,
        is_vip BOOLEAN DEFAULT FALSE,
        vip_expires_at TIMESTAMPTZ,
        vip_weeks_claimed INTEGER DEFAULT 0,
        daily_supports INTEGER DEFAULT 0,
        last_support_date DATE,
        weekly_supports INTEGER DEFAULT 0,
        web_access_code TEXT UNIQUE,
        daily_broadcasts INTEGER DEFAULT 0,
        last_broadcast_date DATE,
        admin_coupons_month TEXT,
        admin_coupons_used NUMERIC(10,2) DEFAULT 0,
        is_banned BOOLEAN DEFAULT FALSE,
        last_active TIMESTAMPTZ DEFAULT NOW(),
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS families (
        id SERIAL PRIMARY KEY,
        name TEXT UNIQUE NOT NULL,
        leader_key TEXT NOT NULL,
        is_vip BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS submissions (
        id SERIAL PRIMARY KEY,
        owner_key TEXT NOT NULL,
        kind TEXT NOT NULL,
        category TEXT NOT NULL,
        url TEXT NOT NULL,
        title TEXT,
        thumbnail TEXT,
        extra_info TEXT,
        active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS interactions (
        id SERIAL PRIMARY KEY,
        submission_id INTEGER NOT NULL,
        supporter_key TEXT NOT NULL,
        owner_key TEXT NOT NULL,
        action_type TEXT NOT NULL,
        reward_lc NUMERIC(10,2) NOT NULL,
        proof_note TEXT,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(submission_id, supporter_key)
    );

    CREATE TABLE IF NOT EXISTS vip_requests (
        id SERIAL PRIMARY KEY,
        user_key TEXT NOT NULL,
        tiktok_user TEXT NOT NULL,
        tiktok_display TEXT NOT NULL,
        proof_url TEXT,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS coupons (
        code TEXT PRIMARY KEY,
        creator_key TEXT NOT NULL,
        amount_lc NUMERIC(10,2) NOT NULL,
        max_uses INTEGER NOT NULL,
        used_count INTEGER DEFAULT 0,
        active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS coupon_redemptions (
        code TEXT NOT NULL,
        user_key TEXT NOT NULL,
        redeemed_at TIMESTAMPTZ DEFAULT NOW(),
        PRIMARY KEY (code, user_key)
    );

    CREATE TABLE IF NOT EXISTS unfollow_reports (
        id SERIAL PRIMARY KEY,
        reporter_key TEXT NOT NULL,
        target_tiktok TEXT NOT NULL,
        note TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS sponsors (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL,
        banner_url TEXT NOT NULL,
        target_url TEXT NOT NULL,
        clicks INTEGER DEFAULT 0,
        active BOOLEAN DEFAULT TRUE
    );

    CREATE TABLE IF NOT EXISTS finance_ledger (
        id SERIAL PRIMARY KEY,
        entry_type TEXT NOT NULL,
        concept TEXT NOT NULL,
        amount_mxn NUMERIC(10,2) NOT NULL,
        related_user TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );
    """)
    cur.close()
    conn.close()


# Obtiene título, miniatura y autor de un enlace de TikTok mediante oEmbed
async def fetch_tiktok_oembed(url: str):
    api = f"https://www.tiktok.com/oembed?url={quote(url, safe='')}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=8) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return {
                        "title": data.get("title", "Video TikTok")[:120],
                        "thumbnail": data.get("thumbnail_url", ""),
                        "author": data.get("author_unique_id", "")
                    }
    except Exception as e:
        logger.warning(f"oEmbed error: {e}")
    return {"title": "Contenido TikTok CW", "thumbnail": "", "author": ""}


# Valida la firma HMAC-SHA256 de init_data enviada por Telegram WebApp
def verify_telegram_webapp(init_data: str):
    if not init_data or not BOT_TOKEN:
        return None
    parsed = dict(parse_qsl(init_data, strict_parsing=False))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        return None
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(
        b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calc_hash = hmac.new(secret_key, data_check.encode(),
                         hashlib.sha256).hexdigest()
    if hmac.compare_digest(calc_hash, received_hash):
        return json.loads(parsed.get("user", "{}"))
    return None


# Envía notificaciones importantes por Telegram al dueño (OWNER_ID)
async def notify_owner(app: Application, text: str, reply_markup=None):
    try:
        await app.bot.send_message(chat_id=OWNER_ID, text=text, parse_mode="HTML", reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"Error notificando dueño: {e}")


# Revisa en qué canales/grupos obligatorios aún no está unido el usuario
async def check_user_subscriptions(app: Application, tg_id: int):
    if tg_id == OWNER_ID:
        return []
    missing = []
    for ch in REQUIRED_CHATS:
        try:
            member = await app.bot.get_chat_member(chat_id=ch["id"], user_id=tg_id)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except Exception:
            missing.append(ch)
    return missing


# Reinicia contadores diarios, revisa expiración VIP y otorga drops semanales VIP
def refresh_user_daily_and_vip(cur, user: dict):
    now = datetime.now(timezone.utc)
    today = now.date()

    if user["last_support_date"] != today:
        cur.execute("UPDATE users SET daily_supports = 0, last_support_date = %s WHERE user_key = %s",
                    (today, user["user_key"]))
        user["daily_supports"] = 0

    if user["last_broadcast_date"] != today:
        cur.execute("UPDATE users SET daily_broadcasts = 0, last_broadcast_date = %s WHERE user_key = %s",
                    (today, user["user_key"]))
        user["daily_broadcasts"] = 0

    if user["is_vip"] and user["vip_expires_at"] and user["vip_expires_at"] < now:
        cur.execute(
            "UPDATE users SET is_vip = FALSE WHERE user_key = %s", (user["user_key"],))
        user["is_vip"] = False

    if user["is_vip"] and user["vip_expires_at"] and user["vip_weeks_claimed"] < 4:
        start_vip = user["vip_expires_at"] - timedelta(days=30)
        elapsed_weeks = min(4, int((now - start_vip).days // 7) + 1)
        if elapsed_weeks > user["vip_weeks_claimed"] and user["daily_supports"] >= VIP_DAILY_GOAL:
            drop_lc = VIP_WEEKLY_DROPS[user["vip_weeks_claimed"]]
            cur.execute("""
                UPDATE users
                SET lc_balance = lc_balance + %s, vip_weeks_claimed = vip_weeks_claimed + 1
                WHERE user_key = %s
            """, (drop_lc, user["user_key"]))
            user["lc_balance"] = float(user["lc_balance"]) + drop_lc
            user["vip_weeks_claimed"] += 1

    return user


# ==============================================================================
# MÓDULO 3: COMANDOS Y CALLBACKS DEL BOT DE TELEGRAM
# Gestiona /start, verificación de suscripciones a canales y aprobación/rechazo VIP.
# ==============================================================================

# Comando /start: exige unirse a canales obligatorios o abre la Mini Web App
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    ref_param = context.args[0] if context.args else ""

    missing = await check_user_subscriptions(context.application, user.id)
    if missing:
        buttons = [[InlineKeyboardButton(
            f"Unirme a {m['name']}", url=m["url"])] for m in missing]
        buttons.append([InlineKeyboardButton(
            "✅ Ya me uní, verificar", callback_data=f"verify_sub:{ref_param}")])
        await update.message.reply_text(
            "🦇 <b>Bienvenido a Comunidad Wampira CW</b>\n\n"
            "Para entrar a nuestra red orgánica de creadores, únete primero a nuestros canales oficiales:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return

    webapp_link = f"{WEBAPP_URL}/?ref={quote(ref_param)}" if ref_param else WEBAPP_URL
    kb = [[InlineKeyboardButton(
        "🦇 Abrir Comunidad Wampira CW", web_app=WebAppInfo(url=webapp_link))]]
    await update.message.reply_text(
        "🦇 <b>¡Acceso verificado a Comunidad Wampira CW!</b>\n\n"
        "Impulsa tu talento de forma 100% orgánica y real. Abre la Mini App:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb)
    )


# Callback del botón de verificación de canales tras ejecutar /start
async def cb_verify_sub(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ref_param = query.data.split(":", 1)[1] if ":" in query.data else ""
    missing = await check_user_subscriptions(context.application, query.from_user.id)
    if missing:
        await query.answer("Aún faltan canales por unirte. Revisa la lista.", show_alert=True)
        return
    webapp_link = f"{WEBAPP_URL}/?ref={quote(ref_param)}" if ref_param else WEBAPP_URL
    kb = [[InlineKeyboardButton(
        "🦇 Entrar a la Mini Web App", web_app=WebAppInfo(url=webapp_link))]]
    await query.edit_message_text(
        "✅ <b>¡Suscripción confirmada!</b> Ya puedes entrar a Comunidad Wampira CW:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb)
    )


# Callback del dueño (vip_ok / vip_no) para aprobar o rechazar solicitudes VIP
async def cb_vip_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("Solo el Dueño puede aprobar VIP.", show_alert=True)
        return
    await query.answer()
    action, req_id = query.data.split(":")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM vip_requests WHERE id = %s", (int(req_id),))
    req = cur.fetchone()
    if not req or req["status"] != "pending":
        await query.edit_message_text("⚠️ Esta solicitud ya fue procesada.")
        cur.close()
        conn.close()
        return

    if action == "vip_ok":
        expires = datetime.now(timezone.utc) + timedelta(days=30)
        cur.execute(
            "UPDATE vip_requests SET status = 'approved' WHERE id = %s", (req["id"],))
        cur.execute("""
            UPDATE users
            SET is_vip = TRUE, vip_expires_at = %s, vip_weeks_claimed = 0
            WHERE user_key = %s
            RETURNING tg_id
        """, (expires, req["user_key"]))
        u = cur.fetchone()

        invite_link = ""
        try:
            link_obj = await context.application.bot.create_chat_invite_link(
                chat_id=GRP_VIP,
                member_limit=1,
                expire_date=datetime.now(timezone.utc) + timedelta(hours=24)
            )
            invite_link = link_obj.invite_link
        except Exception as e:
            logger.error(f"Error link VIP: {e}")

        if u and u["tg_id"]:
            msg = (
                "👑 <b>¡Felicidades! Tu Membresía VIP (30 días) en Comunidad Wampira CW fue APROBADA.</b>\n\n"
                "• Tu interfaz dorada/carmesí ya está activa en la Mini App.\n"
                "• Recibirás tus <b>150 LC</b> en 4 entregas semanales cumpliendo tus 10 apoyos diarios.\n"
            )
            if invite_link:
                msg += f"\n🔐 <b>Tu enlace único de 1 solo uso al Grupo Privado VIP:</b>\n{invite_link}"
            await context.application.bot.send_message(chat_id=u["tg_id"], text=msg, parse_mode="HTML")

        await query.edit_message_text(f"✅ VIP APROBADO (30 días) para {req['tiktok_user']} ({req['tiktok_display']}).")
    else:
        cur.execute(
            "UPDATE vip_requests SET status = 'rejected' WHERE id = %s", (req["id"],))
        await query.edit_message_text(f"❌ Solicitud VIP rechazada para {req['tiktok_user']}.")
    cur.close()
    conn.close()
    # ==============================================================================
# MÓDULO 4: AUTENTICACIÓN, ARRANQUE DE MINI APP (/api/boot) Y REGISTRO (/api/register)
# Resuelve sesión por Telegram WebApp o código web, entrega el estado inicial de la
# Mini App y registra nuevos creadores validando duplicados e hitos.
# ==============================================================================

# Identifica si el usuario entra por Telegram WebApp (init_data) o código web


def resolve_auth(request, body: dict):
    init_data = request.headers.get(
        "X-Telegram-Init-Data") or body.get("init_data", "")
    tg_user = verify_telegram_webapp(init_data)
    if tg_user:
        tg_id = int(tg_user["id"])
        return {"mode": "tg", "tg_id": tg_id, "user_key": f"tg_{tg_id}", "is_owner": tg_id == OWNER_ID}

    access_code = (request.headers.get("X-Access-Code")
                   or body.get("access_code", "")).strip().upper()
    if access_code:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM users WHERE web_access_code = %s AND is_banned = FALSE", (access_code,))
        u = cur.fetchone()
        cur.close()
        conn.close()
        if u:
            return {"mode": "web", "tg_id": None, "user_key": u["user_key"], "is_owner": False}
    return None


# POST /api/boot: carga perfil, feed de apoyos, confirmaciones, referidos y radar
async def api_boot(request):
    body = await request.json() if request.can_read_body else {}
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False, "need_login": True}, status=401)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_key = %s", (auth["user_key"],))
    user = cur.fetchone()

    if not user:
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True, "registered": False, "is_owner": auth["is_owner"]})

    if user["is_banned"]:
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "banned": True}, status=403)

    if auth["is_owner"] and user["role"] != "owner":
        cur.execute(
            "UPDATE users SET role = 'owner', is_vip = TRUE WHERE user_key = %s", (auth["user_key"],))
        user["role"] = "owner"
        user["is_vip"] = True

    user = refresh_user_daily_and_vip(cur, user)
    cur.execute(
        "UPDATE users SET last_active = NOW() WHERE user_key = %s", (auth["user_key"],))

    cur.execute("""
        SELECT s.*, u.tiktok_user, u.tiktok_display, u.is_vip AS owner_vip
        FROM submissions s
        JOIN users u ON s.owner_key = u.user_key
        WHERE s.active = TRUE
          AND s.owner_key != %s
          AND s.id NOT IN (SELECT submission_id FROM interactions WHERE supporter_key = %s)
        ORDER BY (s.category = 'live_vip') DESC, u.is_vip DESC, s.created_at DESC
        LIMIT 40
    """, (auth["user_key"], auth["user_key"]))
    feed = [dict(r) for r in cur.fetchall()]

    cur.execute("""
        SELECT i.*, u.tiktok_user AS supporter_tiktok, u.tiktok_display AS supporter_name, s.title AS sub_title
        FROM interactions i
        JOIN users u ON i.supporter_key = u.user_key
        JOIN submissions s ON i.submission_id = s.id
        WHERE i.owner_key = %s AND i.status = 'pending'
        ORDER BY i.created_at DESC
    """, (auth["user_key"],))
    pending_confirms = [dict(r) for r in cur.fetchall()]

    cur.execute("""
        SELECT tiktok_user, tiktok_display, weekly_supports,
               (last_active >= NOW() - INTERVAL '7 days') AS is_active
        FROM users WHERE referred_by = %s
    """, (auth["user_key"],))
    referrals = [dict(r) for r in cur.fetchall()]

    cur.execute("""
        SELECT
            COUNT(*) AS total_users,
            COUNT(*) FILTER (WHERE last_active >= NOW() - INTERVAL '7 days') AS active_users,
            COUNT(*) FILTER (WHERE is_vip = TRUE) AS total_vips,
            COUNT(*) FILTER (WHERE is_vip = TRUE AND last_active >= NOW() - INTERVAL '7 days') AS active_vips
        FROM users
    """)
    radar = dict(cur.fetchone())
    cur.execute("SELECT COUNT(*) AS total_families FROM families")
    radar["total_families"] = cur.fetchone()["total_families"]

    cur.execute("SELECT * FROM sponsors WHERE active = TRUE ORDER BY id DESC")
    sponsors = [dict(r) for r in cur.fetchall()]

    cur.close()
    conn.close()

    for item in feed + pending_confirms:
        if item.get("created_at"):
            item["created_at"] = item["created_at"].isoformat()
    if user.get("vip_expires_at"):
        user["vip_expires_at"] = user["vip_expires_at"].isoformat()
    if user.get("last_support_date"):
        user["last_support_date"] = str(user["last_support_date"])
    if user.get("last_broadcast_date"):
        user["last_broadcast_date"] = str(user["last_broadcast_date"])
    if user.get("last_active"):
        user["last_active"] = user["last_active"].isoformat()
    if user.get("created_at"):
        user["created_at"] = user["created_at"].isoformat()

    user["lc_balance"] = float(user["lc_balance"])
    user["referral_personal_lc"] = float(user["referral_personal_lc"])
    user["referral_pool_lc"] = float(user["referral_pool_lc"])
    user["admin_coupons_used"] = float(user["admin_coupons_used"])

    return aiohttp.web.json_response({
        "ok": True,
        "registered": True,
        "user": dict(user),
        "feed": feed,
        "pending_confirms": pending_confirms,
        "referrals": referrals,
        "radar": radar,
        "sponsors": sponsors
    })


# POST /api/register: vincula cuenta de Telegram con @usuario de TikTok y referido
async def api_register(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth or auth["mode"] != "tg":
        return aiohttp.web.json_response({"ok": False, "error": "Sesión Telegram inválida"}, status=401)

    tt_user = re.sub(r"[^a-zA-Z0-9._]", "",
                     body.get("tiktok_user", "").strip().lstrip("@")).lower()
    tt_display = body.get("tiktok_display", "").strip()[:40]
    ref_code = body.get("ref", "").strip()

    if not tt_user or not tt_display:
        return aiohttp.web.json_response({"ok": False, "error": "Ingresa tu @usuario y tu nombre visible en TikTok"}, status=400)

    tt_handle = f"@{tt_user}"
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "SELECT user_key, tg_id FROM users WHERE tiktok_user = %s", (tt_handle,))
    existing = cur.fetchone()
    if existing:
        cur.close()
        conn.close()
        await notify_owner(
            request.app["bot_app"],
            f"🚨 <b>Alerta Anti-Duplicados:</b> El usuario TG <code>{auth['tg_id']}</code> intentó registrar <b>{tt_handle}</b>, ya vinculado a <code>{existing['user_key']}</code>."
        )
        return aiohttp.web.json_response({"ok": False, "error": "Ese @usuario de TikTok ya está vinculado a otra cuenta."}, status=409)

    role = "owner" if auth["is_owner"] else "user"
    is_vip = True if auth["is_owner"] else False
    cur.execute("""
        INSERT INTO users (user_key, tg_id, tiktok_user, tiktok_display, role, is_vip, referred_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (auth["user_key"], auth["tg_id"], tt_handle, tt_display, role, is_vip, ref_code or None))

    cur.execute("SELECT COUNT(*) AS c FROM users")
    total = cur.fetchone()["c"]
    cur.close()
    conn.close()

    if total in (100, 250, 500, 750, 1000) or total % 500 == 0:
        await notify_owner(request.app["bot_app"], f"📈 <b>Hito de Crecimiento:</b> ¡Ya somos <b>{total} miembros</b> en Comunidad Wampira CW!")

    return aiohttp.web.json_response({"ok": True})


# ==============================================================================
# MÓDULO 5: PUBLICACIONES, APOYOS, CONFIRMACIONES Y REPARTICIÓN DE REFERIDOS
# Publica videos/lives en canales y alertas, registra apoyos y recompensas LC,
# confirma acciones pendientes y reparte el bote semanal de referidos.
# ==============================================================================

# POST /api/submit: publica video o promoción de LIVE y difunde en canales/alertas
async def api_submit(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False, "error": "No autorizado"}, status=401)

    kind = body.get("kind", "video")
    category = body.get("category", "normal")
    url = body.get("url", "").strip()
    extra_info = body.get("extra_info", "").strip()[:160]

    if not url.startswith("http"):
        return aiohttp.web.json_response({"ok": False, "error": "Enlace inválido"}, status=400)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_key = %s", (auth["user_key"],))
    user = cur.fetchone()
    is_owner = (user["role"] == "owner")

    if category == "ml" and not (user["is_vip"] or is_owner):
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "Mercado Libre es exclusivo para miembros VIP."}, status=403)

    if category == "live_vip" and not (user["is_vip"] or is_owner):
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "La alerta masiva de LIVE es exclusiva VIP."}, status=403)

    cost = 0
    if kind == "live":
        cost = 0 if is_owner else (
            COST_LIVE_MASSIVE if category == "live_vip" else COST_LIVE_NORMAL)
        if float(user["lc_balance"]) < cost:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": f"Necesitas {cost} LC para promocionar este LIVE."}, status=400)
        if cost > 0:
            cur.execute(
                "UPDATE users SET lc_balance = lc_balance - %s WHERE user_key = %s", (cost, auth["user_key"]))

    meta = await fetch_tiktok_oembed(url) if kind == "video" else {"title": f"{user['tiktok_display']} ({user['tiktok_user']})", "thumbnail": ""}

    cur.execute("""
        INSERT INTO submissions (owner_key, kind, category, url, title, thumbnail, extra_info)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
    """, (auth["user_key"], kind, category, url, meta["title"], meta["thumbnail"], extra_info))

    bot_app = request.app["bot_app"]
    target_chat = CH_SHOP_ML if category in ("shop", "ml") else CH_GENERAL
    tag_label = {
        "normal": "🎬 Nuevo Video",
        "shop": "🛍️ TikTok Shop",
        "ml": "📦 Mercado Libre (VIP)",
        "event": "🏆 Video de Evento / Batalla",
        "recruit": "🌟 Campaña Reclutamiento LIVE",
        "duo": "🎭 Video para Dúo / Pegar",
        "profile": "👤 Nuevo Perfil para Seguir",
        "live_normal": "🔴 LIVE Activo en Comunidad",
        "live_vip": "👑🔴 LIVE MASIVO VIP EN VIVO"
    }.get(category, "🦇 Nuevo Aporte")

    caption = (
        f"<b>{tag_label}</b>\n"
        f"👤 Creador: <b>{user['tiktok_display']}</b> ({user['tiktok_user']})\n"
        f"{f'📝 {extra_info}' + chr(10) if extra_info else ''}"
        f"🔗 {url}\n\n"
        f"🦇 Apóyalo y gana Lord Coins en Comunidad Wampira CW."
    )
    try:
        await bot_app.bot.send_message(chat_id=target_chat, text=caption, parse_mode="HTML")
    except Exception as e:
        logger.warning(f"Error publicando en canal {target_chat}: {e}")

    if category == "live_vip":
        cur.execute(
            "SELECT tg_id FROM users WHERE tg_id IS NOT NULL AND is_banned = FALSE")
        targets = cur.fetchall()
        for t in targets:
            try:
                await bot_app.bot.send_message(
                    chat_id=t["tg_id"],
                    text=f"👑🔴 <b>¡ALERTA LIVE VIP!</b>\n<b>{user['tiktok_display']}</b> ({user['tiktok_user']}) está en vivo ahora:\n{url}",
                    parse_mode="HTML"
                )
            except Exception:
                pass

    cur.close()
    conn.close()
    return aiohttp.web.json_response({"ok": True})


# POST /api/support: registra apoyo en video/perfil, acredita o deja pendiente y reparte comisión
async def api_support(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False, "error": "No autorizado"}, status=401)

    sub_id = int(body.get("submission_id", 0))
    action_type = body.get("action_type", "view")
    proof_note = body.get("proof_note", "").strip()[:180]

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM submissions WHERE id = %s", (sub_id,))
    sub = cur.fetchone()
    if not sub or sub["owner_key"] == auth["user_key"]:
        cur.close()
        conn.close()
        await notify_owner(request.app["bot_app"], f"🚨 <b>Sospecha de auto-apoyo:</b> <code>{auth['user_key']}</code> intentó apoyar publicación {sub_id}.")
        return aiohttp.web.json_response({"ok": False, "error": "No puedes apoyar tu propio contenido."}, status=400)

    if action_type == "profile_view":
        reward = 1
        instant = True
    elif action_type == "profile_follow":
        reward = COST_PROFILE_FOLLOW
        instant = False
    else:
        reward = VIDEO_REWARDS.get(action_type, 1)
        instant = (action_type == "view")

    status = "approved" if instant else "pending"
    try:
        cur.execute("""
            INSERT INTO interactions (submission_id, supporter_key, owner_key, action_type, reward_lc, proof_note, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (sub_id, auth["user_key"], sub["owner_key"], action_type, reward, proof_note, status))
    except Exception:
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "Ya registraste apoyo en esta publicación."}, status=409)

    cur.execute("""
        UPDATE users
        SET daily_supports = daily_supports + 1, weekly_supports = weekly_supports + 1
        WHERE user_key = %s
        RETURNING tiktok_user, tiktok_display, referred_by
    """, (auth["user_key"],))
    supporter = cur.fetchone()

    if instant:
        cur.execute("UPDATE users SET lc_balance = lc_balance + %s WHERE user_key = %s",
                    (reward, auth["user_key"]))
        if supporter["referred_by"]:
            comm = round(reward * 0.10, 2)
            half = round(comm / 2, 2)
            cur.execute("""
                UPDATE users
                SET lc_balance = lc_balance + %s,
                    referral_personal_lc = referral_personal_lc + %s,
                    referral_pool_lc = referral_pool_lc + %s
                WHERE user_key = %s
            """, (half, half, comm - half, supporter["referred_by"]))
    else:
        cur.execute("SELECT tg_id FROM users WHERE user_key = %s",
                    (sub["owner_key"],))
        owner_u = cur.fetchone()
        if owner_u and owner_u["tg_id"]:
            try:
                await request.app["bot_app"].bot.send_message(
                    chat_id=owner_u["tg_id"],
                    text=(
                        f"🦇 <b>Nueva verificación pendiente</b>\n"
                        f"<b>{supporter['tiktok_display']}</b> ({supporter['tiktok_user']}) reportó acción: <b>{action_type.upper()}</b> (+{reward} LC).\n"
                        f"Abre tu Mini App en la pestaña <b>Comunidad</b> para confirmar."
                    ),
                    parse_mode="HTML"
                )
            except Exception:
                pass

    cur.close()
    conn.close()
    return aiohttp.web.json_response({"ok": True, "instant": instant, "reward": reward})


# POST /api/confirm: aprueba o rechaza apoyos pendientes y mueve LC y comisiones
async def api_confirm_interaction(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False, "error": "No autorizado"}, status=401)

    inter_id = int(body.get("interaction_id", 0))
    approve = bool(body.get("approve", False))

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM interactions WHERE id = %s AND owner_key = %s AND status = 'pending'",
                (inter_id, auth["user_key"]))
    inter = cur.fetchone()
    if not inter:
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "Solicitud no encontrada"}, status=404)

    if not approve:
        cur.execute(
            "UPDATE interactions SET status = 'rejected' WHERE id = %s", (inter_id,))
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True})

    cur.execute(
        "SELECT role, lc_balance FROM users WHERE user_key = %s", (auth["user_key"],))
    owner_u = cur.fetchone()
    reward = float(inter["reward_lc"])

    if owner_u["role"] != "owner":
        if float(owner_u["lc_balance"]) < reward:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": f"Saldo insuficiente ({reward} LC requeridos) para confirmar."}, status=400)
        cur.execute("UPDATE users SET lc_balance = lc_balance - %s WHERE user_key = %s",
                    (reward, auth["user_key"]))

    cur.execute(
        "UPDATE interactions SET status = 'approved' WHERE id = %s", (inter_id,))
    cur.execute("""
        UPDATE users SET lc_balance = lc_balance + %s
        WHERE user_key = %s
        RETURNING referred_by
    """, (reward, inter["supporter_key"]))
    sup = cur.fetchone()

    if sup and sup["referred_by"]:
        comm = round(reward * 0.10, 2)
        half = round(comm / 2, 2)
        cur.execute("""
            UPDATE users
            SET lc_balance = lc_balance + %s,
                referral_personal_lc = referral_personal_lc + %s,
                referral_pool_lc = referral_pool_lc + %s
            WHERE user_key = %s
        """, (half, half, comm - half, sup["referred_by"]))

    cur.close()
    conn.close()
    return aiohttp.web.json_response({"ok": True})


# POST /api/referrals/distribute: reparte el bote de referidos de forma equitativa o por puntos
async def api_distribute_referrals(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False}, status=401)

    mode = body.get("mode", "equal")
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT referral_pool_lc FROM users WHERE user_key = %s", (auth["user_key"],))
    leader = cur.fetchone()
    pool = float(leader["referral_pool_lc"])
    if pool <= 0:
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "No tienes fondo acumulado en el bote semanal."}, status=400)

    cur.execute("""
        SELECT user_key, weekly_supports FROM users
        WHERE referred_by = %s AND weekly_supports > 0
    """, (auth["user_key"],))
    active_refs = cur.fetchall()
    if not active_refs:
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "No tienes referidos con actividad esta semana."}, status=400)

    if mode == "equal":
        share = round(pool / len(active_refs), 2)
        for r in active_refs:
            cur.execute(
                "UPDATE users SET lc_balance = lc_balance + %s WHERE user_key = %s", (share, r["user_key"]))
    else:
        total_pts = sum(r["weekly_supports"] for r in active_refs)
        for r in active_refs:
            share = round(pool * (r["weekly_supports"] / total_pts), 2)
            cur.execute(
                "UPDATE users SET lc_balance = lc_balance + %s WHERE user_key = %s", (share, r["user_key"]))

    cur.execute(
        "UPDATE users SET referral_pool_lc = 0 WHERE user_key = %s", (auth["user_key"],))
    cur.close()
    conn.close()
    return aiohttp.web.json_response({"ok": True})


# ==============================================================================
# MÓDULO 6: SOLICITUDES VIP, CUPONES, REPORTES UNFOLLOW Y DIFUSIÓN A REFERIDOS
# Maneja solicitudes de membresía VIP, creación/canje de cupones de LC, reportes
# de unfollow y difusión de mensajes a referidos directos.
# ==============================================================================

# POST /api/vip/request: registra solicitud VIP y envía botones al dueño en Telegram
async def api_vip_request(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False}, status=401)

    proof_url = body.get("proof_url", "").strip()
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT tiktok_user, tiktok_display FROM users WHERE user_key = %s", (auth["user_key"],))
    u = cur.fetchone()
    cur.execute("""
        INSERT INTO vip_requests (user_key, tiktok_user, tiktok_display, proof_url)
        VALUES (%s, %s, %s, %s) RETURNING id
    """, (auth["user_key"], u["tiktok_user"], u["tiktok_display"], proof_url))
    req_id = cur.fetchone()["id"]
    cur.close()
    conn.close()

    kb = [[
        InlineKeyboardButton("✅ Aprobar VIP (30d)",
                             callback_data=f"vip_ok:{req_id}"),
        InlineKeyboardButton("❌ Rechazar", callback_data=f"vip_no:{req_id}")
    ]]
    await notify_owner(
        request.app["bot_app"],
        f"👑 <b>Nueva Solicitud VIP</b>\n"
        f"• TikTok: <b>{u['tiktok_user']}</b> ({u['tiktok_display']})\n"
        f"• Comprobante: {proof_url or 'Adjunto en panel'}",
        reply_markup=InlineKeyboardMarkup(kb)
    )
    return aiohttp.web.json_response({"ok": True})


# POST /api/coupons: crea o canjea cupones de Lord Coins con control de saldo/topes
async def api_coupons(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False}, status=401)

    action = body.get("action")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_key = %s", (auth["user_key"],))
    u = cur.fetchone()

    if action == "create":
        code = re.sub(r"[^A-Z0-9]", "", body.get("code", "").upper())[:16]
        amount = float(body.get("amount_lc", 0))
        max_uses = int(body.get("max_uses", 1))
        total_cost = round(amount * max_uses, 2)
        if not code or amount <= 0 or max_uses <= 0:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": "Datos de cupón inválidos."}, status=400)

        if u["role"] == "owner":
            pass
        elif u["role"] == "admin":
            ym = datetime.now(timezone.utc).strftime("%Y-%m")
            used = float(u["admin_coupons_used"]
                         ) if u["admin_coupons_month"] == ym else 0.0
            if used + total_cost > ADMIN_MONTHLY_COUPON_LIMIT:
                cur.close()
                conn.close()
                return aiohttp.web.json_response({"ok": False, "error": f"Superas tu límite mensual admin de {ADMIN_MONTHLY_COUPON_LIMIT} LC."}, status=400)
            cur.execute("UPDATE users SET admin_coupons_month = %s, admin_coupons_used = %s WHERE user_key = %s",
                        (ym, used + total_cost, auth["user_key"]))
        else:
            if float(u["lc_balance"]) < total_cost:
                cur.close()
                conn.close()
                return aiohttp.web.json_response({"ok": False, "error": f"Necesitas {total_cost} LC en tu saldo para crear este cupón."}, status=400)
            cur.execute("UPDATE users SET lc_balance = lc_balance - %s WHERE user_key = %s",
                        (total_cost, auth["user_key"]))

        cur.execute("INSERT INTO coupons (code, creator_key, amount_lc, max_uses) VALUES (%s, %s, %s, %s)",
                    (code, auth["user_key"], amount, max_uses))
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True})

    if action == "redeem":
        code = body.get("code", "").strip().upper()
        cur.execute(
            "SELECT * FROM coupons WHERE code = %s AND active = TRUE", (code,))
        c = cur.fetchone()
        if not c or c["used_count"] >= c["max_uses"]:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": "Cupón inválido o agotado."}, status=400)
        try:
            cur.execute(
                "INSERT INTO coupon_redemptions (code, user_key) VALUES (%s, %s)", (code, auth["user_key"]))
        except Exception:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": "Ya canjeaste este cupón."}, status=409)
        cur.execute(
            "UPDATE coupons SET used_count = used_count + 1 WHERE code = %s", (code,))
        cur.execute("UPDATE users SET lc_balance = lc_balance + %s WHERE user_key = %s",
                    (c["amount_lc"], auth["user_key"]))
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True, "amount_lc": float(c["amount_lc"])})


# POST /api/report_unfollow: registra reportes de unfollow y alerta al llegar a 3+
async def api_report_unfollow(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False}, status=401)

    target = "@" + re.sub(r"[^a-zA-Z0-9._]", "",
                          body.get("target_tiktok", "").lstrip("@")).lower()
    note = body.get("note", "").strip()[:160]
    if len(target) < 2:
        return aiohttp.web.json_response({"ok": False, "error": "Escribe el @usuario que te dejó de seguir."}, status=400)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT INTO unfollow_reports (reporter_key, target_tiktok, note) VALUES (%s, %s, %s)",
                (auth["user_key"], target, note))
    cur.execute(
        "SELECT COUNT(*) AS c FROM unfollow_reports WHERE target_tiktok = %s", (target,))
    count = cur.fetchone()["c"]
    cur.close()
    conn.close()

    if count >= 3:
        await notify_owner(request.app["bot_app"], f"⚠️ <b>Alerta Unfollow:</b> El usuario <b>{target}</b> ya acumula <b>{count} reportes</b> por dejar de seguir.")
    return aiohttp.web.json_response({"ok": True, "count": count})


# POST /api/broadcast_referrals: envía avisos por Telegram a referidos directos
async def api_broadcast_referrals(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False}, status=401)

    message = body.get("message", "").strip()[:250]
    if not message:
        return aiohttp.web.json_response({"ok": False, "error": "Escribe el mensaje para tus referidos."}, status=400)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_key = %s", (auth["user_key"],))
    u = cur.fetchone()
    is_owner = (u["role"] == "owner")

    if not (u["is_vip"] or u["role"] in ("admin", "owner")):
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "Función exclusiva para Miembros VIP y Agencias VIP."}, status=403)

    if not is_owner:
        if u["daily_broadcasts"] >= 2:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": "Límite máximo de 2 avisos diarios alcanzado."}, status=400)
        if u["daily_broadcasts"] == 1:
            if float(u["lc_balance"]) < 3:
                cur.close()
                conn.close()
                return aiohttp.web.json_response({"ok": False, "error": "Tu segundo aviso del día cuesta 3 LC."}, status=400)
            cur.execute(
                "UPDATE users SET lc_balance = lc_balance - 3 WHERE user_key = %s", (auth["user_key"],))

    cur.execute(
        "UPDATE users SET daily_broadcasts = daily_broadcasts + 1 WHERE user_key = %s", (auth["user_key"],))
    cur.execute(
        "SELECT tg_id FROM users WHERE referred_by = %s AND tg_id IS NOT NULL", (auth["user_key"],))
    refs = cur.fetchall()
    cur.close()
    conn.close()

    sent = 0
    for r in refs:
        try:
            await request.app["bot_app"].bot.send_message(
                chat_id=r["tg_id"],
                text=f"📢 <b>Aviso de tu líder {u['tiktok_display']} ({u['tiktok_user']}):</b>\n\n{message}",
                parse_mode="HTML"
            )
            sent += 1
        except Exception:
            pass
    return aiohttp.web.json_response({"ok": True, "sent": sent})


# ==============================================================================
# MÓDULO 7: ADMINISTRACIÓN, REPORTE PDF Y ARRANQUE DEL SERVIDOR (AIOHTTP + BOT)
# Ejecuta acciones de admin/dueño, genera el PDF ejecutivo, sirve la Mini App
# y arranca tanto el bot de Telegram como el servidor HTTP en el puerto de Render.
# ==============================================================================

# POST /api/admin: accesos web, finanzas, consulta general y gestión de usuarios
async def api_admin_actions(request):
    body = await request.json()
    auth = resolve_auth(request, body)
    if not auth:
        return aiohttp.web.json_response({"ok": False}, status=401)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT role FROM users WHERE user_key = %s",
                (auth["user_key"],))
    actor = cur.fetchone()
    if not actor or actor["role"] not in ("owner", "admin"):
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": False, "error": "Acceso denegado"}, status=403)

    cmd = body.get("cmd")

    if cmd == "create_web_access":
        tt_user = re.sub(
            r"[^a-zA-Z0-9._]", "", body.get("tiktok_user", "").strip().lstrip("@")).lower()
        tt_display = body.get("tiktok_display", tt_user).strip()[
            :40] or tt_user
        if not tt_user:
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": "Escribe el @usuario de TikTok."}, status=400)
        tt_handle = f"@{tt_user}"
        cur.execute(
            "SELECT user_key FROM users WHERE tiktok_user = %s", (tt_handle,))
        if cur.fetchone():
            cur.close()
            conn.close()
            return aiohttp.web.json_response({"ok": False, "error": "Ese @usuario ya está registrado en el sistema."}, status=409)
        code = f"CW-{uuid.uuid4().hex[:6].upper()}"
        ukey = f"web_{uuid.uuid4().hex[:8]}"
        cur.execute("""
            INSERT INTO users (user_key, tiktok_user, tiktok_display, web_access_code)
            VALUES (%s, %s, %s, %s)
        """, (ukey, tt_handle, tt_display, code))
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True, "code": code, "magic_link": f"{WEBAPP_URL}/?acceso={code}"})

    if cmd == "add_finance" and actor["role"] == "owner":
        cur.execute("""
            INSERT INTO finance_ledger (entry_type, concept, amount_mxn, related_user)
            VALUES (%s, %s, %s, %s)
        """, (body.get("entry_type"), body.get("concept"), float(body.get("amount_mxn", 0)), body.get("related_user", "")))
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True})

    if cmd == "overview":
        q = f"%{body.get('q', '').strip().lower()}%"
        cur.execute("""
            SELECT user_key, tiktok_user, tiktok_display, role, is_vip, lc_balance, web_access_code, is_banned
            FROM users
            WHERE LOWER(tiktok_user) LIKE %s OR LOWER(tiktok_display) LIKE %s
            ORDER BY created_at DESC LIMIT 50
        """, (q, q))
        users = [dict(r) for r in cur.fetchall()]
        for u in users:
            u["lc_balance"] = float(u["lc_balance"])

        finance = []
        if actor["role"] == "owner":
            cur.execute(
                "SELECT * FROM finance_ledger ORDER BY created_at DESC LIMIT 50")
            finance = [dict(r) for r in cur.fetchall()]
            for f in finance:
                f["amount_mxn"] = float(f["amount_mxn"])
                f["created_at"] = f["created_at"].isoformat()

        cur.execute(
            "SELECT target_tiktok, COUNT(*) AS reports FROM unfollow_reports GROUP BY target_tiktok ORDER BY reports DESC LIMIT 20")
        unfollows = [dict(r) for r in cur.fetchall()]

        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True, "users": users, "finance": finance, "unfollows": unfollows})

    if cmd == "update_user" and actor["role"] == "owner":
        target_key = body.get("target_key")
        if "is_vip" in body:
            exp = (datetime.now(timezone.utc) +
                   timedelta(days=30)) if body["is_vip"] else None
            cur.execute("UPDATE users SET is_vip = %s, vip_expires_at = %s, vip_weeks_claimed = 0 WHERE user_key = %s", (bool(
                body["is_vip"]), exp, target_key))
        if "role" in body and body["role"] in ("user", "admin"):
            cur.execute("UPDATE users SET role = %s WHERE user_key = %s",
                        (body["role"], target_key))
        if "is_banned" in body:
            cur.execute("UPDATE users SET is_banned = %s WHERE user_key = %s", (bool(
                body["is_banned"]), target_key))
        cur.close()
        conn.close()
        return aiohttp.web.json_response({"ok": True})

    cur.close()
    conn.close()
    return aiohttp.web.json_response({"ok": False, "error": "Acción no permitida"}, status=400)


# GET /api/admin/pdf: genera y descarga reporte_comunidad_wampira.pdf con FPDF
async def api_export_pdf(request):
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE is_vip) AS vips FROM users")
    counts = cur.fetchone()
    cur.execute(
        "SELECT entry_type, concept, amount_mxn FROM finance_ledger ORDER BY created_at DESC LIMIT 30")
    rows = cur.fetchall()
    cur.close()
    conn.close()

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Comunidad Wampira CW - Reporte Ejecutivo", ln=True)
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(
        0, 8, f"Usuarios Totales: {counts['total']} | Miembros VIP Activos: {counts['vips']}", ln=True)
    pdf.ln(5)
    for r in rows:
        pdf.cell(
            0, 7, f"[{r['entry_type']}] {r['concept']}: ${r['amount_mxn']} MXN", ln=True)

    pdf_bytes = bytes(pdf.output())
    return aiohttp.web.Response(
        body=pdf_bytes,
        content_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename=reporte_comunidad_wampira.pdf"}
    )


# GET /: entrega el archivo HTML de la Mini Web App
async def serve_index(request):
    return aiohttp.web.FileResponse("webapp/index.html")


# Punto de entrada principal: inicializa BD, arranca bot de Telegram y servidor web
async def main():
    if not BOT_TOKEN:
        raise RuntimeError(
            "Falta BOT_TOKEN en las variables de entorno de Render.")
    init_db()
    bot_app = Application.builder().token(BOT_TOKEN).build()
    bot_app.add_handler(CommandHandler("start", cmd_start))
    bot_app.add_handler(CallbackQueryHandler(
        cb_verify_sub, pattern=r"^verify_sub:"))
    bot_app.add_handler(CallbackQueryHandler(
        cb_vip_decision, pattern=r"^vip_(ok|no):"))

    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling(drop_pending_updates=True)

    web_app = aiohttp.web.Application()
    web_app["bot_app"] = bot_app
    web_app.router.add_get("/", serve_index)
    if os.path.isdir("webapp/assets"):
        web_app.router.add_static("/assets", "webapp/assets", show_index=False)
    web_app.router.add_post("/api/boot", api_boot)
    web_app.router.add_post("/api/register", api_register)
    web_app.router.add_post("/api/submit", api_submit)
    web_app.router.add_post("/api/support", api_support)
    web_app.router.add_post("/api/confirm", api_confirm_interaction)
    web_app.router.add_post("/api/referrals/distribute",
                            api_distribute_referrals)
    web_app.router.add_post("/api/vip/request", api_vip_request)
    web_app.router.add_post("/api/coupons", api_coupons)
    web_app.router.add_post("/api/report_unfollow", api_report_unfollow)
    web_app.router.add_post("/api/broadcast_referrals",
                            api_broadcast_referrals)
    web_app.router.add_post("/api/admin", api_admin_actions)
    web_app.router.add_get("/api/admin/pdf", api_export_pdf)

    runner = aiohttp.web.AppRunner(web_app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"Servidor Comunidad Wampira CW activo en puerto {PORT}")

    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())

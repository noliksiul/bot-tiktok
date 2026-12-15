import os
import json
import datetime
import sqlite3
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

# ==============================================================================
# SECCIÓN 1: RESPALDO Y RESTAURACIÓN DE BASE DE DATOS (PEGA AQUÍ TU JSON)
# ¿Para qué sirve?: Si Render reinicia la base de datos o cambias de mes,
# aquí pegas el texto JSON que te dará tu botón de Administrador y se
# restauran solos todos tus usuarios, saldos de Lord Coins, VIP y advertencias.
# ==============================================================================
BACKUP_JSON_PASTE = """
[]
"""

# ==============================================================================
# SECCIÓN 2: VARIABLES DE ENTORNO (CONEXIÓN CON RENDER)
# ¿Para qué sirve?: Lee automáticamente las llaves que guardaste en Render
# (TOKEN, DATABASE_URL, RENDER_EXTERNAL_URL, ADMIN_ID y tus 4 canales)
# sin tener que escribir contraseñas dentro del código.
# ==============================================================================
BOT_TOKEN = os.getenv("TOKEN", os.getenv("BOT_TOKEN", "")).strip()
WEBAPP_URL = os.getenv("RENDER_EXTERNAL_URL",
                       os.getenv("WEBAPP_URL", "")).rstrip("/")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)

# Lista de los 4 canales obligatorios que el usuario debe seguir para entrar
CANALES_OBLIGATORIOS = [
    {"user": os.getenv("CANAL_1_USER", ""),
     "link": os.getenv("CANAL_1_LINK", "")},
    {"user": os.getenv("CANAL_2_USER", ""),
     "link": os.getenv("CANAL_2_LINK", "")},
    {"user": os.getenv("CANAL_3_USER", ""),
     "link": os.getenv("CANAL_3_LINK", "")},
    {"user": os.getenv("CANAL_4_USER", ""),
     "link": os.getenv("CANAL_4_LINK", "")},
]
# Filtra solo los canales que sí tengan nombre configurado en Render
CANALES_OBLIGATORIOS = [c for c in CANALES_OBLIGATORIOS if c["user"]]
GRUPO_COMUNIDAD_LINK = os.getenv("GRUPO_COMUNIDAD_LINK", "")
LORCITO_IMG_URL = os.getenv("LORCITO_IMG_URL", "")

# Detecta si estás en Render (PostgreSQL) o en tu computadora (SQLite)
USE_POSTGRES = DATABASE_URL.startswith("postgres")

# ==============================================================================
# SECCIÓN 3: BASE DE DATOS AUTOMÁTICA
# ¿Para qué sirve?: Crea solas las tablas de usuarios, videos/enlaces e
# historial de movimientos apenas arranca el servidor, sin que tengas que
# configurar nada manual en PostgreSQL.
# ==============================================================================


def get_connection():
    """Abre la conexión hacia PostgreSQL en Render o SQLite en tu PC."""
    if USE_POSTGRES:
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
        return psycopg2.connect(url, cursor_factory=RealDictCursor)
    conn = sqlite3.connect("lordnolik.db", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Crea las 3 tablas principales si no existen y restaura el JSON si pegaste alguno."""
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        # Tabla 1: Usuarios (ID, TikTok, Lord Coins, VIP, Referidos, Límites diarios y Advertencias)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                tiktok_id TEXT DEFAULT '',
                credits INTEGER DEFAULT 0,
                is_vip BOOLEAN DEFAULT FALSE,
                referrer_id BIGINT NULL,
                channels_verified BOOLEAN DEFAULT FALSE,
                daily_uploads INTEGER DEFAULT 0,
                daily_ml_uploads INTEGER DEFAULT 0,
                daily_vip_interactions INTEGER DEFAULT 0,
                warnings INTEGER DEFAULT 0,
                is_banned BOOLEAN DEFAULT FALSE,
                last_reset DATE DEFAULT CURRENT_DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        # Tabla 2: Contenidos subidos (Videos TikTok, TikTok Shop, Mercado Libre VIP y Lives)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS contents (
                id SERIAL PRIMARY KEY,
                user_id BIGINT,
                tiktok_id TEXT,
                category TEXT,
                title TEXT,
                description TEXT,
                url TEXT,
                is_vip BOOLEAN DEFAULT FALSE,
                active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        # Tabla 3: Historial de movimientos (Auditoría y detector antifraude de >1,000 LC/hora)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id SERIAL PRIMARY KEY,
                user_id BIGINT,
                amount INTEGER,
                reason TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
    else:
        # Mismas 3 tablas adaptadas por si lo pruebas local en tu computadora
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                tiktok_id TEXT DEFAULT '',
                credits INTEGER DEFAULT 0,
                is_vip INTEGER DEFAULT 0,
                referrer_id INTEGER NULL,
                channels_verified INTEGER DEFAULT 0,
                daily_uploads INTEGER DEFAULT 0,
                daily_ml_uploads INTEGER DEFAULT 0,
                daily_vip_interactions INTEGER DEFAULT 0,
                warnings INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                last_reset TEXT DEFAULT CURRENT_DATE,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS contents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                tiktok_id TEXT,
                category TEXT,
                title TEXT,
                description TEXT,
                url TEXT,
                is_vip INTEGER DEFAULT 0,
                active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                amount INTEGER,
                reason TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
    conn.commit()
    cur.close()
    conn.close()
    restaurar_desde_json()


def restaurar_desde_json():
    """Lee el texto de BACKUP_JSON_PASTE y carga los usuarios en la base de datos."""
    raw = BACKUP_JSON_PASTE.strip()
    if not raw or raw == "[]":
        return
    try:
        datos = json.loads(raw)
        if not isinstance(datos, list):
            return
        conn = get_connection()
        cur = conn.cursor()
        ph = "%s" if USE_POSTGRES else "?"
        for u in datos:
            if USE_POSTGRES:
                cur.execute(f"""
                    INSERT INTO users (user_id, username, tiktok_id, credits, is_vip, referrer_id, channels_verified, warnings, is_banned)
                    VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                    ON CONFLICT (user_id) DO UPDATE SET
                        credits = EXCLUDED.credits,
                        is_vip = EXCLUDED.is_vip,
                        tiktok_id = EXCLUDED.tiktok_id,
                        warnings = EXCLUDED.warnings,
                        is_banned = EXCLUDED.is_banned;
                """, (
                    u.get("user_id"), u.get(
                        "username", ""), u.get("tiktok_id", ""),
                    u.get("credits", 0), bool(
                        u.get("is_vip", False)), u.get("referrer_id"),
                    bool(u.get("channels_verified", False)), u.get(
                        "warnings", 0), bool(u.get("is_banned", False))
                ))
            else:
                cur.execute(f"""
                    INSERT OR REPLACE INTO users (user_id, username, tiktok_id, credits, is_vip, referrer_id, channels_verified, warnings, is_banned)
                    VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph});
                """, (
                    u.get("user_id"), u.get(
                        "username", ""), u.get("tiktok_id", ""),
                    u.get("credits", 0), int(
                        bool(u.get("is_vip", False))), u.get("referrer_id"),
                    int(bool(u.get("channels_verified", False))), u.get(
                        "warnings", 0), int(bool(u.get("is_banned", False)))
                ))
        conn.commit()
        cur.close()
        conn.close()
        print(f"✅ Respaldo restaurado: {len(datos)} usuarios.")
    except Exception as e:
        print(f"⚠️ Error en respaldo JSON: {e}")


def exportar_usuarios_json():
    """Genera el texto JSON con todos tus usuarios listo para copiar y pegar."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT user_id, username, tiktok_id, credits, is_vip, referrer_id, channels_verified, warnings, is_banned FROM users;")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    salida = []
    for r in rows:
        d = dict(r)
        d["is_vip"] = bool(d["is_vip"])
        d["channels_verified"] = bool(d["channels_verified"])
        d["is_banned"] = bool(d["is_banned"])
        salida.append(d)
    return json.dumps(salida, ensure_ascii=False, indent=2)


def get_or_create_user(user_id, username="", referrer_id=None):
    """Busca al usuario en la base de datos; si es nuevo lo registra, y cada día reinicia sus topes diarios."""
    conn = get_connection()
    cur = conn.cursor()
    ph = "%s" if USE_POSTGRES else "?"
    cur.execute(f"SELECT * FROM users WHERE user_id = {ph};", (user_id,))
    user = cur.fetchone()
    if not user:
        cur.execute(
            f"INSERT INTO users (user_id, username, referrer_id) VALUES ({ph}, {ph}, {ph});",
            (user_id, username or "", referrer_id)
        )
        conn.commit()
        cur.execute(f"SELECT * FROM users WHERE user_id = {ph};", (user_id,))
        user = cur.fetchone()
    else:
        hoy = str(datetime.date.today())
        if str(user["last_reset"]) != hoy:
            cur.execute(
                f"UPDATE users SET daily_uploads = 0, daily_ml_uploads = 0, daily_vip_interactions = 0, last_reset = {ph} WHERE user_id = {ph};",
                (hoy, user_id)
            )
            conn.commit()
            cur.execute(
                f"SELECT * FROM users WHERE user_id = {ph};", (user_id,))
            user = cur.fetchone()
    cur.close()
    conn.close()
    return dict(user)


def add_credits(user_id, amount, reason):
    """Suma o resta Lord Coins, guarda el historial y avisa si alguien gana más de 1,000 LC en 1 hora."""
    conn = get_connection()
    cur = conn.cursor()
    ph = "%s" if USE_POSTGRES else "?"
    cur.execute(
        f"UPDATE users SET credits = credits + {ph} WHERE user_id = {ph};", (amount, user_id))
    cur.execute(
        f"INSERT INTO transactions (user_id, amount, reason) VALUES ({ph}, {ph}, {ph});", (user_id, amount, reason))
    if USE_POSTGRES:
        cur.execute(
            f"SELECT COALESCE(SUM(amount), 0) AS total FROM transactions WHERE user_id = {ph} AND amount > 0 AND created_at >= NOW() - INTERVAL '1 hour';", (user_id,))
    else:
        cur.execute(
            f"SELECT COALESCE(SUM(amount), 0) AS total FROM transactions WHERE user_id = {ph} AND amount > 0 AND created_at >= datetime('now', '-1 hour');", (user_id,))
    total_hora = dict(cur.fetchone())["total"]
    conn.commit()
    cur.close()
    conn.close()
    return total_hora > 1000
# ==============================================================================
# SECCIÓN 4: FUNCIONES AUXILIARES DE CONTENIDO, VERIFICACIÓN Y SEGURIDAD
# ¿Para qué sirve?: Revisa que el usuario siga tus 4 canales, filtra enlaces
# para permitir solo TikTok y Mercado Libre, y registra los apoyos.
# ==============================================================================


def es_enlace_valido(url: str, category: str, is_vip: bool):
    """Valida que solo entren enlaces de TikTok o Mercado Libre (este último solo VIP)."""
    u = url.lower().strip()
    if category == "mercadolibre":
        if not is_vip:
            return False, "Solo usuarios VIP pueden subir productos de Mercado Libre."
        if "mercadolibre.com" not in u and "mercadolivre.com" not in u and "meli.la" not in u:
            return False, "Solo se permiten enlaces oficiales de Mercado Libre."
        return True, "OK"
    else:
        if "tiktok.com" not in u:
            return False, "Solo se permiten enlaces oficiales de TikTok."
        return True, "OK"


async def verificar_suscripcion_canales(bot, user_id: int) -> bool:
    """Consulta directamente a Telegram si el usuario ya está unido a tus canales."""
    if not CANALES_OBLIGATORIOS:
        return True
    for canal in CANALES_OBLIGATORIOS:
        try:
            miembro = await bot.get_chat_member(chat_id=canal["user"], user_id=user_id)
            if miembro.status in ["left", "kicked"]:
                return False
        except Exception:
            # Si el bot aún no es admin en alguno de esos canales, no bloquea el flujo
            pass
    return True


def teclado_principal(user: dict):
    """Construye los botones del chat de Telegram según el avance del usuario."""
    botones = []
    if not user["channels_verified"]:
        for i, c in enumerate(CANALES_OBLIGATORIOS, start=1):
            if c["link"]:
                botones.append([InlineKeyboardButton(
                    f"📢 Unirme al Canal {i} ({c['user']})", url=c["link"])])
        botones.append([InlineKeyboardButton(
            "✅ Ya me uní a todos (Verificar)", callback_data="check_channels")])
    elif not user["tiktok_id"]:
        botones.append([InlineKeyboardButton(
            "🎵 Registrar mi TikTok ID", callback_data="ask_tiktok")])
    else:
        if WEBAPP_URL:
            botones.append([InlineKeyboardButton(
                "🚀 Abrir Mini Web App Lord Nolik", web_app=WebAppInfo(url=WEBAPP_URL))])
        if GRUPO_COMUNIDAD_LINK:
            botones.append([InlineKeyboardButton(
                "💬 Entrar al Grupo Comunidad", url=GRUPO_COMUNIDAD_LINK)])
    return InlineKeyboardMarkup(botones)

# ==============================================================================
# SECCIÓN 5: LÓGICA DEL BOT DE TELEGRAM (LORCITO, REFERIDOS Y ALERTAS)
# ¿Para qué sirve?: Responde al comando /start, reparte bonos de bienvenida y
# referidos, guarda el TikTok ID y te avisa si hay actividad sospechosa.
# ==============================================================================


telegram_app = Application.builder().token(
    BOT_TOKEN).build() if BOT_TOKEN else None


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Maneja el /start, detecta si viene invitado por un padrino y muestra a Lorcito."""
    tg_user = update.effective_user
    referrer_id = None
    if context.args and context.args[0].isdigit():
        posible_ref = int(context.args[0])
        if posible_ref != tg_user.id:
            referrer_id = posible_ref

    user = get_or_create_user(
        tg_user.id, tg_user.username or tg_user.first_name, referrer_id)

    if user["is_banned"]:
        await update.message.reply_text("🚫 Tu cuenta fue suspendida por acumular 3 advertencias de incumplimiento.")
        return

    texto = (
        f"🦇👑 **¡Hola {tg_user.first_name}! Bienvenido a la Comunidad Lord Nolik**\n\n"
        "Soy **Lorcito**, tu asistente de crecimiento en **TikTok y Mercado Libre**.\n\n"
        "📌 **Pasos para activar tu cuenta y ganar tus primeros Lord Coins:**\n"
        "1️⃣ Únete a los canales oficiales de la comunidad.\n"
        "2️⃣ Registra tu usuario de TikTok (`@tu_usuario`).\n"
        "3️⃣ Abre la **Mini Web App** para subir videos, explorar y ganar recompensas."
    )

    if LORCITO_IMG_URL:
        await update.message.reply_photo(
            photo=LORCITO_IMG_URL,
            caption=texto,
            parse_mode="Markdown",
            reply_markup=teclado_principal(user)
        )
    else:
        await update.message.reply_text(
            texto,
            parse_mode="Markdown",
            reply_markup=teclado_principal(user)
        )


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Atiende los clics en botones inline (verificar canales y pedir TikTok ID)."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    user = get_or_create_user(user_id, query.from_user.username or "")

    if query.data == "check_channels":
        cumple = await verificar_suscripcion_canales(context.bot, user_id)
        if not cumple:
            await query.message.reply_text("⚠️ Aún te falta unirte a alguno de los canales. Únete a todos y vuelve a presionar **Verificar**.", parse_mode="Markdown")
            return

        if not user["channels_verified"]:
            conn = get_connection()
            cur = conn.cursor()
            ph = "%s" if USE_POSTGRES else "?"
            cur.execute(f"UPDATE users SET channels_verified = {ph} WHERE user_id = {ph};", (
                True if USE_POSTGRES else 1, user_id))
            conn.commit()
            cur.close()
            conn.close()

            # Bono de bienvenida (+10 LC) + extra si tiene padrino (+10 LC invitado / +20 LC padrino)
            add_credits(
                user_id, 10, "Bono de bienvenida por verificar canales")
            if user["referrer_id"]:
                add_credits(
                    user_id, 10, "Bono extra por entrar con invitación")
                alerta = add_credits(
                    user["referrer_id"], 20, f"Referido verificado: {user_id}")
                try:
                    await context.bot.send_message(user["referrer_id"], "🎉 ¡Tu invitado verificó los canales! Ganaste **+20 Lord Coins** + 10% vitalicio.", parse_mode="Markdown")
                    if alerta and ADMIN_ID:
                        await context.bot.send_message(ADMIN_ID, f"🚨 ALERTA ANTIFRAUDE: El usuario {user['referrer_id']} superó +1,000 LC en 1 hora.")
                except Exception:
                    pass

        user = get_or_create_user(user_id)
        await query.message.reply_text(
            "✅ **¡Canales verificados con éxito!**\n\nAhora escribe aquí en el chat tu **usuario de TikTok** (ejemplo: `@lordnolik`) para vincular tu perfil:",
            parse_mode="Markdown"
        )
        context.user_data["esperando_tiktok"] = True

    elif query.data == "ask_tiktok":
        context.user_data["esperando_tiktok"] = True
        await query.message.reply_text("✍️ Escribe aquí tu usuario de TikTok (ejemplo: `@lordnolik`):", parse_mode="Markdown")


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Guarda el TikTok ID cuando el usuario lo escribe en el chat."""
    if not context.user_data.get("esperando_tiktok"):
        return
    tiktok_id = update.message.text.strip().split()[0]
    if not tiktok_id.startswith("@"):
        tiktok_id = "@" + tiktok_id

    user_id = update.effective_user.id
    conn = get_connection()
    cur = conn.cursor()
    ph = "%s" if USE_POSTGRES else "?"
    cur.execute(
        f"UPDATE users SET tiktok_id = {ph} WHERE user_id = {ph};", (tiktok_id, user_id))
    conn.commit()
    cur.close()
    conn.close()

    context.user_data["esperando_tiktok"] = False
    user = get_or_create_user(user_id)
    await update.message.reply_text(
        f"🔥 **¡Perfil {tiktok_id} vinculado!**\nYa tienes todo listo. Presiona el botón de abajo para abrir tu panel en la **Mini Web App**:",
        parse_mode="Markdown",
        reply_markup=teclado_principal(user)
    )

if telegram_app:
    telegram_app.add_handler(CommandHandler("start", cmd_start))
    telegram_app.add_handler(CallbackQueryHandler(callback_handler))
    telegram_app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, text_handler))

# ==============================================================================
# SECCIÓN 6: SERVIDOR WEB UNIFICADO (SIN ERROR 404 EN RENDER)
# ¿Para qué sirve?: Sirve la Mini Web App (webapp/index.html), recibe los
# mensajes de Telegram por Webhook y procesa los botones de Subir, Explorar y Admin.
# ==============================================================================

app = FastAPI(title="Lord Nolik Mini App & Bot")

# Monta la carpeta webapp para archivos estáticos si se requieren
if os.path.isdir("webapp"):
    app.mount("/static", StaticFiles(directory="webapp"), name="static")


@app.on_event("startup")
async def on_startup():
    """Se ejecuta automáticamente al prender Render: crea tablas y conecta el Webhook."""
    init_db()
    if telegram_app and WEBAPP_URL:
        await telegram_app.initialize()
        await telegram_app.start()
        await telegram_app.bot.set_webhook(
            url=f"{WEBAPP_URL}/webhook",
            allowed_updates=["message", "callback_query"],
            drop_pending_updates=True,
        )
        print(f"✅ Webhook conectado en {WEBAPP_URL}/webhook")


@app.on_event("shutdown")
async def on_shutdown():
    if telegram_app:
        await telegram_app.stop()
        await telegram_app.shutdown()


@app.post("/webhook")
async def telegram_webhook(request: Request):
    """Recibe las actualizaciones de Telegram en tiempo real."""
    if telegram_app:
        try:
            data = await request.json()
            print("📩 UPDATE RECIBIDO:", data.keys(), flush=True)
            update = Update.de_json(data, telegram_app.bot)
            await telegram_app.process_update(update)
        except Exception as e:
            import traceback
            print("❌ ERROR EN WEBHOOK:", e, flush=True)
            traceback.print_exc()
    return JSONResponse({"ok": True})


@app.get("/", response_class=HTMLResponse)
@app.get("/webapp", response_class=HTMLResponse)
async def serve_webapp():
    """Entrega la Mini Web App tanto en la raíz / como en /webapp para evitar error 404."""
    ruta_html = os.path.join("webapp", "index.html")
    if os.path.exists(ruta_html):
        with open(ruta_html, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse("<h1>Falta el archivo webapp/index.html</h1>", status_code=200)

# --- Rutas API que consume la Mini Web App ---


@app.get("/api/user/{user_id}")
async def api_get_user(user_id: int):
    """Devuelve saldo, estado VIP, progreso diario y enlaces de canales al abrir la Mini App."""
    user = get_or_create_user(user_id)
    return JSONResponse(jsonable_encoder({
        "user": user,
        "is_admin": (user_id == ADMIN_ID and ADMIN_ID != 0),
        "canales": CANALES_OBLIGATORIOS,
        "grupo": GRUPO_COMUNIDAD_LINK,
        "ref_link": f"https://t.me/{(await telegram_app.bot.get_me()).username}?start={user_id}" if telegram_app else ""
    }))


@app.get("/api/contents")
async def api_list_contents():
    """Lista los videos, perfiles y Lives activos para la pestaña Explorar."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM contents WHERE active = TRUE ORDER BY is_vip DESC, id DESC LIMIT 30;" if USE_POSTGRES else "SELECT * FROM contents WHERE active = 1 ORDER BY is_vip DESC, id DESC LIMIT 30;")
    items = [dict(r) for r in cur.fetchall()]
    cur.close()
    conn.close()
    return JSONResponse(jsonable_encoder({"items": items}))


@app.post("/api/upload")
async def api_upload_content(request: Request):
    """Guarda un video de TikTok, TikTok Shop, Mercado Libre VIP o Live y verifica límites diarios."""
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    category = data.get("category", "tiktok")
    title = data.get("title", "").strip()
    description = data.get("description", "").strip()
    url = data.get("url", "").strip()

    user = get_or_create_user(user_id)
    if user["is_banned"]:
        return JSONResponse({"ok": False, "error": "Cuenta suspendida."}, status_code=403)
    if not title or not description or not url:
        return JSONResponse({"ok": False, "error": "Completa título, descripción y enlace."}, status_code=400)

    valido, msg = es_enlace_valido(url, category, bool(user["is_vip"]))
    if not valido:
        return JSONResponse({"ok": False, "error": msg}, status_code=400)

    # Revisar topes diarios (Gratis: 3 diarios | VIP: 10 diarios y 5 de Mercado Libre)
    is_vip = bool(user["is_vip"])
    if category == "mercadolibre":
        if user["daily_ml_uploads"] >= 5:
            return JSONResponse({"ok": False, "error": "Alcanzaste tu límite diario de 5 enlaces de Mercado Libre."}, status_code=400)
    else:
        limite = 10 if is_vip else 3
        if user["daily_uploads"] >= limite:
            return JSONResponse({"ok": False, "error": f"Alcanzaste tu límite diario de {limite} publicaciones."}, status_code=400)

    conn = get_connection()
    cur = conn.cursor()
    ph = "%s" if USE_POSTGRES else "?"
    cur.execute(
        f"INSERT INTO contents (user_id, tiktok_id, category, title, description, url, is_vip) VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph});",
        (user_id, user["tiktok_id"], category, title, description,
         url, is_vip if USE_POSTGRES else int(is_vip))
    )
    if category == "mercadolibre":
        cur.execute(
            f"UPDATE users SET daily_ml_uploads = daily_ml_uploads + 1 WHERE user_id = {ph};", (user_id,))
    else:
        cur.execute(
            f"UPDATE users SET daily_uploads = daily_uploads + 1 WHERE user_id = {ph};", (user_id,))
    conn.commit()
    cur.close()
    conn.close()

    # Si es un Live VIP, dispara alerta masiva en Telegram a toda la comunidad
    if category == "live" and is_vip and telegram_app:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT user_id FROM users WHERE is_banned = FALSE;" if USE_POSTGRES else "SELECT user_id FROM users WHERE is_banned = 0;")
        todos = cur.fetchall()
        cur.close()
        conn.close()
        for row in todos:
            try:
                await telegram_app.bot.send_message(
                    dict(row)["user_id"],
                    f"🔴 **¡LIVE VIP EN VIVO AHORA!**\n👤 Creador: {user['tiktok_id']}\n📌 {title}\n👉 Entra aquí: {url}",
                    parse_mode="Markdown"
                )
            except Exception:
                pass

    return JSONResponse({"ok": True, "message": "Publicado correctamente en Explorar."})


@app.post("/api/interact")
async def api_interact(request: Request):
    """Acredita +3 LC (Solo vi) o +5 LC (Interactué), suma progreso VIP y da 10% al padrino."""
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    owner_id = int(data.get("owner_id", 0))
    action = data.get("action", "view")  # 'view' (+3 LC) o 'interact' (+5 LC)

    user = get_or_create_user(user_id)
    puntos = 5 if action == "interact" else 3
    alerta = add_credits(user_id, puntos, f"Apoyo en Explorar ({action})")

    # Suma 1 al contador diario de interacciones (para el requisito de 10 diarias en VIP)
    conn = get_connection()
    cur = conn.cursor()
    ph = "%s" if USE_POSTGRES else "?"
    cur.execute(
        f"UPDATE users SET daily_vip_interactions = daily_vip_interactions + 1 WHERE user_id = {ph};", (user_id,))
    conn.commit()
    cur.close()
    conn.close()

    # 10% vitalicio para el padrino si gana al menos 10 o redondeado a 1 LC
    if user["referrer_id"]:
        bono_padrino = max(1, int(puntos * 0.10))
        add_credits(user["referrer_id"], bono_padrino,
                    f"Comisión 10% por actividad de {user_id}")

    # Notifica al dueño del video si interactuaron con su publicación
    if action == "interact" and owner_id and owner_id != user_id and telegram_app:
        try:
            await telegram_app.bot.send_message(
                owner_id,
                f"💜 ¡**{user['tiktok_id'] or 'Un miembro'}** interactuó (Like/Comentario/Compartir) con tu publicación!"
            )
        except Exception:
            pass

    if alerta and ADMIN_ID and telegram_app:
        try:
            await telegram_app.bot.send_message(ADMIN_ID, f"🚨 ALERTA ANTIFRAUDE: Usuario {user_id} acumuló más de 1,000 LC en 1 hora.")
        except Exception:
            pass

    return JSONResponse({"ok": True, "added": puntos})


@app.get("/api/admin/export/{user_id}")
async def api_admin_export(user_id: int):
    """Botón exclusivo de Administrador: devuelve el JSON listo para copiar y pegar."""
    if user_id != ADMIN_ID or ADMIN_ID == 0:
        return JSONResponse({"ok": False, "error": "No autorizado."}, status_code=403)
    return JSONResponse({"ok": True, "backup_json": exportar_usuarios_json()})

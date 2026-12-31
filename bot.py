import os
import uuid
import hmac
import hashlib
import sqlite3
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__, static_folder=".")

OWNER_ID = int(os.environ.get("OWNER_ID", "890166032"))
ADSGRAM_BLOCK_ID = os.environ.get("ADSGRAM_BLOCK_ID", "64007")
ADSGRAM_SECRET = os.environ.get("ADSGRAM_SECRET", "").strip()
BOT_NAME = os.environ.get("BOT_NAME", "ComunidadCw_bot")
UPLOAD_FOLDER = os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
DB_PATH = os.environ.get("DB_PATH", "comunidad_cw.db")

VIDEO_TYPES = {
    "normal": {"label": "Video normal", "daily_limit": 5, "shop_split": 0},
    "shop_promo": {"label": "Video Shop promo", "daily_limit": 5, "shop_split": 20},
    "live_clip": {"label": "Clip de Live", "daily_limit": 4, "shop_split": 10},
    "collab": {"label": "Colaboración CW", "daily_limit": 3, "shop_split": 15},
    "featured": {"label": "Destacado / Campaña", "daily_limit": 2, "shop_split": 30},
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def now_dt():
    return datetime.utcnow()


def now_str():
    return now_dt().isoformat()


def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            tg_id INTEGER PRIMARY KEY,
            tiktok_handle TEXT DEFAULT '',
            tiktok_official_id TEXT DEFAULT '',
            display_name TEXT DEFAULT '',
            account_type TEXT DEFAULT 'persona',
            agency_name TEXT DEFAULT 'Comunidad CW',
            avatar_url TEXT DEFAULT '/lordcito.png',
            referred_by INTEGER DEFAULT 0,
            balance_main INTEGER DEFAULT 0,
            balance_ref INTEGER DEFAULT 0,
            balance_ads INTEGER DEFAULT 0,
            is_owner INTEGER DEFAULT 0,
            is_admin INTEGER DEFAULT 0,
            has_vip INTEGER DEFAULT 0,
            vip_expires_at TEXT DEFAULT '',
            onboarding_completed INTEGER DEFAULT 0,
            last_ad_claim_at TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tg_id INTEGER,
            kind TEXT DEFAULT 'videos',
            subtype TEXT DEFAULT 'normal',
            title TEXT DEFAULT '',
            url TEXT DEFAULT '',
            thumbnail_url TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            shop_split INTEGER DEFAULT 0,
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_tg_id INTEGER,
            owner_tg_id INTEGER,
            action_type TEXT DEFAULT 'video',
            reward_lc INTEGER DEFAULT 2,
            status TEXT DEFAULT 'completed',
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_tg_id INTEGER DEFAULT 0,
            actor_tg_id INTEGER DEFAULT 0,
            notif_type TEXT DEFAULT 'support',
            text TEXT DEFAULT '',
            reward_lc INTEGER DEFAULT 0,
            vip_days INTEGER DEFAULT 0,
            action_payload TEXT DEFAULT '',
            status TEXT DEFAULT 'pending',
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS coupons (
            code TEXT PRIMARY KEY,
            reward_lc INTEGER DEFAULT 0,
            vip_days INTEGER DEFAULT 0,
            max_uses INTEGER DEFAULT 1,
            used_count INTEGER DEFAULT 0,
            created_by INTEGER DEFAULT 0,
            expires_at TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS coupon_redemptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT,
            tg_id INTEGER,
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS external_deals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            store TEXT DEFAULT 'tiktok_shop',
            title TEXT DEFAULT '',
            code TEXT DEFAULT '',
            url TEXT DEFAULT '',
            commission_note TEXT DEFAULT '',
            created_by INTEGER DEFAULT 0,
            created_at TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ad_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            buyer_tg_id INTEGER DEFAULT 0,
            advertiser_name TEXT DEFAULT '',
            contact TEXT DEFAULT '',
            placement TEXT DEFAULT 'explore_banner',
            title TEXT DEFAULT '',
            url TEXT DEFAULT '',
            banner_url TEXT DEFAULT '',
            duration_days INTEGER DEFAULT 7,
            price_mxn INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending_review',
            activated_at TEXT DEFAULT '',
            expires_at TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    # Migración segura para bases existentes sin columnas activated_at / expires_at
    cur.execute("PRAGMA table_info(ad_orders)")
    ad_cols = {r[1] for r in cur.fetchall()}
    if "activated_at" not in ad_cols:
        cur.execute(
            "ALTER TABLE ad_orders ADD COLUMN activated_at TEXT DEFAULT ''")
    if "expires_at" not in ad_cols:
        cur.execute(
            "ALTER TABLE ad_orders ADD COLUMN expires_at TEXT DEFAULT ''")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS vip_chat (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tg_id INTEGER,
            sender_label TEXT DEFAULT '',
            message TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    conn.commit()
    conn.close()


init_db()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def is_valid_image_bytes(data: bytes) -> bool:
    if not data or len(data) < 12:
        return False
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"\xff\xd8\xff"):
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):
        return True
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return True
    return False


def expire_old_ads():
    """Desactiva automáticamente campañas activas cuya fecha expires_at ya venció."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, expires_at FROM ad_orders WHERE status = 'active' AND expires_at != ''")
    now = now_dt()
    to_expire = []
    for row in cur.fetchall():
        try:
            if now > datetime.fromisoformat(row["expires_at"]):
                to_expire.append(row["id"])
        except Exception:
            pass
    if to_expire:
        cur.executemany("UPDATE ad_orders SET status = 'expired' WHERE id = ?", [
                        (i,) for i in to_expire])
        conn.commit()
    conn.close()


def ensure_user(tg_id: int):
    tg_id = int(tg_id)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
    row = cur.fetchone()
    if not row:
        is_owner = 1 if tg_id == OWNER_ID else 0
        cur.execute("""
            INSERT INTO users (tg_id, tiktok_handle, is_owner, is_admin, has_vip, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (tg_id, f"ID {tg_id}", is_owner, is_owner, is_owner, now_str()))
        conn.commit()
        cur.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
        row = cur.fetchone()
    user = dict(row)
    # Expirar VIP si ya pasó vip_expires_at (excepto dueño)
    vip_exp = user.get("vip_expires_at") or ""
    if vip_exp:
        try:
            if now_dt() > datetime.fromisoformat(vip_exp) and not user.get("is_owner"):
                cur.execute(
                    "UPDATE users SET has_vip = 0 WHERE tg_id = ?", (tg_id,))
                conn.commit()
                user["has_vip"] = 0
        except Exception:
            pass
    conn.close()
    return user


def grant_vip_days(tg_id: int, days: int):
    user = ensure_user(tg_id)
    base_dt = now_dt()
    if user.get("vip_expires_at"):
        try:
            exp_dt = datetime.fromisoformat(user["vip_expires_at"])
            if exp_dt > base_dt:
                base_dt = exp_dt
        except Exception:
            pass
    new_exp = (base_dt + timedelta(days=int(days))).isoformat()
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET has_vip = 1, vip_expires_at = ? WHERE tg_id = ?", (new_exp, int(tg_id)))
    conn.commit()
    conn.close()
    return new_exp


def is_admin_or_owner(user: dict) -> bool:
    return bool(user and (int(user.get("is_owner") or 0) == 1 or int(user.get("is_admin") or 0) == 1))


def is_owner_only(user: dict) -> bool:
    return bool(user and int(user.get("is_owner") or 0) == 1)


@app.route("/")
def serve_index():
    return send_from_directory(".", "index.html")


@app.route("/<path:filename>")
def serve_static_asset(filename):
    if filename.startswith("api/"):
        return jsonify({"ok": False, "error": "Ruta no encontrada."}), 404
    safe_rel = os.path.normpath(filename)
    if safe_rel.startswith(".."):
        return jsonify({"ok": False, "error": "Ruta inválida."}), 400
    full_path = os.path.join(os.path.dirname(
        os.path.abspath(__file__)), safe_rel)
    if os.path.isfile(full_path):
        return send_from_directory(".", safe_rel)
    return jsonify({"ok": False, "error": "Archivo no encontrado."}), 404


@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


@app.route("/api/upload/image", methods=["POST"])
def api_upload_image():
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No se recibió archivo."}), 400
    file = request.files["file"]
    if not file or not file.filename or not allowed_file(file.filename):
        return jsonify({"ok": False, "error": "Formato de imagen no permitido."}), 400
    raw = file.read()
    if len(raw) > 5 * 1024 * 1024:
        return jsonify({"ok": False, "error": "La imagen supera los 5 MB."}), 400
    if not is_valid_image_bytes(raw):
        return jsonify({"ok": False, "error": "El archivo no es una imagen válida."}), 400
    ext = file.filename.rsplit(".", 1)[1].lower()
    fname = f"{uuid.uuid4().hex}.{ext}"
    safe_name = secure_filename(fname)
    with open(os.path.join(UPLOAD_FOLDER, safe_name), "wb") as f:
        f.write(raw)
    return jsonify({"ok": True, "url": f"/uploads/{safe_name}"})


@app.route("/api/auth/session-login", methods=["POST"])
def api_session_login():
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("identifier") or data.get(
        "tiktok_id") or "").strip().lower()
    if not identifier:
        return jsonify({"ok": False, "error": "Ingresa tu ID o @usuario de TikTok o ID de Telegram."}), 400

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT * FROM users
        WHERE lower(tiktok_official_id) = ? OR lower(tiktok_handle) = ? OR cast(tg_id as text) = ?
        LIMIT 1
    """, (identifier, identifier, identifier))
    row = cur.fetchone()
    conn.close()
    if not row:
        return jsonify({"ok": False, "error": "Usuario no encontrado. Completa el registro inicial."}), 404
    return jsonify({"ok": True, "tg_id": row["tg_id"], "user": dict(row)})


@app.route("/api/onboarding/save", methods=["POST"])
def api_onboarding_save():
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    if not tg_id:
        tg_id = int(uuid.uuid4().int % 900000000) + 100000000
    ensure_user(tg_id)

    account_type = str(data.get("account_type") or "persona").strip()
    official_id = str(data.get("tiktok_official_id") or "").strip()
    agency_name = str(data.get("agency_name") or "Comunidad CW").strip()
    ref_by = int(data.get("referred_by") or 0)
    if not official_id:
        return jsonify({"ok": False, "error": "Falta tu ID o @usuario de TikTok."}), 400

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT referred_by FROM users WHERE tg_id = ?", (tg_id,))
    existing = cur.fetchone()
    final_ref = existing["referred_by"] if existing and existing["referred_by"] else (
        ref_by if ref_by != tg_id else 0)

    cur.execute("""
        UPDATE users
        SET account_type = ?, tiktok_official_id = ?, tiktok_handle = ?, agency_name = ?,
            referred_by = ?, onboarding_completed = 1
        WHERE tg_id = ?
    """, (account_type, official_id, official_id, agency_name, final_ref, tg_id))

    if final_ref:
        ensure_user(final_ref)
        cur.execute(
            "UPDATE users SET balance_ref = balance_ref + 25 WHERE tg_id = ?", (final_ref,))
        cur.execute("""
            INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, status, created_at)
            VALUES (?, ?, 'referral', ?, 25, 'info', ?)
        """, (final_ref, tg_id, f"🎉 Nuevo referido registrado ({official_id}): +25 LC.", now_str()))

    conn.commit()
    conn.close()
    return jsonify({"ok": True, "tg_id": tg_id})


@app.route("/api/uploads/create", methods=["POST"])
def api_uploads_create():
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    if not tg_id:
        return jsonify({"ok": False, "error": "Sesión requerida."}), 401
    ensure_user(tg_id)

    kind = str(data.get("kind") or "videos").strip()
    subtype = str(data.get("subtype") or "normal").strip()
    if subtype not in VIDEO_TYPES:
        subtype = "normal"

    title = str(data.get("title") or "").strip()
    url = str(data.get("url") or "").strip()
    thumbnail_url = str(data.get("thumbnail_url") or "").strip()
    notes = str(data.get("notes") or "").strip()
    if not url:
        return jsonify({"ok": False, "error": "Falta el enlace."}), 400

    # Límite diario por tipo de video
    day_prefix = now_dt().strftime("%Y-%m-%d")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT COUNT(*) as cnt FROM uploads
        WHERE tg_id = ? AND subtype = ? AND created_at LIKE ?
    """, (tg_id, subtype, f"{day_prefix}%"))
    used_today = cur.fetchone()["cnt"]
    limit_today = VIDEO_TYPES[subtype]["daily_limit"]
    if used_today >= limit_today:
        conn.close()
        return jsonify({"ok": False, "error": f"Límite diario alcanzado para {VIDEO_TYPES[subtype]['label']} ({limit_today}/día)."}), 429

    shop_split = VIDEO_TYPES[subtype]["shop_split"] if kind == "shop" else 0
    cur.execute("""
        INSERT INTO uploads (tg_id, kind, subtype, title, url, thumbnail_url, notes, shop_split, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (tg_id, kind, subtype, title, url, thumbnail_url, notes, shop_split, now_str()))
    conn.commit()
    upload_id = cur.lastrowid
    conn.close()
    return jsonify({"ok": True, "id": upload_id, "shop_split": shop_split})


@app.route("/api/task/complete", methods=["POST"])
def api_task_complete():
    data = request.get_json(silent=True) or {}
    actor_id = int(data.get("tg_id") or 0)
    owner_id = int(data.get("owner_tg_id") or OWNER_ID)
    reward_lc = max(1, min(20, int(data.get("reward_lc") or 2)))
    require_approval = bool(data.get("require_approval"))
    action_type = str(data.get("action_type") or "video").strip()
    if not actor_id:
        return jsonify({"ok": False, "error": "Sesión requerida."}), 401

    ensure_user(actor_id)
    ensure_user(owner_id)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO tasks_log (actor_tg_id, owner_tg_id, action_type, reward_lc, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (actor_id, owner_id, action_type, reward_lc, "pending" if require_approval else "completed", now_str()))

    if require_approval:
        cur.execute("""
            INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, status, created_at)
            VALUES (?, ?, 'support', ?, ?, 'pending', ?)
        """, (owner_id, actor_id, f"Usuario {actor_id} reportó '{action_type}' (+{reward_lc} LC).", reward_lc, now_str()))
    else:
        cur.execute(
            "UPDATE users SET balance_main = balance_main + ? WHERE tg_id = ?", (reward_lc, actor_id))
        cur.execute("""
            INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, status, created_at)
            VALUES (?, ?, 'reward', ?, ?, 'info', ?)
        """, (actor_id, actor_id, f"✅ Acción '{action_type}' acreditada (+{reward_lc} LC).", reward_lc, now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/admin/request-role", methods=["POST"])
def api_admin_request_role():
    data = request.get_json(silent=True) or {}
    actor_id = int(data.get("tg_id") or 0)
    note = str(data.get("note") or "Solicitud de admin secundario").strip()
    if not actor_id:
        return jsonify({"ok": False, "error": "Sesión requerida."}), 401
    ensure_user(actor_id)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, action_payload, status, created_at)
        VALUES (?, ?, 'admin_role', ?, 0, 'grant_admin', 'pending', ?)
    """, (OWNER_ID, actor_id, f"Solicitud de admin secundario del usuario {actor_id}: {note}", now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/notifications/resolve", methods=["POST"])
def api_notifications_resolve():
    data = request.get_json(silent=True) or {}
    notif_id = int(data.get("id") or 0)
    accepted = bool(data.get("accepted"))
    actor_req = int(data.get("actor_tg_id") or 0)
    if not notif_id or not actor_req:
        return jsonify({"ok": False, "error": "Solicitud inválida."}), 400

    req_user = ensure_user(actor_req)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM notifications WHERE id = ?", (notif_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "Notificación no encontrada."}), 404

    if int(row["target_tg_id"]) != actor_req and not is_admin_or_owner(req_user):
        conn.close()
        return jsonify({"ok": False, "error": "Sin permisos para resolver esta notificación."}), 403

    if row["status"] != "pending":
        conn.close()
        return jsonify({"ok": False, "error": "Esta notificación ya fue resuelta."}), 409

    new_status = "approved" if accepted else "rejected"
    cur.execute("UPDATE notifications SET status = ? WHERE id = ?",
                (new_status, notif_id))

    actor_target = int(row["actor_tg_id"])
    reward_lc = int(row["reward_lc"] or 0)
    vip_days = int(row["vip_days"] or 0)
    payload = row["action_payload"] or ""

    if accepted:
        if reward_lc > 0:
            cur.execute(
                "UPDATE users SET balance_main = balance_main + ? WHERE tg_id = ?", (reward_lc, actor_target))
        if vip_days > 0:
            grant_vip_days(actor_target, vip_days)
        if payload == "grant_admin":
            cur.execute(
                "UPDATE users SET is_admin = 1 WHERE tg_id = ?", (actor_target,))

    result_text = (
        f"✅ Solicitud APROBADA"
        + (f" (+{reward_lc} LC)" if reward_lc else "")
        + (f" (VIP {vip_days} días)" if vip_days else "")
        + (" (Admin secundario activado)" if payload == "grant_admin" else ".")
        if accepted else
        "⛔ Solicitud RECHAZADA por el dueño/admin."
    )
    cur.execute("""
        INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, status, created_at)
        VALUES (?, ?, 'result', ?, ?, 'info', ?)
    """, (actor_target, actor_req, result_text, reward_lc if accepted else 0, now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "status": new_status})


@app.route("/api/coupons/create", methods=["POST"])
def api_coupons_create():
    data = request.get_json(silent=True) or {}
    actor_id = int(data.get("tg_id") or 0)
    actor = ensure_user(actor_id)
    if not is_admin_or_owner(actor):
        return jsonify({"ok": False, "error": "Solo el dueño o admin secundario puede crear cupones."}), 403

    code = str(data.get("code") or "").strip().upper()
    if not code:
        code = "CW-" + uuid.uuid4().hex[:6].upper()
    reward_lc = max(0, int(data.get("reward_lc") or 0))
    vip_days = max(0, int(data.get("vip_days") or 0))
    max_uses = max(1, int(data.get("max_uses") or 1))
    valid_hours = max(1, int(data.get("valid_hours") or 120)
                      )  # 5 días por defecto
    expires_at = (now_dt() + timedelta(hours=valid_hours)).isoformat()

    if reward_lc == 0 and vip_days == 0:
        return jsonify({"ok": False, "error": "Indica LC o días VIP para el cupón."}), 400

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT OR REPLACE INTO coupons (code, reward_lc, vip_days, max_uses, used_count, created_by, expires_at, created_at)
        VALUES (?, ?, ?, ?, 0, ?, ?, ?)
    """, (code, reward_lc, vip_days, max_uses, actor_id, expires_at, now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "code": code, "reward_lc": reward_lc, "vip_days": vip_days, "expires_at": expires_at})


@app.route("/api/coupons/redeem", methods=["POST"])
def api_coupons_redeem():
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    code = str(data.get("code") or "").strip().upper()
    if not tg_id or not code:
        return jsonify({"ok": False, "error": "Ingresa un código válido."}), 400
    ensure_user(tg_id)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM coupons WHERE code = ?", (code,))
    coupon = cur.fetchone()
    if not coupon:
        conn.close()
        return jsonify({"ok": False, "error": "Cupón inexistente."}), 404
    if coupon["used_count"] >= coupon["max_uses"]:
        conn.close()
        return jsonify({"ok": False, "error": "Cupón agotado."}), 400
    if coupon["expires_at"] and now_dt() > datetime.fromisoformat(coupon["expires_at"]):
        conn.close()
        return jsonify({"ok": False, "error": "Cupón expirado."}), 400

    cur.execute(
        "SELECT id FROM coupon_redemptions WHERE code = ? AND tg_id = ?", (code, tg_id))
    if cur.fetchone():
        conn.close()
        return jsonify({"ok": False, "error": "Ya canjeaste este cupón."}), 409

    reward_lc = int(coupon["reward_lc"] or 0)
    vip_days = int(coupon["vip_days"] or 0)
    if reward_lc > 0:
        cur.execute(
            "UPDATE users SET balance_main = balance_main + ? WHERE tg_id = ?", (reward_lc, tg_id))
    cur.execute(
        "UPDATE coupons SET used_count = used_count + 1 WHERE code = ?", (code,))
    cur.execute("INSERT INTO coupon_redemptions (code, tg_id, created_at) VALUES (?, ?, ?)",
                (code, tg_id, now_str()))
    conn.commit()
    conn.close()

    vip_exp = grant_vip_days(tg_id, vip_days) if vip_days > 0 else ""
    return jsonify({"ok": True, "reward_lc": reward_lc, "vip_days": vip_days, "vip_expires_at": vip_exp})


@app.route("/api/deals/create", methods=["POST"])
def api_deals_create():
    """Espacio de cupones externos TikTok Shop / Mercado Libre: EXCLUSIVO DEL DUEÑO."""
    data = request.get_json(silent=True) or {}
    actor_id = int(data.get("tg_id") or 0)
    actor = ensure_user(actor_id)
    if not is_owner_only(actor):
        return jsonify({"ok": False, "error": "Solo el dueño puede publicar cupones de TikTok Shop / Mercado Libre."}), 403

    store = str(data.get("store") or "tiktok_shop").strip()
    title = str(data.get("title") or "").strip()
    code = str(data.get("code") or "").strip()
    url = str(data.get("url") or "").strip()
    commission_note = str(data.get("commission_note") or "").strip()
    if not title or not url:
        return jsonify({"ok": False, "error": "Falta título o enlace."}), 400

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO external_deals (store, title, code, url, commission_note, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (store, title, code, url, commission_note, actor_id, now_str()))
    conn.commit()
    deal_id = cur.lastrowid
    conn.close()
    return jsonify({"ok": True, "id": deal_id})


@app.route("/api/ads/purchase", methods=["POST"])
def api_ads_purchase():
    data = request.get_json(silent=True) or {}
    buyer_id = int(data.get("tg_id") or 0)
    advertiser = str(data.get("advertiser_name") or "").strip()
    contact = str(data.get("contact") or "").strip()
    placement = str(data.get("placement") or "explore_banner").strip()
    title = str(data.get("title") or "").strip()
    url = str(data.get("url") or "").strip()
    banner_url = str(data.get("banner_url") or "").strip()
    duration_days = max(1, min(60, int(data.get("duration_days") or 7)))
    price_mxn = max(1, int(data.get("price_mxn") or 299))

    if not advertiser or not title or not url:
        return jsonify({"ok": False, "error": "Completa anunciante, título y enlace."}), 400
    if buyer_id:
        ensure_user(buyer_id)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO ad_orders (buyer_tg_id, advertiser_name, contact, placement, title, url, banner_url, duration_days, price_mxn, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', ?)
    """, (buyer_id, advertiser, contact, placement, title, url, banner_url, duration_days, price_mxn, now_str()))
    order_id = cur.lastrowid

    cur.execute("""
        INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, action_payload, status, created_at)
        VALUES (?, ?, 'ad_order', ?, 0, ?, 'pending', ?)
    """, (OWNER_ID, buyer_id or OWNER_ID, f"💼 Nueva compra de publicidad #{order_id}: {advertiser} ({duration_days}d, ${price_mxn} MXN).", f"approve_ad:{order_id}", now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "order_id": order_id, "status": "pending_review"})


@app.route("/api/ads/resolve", methods=["POST"])
def api_ads_resolve():
    data = request.get_json(silent=True) or {}
    actor_id = int(data.get("tg_id") or 0)
    actor = ensure_user(actor_id)
    if not is_owner_only(actor):
        return jsonify({"ok": False, "error": "Solo el dueño puede activar o rechazar campañas."}), 403

    order_id = int(data.get("order_id") or 0)
    approve = bool(data.get("approve"))

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT duration_days FROM ad_orders WHERE id = ?", (order_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "Orden no encontrada."}), 404

    if approve:
        act = now_dt()
        exp = act + timedelta(days=int(row["duration_days"] or 7))
        cur.execute("""
            UPDATE ad_orders
            SET status = 'active', activated_at = ?, expires_at = ?
            WHERE id = ?
        """, (act.isoformat(), exp.isoformat(), order_id))
        new_status = "active"
    else:
        cur.execute(
            "UPDATE ad_orders SET status = 'rejected' WHERE id = ?", (order_id,))
        new_status = "rejected"

    conn.commit()
    conn.close()
    return jsonify({"ok": True, "status": new_status})


@app.route("/api/adsgram/claim", methods=["POST"])
@app.route("/api/reward", methods=["POST", "GET"])
def api_adsgram_claim():
    if request.method == "GET":
        tg_id = int(request.args.get("userid")
                    or request.args.get("tg_id") or 0)
        sig = str(request.args.get("sig") or "").strip()
        reward_lc = 5
    else:
        data = request.get_json(silent=True) or {}
        tg_id = int(data.get("tg_id") or data.get("userid") or 0)
        sig = str(data.get("sig") or "").strip()
        reward_lc = 5

    if not tg_id:
        return jsonify({"ok": False, "error": "Falta userid."}), 400

    # Si ADSGRAM_SECRET está configurada en callbacks GET, valida firma HMAC básica
    if ADSGRAM_SECRET and request.method == "GET":
        expected = hmac.new(ADSGRAM_SECRET.encode(), str(
            tg_id).encode(), hashlib.sha256).hexdigest()
        if not sig or not hmac.compare_digest(expected, sig):
            return jsonify({"ok": False, "error": "Firma inválida."}), 403

    user = ensure_user(tg_id)
    if user.get("last_ad_claim_at"):
        try:
            last_dt = datetime.fromisoformat(user["last_ad_claim_at"])
            if now_dt() - last_dt < timedelta(seconds=25):
                return jsonify({"ok": False, "error": "Espera unos segundos antes de volver a cobrar."}), 429
        except Exception:
            pass

    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE users SET balance_ads = balance_ads + ?, last_ad_claim_at = ? WHERE tg_id = ?",
                (reward_lc, now_str(), tg_id))
    cur.execute("""
        INSERT INTO notifications (target_tg_id, actor_tg_id, notif_type, text, reward_lc, status, created_at)
        VALUES (?, ?, 'adsgram', ?, ?, 'info', ?)
    """, (tg_id, tg_id, f"🪙 Recibiste +{reward_lc} LC por anuncio Adsgram.", reward_lc, now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "reward_lc": reward_lc})


@app.route("/api/vip/claim-5d", methods=["POST"])
@app.route("/api/vip/claim-free", methods=["POST"])
def api_vip_claim_5d():
    """Descuenta 500 LC en cascada: balance_main -> balance_ads -> balance_ref."""
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    if not tg_id:
        return jsonify({"ok": False, "error": "Sesión requerida."}), 401
    user = ensure_user(tg_id)
    b_main = int(user["balance_main"])
    b_ads = int(user["balance_ads"])
    b_ref = int(user["balance_ref"])
    total = b_main + b_ads + b_ref
    cost = 500
    if total < cost:
        return jsonify({"ok": False, "error": f"Necesitas {cost} LC para VIP de 5 días."}), 400

    rem = cost
    take_main = min(b_main, rem)
    b_main -= take_main
    rem -= take_main
    take_ads = min(b_ads, rem)
    b_ads -= take_ads
    rem -= take_ads
    take_ref = min(b_ref, rem)
    b_ref -= take_ref
    rem -= take_ref

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        UPDATE users
        SET balance_main = ?, balance_ads = ?, balance_ref = ?
        WHERE tg_id = ?
    """, (b_main, b_ads, b_ref, tg_id))
    conn.commit()
    conn.close()

    exp = grant_vip_days(tg_id, 5)
    return jsonify({
        "ok": True,
        "vip_days": 5,
        "vip_expires_at": exp,
        "deducted": {"main": take_main, "ads": take_ads, "ref": take_ref},
    })


@app.route("/api/vip/chat/send", methods=["POST"])
def api_vip_chat_send():
    data = request.get_json(silent=True) or {}
    tg_id = int(data.get("tg_id") or 0)
    message = str(data.get("message") or "").strip()
    if not tg_id or not message:
        return jsonify({"ok": False, "error": "Mensaje vacío."}), 400
    user = ensure_user(tg_id)
    if not user.get("has_vip") and not is_admin_or_owner(user):
        return jsonify({"ok": False, "error": "Chat exclusivo para miembros VIP."}), 403
    label = user.get("display_name") or user.get(
        "tiktok_handle") or f"ID {tg_id}"
    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT INTO vip_chat (tg_id, sender_label, message, created_at) VALUES (?, ?, ?, ?)",
                (tg_id, label, message, now_str()))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/state/<int:tg_id>")
def api_state(tg_id):
    expire_old_ads()
    user = ensure_user(tg_id)
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "SELECT COUNT(*) as cnt, COALESCE(SUM(balance_main + balance_ads + balance_ref), 0) as total_lc FROM users")
    eco = dict(cur.fetchone())

    cur.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE referred_by = ?", (tg_id,))
    ref_count = cur.fetchone()["cnt"]

    cur.execute("SELECT * FROM uploads ORDER BY id DESC LIMIT 50")
    all_uploads = [dict(r) for r in cur.fetchall()]
    active_lives = [u for u in all_uploads if u.get("kind") == "live"]

    cur.execute("""
        SELECT * FROM notifications
        WHERE target_tg_id = ? AND status = 'pending'
        ORDER BY id DESC LIMIT 30
    """, (tg_id,))
    notifications = [dict(r) for r in cur.fetchall()]

    cur.execute("""
        SELECT * FROM notifications
        WHERE target_tg_id = ? AND status != 'pending'
        ORDER BY id DESC LIMIT 25
    """, (tg_id,))
    alerts = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM external_deals ORDER BY id DESC LIMIT 25")
    deals = [dict(r) for r in cur.fetchall()]

    cur.execute(
        "SELECT * FROM ad_orders WHERE status = 'active' ORDER BY id DESC LIMIT 20")
    active_ads = [dict(r) for r in cur.fetchall()]

    pending_ads = []
    if is_owner_only(user):
        cur.execute("SELECT * FROM ad_orders ORDER BY id DESC LIMIT 30")
        pending_ads = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM vip_chat ORDER BY id DESC LIMIT 30")
    vip_chat = [dict(r) for r in cur.fetchall()]

    # Estadísticas separadas por rol
    cur.execute("SELECT COUNT(*) as c FROM users WHERE is_owner = 1")
    owner_cnt = cur.fetchone()["c"]
    cur.execute(
        "SELECT COUNT(*) as c FROM users WHERE is_admin = 1 AND is_owner = 0")
    admin_cnt = cur.fetchone()["c"]
    cur.execute("SELECT COUNT(*) as c FROM users WHERE has_vip = 1")
    vip_cnt = cur.fetchone()["c"]
    cur.execute(
        "SELECT COUNT(*) as c FROM users WHERE is_owner = 0 AND is_admin = 0 AND has_vip = 0")
    member_cnt = cur.fetchone()["c"]

    conn.close()
    referral_link = f"https://t.me/{BOT_NAME}?start=ref_{tg_id}"

    return jsonify({
        "ok": True,
        "adsgram_block_id": ADSGRAM_BLOCK_ID,
        "onboarding_completed": bool(user.get("onboarding_completed")),
        "referral_link": referral_link,
        "referral_count": ref_count,
        "user": user,
        "total_users": eco["cnt"],
        "role_stats": {
            "owner": owner_cnt,
            "secondary_admins": admin_cnt,
            "vip": vip_cnt,
            "members": member_cnt,
        },
        "alerts_count": len(notifications) + len(alerts),
        "economy": {"circulating_lc": eco["total_lc"], "vip_5d_cost_lc": 500},
        "notifications": notifications,
        "alerts": alerts,
        "all_uploads": all_uploads,
        "active_lives": active_lives,
        "deals": deals,
        "active_ads": active_ads,
        "ad_orders_admin": pending_ads,
        "vip_chat": vip_chat,
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)

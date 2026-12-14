import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import time
from urllib.parse import parse_qsl

import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ChatJoinRequest,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from aiohttp import web
from dotenv import load_dotenv

import db

load_dotenv()

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_IDS = {int(x) for x in os.environ["ADMIN_IDS"].split(",") if x.strip()}
GROUP_ID = int(os.environ["GROUP_ID"])
MINIAPP_URL = os.environ.get("MINIAPP_URL", "").strip()
GROUP_LINK = os.environ.get("GROUP_LINK", "").strip()
WELCOME_TEXT = os.environ.get("WELCOME_TEXT", "Bienvenue, ton compte est validé.")
REFUSE_TEXT = os.environ.get("REFUSE_TEXT", "Ta demande n'a pas été retenue.")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "MisterBLF_bot").lstrip("@")

# ===== CATALOGUE =====
CATALOG = {
    "brand": "COFEE EXPRESS",
    "currency": "€",
    "delivery_fee": 0,
    "delivery_min": 30,
    "free_delivery_from": 40,
    "pickup_address": "",
    "hours": "Tous les jours, 9h - 22h",
    "contacts": ["@coffeeeexpress", "@carlosgambinos7"],
    "zones": "Belfort, Delle, Montbéliard, Héricourt, Lure et tous les alentours (90, 25, 70)",
    "categories": ["Tout", "Cannabis", "Hashish", "Hashish high qualité"],
    "products": [
        {"id": 1, "cat": "Hashish high qualité", "name": "Olivette Frozen Sift", "emoji": "🧊",
         "medias": ["/media/AAF9CD21-4858-478B-B103-628FBA26575A.mov"], "variants": [
             {"label": "5 g", "price": 60}, {"label": "2 × 5 g", "price": 110},
             {"label": "4 × 5 g", "price": 200}, {"label": "100 g", "price": 750},
             {"label": "Dm pour +", "price": None}]},
        {"id": 2, "cat": "Hashish high qualité", "name": "Olivette Plasma Static 10 g", "emoji": "⚡",
         "medias": ["/media/006D5158-6E4B-46AA-9546-42BE33D304C6.mov"], "variants": [
             {"label": "10 g", "price": 120}, {"label": "2 × 10 g", "price": 220},
             {"label": "3 × 10 g", "price": 300}, {"label": "5 × 10 g", "price": 480},
             {"label": "100 g", "price": 850}, {"label": "Dm pour +", "price": None}]},
        {"id": 3, "cat": "Cannabis", "name": "Jaune mousseux", "emoji": "🍋",
         "medias": ["/media/IMG_0956.png", "/media/4044D014-CC23-450E-8847-F98EFC1C661B.mov"], "variants": [
             {"label": "2 g", "price": 10}, {"label": "4 g", "price": 20}, {"label": "10 g", "price": 40},
             {"label": "25 g", "price": 100}, {"label": "50 g", "price": 170}, {"label": "100 g", "price": 300},
             {"label": "Dm pour +", "price": None}]},
        {"id": 4, "cat": "Cannabis", "name": "Winterfell", "emoji": "❄️",
         "medias": ["/media/034ECD6B-9B14-47A3-AD3D-4BED3A223E38.mov",
                    "/media/341244A1-59B6-4E07-8958-4BE572660148.mov"], "variants": [
             {"label": "0,5 g", "price": 30}, {"label": "1 g", "price": 50},
             {"label": "2 g", "price": 90}, {"label": "3 g", "price": 130},
             {"label": "Dm pour +", "price": None}]},
        {"id": 5, "cat": "Hashish", "name": "Dry Premium", "emoji": "🍂",
         "medias": ["/media/117F6736-4929-49EA-9839-26A6709C4C7C.mov"], "variants": [
             {"label": "5 g", "price": 30}, {"label": "10 g", "price": 50}, {"label": "25 g", "price": 130},
             {"label": "50 g", "price": 230}, {"label": "100 g", "price": 400},
             {"label": "Dm pour +", "price": None}]},
        {"id": 6, "cat": "Cannabis", "name": "Cali US 🇺🇸", "emoji": "🇺🇸",
         "medias": ["/media/9A168F24-1784-44F8-A845-D7D8890CCC4A.mov"], "variants": [
             {"label": "2 g", "price": 20},
             {"label": "5,5 g", "price": 50}, {"label": "10 g", "price": 80},
             {"label": "Dm pour +", "price": None}]},
        {"id": 7, "cat": "Cannabis", "name": "Double Static", "emoji": "🍀",
         "medias": ["/media/833E4ECC-77AC-4E6E-A865-4F7C78EA85EA.mov"], "variants": [
             {"label": "2,5 g", "price": 30},
             {"label": "5 g", "price": 50}, {"label": "10 g", "price": 80},
             {"label": "Dm pour +", "price": None}]},
    ],
}
# =====================

logging.basicConfig(level=logging.INFO)
router = Dispatcher()
BOT = None


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def join_button():
    if not GROUP_LINK:
        return None
    return InlineKeyboardButton(text="Rejoindre le groupe", url=GROUP_LINK)


def app_kb():
    if not MINIAPP_URL:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Ouvrir le menu", web_app=WebAppInfo(url=MINIAPP_URL))]]
    )


def contact_kb():
    rows = [[InlineKeyboardButton(
        text=f"Contacter @{c.lstrip('@')}", url=f"https://t.me/{c.lstrip('@')}")]
        for c in CATALOG["contacts"]]
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def money(n: float) -> str:
    return f"{n:.2f}{CATALOG['currency']}".replace(".", ",")


def check_init_data(init_data: str):
    try:
        pairs = dict(parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received):
        return None
    try:
        return json.loads(pairs.get("user", "{}"))
    except json.JSONDecodeError:
        return None


async def init_orders():
    async with aiosqlite.connect(db.DB_PATH) as c:
        await c.execute("""CREATE TABLE IF NOT EXISTS orders_v2(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, mode TEXT,
            address TEXT, note TEXT, items TEXT, total REAL, status TEXT DEFAULT 'recue',
            admin_msg_id INTEGER, admin_id INTEGER, created_at INTEGER)""")
        await c.execute("""CREATE TABLE IF NOT EXISTS order_msgs(
            order_id INTEGER NOT NULL, admin_id INTEGER NOT NULL,
            msg_id INTEGER NOT NULL, PRIMARY KEY(order_id, admin_id))""")
        await c.commit()


async def create_order(uid, mode, address, note, items, total):
    async with aiosqlite.connect(db.DB_PATH) as c:
        cur = await c.execute(
            "INSERT INTO orders_v2(user_id, mode, address, note, items, total, created_at) VALUES(?,?,?,?,?,?,?)",
            (uid, mode, address, note, items, total, int(time.time())),
        )
        await c.commit()
        return cur.lastrowid


async def add_order_msg(order_id, admin_id, msg_id):
    async with aiosqlite.connect(db.DB_PATH) as c:
        await c.execute(
            "INSERT OR REPLACE INTO order_msgs(order_id, admin_id, msg_id) VALUES(?,?,?)",
            (order_id, admin_id, msg_id))
        await c.commit()


async def order_by_admin_msg(msg_id, admin_id):
    async with aiosqlite.connect(db.DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute(
            "SELECT order_id FROM order_msgs WHERE msg_id=? AND admin_id=?", (msg_id, admin_id))
        row = await cur.fetchone()
        if not row:
            return None
        cur = await c.execute("SELECT * FROM orders_v2 WHERE id=?", (row["order_id"],))
        return await cur.fetchone()


async def notify_admins(order_id, body):
    for admin in ADMIN_IDS:
        try:
            sent = await BOT.send_message(admin, body)
            await add_order_msg(order_id, admin, sent.message_id)
        except Exception:
            logging.exception("envoi admin")


async def set_order_status(order_id, status):
    async with aiosqlite.connect(db.DB_PATH) as c:
        await c.execute("UPDATE orders_v2 SET status=? WHERE id=?", (status, order_id))
        await c.commit()


async def open_orders():
    async with aiosqlite.connect(db.DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute("SELECT * FROM orders_v2 WHERE status IN ('recue','repondu','devis') ORDER BY id DESC LIMIT 30")
        return await cur.fetchall()


@router.message(Command("id"))
async def cmd_id(m: Message):
    await m.reply(f"chat_id : <code>{m.chat.id}</code>\nton user_id : <code>{m.from_user.id}</code>")


@router.message(CommandStart())
async def cmd_start(m: Message, bot: Bot):
    u = m.from_user
    if m.chat.type in ("group", "supergroup"):
        await m.answer(
            "Pour t'inscrire, ouvre le bot en privé :",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Continuer en privé", url=f"https://t.me/{BOT_USERNAME}?start=go")
            ]]),
        )
        return
    row = await db.get_user(u.id)
    if row and row["status"] == "blacklisted":
        await m.answer("Ton accès est suspendu. Contacte un admin si tu penses qu'il s'agit d'une erreur.")
        return
    if row and row["status"] == "approved":
        await m.answer(WELCOME_TEXT, reply_markup=app_kb())
        return
    if row and row["status"] == "pending":
        await m.answer("Ta demande est déjà en cours d'examen. Tu seras prévenu dès qu'elle est traitée.")
        return

    await db.upsert_user(u.id, u.username or "", u.full_name, "pending")
    await m.answer(
        "Bienvenue chez COFEE EXPRESS.\n\n"
        "Ta demande d'accès est envoyée. Un admin va l'examiner, tu recevras le bouton du menu dès qu'elle est acceptée."
    )

    text = (
        "Nouvelle demande d'accès\n\n"
        f"Nom : {html.escape(u.full_name)}\n"
        f"Username : @{u.username if u.username else '—'}\n"
        f"ID : <code>{u.id}</code>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Accepter", callback_data=f"jr:ok:{u.id}"),
        InlineKeyboardButton(text="❌ Refuser", callback_data=f"jr:no:{u.id}"),
    ]])
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(admin, text, reply_markup=kb)
        except Exception:
            logging.warning("admin %s injoignable", admin)


@router.message(Command("lien"))
async def cmd_lien(m: Message, bot: Bot):
    row = await db.get_user(m.from_user.id)
    if not row or row["status"] != "approved":
        await m.answer("Ton compte n'est pas encore validé.")
        return
    if not GROUP_LINK:
        await m.answer("Aucun lien configuré.")
        return
    await m.answer("Voici ton lien d'accès :", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[join_button()]]))


@router.message(Command("menu"))
async def cmd_menu(m: Message):
    row = await db.get_user(m.from_user.id)
    if not row or row["status"] != "approved":
        await m.answer("Ton compte n'est pas encore validé.")
        return
    if not MINIAPP_URL:
        await m.answer("Le menu n'est pas encore disponible.")
        return
    await m.answer("Voici notre carte :", reply_markup=app_kb())


@router.chat_join_request()
async def on_join_request(jr: ChatJoinRequest, bot: Bot):
    u = jr.from_user
    row = await db.get_user(u.id)
    if row and row["status"] == "approved":
        await bot.approve_chat_join_request(chat_id=jr.chat.id, user_id=u.id)
        return
    await bot.decline_chat_join_request(chat_id=jr.chat.id, user_id=u.id)
    msg = ("Accès refusé : ton compte est en liste noire."
           if row and row["status"] == "blacklisted"
           else "Demande non validée. Ouvre le bot et envoie /start pour t'inscrire.")
    try:
        await bot.send_message(u.id, msg)
    except Exception:
        pass


@router.callback_query(F.data.startswith("jr:"))
async def on_decision(cb: CallbackQuery, bot: Bot):
    if not is_admin(cb.from_user.id):
        await cb.answer("Réservé aux admins.", show_alert=True)
        return
    _, action, uid_s = cb.data.split(":")
    uid = int(uid_s)
    row = await db.get_user(uid)
    if action == "ok":
        if row and row["status"] == "approved":
            await cb.answer("Déjà validé.")
            return
        await db.set_status(uid, "approved", cb.from_user.id)
        sent = False
        try:
            await bot.send_message(uid, WELCOME_TEXT, reply_markup=app_kb())
            sent = True
        except Exception:
            logging.exception("envoi menu")
        if not sent:
            try:
                name = html.escape(row["full_name"]) if row and row["full_name"] else str(uid)
                await bot.send_message(
                    GROUP_ID,
                    f'<a href="tg://user?id={uid}">{name}</a> : ton accès est validé, '
                    f'<a href="{GROUP_LINK}">rejoins le groupe</a>.',
                )
            except Exception:
                await cb.message.answer("⚠️ Message non envoyé : vérifie GROUP_LINK.")
        verdict = f"✅ Accepté par {html.escape(cb.from_user.full_name)}"
    else:
        await db.set_status(uid, "refused", cb.from_user.id)
        try:
            await bot.send_message(uid, REFUSE_TEXT)
        except Exception:
            pass
        verdict = f"❌ Refusé par {html.escape(cb.from_user.full_name)}"
    await cb.message.edit_text(cb.message.html_text + f"\n\n{verdict}", reply_markup=None)
    await cb.answer()


@router.message(Command("pending"))
async def cmd_pending(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.by_status("pending")
    if not rows:
        await m.answer("Aucune demande en attente.")
        return
    for r in rows:
        await m.answer(
            f"{html.escape(r['full_name'])} — @{r['username'] or '—'} — <code>{r['user_id']}</code>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="✅", callback_data=f"jr:ok:{r['user_id']}"),
                InlineKeyboardButton(text="❌", callback_data=f"jr:no:{r['user_id']}"),
            ]]),
        )


@router.message(Command("approve"))
async def cmd_approve(m: Message, bot: Bot):
    if not is_admin(m.from_user.id):
        return
    parts = m.text.split()
    if len(parts) < 2:
        await m.answer("Usage : /approve <user_id>")
        return
    uid = int(parts[1])
    await db.set_status(uid, "approved", m.from_user.id)
    try:
        await bot.send_message(uid, WELCOME_TEXT, reply_markup=app_kb())
    except Exception:
        pass
    await m.answer(f"{uid} validé.")


@router.message(Command("refuse"))
async def cmd_refuse(m: Message, bot: Bot):
    if not is_admin(m.from_user.id):
        return
    parts = m.text.split()
    if len(parts) < 2:
        await m.answer("Usage : /refuse <user_id>")
        return
    uid = int(parts[1])
    await db.set_status(uid, "refused", m.from_user.id)
    try:
        await bot.send_message(uid, REFUSE_TEXT)
    except Exception:
        pass
    await m.answer(f"{uid} refusé.")


@router.message(Command("blacklist"))
async def cmd_blacklist(m: Message):
    if not is_admin(m.from_user.id):
        return
    parts = m.text.split()
    if len(parts) < 2:
        await m.answer("Usage : /blacklist <user_id>")
        return
    await db.set_status(int(parts[1]), "blacklisted", m.from_user.id)
    await m.answer("Ajouté à la liste noire.")


@router.message(Command("unblacklist"))
async def cmd_unblacklist(m: Message):
    if not is_admin(m.from_user.id):
        return
    parts = m.text.split()
    if len(parts) < 2:
        await m.answer("Usage : /unblacklist <user_id>")
        return
    await db.set_status(int(parts[1]), "refused", m.from_user.id)
    await m.answer("Retiré de la liste noire.")


@router.message(Command("stats"))
async def cmd_stats(m: Message):
    if not is_admin(m.from_user.id):
        return
    s = await db.stats()
    await m.answer(
        f"En attente : {s['pending']}\nValidés : {s['approved']}\n"
        f"Refusés : {s['refused']}\nBloqués : {s['blacklisted']}"
    )


@router.message(Command("commandes"))
async def cmd_orders(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await open_orders()
    if not rows:
        await m.answer("Aucune commande en cours.")
        return
    for r in rows:
        await m.answer(f"#{r['id']} — {r['mode']} — {money(r['total'])} — {r['status']}")


@router.message(F.chat.type == "private", F.reply_to_message)
async def admin_reply(m: Message, bot: Bot):
    if not is_admin(m.from_user.id) or not m.text:
        return
    order = await order_by_admin_msg(m.reply_to_message.message_id, m.from_user.id)
    if not order:
        return
    if order["mode"] == "devis":
        await bot.send_message(
            order["user_id"],
            f"Devis pour {html.escape(order['note'])} :\n\n{html.escape(m.text)}\n\nDis-moi si tu veux commander.",
            reply_markup=contact_kb(),
        )
    else:
        await bot.send_message(
            order["user_id"],
            f"Commande n°{order['id']} :\n\n{html.escape(m.text)}",
            reply_markup=contact_kb(),
        )
    await set_order_status(order["id"], "repondu")
    await m.reply("Transmis au client.")


async def health(request):
    return web.Response(text="ok")


async def app_index(request):
    with open(os.path.join("app", "index.html"), encoding="utf-8") as f:
        return web.Response(
            text=f.read(),
            content_type="text/html",
            headers={"Cache-Control": "no-store, max-age=0"},
        )


async def api_menu(request):
    return web.json_response(CATALOG)


async def api_devis(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Requête invalide"}, status=400)
    user = check_init_data(data.get("initData", ""))
    if not user:
        return web.json_response({"error": "Session Telegram invalide"}, status=401)
    uid = user.get("id")
    row = await db.get_user(uid)
    if not row or row["status"] != "approved":
        return web.json_response({"error": "Compte non validé"}, status=403)
    try:
        pid = int(data.get("id"))
    except (TypeError, ValueError):
        return web.json_response({"error": "Article invalide"}, status=400)
    vlabel = str(data.get("variant", ""))
    qty = str(data.get("qty", "")).strip()[:60]
    prod = next((p for p in CATALOG["products"] if p["id"] == pid), None)
    if not prod:
        return web.json_response({"error": "Article inconnu"}, status=400)
    if len(qty) < 1:
        return web.json_response({"error": "Quantité manquante"}, status=400)

    label = f"{prod['name']} ({vlabel})" if vlabel else prod["name"]
    order_id = await create_order(uid, "devis", "", f"{label} — {qty}", label, 0)

    name = html.escape(row["full_name"] or str(uid))
    body = (
        f"📩 <b>Demande de devis #{order_id}</b>\n"
        f"Produit : {html.escape(label)}\n"
        f"Quantité souhaitée : <b>{html.escape(qty)}</b>\n"
        f"Client : {name}\n\n"
        "<b>Réponds à ce message avec le prix.</b>"
    )
    await notify_admins(order_id, body)

    try:
        await BOT.send_message(
            uid,
            f"Demande envoyée pour {label} — {qty}.\nTu recevras le prix ici.\n\n"
            "Besoin de préciser quelque chose ? Contacte-nous :",
            reply_markup=contact_kb(),
        )
    except Exception:
        pass

    return web.json_response({"ok": True, "order_id": order_id})


async def api_order(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Requête invalide"}, status=400)
    user = check_init_data(data.get("initData", ""))
    if not user:
        return web.json_response({"error": "Session Telegram invalide"}, status=401)
    uid = user.get("id")
    row = await db.get_user(uid)
    if not row or row["status"] != "approved":
        return web.json_response({"error": "Compte non validé"}, status=403)

    mode = data.get("mode")
    if mode not in ("livraison", "retrait"):
        return web.json_response({"error": "Mode invalide"}, status=400)
    address = (data.get("address") or "").strip()[:300]
    note = (data.get("note") or "").strip()[:300]
    if mode == "livraison" and len(address) < 5:
        return web.json_response({"error": "Adresse manquante"}, status=400)

    raw = data.get("items") or []
    if not raw or len(raw) > 60:
        return web.json_response({"error": "Panier invalide"}, status=400)

    lines, total, devis = [], 0.0, False
    for it in raw:
        try:
            pid = int(it["id"])
            vlabel = str(it.get("variant", ""))
            qty = max(1, min(20, int(it["qty"])))
        except (KeyError, TypeError, ValueError):
            continue
        prod = next((p for p in CATALOG["products"] if p["id"] == pid), None)
        if not prod:
            continue
        var = next((v for v in prod["variants"] if v["label"] == vlabel), None)
        if not var:
            continue
        if var["price"] is None:
            devis = True
            lines.append(f"{qty} × {prod['name']} {var['label']} — sur devis")
        else:
            total += var["price"] * qty
            lines.append(f"{qty} × {prod['name']} {var['label']} — {money(var['price'] * qty)}")

    if not lines:
        return web.json_response({"error": "Aucun article valide"}, status=400)

    if mode == "livraison":
        if not devis and total < CATALOG["delivery_min"]:
            return web.json_response(
                {"error": f"Livraison à partir de {money(CATALOG['delivery_min'])} — en dessous, retrait sur place."},
                status=400,
            )
        total += CATALOG["delivery_fee"]

    order_id = await create_order(uid, mode, address, note, " | ".join(lines), total)
    name = html.escape(row["full_name"] or str(uid))
    head = (f"🛒 <b>Commande #{order_id}</b> — {'LIVRAISON' if mode == 'livraison' else 'RETRAIT'}\n"
            f"Client : {name}\n")
    if mode == "livraison":
        head += f"Adresse : {html.escape(address)}\n"
    if note:
        head += f"Précisions : {html.escape(note)}\n"
    tail = ("\n<b>Réponds à ce message avec le délai estimé.</b>" if mode == "livraison"
            else "\n<b>Réponds à ce message avec l'adresse de retrait.</b>")
    suffix = " + sur devis" if devis else ""
    body = head + "\n" + "\n".join(lines) + f"\n\nTotal : <b>{money(total)}</b>{suffix} (espèces)" + tail

    await notify_admins(order_id, body)

    extra = ""
    if mode == "retrait" and CATALOG["pickup_address"]:
        extra = f"\n\nRetrait à : {CATALOG['pickup_address']}"

    try:
        await BOT.send_message(
            uid,
            f"Commande n°{order_id} enregistrée.{extra}\n\n"
            "Un souci, une précision, un changement ? Contacte-nous directement :",
            reply_markup=contact_kb(),
        )
    except Exception:
        logging.exception("confirmation client")

    return web.json_response({"ok": True, "order_id": order_id})


async def main_run():
    global BOT
    await db.init()
    await init_orders()
    BOT = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        await BOT.delete_webhook(drop_pending_updates=False)
    except Exception:
        logging.exception("delete_webhook")

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/api/menu", api_menu)
    app.router.add_post("/api/order", api_order)
    app.router.add_post("/api/devis", api_devis)
    app.router.add_get("/app/index.html", app_index)
    app.router.add_static("/app", "app", show_index=True)
    app.router.add_static("/media", ".")

    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 8080))).start()

    while True:
        try:
            await router.start_polling(BOT)
            logging.warning("polling arrêté, relance dans 3 s")
        except Exception:
            logging.exception("polling planté")
        await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main_run())

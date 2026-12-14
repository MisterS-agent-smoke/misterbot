import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import time
from urllib.parse import parse_qsl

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
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").strip().lstrip("@")
WELCOME_TEXT = os.environ.get("WELCOME_TEXT", "Bienvenue, ton compte est validé.")
REFUSE_TEXT = os.environ.get("REFUSE_TEXT", "Ta demande n'a pas été retenue.")

CATALOG = {
    "brand": "COFEE EXPRESS",
    "currency": "€",
    "delivery_fee": 0,
    "delivery_min": 30,
    "pickup_address": "",
    "hours": "Tous les jours, 9h - 22h",
    "contacts": ["@coffeeeexpress", "@carlosgambinos7"],
    "zones": "Belfort, Delle, Montbéliard, Héricourt, Lure et tous les alentours (90, 25, 70)",
    "products": [
        {"id": 1, "name": "Olivette Frozen Sift", "emoji": "🧊",
         "medias": ["/media/AAF9CD21-4858-478B-B103-628FBA26575A.mov"],
         "variants": [("5 g", 60), ("2 × 5 g", 110), ("4 × 5 g", 200),
                      ("100 g", 750), ("Dm pour +", None)]},
        {"id": 2, "name": "Olivette Plasma Static 10 g", "emoji": "⚡",
         "medias": ["/media/006D5158-6E4B-46AA-9546-42BE33D304C6.mov"],
         "variants": [("10 g", 120), ("2 × 10 g", 220), ("3 × 10 g", 300),
                      ("5 × 10 g", 480), ("100 g", 850), ("Dm pour +", None)]},
        {"id": 3, "name": "Jaune mousseux", "emoji": "🍋",
         "medias": ["/media/IMG_0956.png", "/media/4044D014-CC23-450E-8847-F98EFC1C661B.mov"],
         "variants": [("2 g", 10), ("4 g", 20), ("10 g", 40),
                      ("25 g", 100), ("50 g", 170), ("100 g", 300), ("Dm pour +", None)]},
        {"id": 4, "name": "Winterfell", "emoji": "❄️",
         "medias": ["/media/034ECD6B-9B14-47A3-AD3D-4BED3A223E38.mov",
                    "/media/341244A1-59B6-4E07-8958-4BE572660148.mov"],
         "variants": [("0,5 g", 30), ("1 g", 50), ("2 g", 90),
                      ("3 g", 130), ("Dm pour +", None)]},
        {"id": 5, "name": "Dry Premium", "emoji": "🍂",
         "medias": ["/media/117F6736-4929-49EA-9839-26A6709C4C7C.mov"],
         "variants": [("5 g", 30), ("10 g", 50), ("25 g", 130),
                      ("50 g", 230), ("100 g", 400), ("Dm pour +", None)]},
        {"id": 6, "name": "Cali US 🇺🇸", "emoji": "🇺🇸",
         "medias": ["/media/9A168F24-1784-44F8-A845-D7D8890CCC4A.mov"],
         "variants": [("2 g", 20), ("5,5 g", 50), ("10 g", 80), ("Dm pour +", None)]},
        {"id": 7, "name": "Double Static", "emoji": "🍀",
         "medias": ["/media/833E4ECC-77AC-4E6E-A865-4F7C78EA85EA.mov"],
         "variants": [("2,5 g", 30), ("5 g", 50), ("10 g", 80), ("Dm pour +", None)]},
    ],
}

logging.basicConfig(level=logging.INFO)
router = Dispatcher()
BOT: Bot | None = None


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def kb_menu():
    if not MINIAPP_URL:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Ouvrir le menu", web_app=WebAppInfo(url=MINIAPP_URL))
    ]])


def kb_join():
    if not GROUP_LINK:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Rejoindre le groupe", url=GROUP_LINK)
    ]])


def kb_contact():
    if not CATALOG["contacts"]:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Contacter {c}", url=f"https://t.me/{c.lstrip('@')}")]
        for c in CATALOG["contacts"]
    ])


def money(n: float) -> str:
    return f"{n:.2f} €".replace(".", ",")


def verify(init_data: str):
    try:
        pairs = dict(parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), received):
        return None
    try:
        return json.loads(pairs.get("user", "{}"))
    except json.JSONDecodeError:
        return None


async def auth(data):
    """Session valide + compte non suspendu. Renvoie (uid, row)."""
    user = verify(data.get("initData", ""))
    if not user or not user.get("id"):
        return None, None
    uid = user["id"]
    row = await db.get_user(uid)
    if row is None:
        await db.upsert_user(uid, user.get("username") or "", user.get("first_name") or "", "approved")
        row = await db.get_user(uid)
    if row and row["status"] == "blacklisted":
        return None, row
    return uid, row


async def notify_admins(order_id: int, body: str):
    for admin in ADMIN_IDS:
        try:
            sent = await BOT.send_message(admin, body)
            await db.add_order_msg(order_id, admin, sent.message_id)
        except Exception:
            logging.exception("envoi admin")


# ---------- accès ----------

@router.message(Command("id"))
async def cmd_id(m: Message):
    await m.reply(f"chat_id : <code>{m.chat.id}</code>\nton user_id : <code>{m.from_user.id}</code>")


@router.message(CommandStart())
async def cmd_start(m: Message, bot: Bot):
    u = m.from_user
    if m.chat.type != "private":
        if not BOT_USERNAME:
            return
        await m.answer(
            "Pour t'inscrire, ouvre le bot en privé :",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Continuer en privé", url=f"https://t.me/{BOT_USERNAME}?start=go")
            ]]),
        )
        return

    row = await db.get_user(u.id)
    status = row["status"] if row else None
    if status == "blacklisted":
        await m.answer("Ton accès est suspendu. Contacte un admin si c'est une erreur.")
    elif status == "approved":
        await m.answer(WELCOME_TEXT, reply_markup=kb_menu())
    elif status == "pending":
        await m.answer("Ta demande est déjà en cours d'examen.")
    else:
        await db.upsert_user(u.id, u.username or "", u.full_name, "pending")
        await m.answer(
            "Bienvenue chez COFEE EXPRESS.\n\n"
            "Ta demande est envoyée. Un admin va l'examiner, tu recevras le menu dès qu'elle est acceptée."
        )
        await notify_admins(
            0,
            "Nouvelle demande d'accès\n\n"
            f"Nom : {html.escape(u.full_name)}\n"
            f"Username : @{u.username or '—'}\n"
            f"ID : <code>{u.id}</code>",
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Accepter", callback_data=f"jr:ok:{u.id}"),
            InlineKeyboardButton(text="❌ Refuser", callback_data=f"jr:no:{u.id}"),
        ]])
        for admin in ADMIN_IDS:
            try:
                await bot.send_message(admin, "Demande ci-dessus.", reply_markup=kb)
            except Exception:
                pass


@router.message(Command("menu"))
async def cmd_menu(m: Message):
    row = await db.get_user(m.from_user.id)
    if row and row["status"] == "blacklisted":
        await m.answer("Ton accès est suspendu.")
        return
    if not MINIAPP_URL:
        await m.answer("Le menu n'est pas encore disponible.")
        return
    await m.answer("Voici notre carte :", reply_markup=kb_menu())


@router.message(Command("lien"))
async def cmd_lien(m: Message):
    if not GROUP_LINK:
        await m.answer("Aucun lien configuré.")
        return
    await m.answer("Voici ton lien d'accès :", reply_markup=kb_join())


@router.chat_join_request()
async def on_join_request(jr: ChatJoinRequest, bot: Bot):
    row = await db.get_user(jr.from_user.id)
    if row and row["status"] == "approved":
        await bot.approve_chat_join_request(chat_id=jr.chat.id, user_id=jr.from_user.id)
        return
    await bot.decline_chat_join_request(chat_id=jr.chat.id, user_id=jr.from_user.id)
    msg = ("Accès refusé : compte suspendu."
           if row and row["status"] == "blacklisted"
           else "Demande non validée. Ouvre le bot et envoie /start.")
    try:
        await bot.send_message(jr.from_user.id, msg)
    except Exception:
        pass


# ---------- décision admin ----------

@router.callback_query(F.data.startswith("jr:"))
async def on_decision(cb: CallbackQuery, bot: Bot):
    if not is_admin(cb.from_user.id):
        await cb.answer("Réservé aux admins.", show_alert=True)
        return
    _, action, uid_s = cb.data.split(":")
    uid = int(uid_s)
    if action == "ok":
        await db.set_status(uid, "approved", cb.from_user.id)
        try:
            await bot.send_message(uid, WELCOME_TEXT, reply_markup=kb_menu())
        except Exception:
            logging.exception("envoi menu")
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


@router.message(Command("stats"))
async def cmd_stats(m: Message):
    if not is_admin(m.from_user.id):
        return
    s = await db.stats()
    await m.answer(f"En attente : {s['pending']}\nValidés : {s['approved']}\n"
                   f"Refusés : {s['refused']}\nBloqués : {s['blacklisted']}")


@router.message(Command("commandes"))
async def cmd_orders(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.open_orders()
    if not rows:
        await m.answer("Aucune commande en cours.")
        return
    for r in rows:
        await m.answer(f"#{r['id']} — {r['mode']} — {money(r['total'])} — {r['status']}")


@router.message(Command("fermer"))
async def cmd_close(m: Message):
    if not is_admin(m.from_user.id):
        return
    parts = m.text.split()
    if len(parts) < 2 or not parts[1].isdigit():
        await m.answer("Usage : /fermer <numéro>")
        return
    await db.set_order_status(int(parts[1]), "terminee")
    await m.answer("Commande clôturée.")


@router.message(F.chat.type == "private", F.reply_to_message)
async def admin_reply(m: Message, bot: Bot):
    if not is_admin(m.from_user.id) or not m.text:
        return
    order = await db.order_by_msg(m.reply_to_message.message_id, m.from_user.id)
    if not order:
        return
    await bot.send_message(
        order["user_id"],
        f"Commande n°{order['id']} :\n\n{html.escape(m.text)}",
        reply_markup=kb_contact(),
    )
    await db.set_order_status(order["id"], "repondu")
    await m.reply("Transmis au client.")


# ---------- web ----------

async def health(request):
    return web.Response(text="ok")


async def app_index(request):
    with open(os.path.join("app", "index.html"), encoding="utf-8") as f:
        return web.Response(text=f.read(), content_type="text/html",
                            headers={"Cache-Control": "no-store, max-age=0"})


async def api_menu(request):
    return web.json_response(CATALOG)


async def api_order(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Requête invalide"}, status=400)

    uid, row = await auth(data)
    if not uid:
        if row is not None:
            return web.json_response({"error": "Compte suspendu. Contacte un admin."}, status=403)
        return web.json_response({"error": "Session expirée, rouvre le menu depuis le bot."}, status=401)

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

    lines, total, sur_devis = [], 0.0, False
    for it in raw:
        try:
            prod = next(p for p in CATALOG["products"] if p["id"] == int(it["id"]))
            var = next(v for v in prod["variants"] if v[0] == str(it.get("variant", "")))
            qty = max(1, min(20, int(it["qty"])))
        except (StopIteration, KeyError, TypeError, ValueError):
            continue
        if var[1] is None:
            sur_devis = True
            lines.append(f"{qty} × {prod['name']} {var[0]} — sur devis")
        else:
            total += var[1] * qty
            lines.append(f"{qty} × {prod['name']} {var[0]} — {money(var[1] * qty)}")

    if not lines:
        return web.json_response({"error": "Aucun article valide"}, status=400)
    if mode == "livraison":
        if not sur_devis and total < CATALOG["delivery_min"]:
            return web.json_response(
                {"error": f"Livraison à partir de {money(CATALOG['delivery_min'])} — sinon retrait."},
                status=400)
        total += CATALOG["delivery_fee"]

    order_id = await db.create_order(uid, mode, address, note, " | ".join(lines), total)
    head = (f"🛒 <b>Commande #{order_id}</b> — {mode.upper()}\n"
            f"Client : {html.escape(row['full_name'] or str(uid))}\n")
    if mode == "livraison":
        head += f"Adresse : {html.escape(address)}\n"
    if note:
        head += f"Précisions : {html.escape(note)}\n"
    tail = ("\n<b>Réponds avec le délai estimé.</b>" if mode == "livraison"
            else "\n<b>Réponds avec l'adresse de retrait.</b>")
    body = (head + "\n" + "\n".join(lines)
            + f"\n\nTotal : <b>{money(total)}</b>{' + sur devis' if sur_devis else ''} (espèces)" + tail)
    await notify_admins(order_id, body)

    extra = f"\n\nRetrait à : {CATALOG['pickup_address']}" if (
        mode == "retrait" and CATALOG["pickup_address"]) else ""
    try:
        await BOT.send_message(
            uid,
            f"Commande n°{order_id} enregistrée.{extra}\n\n"
            "Un souci, une précision ? Contacte-nous directement :",
            reply_markup=kb_contact(),
        )
    except Exception:
        logging.exception("confirmation client")

    return web.json_response({"ok": True, "order_id": order_id})


async def main_run():
    global BOT
    await db.init()
    BOT = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        await BOT.delete_webhook(drop_pending_updates=False)
    except Exception:
        logging.exception("delete_webhook")

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/api/menu", api_menu)
    app.router.add_post("/api/order", api_order)
    app.router.add_get("/app/index.html", app_index)
    app.router.add_static("/app", "app", show_index=True)
    app.router.add_static("/media", ".")

    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 8080))).start()

    while True:
        try:
            await router.start_polling(BOT)
        except Exception:
            logging.exception("polling planté")
        await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main_run())

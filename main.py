import asyncio
import html
import logging
import os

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
WELCOME_TEXT = os.environ.get("WELCOME_TEXT", "Bienvenue, ton compte est validé.")
REFUSE_TEXT = os.environ.get("REFUSE_TEXT", "Ta demande n'a pas été retenue.")

logging.basicConfig(level=logging.INFO)

router = Dispatcher()


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def app_kb() -> InlineKeyboardMarkup | None:
    if not MINIAPP_URL:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Ouvrir le menu", web_app=WebAppInfo(url=MINIAPP_URL))]
        ]
    )


async def get_invite_link(bot: Bot) -> str:
    link = await db.get_setting("invite_link")
    if link:
        return link
    inv = await bot.create_chat_invite_link(
        chat_id=GROUP_ID, name="Accès client", creates_join_request=True
    )
    await db.set_setting("invite_link", inv.invite_link)
    return inv.invite_link


@router.message(Command("id"))
async def cmd_id(m: Message):
    await m.reply(f"chat_id : <code>{m.chat.id}</code>\nton user_id : <code>{m.from_user.id}</code>")


@router.message(CommandStart())
async def cmd_start(m: Message, bot: Bot):
    u = m.from_user
    row = await db.get_user(u.id)

    if row and row["status"] == "approved":
        await m.answer(WELCOME_TEXT, reply_markup=app_kb())
        return
    if row and row["status"] == "pending":
        await m.answer("Ta demande est déjà en cours d'examen. Tu seras prévenu dès qu'elle est traitée.")
        return
    if row and row["status"] == "blacklisted":
        await m.answer("Ton accès est suspendu. Contacte un admin si tu penses qu'il s'agit d'une erreur.")
        return

    try:
        link = await get_invite_link(bot)
    except Exception:
        logging.exception("invite link")
        await m.answer("L'accès est momentanément indisponible. Réessaie dans un instant.")
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Demander l'accès", url=link)]]
    )
    await m.answer(
        "Bienvenue chez MisterBLF.\n\n"
        "1. Clique sur le bouton ci-dessous pour envoyer ta demande.\n"
        "2. Un admin la valide.\n"
        "3. Tu reçois l'accès au menu.",
        reply_markup=kb,
    )


@router.chat_join_request()
async def on_join_request(jr: ChatJoinRequest, bot: Bot):
    u = jr.from_user
    row = await db.get_user(u.id)

    if row and row["status"] == "blacklisted":
        await bot.decline_chat_join_request(chat_id=jr.chat.id, user_id=u.id)
        try:
            await bot.send_message(u.id, "Accès refusé : ton compte est en liste noire.")
        except Exception:
            pass
        return

    if row and row["status"] == "approved":
        await bot.approve_chat_join_request(chat_id=jr.chat.id, user_id=u.id)
        return

    await db.upsert_user(u.id, u.username or "", u.full_name, "pending")

    text = (
        "Nouvelle demande d'accès\n\n"
        f"Nom : {html.escape(u.full_name)}\n"
        f"Username : @{u.username if u.username else '—'}\n"
        f"ID : <code>{u.id}</code>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Accepter", callback_data=f"jr:ok:{u.id}"),
                InlineKeyboardButton(text="❌ Refuser", callback_data=f"jr:no:{u.id}"),
            ]
        ]
    )
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(admin, text, reply_markup=kb)
        except Exception:
            logging.warning("admin %s injoignable", admin)

    try:
        await bot.send_message(u.id, "Demande envoyée. Un admin va l'examiner, tu seras prévenu.")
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
        try:
            await bot.approve_chat_join_request(chat_id=GROUP_ID, user_id=uid)
        except Exception:
            await cb.answer("Échec de l'approbation (droits du bot ?).", show_alert=True)
            return
        await db.set_status(uid, "approved", cb.from_user.id)
        try:
            await bot.send_message(uid, WELCOME_TEXT, reply_markup=app_kb())
        except Exception:
            pass
        verdict = f"✅ Accepté par {cb.from_user.full_name}"
    else:
        try:
            await bot.decline_chat_join_request(chat_id=GROUP_ID, user_id=uid)
        except Exception:
            pass
        await db.set_status(uid, "refused", cb.from_user.id)
        try:
            await bot.send_message(uid, REFUSE_TEXT)
        except Exception:
            pass
        verdict = f"❌ Refusé par {cb.from_user.full_name}"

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
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="✅", callback_data=f"jr:ok:{r['user_id']}"),
                        InlineKeyboardButton(text="❌", callback_data=f"jr:no:{r['user_id']}"),
                    ]
                ]
            ),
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
    await bot.approve_chat_join_request(chat_id=GROUP_ID, user_id=uid)
    await db.set_status(uid, "approved", m.from_user.id)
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
    try:
        await bot.decline_chat_join_request(chat_id=GROUP_ID, user_id=uid)
    except Exception:
        pass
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


@router.message(Command("link"))
async def cmd_link(m: Message, bot: Bot):
    if not is_admin(m.from_user.id):
        return
    inv = await bot.create_chat_invite_link(
        chat_id=GROUP_ID, name=f"Accès {m.from_user.id}", creates_join_request=True
    )
    await db.set_setting("invite_link", inv.invite_link)
    await m.answer(inv.invite_link)


async def health(request):
    return web.Response(text="ok")


async def main_run():
    await db.init()

    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 8080))).start()

    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await router.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main_run())

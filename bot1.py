import asyncio
import datetime
import html
import os
import random
import sqlite3
from aiohttp import web, ClientSession
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler

BOT_TOKEN = os.getenv("BOT_TOKEN", "9022071337:AAGSbcoV0nWD23SUwtP5GcJz-04gAXoLLk8")
CHANNEL_ID = int(os.getenv("CHANNEL_ID", "0"))
PORT = int(os.getenv("PORT", "10000"))
RENDER_URL = os.getenv("RENDER_EXTERNAL_URL", "[https://dxiscgev2x.onrender.com](https://dxiscgev2x.onrender.com)")

ADMIN_USERNAMES = {"holoun", "dahqwll1dirt"}

conn = sqlite3.connect("giveaway.db")
cur = conn.cursor()
cur.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    full_name TEXT
)
""")
cur.execute("""
CREATE TABLE IF NOT EXISTS admins (
    user_id INTEGER PRIMARY KEY,
    username TEXT
)
""")
cur.execute("""
CREATE TABLE IF NOT EXISTS giveaway (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    title TEXT,
    end_at TEXT,
    winners_count INTEGER,
    finished INTEGER DEFAULT 0
)
""")
conn.commit()

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()


def is_admin(user_id: int, username: str | None) -> bool:
    uname = (username or "").lower().lstrip("@")
    if uname in ADMIN_USERNAMES:
        return True
    row = cur.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,)).fetchone()
    return row is not None


def get_participants_count() -> int:
    return cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def join_keyboard(count: int = 0) -> InlineKeyboardMarkup:
    text = f"Участвовать ({count})" if count > 0 else "Участвовать"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data="join_giveaway")]
        ]
    )


def format_post_text(title: str, end_dt: datetime.datetime, winners_count: int) -> str:
    safe_title = html.escape(title)
    return (
        f"🎁 <b>РОЗЫГРЫШ: {safe_title}</b>\n\n"
        f"🏆 Победителей: <b>{winners_count}</b>\n"
        f"📅 Итоги: <b>{end_dt.strftime('%d.%m.%Y в %H:%M')}</b>\n\n"
        f"Жми кнопку «Участвовать» ниже, чтобы попасть в список.\n"
        f"Всем удачи 🔥"
    )


async def notify_admins(text: str):
    rows = cur.execute("SELECT user_id FROM admins").fetchall()
    for (admin_id,) in rows:
        try:
            await bot.send_message(admin_id, text, parse_mode="HTML")
        except Exception:
            pass


async def pick_winners():
    row = cur.execute(
        "SELECT title, winners_count, finished FROM giveaway WHERE id = 1"
    ).fetchone()
    if not row:
        return
    title, winners_count, finished = row
    if finished:
        return

    participants = cur.execute(
        "SELECT user_id, username, full_name FROM users"
    ).fetchall()
    cur.execute("UPDATE giveaway SET finished = 1 WHERE id = 1")
    conn.commit()

    safe_title = html.escape(title)

    if not participants:
        await bot.send_message(
            CHANNEL_ID,
            f"🏁 Розыгрыш «<b>{safe_title}</b>» завершён, но никто не успел записаться.",
            parse_mode="HTML",
        )
        return

    count = min(winners_count, len(participants))
    winners = random.sample(participants, k=count)

    lines = [
        f"🎉 <b>ИТОГИ РОЗЫГРЫША «{safe_title}»</b>\n",
        f"👥 Всего участников: <b>{len(participants)}</b>",
        "🏆 Победители:\n",
    ]
    for idx, (uid, uname, fname) in enumerate(winners, start=1):
        safe_name = html.escape(fname or "Участник")
        mention = f"@{uname}" if uname else f'<a href="tg://user?id={uid}">{safe_name}</a>'
        lines.append(f"{idx}. {mention}")

    lines.append("\nПоздравляем! По поводу приза свяжемся в ближайшее время ✨")
    await bot.send_message(CHANNEL_ID, "\n".join(lines), parse_mode="HTML")


def schedule_giveaway(end_dt: datetime.datetime):
    scheduler.remove_all_jobs()
    scheduler.add_job(pick_winners, "date", run_date=end_dt)


@dp.message(Command("start"))
async def cmd_start(message: Message):
    uname = (message.from_user.username or "").lower()
    if uname in ADMIN_USERNAMES:
        cur.execute(
            "INSERT OR REPLACE INTO admins (user_id, username) VALUES (?, ?)",
            (message.from_user.id, uname),
        )
        conn.commit()
        await message.answer(
            "Админ-доступ активен ✅\n\n"
            "Команды:\n"
            "/new Название | YYYY-MM-DD HH:MM | кол_во_победителей — запустить розыгрыш\n"
            "/participants — список и число участников\n"
            "/draw_now — подвести итоги прямо сейчас"
        )
    else:
        await message.answer("Привет! Чтобы поучаствовать, нажми кнопку под постом с розыгрышем.")


@dp.message(Command("new"))
async def cmd_new(message: Message):
    if not is_admin(message.from_user.id, message.from_user.username):
        return
    try:
        payload = message.text.split("/new", 1)[1].strip()
        title, date_str, winners_str = [p.strip() for p in payload.split("|")]
        end_dt = datetime.datetime.strptime(date_str, "%Y-%m-%d %H:%M")
        winners_count = int(winners_str)
        if not title or winners_count < 1:
            raise ValueError
    except Exception:
        await message.answer(
            "Неверный формат. Используй так:\n"
            "/new Название приза | 2026-12-25 20:00 | 1"
        )
        return

    cur.execute("DELETE FROM users")
    cur.execute(
        "INSERT OR REPLACE INTO giveaway (id, title, end_at, winners_count, finished) "
        "VALUES (1, ?, ?, ?, 0)",
        (title, end_dt.isoformat(), winners_count),
    )
    conn.commit()
    schedule_giveaway(end_dt)

    await bot.send_message(
        CHANNEL_ID,
        format_post_text(title, end_dt, winners_count),
        reply_markup=join_keyboard(0),
        parse_mode="HTML",
    )
    await message.answer("Розыгрыш запущен и пост опубликован в канале ✅")


@dp.callback_query(F.data == "join_giveaway")
async def on_join(callback: CallbackQuery):
    row = cur.execute("SELECT finished FROM giveaway WHERE id = 1").fetchone()
    if not row or row[0] == 1:
        await callback.answer("Розыгрыш уже завершён.", show_alert=True)
        return

    u = callback.from_user
    exists = cur.execute("SELECT 1 FROM users WHERE user_id = ?", (u.id,)).fetchone()
    if exists:
        await callback.answer("Ты уже в списке участников!", show_alert=False)
        return

    cur.execute(
        "INSERT INTO users (user_id, username, full_name) VALUES (?, ?, ?)",
        (u.id, u.username, u.full_name),
    )
    conn.commit()

    count = get_participants_count()
    try:
        await callback.message.edit_reply_markup(reply_markup=join_keyboard(count))
    except Exception:
        pass

    u_label = f"@{u.username}" if u.username else html.escape(u.full_name or "Без имени")
    await notify_admins(f"➕ Новый участник: {u_label} (всего: <b>{count}</b>)")

    await callback.answer("Ты в списке участников! Удачи!", show_alert=False)


@dp.message(Command("participants"))
async def cmd_participants(message: Message):
    if not is_admin(message.from_user.id, message.from_user.username):
        return
    rows = cur.execute("SELECT user_id, username, full_name FROM users").fetchall()
    if not rows:
        await message.answer("Участников пока нет (0 человек).")
        return

    lines = [f"👥 Всего участников: <b>{len(rows)}</b>\n"]
    for i, (uid, uname, fname) in enumerate(rows[:100], start=1):
        safe_name = html.escape(fname or "Без имени")
        u_str = f"@{uname}" if uname else "без @username"
        lines.append(f"{i}. {safe_name} ({u_str}, ID: <code>{uid}</code>)")
    if len(rows) > 100:
        lines.append(f"\n...и ещё {len(rows) - 100} человек.")
    await message.answer("\n".join(lines), parse_mode="HTML")


@dp.message(Command("draw_now"))
async def cmd_draw_now(message: Message):
    if not is_admin(message.from_user.id, message.from_user.username):
        return
    cur.execute("UPDATE giveaway SET finished = 0 WHERE id = 1")
    conn.commit()
    await pick_winners()
    await message.answer("Итоги подведены ✅")


async def self_ping():
    if not RENDER_URL:
        return
    try:
        async with ClientSession() as session:
            async with session.get(RENDER_URL) as resp:
                await resp.text()
    except Exception:
        pass


async def handle_health(request):
    return web.Response(text="Bot is running!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()


async def main():
    await start_web_server()

    row = cur.execute("SELECT end_at, finished FROM giveaway WHERE id = 1").fetchone()
    if row and row[1] == 0:
        end_dt = datetime.datetime.fromisoformat(row[0])
        if end_dt > datetime.datetime.now():
            schedule_giveaway(end_dt)
        else:
            await pick_winners()

    if RENDER_URL:
        scheduler.add_job(self_ping, "interval", minutes=10)

    scheduler.start()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
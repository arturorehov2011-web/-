import asyncio
import datetime
import html
import os
import random
import sqlite3
from aiohttp import web, ClientSession
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler

BOT_TOKEN = os.getenv("BOT_TOKEN", "9022071337:AAGSbcoV0nWD23SUwtP5GcJz-04gAXoLLk8")
CHANNEL_ID_RAW = os.getenv("CHANNEL_ID", "0").strip()
CHANNEL_ID = int(CHANNEL_ID_RAW) if CHANNEL_ID_RAW.lstrip("-").isdigit() else 0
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
dp = Dispatcher(storage=MemoryStorage())
scheduler = AsyncIOScheduler()


class NewGiveaway(StatesGroup):
    title = State()
    end_date = State()
    winners = State()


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
        try:
            await bot.send_message(
                CHANNEL_ID,
                f"🏁 Розыгрыш «<b>{safe_title}</b>» завершён, но никто не успел записаться.",
                parse_mode="HTML",
            )
        except Exception as e:
            await notify_admins(f"⚠️ Не удалось отправить итоги в канал: {html.escape(str(e))}")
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
    try:
        await bot.send_message(CHANNEL_ID, "\n".join(lines), parse_mode="HTML")
    except Exception as e:
        await notify_admins(f"⚠️ Не удалось отправить итоги в канал: {html.escape(str(e))}")


def schedule_giveaway(end_dt: datetime.datetime):
    scheduler.remove_all_jobs()
    scheduler.add_job(pick_winners, "date", run_date=end_dt)


@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    uname = (message.from_user.username or "").lower()
    if uname in ADMIN_USERNAMES:
        cur.execute(
            "INSERT OR REPLACE INTO admins (user_id, username) VALUES (?, ?)",
            (message.from_user.id, uname),
        )
        conn.commit()
        await message.answer(
            "Админ-доступ активен ✅\n\n"
            "📋 <b>Команды:</b>\n"
            "/new — создать новый розыгрыш (по шагам)\n"
            "/participants — кто и сколько записалось\n"
            "/draw_now — подвести итоги прямо сейчас\n"
            "/cancel — отменить создание розыгрыша",
            parse_mode="HTML",
        )
    else:
        await message.answer("Привет! Чтобы поучаствовать, нажми кнопку под постом с розыгрышем.")


@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.")


# --- ПОШАГОВОЕ СОЗДАНИЕ РОЗЫГРЫША ---

@dp.message(Command("new"))
async def cmd_new_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id, message.from_user.username):
        return
    if CHANNEL_ID == 0:
        await message.answer(
            "⚠️ Не задан <code>CHANNEL_ID</code> в переменных окружения на Render!\n"
            "Добавь <code>CHANNEL_ID</code> (число вида <code>-1001234567890</code>) в Environment и перезапусти сервис.",
            parse_mode="HTML",
        )
        return
    await state.set_state(NewGiveaway.title)
    await message.answer(
        "<b>Шаг 1 из 3.</b> Напиши название приза (например: <i>Секретный приз</i>).\n"
        "Чтобы отменить — отправь /cancel",
        parse_mode="HTML",
    )


@dp.message(NewGiveaway.title)
async def process_title(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        await message.answer("Напиши название текстом.")
        return
    await state.update_data(title=title)
    await state.set_state(NewGiveaway.end_date)
    await message.answer(
        "<b>Шаг 2 из 3.</b> Напиши дату и время окончания в формате:\n"
        "<code>ДД.ММ.ГГГГ ЧЧ:ММ</code>\n"
        "Например: <code>25.12.2026 20:00</code>",
        parse_mode="HTML",
    )


@dp.message(NewGiveaway.end_date)
async def process_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    end_dt = None
    for fmt in ("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M"):
        try:
            end_dt = datetime.datetime.strptime(raw, fmt)
            break
        except ValueError:
            pass
    if not end_dt:
        await message.answer(
            "Не понял дату. Напиши так:\n<code>25.12.2026 20:00</code>",
            parse_mode="HTML",
        )
        return
    await state.update_data(end_dt=end_dt.isoformat())
    await state.set_state(NewGiveaway.winners)
    await message.answer(
        "<b>Шаг 3 из 3.</b> Сколько будет победителей? Напиши просто число (например: <code>1</code>).",
        parse_mode="HTML",
    )


@dp.message(NewGiveaway.winners)
async def process_winners(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) < 1:
        await message.answer("Напиши целое число от 1 и выше (например: <code>1</code>).", parse_mode="HTML")
        return

    winners_count = int(raw)
    data = await state.get_data()
    title = data["title"]
    end_dt = datetime.datetime.fromisoformat(data["end_dt"])
    await state.clear()

    try:
        await bot.send_message(
            CHANNEL_ID,
            format_post_text(title, end_dt, winners_count),
            reply_markup=join_keyboard(0),
            parse_mode="HTML",
        )
    except Exception as e:
        await message.answer(
            f"❌ Не удалось опубликовать пост в канале (<code>{CHANNEL_ID}</code>).\n"
            f"Ошибка: <code>{html.escape(str(e))}</code>\n\n"
            "Проверь, что:\n"
            "1. Бот добавлен в админы канала с правом публиковать сообщения.\n"
            "2. В Render указан правильный <code>CHANNEL_ID</code> (начинается с <code>-100</code>).",
            parse_mode="HTML",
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

    await message.answer("Готово! Розыгрыш запущен и пост опубликован в канале ✅")


# --- УЧАСТИЕ И ПРОСМОТР ---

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


# --- ВЕБ-СЕРВЕР И САМОПИНГ ДЛЯ RENDER ---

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
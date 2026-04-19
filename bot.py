import asyncio
import logging
import random
import sqlite3
import string
import time
from datetime import datetime

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import ReplyKeyboardBuilder

# ========== CONFIG ==========
BOT_TOKEN = "PASTE_YOUR_BOT_TOKEN_HERE"
ADMIN_ID = 8256340679
CHANNEL_ID = "@channelharuka"

USERNAME_GEN_ATTEMPTS = 5

PRICES = {"1day": 5, "7days": 35, "30days": 95, "forever": 125}
SUBSCRIPTION_DAYS = {"1day": 1, "7days": 7, "30days": 30, "forever": 3650}

# ========== INIT ==========
logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# ========== DB ==========
def init_db() -> None:
    with sqlite3.connect("boost_bot.db") as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                subscription_until INTEGER,
                free_usernames_used INTEGER DEFAULT 0,
                free_reports_used INTEGER DEFAULT 0,
                free_search_used INTEGER DEFAULT 0
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        cur.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('bot_enabled', 'true')"
        )
        conn.commit()


init_db()


def is_bot_enabled() -> bool:
    with sqlite3.connect("boost_bot.db") as conn:
        cur = conn.cursor()
        cur.execute("SELECT value FROM settings WHERE key='bot_enabled'")
        row = cur.fetchone()
    return bool(row and row[0] == "true")


def set_bot_enabled(enabled: bool) -> None:
    with sqlite3.connect("boost_bot.db") as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE settings SET value=? WHERE key='bot_enabled'",
            ("true" if enabled else "false",),
        )
        conn.commit()


def get_user(user_id: int, username: str = "") -> dict:
    with sqlite3.connect("boost_bot.db") as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT subscription_until, free_usernames_used, free_reports_used, free_search_used
            FROM users
            WHERE user_id=?
            """,
            (user_id,),
        )
        row = cur.fetchone()
        if not row:
            cur.execute(
                """
                INSERT INTO users (
                    user_id, username, subscription_until,
                    free_usernames_used, free_reports_used, free_search_used
                ) VALUES (?,?,0,0,0,0)
                """,
                (user_id, username),
            )
            conn.commit()
            row = (0, 0, 0, 0)

    return {
        "subscription_until": row[0],
        "free_usernames_used": row[1],
        "free_reports_used": row[2],
        "free_search_used": row[3],
    }


def update_user(
    user_id: int,
    subscription_until: int | None = None,
    free_usernames_used: int | None = None,
    free_reports_used: int | None = None,
    free_search_used: int | None = None,
) -> None:
    updates = []
    params = []

    if subscription_until is not None:
        updates.append("subscription_until=?")
        params.append(subscription_until)
    if free_usernames_used is not None:
        updates.append("free_usernames_used=?")
        params.append(free_usernames_used)
    if free_reports_used is not None:
        updates.append("free_reports_used=?")
        params.append(free_reports_used)
    if free_search_used is not None:
        updates.append("free_search_used=?")
        params.append(free_search_used)

    if not updates:
        return

    params.append(user_id)
    with sqlite3.connect("boost_bot.db") as conn:
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id=?", params)
        conn.commit()


def has_subscription(user_id: int) -> bool:
    user = get_user(user_id)
    return user["subscription_until"] != 0 and user["subscription_until"] > int(time.time())


# ========== ACCESS CHECKS ==========
async def is_subscribed_to_channel(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in {"member", "administrator", "creator"}
    except Exception:
        return False


async def ensure_access_message(message: Message) -> bool:
    if not is_bot_enabled():
        await message.answer(
            "✨ Бот временно отключён администратором.\nПожалуйста, зайдите позже."
        )
        return False

    if not await is_subscribed_to_channel(message.from_user.id):
        await message.answer(
            "🛡️ Доступ ограничен\n\n"
            "Для использования бота необходимо подписаться на канал:\n"
            f"{CHANNEL_ID}\n\n"
            "После подписки нажмите /start снова."
        )
        return False

    return True


async def ensure_access_callback(callback: CallbackQuery) -> bool:
    if not is_bot_enabled():
        await callback.message.answer(
            "✨ Бот временно отключён администратором.\nПожалуйста, зайдите позже."
        )
        await callback.answer()
        return False

    if not await is_subscribed_to_channel(callback.from_user.id):
        await callback.message.answer(
            "🛡️ Доступ ограничен\n\n"
            f"Подпишитесь на канал:\n{CHANNEL_ID}\n\n"
            "После подписки нажмите /start снова."
        )
        await callback.answer()
        return False

    return True


# ========== KEYBOARDS ==========
def get_main_keyboard() -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.button(text="✨ Юзернеймы")
    builder.button(text="🔍 Поиск данных")
    builder.button(text="💎 Подписка")
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)


MAIN_MENU_TEXT = (
    "❄️ ДОБРО ПОЖАЛОВАТЬ В BOOST ❄️\n\n"
    "✨ Премиум-инструменты для Telegram:\n\n"
    "• 🧸 Генератор уникальных юзернеймов\n"
    "• 🕵️ Поиск данных по открытым источникам\n\n"
    "💎 У вас есть 1 бесплатная попытка на каждую функцию.\n"
    "Оформите подписку → безлимит!\n\n"
    "👇 Выберите действие:"
)


# ========== STATES ==========
class UsernameGen(StatesGroup):
    waiting_length = State()
    waiting_count = State()


class SearchFlow(StatesGroup):
    waiting_username = State()


class AdminFlow(StatesGroup):
    waiting_give = State()
    waiting_remove = State()


# ========== USERNAME CHECKS ==========
async def check_username_telegram(username: str) -> bool:
    url = f"https://t.me/{username}"
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            text = await resp.text()
            return resp.status == 200 and "join" not in text.lower()


async def check_username_fragment(username: str) -> bool:
    try:
        url = f"https://fragment.com/username/{username}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=5) as resp:
                text = await resp.text()
                return "not available" in text.lower() or "already taken" in text.lower()
    except Exception:
        return False


async def check_username_availability(username: str) -> bool:
    tg_taken = await check_username_telegram(username)
    frag_taken = await check_username_fragment(username)
    return not (tg_taken or frag_taken)


def get_progress_bar(current: int, total: int, length: int = 10) -> str:
    percent = current / total if total else 0
    filled = int(length * percent)
    bar = "🟩" * filled + "⬜" * (length - filled)
    return f"{bar} {int(percent * 100)}%"


# ========== HANDLERS ==========
@dp.message(Command("start"))
async def cmd_start(message: Message):
    if not await ensure_access_message(message):
        return

    user_id = message.from_user.id
    username = message.from_user.username or ""
    get_user(user_id, username)
    await message.answer(MAIN_MENU_TEXT, reply_markup=get_main_keyboard())


@dp.message(F.text == "✨ Юзернеймы")
async def username_start(message: Message, state: FSMContext):
    if not await ensure_access_message(message):
        return

    user_id = message.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id) and user["free_usernames_used"] >= 1:
        await message.answer(
            "💎 Лимит бесплатных попыток исчерпан.\nОформите подписку в меню."
        )
        return

    await message.answer("✍️ Генерация уникальных юзернеймов\n\nВведите длину (5–32):")
    await state.set_state(UsernameGen.waiting_length)


@dp.message(UsernameGen.waiting_length)
async def username_get_length(message: Message, state: FSMContext):
    if not await ensure_access_message(message):
        return

    try:
        length = int(message.text.strip())
        if 5 <= length <= 32:
            await state.update_data(length=length)
            await message.answer("Сколько юзернеймов? (1–20):")
            await state.set_state(UsernameGen.waiting_count)
        else:
            await message.answer("❌ Длина должна быть от 5 до 32.")
    except ValueError:
        await message.answer("❌ Введите число.")


@dp.message(UsernameGen.waiting_count)
async def username_generate(message: Message, state: FSMContext):
    if not await ensure_access_message(message):
        return

    try:
        count = int(message.text.strip())
        if not 1 <= count <= 20:
            await message.answer("❌ От 1 до 20.")
            return
    except ValueError:
        await message.answer("❌ Введите число.")
        return

    data = await state.get_data()
    length = data["length"]
    await state.clear()

    user_id = message.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id):
        update_user(user_id, free_usernames_used=user["free_usernames_used"] + 1)

    progress_msg = await message.answer(
        "🔄 Генерация начата...\n▸ Сгенерировано: 0\n▸ Проверено: 0"
    )

    unique = []
    gen_total = 0
    check_total = 0

    while len(unique) < count and gen_total < count * USERNAME_GEN_ATTEMPTS:
        username = "".join(
            random.choices(string.ascii_lowercase + string.digits + "_", k=length)
        )
        gen_total += 1
        check_total += 1

        free = await check_username_availability(username)
        if free:
            unique.append(username)

        await progress_msg.edit_text(
            f"🔄 Генерация\n"
            f"▸ Сгенерировано: {gen_total}/{count * USERNAME_GEN_ATTEMPTS}\n"
            f"▸ Проверено: {check_total}/{count * USERNAME_GEN_ATTEMPTS}\n"
            f"✅ Найдено: {len(unique)}/{count}"
        )
        await asyncio.sleep(0.2)

    if unique:
        await message.answer("🎯 Готово!\n\n" + "\n".join(f"`{u}`" for u in unique))
    else:
        await message.answer("❌ Не найдено свободных юзернеймов.")

    await progress_msg.delete()


@dp.message(F.text == "🔍 Поиск данных")
async def search_start(message: Message, state: FSMContext):
    if not await ensure_access_message(message):
        return

    user_id = message.from_user.id
    user = get_user(user_id)
    if not has_subscription(user_id) and user["free_search_used"] >= 1:
        await message.answer("💎 Лимит бесплатных поисков исчерпан. Оформите подписку.")
        return

    await message.answer("🔎 Поиск информации\nВведите юзернейм (без @):")
    await state.set_state(SearchFlow.waiting_username)


@dp.message(SearchFlow.waiting_username)
async def search_process(message: Message, state: FSMContext):
    if not await ensure_access_message(message):
        return

    await state.clear()
    user_id = message.from_user.id
    user = get_user(user_id)

    if not has_subscription(user_id):
        update_user(user_id, free_search_used=user["free_search_used"] + 1)

    await message.answer(
        "🛠️ Функция в разработке\nПолноценный поиск появится в следующем обновлении."
    )


@dp.message(F.text == "💎 Подписка")
async def subscription_menu(message: Message):
    if not await ensure_access_message(message):
        return

    text = (
        "💎 Премиум подписка BOOST\n\n"
        "Безлимит на все функции.\n\n"
        "⭐ 1 день — 5 звёзд\n"
        "⭐ 7 дней — 35 звёзд\n"
        "⭐ 30 дней — 95 звёзд\n"
        "⭐ Навсегда — 125 звёзд\n\n"
        "Выберите период:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="1 день ⭐5", callback_data="sub_1day")],
            [InlineKeyboardButton(text="7 дней ⭐35", callback_data="sub_7days")],
            [InlineKeyboardButton(text="30 дней ⭐95", callback_data="sub_30days")],
            [InlineKeyboardButton(text="Навсегда ⭐125", callback_data="sub_forever")],
        ]
    )
    await message.answer(text, reply_markup=kb)


@dp.callback_query(F.data.startswith("sub_"))
async def process_subscription(callback: CallbackQuery):
    if not await ensure_access_callback(callback):
        return

    sub_type = callback.data.split("_")[1]
    price = PRICES[sub_type]
    days = SUBSCRIPTION_DAYS[sub_type]
    title = f"BOOST Premium — {days} дней" if days != 3650 else "BOOST Premium — Навсегда"

    await bot.send_invoice(
        chat_id=callback.from_user.id,
        title=title,
        description="Доступ ко всем функциям без лимитов.",
        payload=f"sub_{sub_type}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Подписка", amount=price)],
    )
    await callback.answer()


@dp.pre_checkout_query()
async def pre_checkout(pre_checkout: PreCheckoutQuery):
    await pre_checkout.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    if not await ensure_access_message(message):
        return

    payload = message.successful_payment.invoice_payload
    sub_type = payload.split("_")[1]
    days = SUBSCRIPTION_DAYS[sub_type]

    user_id = message.from_user.id
    user = get_user(user_id)
    now = int(time.time())
    new_until = max(now, user["subscription_until"]) + days * 86400
    update_user(user_id, subscription_until=new_until)

    await message.answer(
        f"✅ Подписка оформлена!\n"
        f"Действует до {datetime.fromtimestamp(new_until).strftime('%d.%m.%Y %H:%M')}"
    )


# ========== REPORTS DISABLED ==========
@dp.message(F.text == "⚠️ Жалобы")
async def reports_disabled(message: Message):
    if not await ensure_access_message(message):
        return

    await message.answer(
        "⚠️ Эта функция отключена.\n"
        "Я не помогу с массовой отправкой жалоб или автоматизацией злоупотреблений."
    )


# ========== ADMIN PANEL ==========
def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("❌ Доступ запрещён.")
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Выдать подписку", callback_data="admin_give")],
            [InlineKeyboardButton(text="➖ Снять подписку", callback_data="admin_remove")],
            [InlineKeyboardButton(text="⛔ Отключить бота", callback_data="admin_disable")],
            [InlineKeyboardButton(text="✅ Включить бота", callback_data="admin_enable")],
        ]
    )
    await message.answer("🔧 Админ-панель", reply_markup=kb)


@dp.callback_query(F.data.startswith("admin_"))
async def admin_actions(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Не админ", show_alert=True)
        return

    action = callback.data.split("_")[1]

    if action == "give":
        await callback.message.answer("Введите ID пользователя и количество дней через пробел:\nПример: `123456789 30`")
        await state.set_state(AdminFlow.waiting_give)
    elif action == "remove":
        await callback.message.answer("Введите ID пользователя:")
        await state.set_state(AdminFlow.waiting_remove)
    elif action == "disable":
        set_bot_enabled(False)
        await callback.message.answer("⛔ Бот отключён.")
    elif action == "enable":
        set_bot_enabled(True)
        await callback.message.answer("✅ Бот включён.")

    await callback.answer()


@dp.message(AdminFlow.waiting_give, F.text)
async def admin_give_subscription(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await message.answer("❌ Доступ запрещён.")
        return

    parts = message.text.split()
    if len(parts) != 2:
        await message.answer("Неверный формат. Нужно: `user_id дни`")
        return

    try:
        user_id = int(parts[0])
        days = int(parts[1])
    except ValueError:
        await message.answer("ID и дни должны быть числами.")
        return

    user = get_user(user_id, "")
    now = int(time.time())
    new_until = max(now, user["subscription_until"]) + days * 86400
    update_user(user_id, subscription_until=new_until)

    await message.answer(f"✅ Пользователю {user_id} выдана подписка на {days} дней.")
    await state.clear()


@dp.message(AdminFlow.waiting_remove, F.text)
async def admin_remove_subscription(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await message.answer("❌ Доступ запрещён.")
        return

    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer("Введите числовой ID пользователя.")
        return

    update_user(user_id, subscription_until=0)
    await message.answer(f"➖ Подписка пользователя {user_id} снята.")
    await state.clear()


# ========== MAIN ==========
async def main() -> None:
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

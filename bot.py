import asyncio
import random
import sqlite3
import os
import traceback
from datetime import datetime

from aiogram import Bot, Dispatcher, types
from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    FSInputFile,
    WebAppInfo,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State

# ---------------- Конфигурация ----------------
API_TOKEN = os.getenv("MOVELI_API_TOKEN") or "8621987147:AAGoQyp1fZxXprU7UJF-_VLwfl6OYXLmFGg"
OWNER_ID = 5150637971

bot = Bot(token=API_TOKEN)
dp = Dispatcher()

# ---------------- БАЗА ----------------
conn = sqlite3.connect("moveli.db", check_same_thread=False)
cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY,
    phone TEXT,
    email TEXT,
    name TEXT,
    birthdate TEXT,
    email_sub TEXT,
    sms_sub TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS bonuses(
    user_id INTEGER PRIMARY KEY,
    balance INTEGER DEFAULT 0,
    last_add TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS bonus_transactions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    change_amount INTEGER,
    reason TEXT,
    admin_id INTEGER,
    created_at TEXT
)
""")

conn.commit()

# ---------------- МИГРАЦИЯ СТАРЫХ ДАННЫХ (опционально) ----------------
def migrate_existing_bonuses():
    try:
        cursor.execute("SELECT COUNT(1) FROM bonus_transactions")
        tx_count = cursor.fetchone()[0]
        if tx_count > 0:
            return
        cursor.execute("SELECT user_id, balance, last_add FROM bonuses")
        rows = cursor.fetchall()
        if not rows:
            return
        now = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        cursor.execute("BEGIN")
        for user_id, balance, last_add in rows:
            if balance is None:
                continue
            if int(balance) == 0:
                continue
            cursor.execute(
                "INSERT INTO bonus_transactions(user_id, change_amount, reason, admin_id, created_at) VALUES(?,?,?,?,?)",
                (user_id, int(balance), "migration", None, last_add or now)
            )
        conn.commit()
        print("Migration: done")
    except Exception:
        conn.rollback()
        print("Migration error:")
        traceback.print_exc()

migrate_existing_bonuses()

# ---------------- Утилиты для бонусов ----------------
def _now_str():
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")

def _ensure_bonus_row(user_id: int):
    cursor.execute("INSERT OR IGNORE INTO bonuses(user_id,balance,last_add) VALUES(?,?,?)", (user_id, 0, None))
    conn.commit()

def get_bonus(user_id: int) -> int:
    cursor.execute("SELECT balance FROM bonuses WHERE user_id=?", (user_id,))
    row = cursor.fetchone()
    return int(row[0]) if row and row[0] is not None else 0

def get_last_bonus(user_id: int) -> str:
    cursor.execute("SELECT last_add FROM bonuses WHERE user_id=?", (user_id,))
    row = cursor.fetchone()
    return row[0] if row and row[0] else "-"

def add_bonus(user_id: int, amount: int, admin_id: int = None, reason: str = "manual"):
    """
    Пополнение баланса (положительная сумма).
    """
    try:
        amount = int(amount)
    except Exception:
        raise ValueError("Сумма должна быть целым числом.")
    if amount <= 0:
        raise ValueError("Сумма для добавления должна быть положительной.")
    now = _now_str()
    _ensure_bonus_row(user_id)
    try:
        cursor.execute("BEGIN")
        cursor.execute("SELECT balance FROM bonuses WHERE user_id=?", (user_id,))
        row = cursor.fetchone()
        current = int(row[0]) if row and row[0] is not None else 0
        new_balance = current + amount
        cursor.execute("UPDATE bonuses SET balance=?, last_add=? WHERE user_id=?", (new_balance, now, user_id))
        cursor.execute(
            "INSERT INTO bonus_transactions(user_id, change_amount, reason, admin_id, created_at) VALUES(?,?,?,?,?)",
            (user_id, amount, reason, admin_id, now)
        )
        conn.commit()
        print(f"[add_bonus] user={user_id} +{amount} -> {new_balance} ({reason})")
        return new_balance
    except Exception:
        conn.rollback()
        print("[add_bonus] error:")
        traceback.print_exc()
        raise

def spend_bonus(user_id: int, amount: int, admin_id: int = None, reason: str = "manual"):
    """
    Списание с баланса (положительная amount означает сколько списать).
    """
    try:
        amount = int(amount)
    except Exception:
        raise ValueError("Сумма должна быть целым числом.")
    if amount <= 0:
        raise ValueError("Сумма для списания должна быть положительной.")
    _ensure_bonus_row(user_id)
    now = _now_str()
    try:
        cursor.execute("BEGIN")
        cursor.execute("SELECT balance FROM bonuses WHERE user_id=?", (user_id,))
        row = cursor.fetchone()
        current = int(row[0]) if row and row[0] is not None else 0

        # Диагностика: печатаем текущий баланс перед списанием
        print(f"[spend_bonus] attempt user={user_id} current={current} spend={amount} reason={reason} admin={admin_id}")

        if current < amount:
            conn.rollback()
            raise ValueError("Недостаточно бонусов для списания.")
        new_balance = current - amount
        cursor.execute("UPDATE bonuses SET balance=?, last_add=? WHERE user_id=?", (new_balance, now, user_id))
        cursor.execute(
            "INSERT INTO bonus_transactions(user_id, change_amount, reason, admin_id, created_at) VALUES(?,?,?,?,?)",
            (user_id, -amount, reason, admin_id, now)
        )
        conn.commit()
        print(f"[spend_bonus] user={user_id} -{amount} -> {new_balance} ({reason})")
        return new_balance
    except Exception:
        conn.rollback()
        print("[spend_bonus] error:")
        traceback.print_exc()
        raise

def get_bonus_history(user_id: int, limit: int = 20):
    cursor.execute(
        "SELECT change_amount, reason, admin_id, created_at FROM bonus_transactions WHERE user_id=? ORDER BY id DESC LIMIT ?",
        (user_id, limit)
    )
    return cursor.fetchall()

# ---------------- МЕНЮ ----------------
main_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Печенье с предсказанием 🥠")],
        [KeyboardButton(text="Я хочу задать вопрос")],
        [KeyboardButton(text="Смотреть новую коллекцию")],
        [KeyboardButton(text="Мои бонусы")],
        [KeyboardButton(text="История покупок")],
        [KeyboardButton(text="Подарочный сертификат")],
        [KeyboardButton(text="Оформить заказ 🛒")]
    ],
    resize_keyboard=True
)

# ---------------- СОСТОЯНИЯ ----------------
class Registration(StatesGroup):
    email = State()
    name = State()
    birthdate = State()
    email_sub = State()
    sms_sub = State()

questions = {}  # mapping owner_message_id -> user_id for forwarded questions

# ---------------- Pending question utilities ----------------
pending_questions = {}  # user_id -> {"answered": bool, "task": asyncio.Task}

QUESTION_PROMPT = (
    "В чат-боте Moveli вы можете спросить наличие товара, адреса магазинов, узнать статус вашего заказа и количество бонусных баллов, "
    "а также получить ответы на любые вопросы. Мы на связи ежедневно с 10:00 до 21:00 по московскому времени и всегда рады помочь.\n\n"
    "✍️ Напишите ваш вопрос. Время ожидания до 3-х минут."
)

REMINDER_TEXT = "Остались вопросы ?"

def make_yes_no_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да", callback_data="faq_yes"),
                InlineKeyboardButton(text="Нет", callback_data="faq_no")
            ]
        ]
    )

async def start_question_timer(user_id: int, timeout_seconds: int = 420):
    try:
        await asyncio.sleep(timeout_seconds)
        info = pending_questions.get(user_id)
        if not info:
            return
        if info.get("answered"):
            return

        # Проверяем доступность чата перед отправкой
        try:
            await bot.get_chat(user_id)
        except Exception as e:
            print(f"[timer] get_chat failed for {user_id}: {e}")
            traceback.print_exc()
            try:
                await bot.send_message(OWNER_ID, f"Не удалось отправить напоминание пользователю {user_id}: {e}")
            except Exception:
                pass
            return

        try:
            await bot.send_message(user_id, REMINDER_TEXT, reply_markup=make_yes_no_keyboard())
            print(f"[timer] reminder sent to {user_id}")
        except Exception as e:
            print(f"[timer] failed to send reminder to {user_id}: {e}")
            traceback.print_exc()
            try:
                await bot.send_message(OWNER_ID, f"Не удалось отправить напоминание пользователю {user_id}: {e}")
            except Exception:
                pass

    except asyncio.CancelledError:
        return
    except Exception:
        traceback.print_exc()

def ensure_pending_entry(user_id: int):
    if user_id not in pending_questions:
        pending_questions[user_id] = {"answered": False, "task": None}

def cancel_pending_task(user_id: int):
    info = pending_questions.get(user_id)
    if not info:
        return
    task = info.get("task")
    if task and not task.done():
        task.cancel()
    pending_questions.pop(user_id, None)

# ---------------- ХЕНДЛЕРЫ ----------------
@dp.message(Command("start"))
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    text = """Для продолжения работы в чат-боте Moveli вам необходимо ввести свой номер телефона для авторизации или регистрации.

Чтобы продолжить, нажмите кнопку «Поделиться номером» 👇"""
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Поделиться номером", request_contact=True)]], resize_keyboard=True)
    await message.answer(text, reply_markup=kb)

@dp.message(lambda m: m.contact)
async def phone_received(message: types.Message):
    phone = message.contact.phone_number
    cursor.execute("INSERT OR IGNORE INTO users(user_id,phone) VALUES(?,?)", (message.from_user.id, phone))
    conn.commit()
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Зарегистрироваться и получить бонус")],[KeyboardButton(text="Я хочу задать вопрос")]], resize_keyboard=True)
    await message.answer("Выберите действие:", reply_markup=kb)

@dp.message(lambda m: m.text == "Зарегистрироваться и получить бонус")
async def start_registration(message: types.Message, state: FSMContext):
    cursor.execute("SELECT email FROM users WHERE user_id=?", (message.from_user.id,))
    user = cursor.fetchone()
    if user and user[0]:
        await message.answer("С возвращением 💓", reply_markup=main_menu)
        return
    await state.set_state(Registration.email)
    await message.answer("✉️ Напишите ваш email:")

@dp.message(Registration.email)
async def reg_email(message: types.Message, state: FSMContext):
    cursor.execute("UPDATE users SET email=? WHERE user_id=?", (message.text, message.from_user.id))
    conn.commit()
    await state.set_state(Registration.name)
    await message.answer("Напишите ваше имя и фамилию 💓")

@dp.message(Registration.name)
async def reg_name(message: types.Message, state: FSMContext):
    cursor.execute("UPDATE users SET name=? WHERE user_id=?", (message.text, message.from_user.id))
    conn.commit()
    await state.set_state(Registration.birthdate)
    await message.answer("📅 Укажите дату рождения ДД.ММ.ГГГГ")

@dp.message(Registration.birthdate)
async def reg_birth(message: types.Message, state: FSMContext):
    cursor.execute("UPDATE users SET birthdate=? WHERE user_id=?", (message.text, message.from_user.id))
    conn.commit()
    await state.set_state(Registration.email_sub)
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="ДА"), KeyboardButton(text="НЕТ")]], resize_keyboard=True)
    await message.answer("Согласны ли вы получать Email-рассылку?", reply_markup=kb)

@dp.message(Registration.email_sub)
async def email_sub(message: types.Message, state: FSMContext):
    cursor.execute("UPDATE users SET email_sub=? WHERE user_id=?", (message.text, message.from_user.id))
    conn.commit()
    await state.set_state(Registration.sms_sub)
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="ДА"), KeyboardButton(text="НЕТ")]], resize_keyboard=True)
    await message.answer("Согласны ли вы получать SMS-рассылку?", reply_markup=kb)

@dp.message(Registration.sms_sub)
async def sms_sub(message: types.Message, state: FSMContext):
    cursor.execute("UPDATE users SET sms_sub=? WHERE user_id=?", (message.text, message.from_user.id))
    conn.commit()
    try:
        add_bonus(message.from_user.id, 1000, admin_id=None, reason="registration")
    except Exception:
        await message.answer("Произошла ошибка при начислении бонусов. Администратор проверит.")
    await state.clear()
    await message.answer("🎉 Регистрация завершена!\nВам начислено 1000 бонусов.", reply_markup=main_menu)

@dp.message(lambda m: m.text == "Я хочу задать вопрос")
async def ask_question_start(message: types.Message):
    user_id = message.from_user.id
    await message.answer(QUESTION_PROMPT)
    ensure_pending_entry(user_id)
    info = pending_questions[user_id]
    old_task = info.get("task")
    if old_task and not old_task.done():
        old_task.cancel()
    task = asyncio.create_task(start_question_timer(user_id, timeout_seconds=420))  # 7 минут
    pending_questions[user_id] = {"answered": False, "task": task}

@dp.callback_query(lambda c: c.data in ("faq_yes", "faq_no"))
async def faq_callback_handler(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    data = callback.data
    if data == "faq_yes":
        await bot.send_message(user_id, QUESTION_PROMPT)
        ensure_pending_entry(user_id)
        info = pending_questions[user_id]
        old_task = info.get("task")
        if old_task and not old_task.done():
            old_task.cancel()
        task = asyncio.create_task(start_question_timer(user_id, timeout_seconds=420))
        pending_questions[user_id] = {"answered": False, "task": task}
        await callback.answer()
    else:  # faq_no
        cancel_pending_task(user_id)
        await bot.send_message(user_id, "Хорошо. Возвращаемся в главное меню.", reply_markup=main_menu)
        await callback.answer()

@dp.message(lambda m: m.text == "Смотреть новую коллекцию")
async def open_catalog(message: types.Message):
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Открыть каталог", web_app=WebAppInfo(url="https://moveli.ru"))],[KeyboardButton(text="Назад")]], resize_keyboard=True)
    await message.answer("Каталог:", reply_markup=kb)

@dp.message(lambda m: m.text == "Подарочный сертификат")
async def gift_card(message: types.Message):
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Открыть сертификат", web_app=WebAppInfo(url="https://moveli.getprime.cards"))],[KeyboardButton(text="Назад")]], resize_keyboard=True)
    await message.answer("Подарочный сертификат:", reply_markup=kb)

@dp.message(lambda m: m.text == "Оформить заказ 🛒")
async def order(message: types.Message):
    # Уведомляем владельца о намерении оформить заказ
    msg = await bot.send_message(OWNER_ID, f"🛒 Клиент нажал оформить заказ\nID: {message.from_user.id}")
    questions[msg.message_id] = message.from_user.id

    # Показываем клавиатуру только с кнопкой "Назад"
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Назад")]
        ],
        resize_keyboard=True
    )
    await message.answer("Сейчас подключиться менеджер:", reply_markup=kb)

@dp.message(lambda m: m.text == "История покупок")
async def history(message: types.Message):
    cursor.execute("SELECT name FROM users WHERE user_id=?", (message.from_user.id,))
    row = cursor.fetchone()
    name = row[0] if row else "Клиент"
    msg = f"""{name}

История покупок — 0
"""
    await message.answer(msg)

@dp.message(lambda m: m.text == "Назад")
async def back(message: types.Message):
    # При возврате в меню отменяем ожидание, если оно было
    cancel_pending_task(message.from_user.id)
    await message.answer("Главное меню", reply_markup=main_menu)

@dp.message(lambda m: m.text == "Печенье с предсказанием 🥠")
async def fortune_cookie(message: types.Message):
    files = [f for f in os.listdir("fortune") if f.endswith((".png", ".jpg", ".jpeg"))]
    if not files:
        await message.answer("Файлы предсказаний не найдены.")
        return
    img = random.choice(files)
    await message.answer_photo(FSInputFile(f"fortune/{img}"), caption="🥠 Ваше предсказание")

@dp.message(lambda m: m.text == "Мои бонусы")
async def my_bonus(message: types.Message):
    balance = get_bonus(message.from_user.id)
    last = get_last_bonus(message.from_user.id)
    msg = f"""
На вашем счету {balance} бонусов

Последнее начисление: {last}
"""
    await message.answer(msg)

@dp.message(lambda m: m.reply_to_message and m.from_user.id == OWNER_ID)
async def admin_reply(message: types.Message):
    reply_id = message.reply_to_message.message_id
    if reply_id not in questions:
        return
    user_id = questions[reply_id]
    await bot.send_message(user_id, f"💬 Ответ менеджера:\n\n{message.text}")

# ---------------- АДМИН-КОМАНДЫ ----------------
def parse_args_from_message_text(text: str):
    parts = text.strip().split()
    if not parts:
        return []
    if parts[0].startswith('/'):
        return parts[1:]
    return parts

# ВАЖНОЕ ИЗМЕНЕНИЕ:
# По просьбе пользователя команда /add_bonus теперь выполняет списание (вызов spend_bonus).
# Команда /spend_bonus остаётся для явного списания (и тоже вызывает spend_bonus).
# Если нужно вернуть стандартное поведение, поменяйте вызов на add_bonus.
@dp.message(Command("add_bonus"))
@dp.message(Command("addbonus"))
async def admin_add_bonus(message: types.Message):
    """
    Теперь /add_bonus будет списывать указанную сумму с баланса пользователя.
    Формат: /add_bonus <user_id> <amount> [reason]
    """
    if message.from_user.id != OWNER_ID:
        await message.reply("У вас нет прав для выполнения этой команды.")
        return
    args = parse_args_from_message_text(message.text)
    if len(args) < 2:
        await message.reply("Использование: /add_bonus <user_id> <amount> [reason]\n(В этой сборке команда выполняет списание.)")
        return
    try:
        target_id = int(args[0])
        amount = int(args[1])
        reason = args[2] if len(args) >= 3 else "admin_spend_via_add"
        try:
            new_bal = spend_bonus(target_id, amount, admin_id=message.from_user.id, reason=reason)
        except ValueError as ve:
            await message.reply(f"Ошибка: {ve}")
            return
        except Exception as ex:
            traceback.print_exc()
            await message.reply(f"Произошла ошибка при списании бонусов: {ex}")
            return
        try:
            await bot.send_message(target_id, f"➖ С вашего счета списано {amount} бонусов.\n\nТекущий баланс: {new_bal}")
        except Exception:
            pass
        await message.reply(f"Команда /add_bonus выполнила списание. Новый баланс пользователя {target_id}: {new_bal}")
    except ValueError as e:
        await message.reply(f"Ошибка: {e}")
    except Exception as e:
        traceback.print_exc()
        await message.reply(f"Произошла ошибка при обработке команды: {e}")

# Обычная команда списания (оставлена для совместимости)
@dp.message(Command("spend_bonus"))
@dp.message(Command("spendbonus"))
async def admin_spend_bonus(message: types.Message):
    if message.from_user.id != OWNER_ID:
        await message.reply("У вас нет прав для выполнения этой команды.")
        return
    args = parse_args_from_message_text(message.text)
    if len(args) < 2:
        await message.reply("Использование: /spend_bonus <user_id> <amount> [reason]")
        return
    try:
        target_id = int(args[0])
        amount = int(args[1])
        reason = args[2] if len(args) >= 3 else "admin_spend"
        try:
            new_bal = spend_bonus(target_id, amount, admin_id=message.from_user.id, reason=reason)
        except ValueError as ve:
            await message.reply(f"Ошибка: {ve}")
            return
        except Exception as ex:
            traceback.print_exc()
            await message.reply(f"Произошла ошибка при списании бонусов: {ex}")
            return
        try:
            await bot.send_message(target_id, f"➖ С вашего счета списано {amount} бонусов.\n\nТекущий баланс: {new_bal}")
        except Exception:
            pass
        await message.reply(f"Бонусы списаны. Новый баланс пользователя {target_id}: {new_bal}")
    except ValueError as e:
        await message.reply(f"Ошибка: {e}")
    except Exception as e:
        traceback.print_exc()
        await message.reply(f"Произошла ошибка при обработке команды: {e}")

@dp.message(Command("bonus_history"))
async def cmd_bonus_history(message: types.Message):
    if message.from_user.id != OWNER_ID:
        await message.reply("У вас нет прав для выполнения этой команды.")
        return
    args = parse_args_from_message_text(message.text)
    try:
        target_id = int(args[0]) if len(args) >= 1 else message.from_user.id
    except Exception:
        await message.reply("Использование: /bonus_history [user_id]")
        return
    rows = get_bonus_history(target_id, limit=50)
    if not rows:
        await message.reply("Транзакций не найдено.")
        return
    lines = []
    for change, reason, admin_id, created_at in rows:
        sign = "+" if change > 0 else ""
        admin_part = f" by {admin_id}" if admin_id else ""
        lines.append(f"{created_at}: {sign}{change} ({reason}){admin_part}")
    text = "История бонусов:\n\n" + "\n".join(lines)
    await message.reply(text)

# Отладочная команда: показать баланс и последние транзакции (только для владельца)
@dp.message(Command("debug_balance"))
async def cmd_debug_balance(message: types.Message):
    if message.from_user.id != OWNER_ID:
        await message.reply("У вас нет прав.")
        return
    args = parse_args_from_message_text(message.text)
    try:
        target_id = int(args[0]) if len(args) >= 1 else message.from_user.id
    except Exception:
        await message.reply("Использование: /debug_balance [user_id]")
        return
    try:
        bal = get_bonus(target_id)
        txs = get_bonus_history(target_id, limit=10)
        await message.reply(f"Баланс {target_id}: {bal}\nПоследние транзакции: {len(txs)}")
    except Exception:
        traceback.print_exc()
        await message.reply("Ошибка при получении данных из БД. Смотрите логи сервера.")

# ---------------- ПЕРЕСЫЛКА ВОПРОСА (catch-all в конце) ----------------
@dp.message()
async def forward_question(message: types.Message):
    text = (message.text or "").strip()
    ignore = {
        "ДА","НЕТ","Печенье с предсказанием 🥠","Я хочу задать вопрос","Смотреть новую коллекцию",
        "Мои бонусы","История покупок","Подарочный сертификат","Оформить заказ 🛒",
        "Зарегистрироваться и получить бонус","Назад"
    }
    if not text or text in ignore:
        return

    user_id = message.from_user.id

    # Если пользователь был в ожидании — считаем, что он отвечает
    info = pending_questions.get(user_id)
    if info:
        info["answered"] = True

        try:
            msg = await bot.send_message(OWNER_ID, f"❓ Новый вопрос\n\nID клиента: {user_id}\n\n{text}")
            questions[msg.message_id] = user_id
        except Exception:
            traceback.print_exc()
            await message.answer("❤️")
            return

        await message.answer("Ваш вопрос отправлен менеджеру. Ожидайте ответ.")
        return

    # Если не было ожидания — обычная логика: пересылаем владельцу и сохраняем mapping
    try:
        msg = await bot.send_message(OWNER_ID, f"❓ Новый вопрос\n\nID клиента: {user_id}\n\n{text}")
        questions[msg.message_id] = user_id
    except Exception:
        traceback.print_exc()
        await message.answer("Не удалось отправить вопрос менеджеру. Попробуйте позже.")
        return
    await message.answer("Ваш вопрос отправлен менеджеру. Ожидайте ответ.")

# ---------------- ЗАПУСК ----------------
async def main():
    print("Bot starting...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped by user")
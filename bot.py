import asyncio
import os
import aiosqlite
import pandas as pd
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()]

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

DB_NAME = "homework.db"
EXCEL_PATH = "Ответы.xlsx"   # положи файл рядом с bot.py

# ==================== FSM ====================
class CheckAnswer(StatesGroup):
    choosing_task = State()
    choosing_proto = State()
    waiting_answer = State()

# ==================== База данных ====================
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                number TEXT PRIMARY KEY,
                answer TEXT NOT NULL
            )
        """)
        await db.commit()

async def load_from_excel():
    """Загружает только задания 1–5 из Excel"""
    try:
        df = pd.read_excel(EXCEL_PATH, header=None)
    except Exception as e:
        print(f"Ошибка чтения Excel: {e}")
        return

    # Маппинг колонок (только первые 5 заданий)
    # Колонка 1 = №1, 2 = №2, 3 = №3, 4 = №4, 5 = №5
    col_map = {
        1: "1",
        2: "2",
        3: "3",
        4: "4",
        5: "5",
    }

    async with aiosqlite.connect(DB_NAME) as db:
        # Очищаем старые данные по этим заданиям
        for n in col_map.values():
            await db.execute("DELETE FROM tasks WHERE number LIKE ?", (f"{n}_%",))

        for row_idx in range(1, 9):  # строки #1 – #8
            proto = str(row_idx)
            for col, task_num in col_map.items():
                value = df.iloc[row_idx, col]
                if pd.isna(value):
                    continue
                answer = str(value).strip()
                key = f"{task_num}_{proto}"
                await db.execute(
                    "INSERT OR REPLACE INTO tasks (number, answer) VALUES (?, ?)",
                    (key, answer)
                )
        await db.commit()
    print("Ответы из Excel загружены (задания 1–5)")

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

# ==================== Клавиатуры ====================
def tasks_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="1", callback_data="task_1"),
            InlineKeyboardButton(text="2", callback_data="task_2"),
            InlineKeyboardButton(text="3", callback_data="task_3"),
            InlineKeyboardButton(text="4", callback_data="task_4"),
            InlineKeyboardButton(text="5", callback_data="task_5"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def proto_keyboard(task: str) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="#1", callback_data=f"proto_{task}_1"),
            InlineKeyboardButton(text="#2", callback_data=f"proto_{task}_2"),
            InlineKeyboardButton(text="#3", callback_data=f"proto_{task}_3"),
            InlineKeyboardButton(text="#4", callback_data=f"proto_{task}_4"),
        ],
        [
            InlineKeyboardButton(text="#5", callback_data=f"proto_{task}_5"),
            InlineKeyboardButton(text="#6", callback_data=f"proto_{task}_6"),
            InlineKeyboardButton(text="#7", callback_data=f"proto_{task}_7"),
            InlineKeyboardButton(text="#8", callback_data=f"proto_{task}_8"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_tasks"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def after_check_keyboard(task: str, proto: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔄 Попробовать ещё раз", callback_data=f"proto_{task}_{proto}"),
            InlineKeyboardButton(text="📋 Другое задание", callback_data="start_check")
        ],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="cancel")]
    ])

# ==================== Хендлеры ====================
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    text = (
        "Привет! Я бот для проверки ответов ЕГЭ по информатике.\n\n"
        "Сейчас доступны задания <b>1–5</b>.\n\n"
        "Нажми кнопку ниже, чтобы начать проверку:"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Проверить ответ", callback_data="start_check")]
    ])
    await message.answer(text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data == "start_check")
async def start_check(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CheckAnswer.choosing_task)
    await callback.message.edit_text(
        "Выбери номер задания:",
        reply_markup=tasks_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "cancel")
async def cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "Главное меню.\nНажми /start чтобы начать заново."
    )
    await callback.answer()

@dp.callback_query(F.data == "back_to_tasks")
async def back_to_tasks(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CheckAnswer.choosing_task)
    await callback.message.edit_text(
        "Выбери номер задания:",
        reply_markup=tasks_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("task_"))
async def choose_task(callback: CallbackQuery, state: FSMContext):
    task = callback.data.split("_")[1]
    await state.update_data(task=task)
    await state.set_state(CheckAnswer.choosing_proto)
    await callback.message.edit_text(
        f"Задание <b>{task}</b>\nВыбери номер прототипа:",
        reply_markup=proto_keyboard(task),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("proto_"))
async def choose_proto(callback: CallbackQuery, state: FSMContext):
    _, task, proto = callback.data.split("_")
    key = f"{task}_{proto}"

    # Проверяем, есть ли такое задание в базе
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT answer FROM tasks WHERE number = ?", (key,)) as cursor:
            row = await cursor.fetchone()

    if not row:
        await callback.answer("Для этого прототипа ответа пока нет", show_alert=True)
        return

    await state.update_data(task=task, proto=proto, key=key)
    await state.set_state(CheckAnswer.waiting_answer)

    await callback.message.edit_text(
        f"Ты выбрал задание <b>{key}</b>\n\n"
        f"Напиши свой ответ:",
        parse_mode="HTML"
    )
    await callback.answer()

@dp.message(CheckAnswer.waiting_answer)
async def process_answer(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data["key"]
    task = data["task"]
    proto = data["proto"]
    user_answer = message.text.strip()

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT answer FROM tasks WHERE number = ?", (key,)) as cursor:
            row = await cursor.fetchone()

    if not row:
        await message.answer("Ошибка: задание не найдено.")
        await state.clear()
        return

    correct = str(row[0]).strip()

    # Сравнение без учёта регистра и пробелов
    is_correct = user_answer.lower().replace(" ", "") == correct.lower().replace(" ", "")

    if is_correct:
        text = f"✅ <b>Верно!</b>\n\nЗадание {key}"
    else:
        text = f"❌ <b>Неверно</b>\n\nЗадание {key}\nПопробуй ещё раз или выбери другое."

    await message.answer(
        text,
        reply_markup=after_check_keyboard(task, proto),
        parse_mode="HTML"
    )
    await state.clear()

# ==================== Админ-команды ====================
@dp.message(Command("add"))
async def cmd_add(message: Message, command: CommandObject):
    if not is_admin(message.from_user.id):
        return await message.answer("Только для администратора.")

    if not command.args:
        return await message.answer("Формат: /add 3_2 4500")

    parts = command.args.split(maxsplit=1)
    if len(parts) < 2:
        return await message.answer("Нужно указать номер и ответ.\nПример: /add 3_2 4500")

    number, answer = parts[0].strip(), parts[1].strip()

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT OR REPLACE INTO tasks (number, answer) VALUES (?, ?)",
            (number, answer)
        )
        await db.commit()

    await message.answer(f"✅ Сохранено: <b>{number}</b> → <code>{answer}</code>", parse_mode="HTML")

@dp.message(Command("del"))
async def cmd_del(message: Message, command: CommandObject):
    if not is_admin(message.from_user.id):
        return await message.answer("Только для администратора.")

    if not command.args:
        return await message.answer("Формат: /del 3_2")

    number = command.args.strip()
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("DELETE FROM tasks WHERE number = ?", (number,))
        await db.commit()
        if cursor.rowcount:
            await message.answer(f"Удалено: {number}")
        else:
            await message.answer("Такого задания нет.")

@dp.message(Command("list"))
async def cmd_list(message: Message):
    if not is_admin(message.from_user.id):
        return await message.answer("Только для администратора.")

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT number, answer FROM tasks ORDER BY number") as cursor:
            rows = await cursor.fetchall()

    if not rows:
        return await message.answer("База пуста.")

    text = "📋 Задания в базе:\n\n"
    for num, ans in rows:
        text += f"<b>{num}</b> → <code>{ans}</code>\n"

    # Разбиваем длинные сообщения
    for i in range(0, len(text), 4000):
        await message.answer(text[i:i+4000], parse_mode="HTML")

@dp.message(Command("reload"))
async def cmd_reload(message: Message):
    if not is_admin(message.from_user.id):
        return
    await load_from_excel()
    await message.answer("Ответы из Excel перезагружены.")

# ==================== Запуск ====================
async def main():
    await init_db()
    await load_from_excel()
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
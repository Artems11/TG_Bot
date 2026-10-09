import asyncio
import os
import aiosqlite
import pandas as pd
import aiohttp
from io import StringIO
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

# Ссылка на Google Таблицу (export CSV)
GOOGLE_SHEET_CSV = "https://docs.google.com/spreadsheets/d/1bHSLD_Ru9HIVtlKMBADj8DlMXyz_MdBs37nC_KlHJcE/export?format=csv&gid=0"

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

DB_NAME = "homework.db"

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

async def load_from_google():
    """Загружает все ответы из Google Таблицы"""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(GOOGLE_SHEET_CSV) as resp:
                if resp.status != 200:
                    print(f"Ошибка загрузки таблицы: {resp.status}")
                    return False
                text = await resp.text()

        df = pd.read_csv(StringIO(text), header=None)

        # Маппинг колонок
        # 0 - прототип (#1, #2...), дальше задания
        col_map = {}
        for col_idx in range(1, df.shape[1]):
            header = str(df.iloc[0, col_idx]).strip()
            if header.startswith("№"):
                # Чистим название
                name = header.replace("№", "").strip()
                if "графика" in name.lower():
                    key = "7g"
                elif "звук" in name.lower():
                    key = "7s"
                elif "отрезки" in name.lower():
                    key = "15o"
                else:
                    key = name.split()[0]  # просто номер
                col_map[col_idx] = key

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("DELETE FROM tasks")  # очищаем старые

            for row_idx in range(1, df.shape[0]):
                proto = str(df.iloc[row_idx, 0]).replace("#", "").strip()
                if not proto.isdigit():
                    continue

                for col_idx, task_key in col_map.items():
                    value = df.iloc[row_idx, col_idx]
                    if pd.isna(value) or str(value).strip() == "":
                        continue
                    answer = str(value).strip()
                    number = f"{task_key}_{proto}"
                    await db.execute(
                        "INSERT OR REPLACE INTO tasks (number, answer) VALUES (?, ?)",
                        (number, answer)
                    )
            await db.commit()

        print("Ответы из Google Таблицы успешно загружены")
        return True
    except Exception as e:
        print(f"Ошибка при загрузке Google Таблицы: {e}")
        return False

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

# ==================== Клавиатуры ====================
def tasks_keyboard() -> InlineKeyboardMarkup:
    # Основные задания + варианты
    buttons = [
        [
            InlineKeyboardButton(text="1", callback_data="task_1"),
            InlineKeyboardButton(text="2", callback_data="task_2"),
            InlineKeyboardButton(text="3", callback_data="task_3"),
            InlineKeyboardButton(text="4", callback_data="task_4"),
            InlineKeyboardButton(text="5", callback_data="task_5"),
            InlineKeyboardButton(text="6", callback_data="task_6"),
        ],
        [
            InlineKeyboardButton(text="7g", callback_data="task_7g"),
            InlineKeyboardButton(text="7s", callback_data="task_7s"),
            InlineKeyboardButton(text="8", callback_data="task_8"),
            InlineKeyboardButton(text="9", callback_data="task_9"),
            InlineKeyboardButton(text="10", callback_data="task_10"),
            InlineKeyboardButton(text="11", callback_data="task_11"),
        ],
        [
            InlineKeyboardButton(text="12", callback_data="task_12"),
            InlineKeyboardButton(text="13", callback_data="task_13"),
            InlineKeyboardButton(text="14", callback_data="task_14"),
            InlineKeyboardButton(text="15", callback_data="task_15"),
            InlineKeyboardButton(text="15o", callback_data="task_15o"),
            InlineKeyboardButton(text="16", callback_data="task_16"),
        ],
        [
            InlineKeyboardButton(text="17", callback_data="task_17"),
            InlineKeyboardButton(text="18", callback_data="task_18"),
            InlineKeyboardButton(text="19", callback_data="task_19"),
            InlineKeyboardButton(text="20", callback_data="task_20"),
            InlineKeyboardButton(text="21", callback_data="task_21"),
            InlineKeyboardButton(text="22", callback_data="task_22"),
        ],
        [
            InlineKeyboardButton(text="23", callback_data="task_23"),
            InlineKeyboardButton(text="24", callback_data="task_24"),
            InlineKeyboardButton(text="25", callback_data="task_25"),
            InlineKeyboardButton(text="26", callback_data="task_26"),
            InlineKeyboardButton(text="27", callback_data="task_27"),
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

def result_keyboard(task: str, proto: str, is_correct: bool) -> InlineKeyboardMarkup:
    color_text = "✅ Верно" if is_correct else "❌ Неверно"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=color_text, callback_data="ignore")],
        [
            InlineKeyboardButton(text="🔄 Ещё раз", callback_data=f"proto_{task}_{proto}"),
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
        "Нажми кнопку ниже, чтобы начать проверку:"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Проверить ответ", callback_data="start_check")]
    ])
    await message.answer(text, reply_markup=kb)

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
    await callback.message.edit_text("Главное меню.\nНажми /start чтобы начать заново.")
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
    parts = callback.data.split("_")
    task = parts[1]
    proto = parts[2]
    key = f"{task}_{proto}"

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT answer FROM tasks WHERE number = ?", (key,)) as cursor:
            row = await cursor.fetchone()

    if not row:
        await callback.answer("Для этого прототипа ответа пока нет", show_alert=True)
        return

    await state.update_data(task=task, proto=proto, key=key)
    await state.set_state(CheckAnswer.waiting_answer)

    await callback.message.edit_text(
        f"Ты выбрал задание <b>{key}</b>\n\nНапиши свой ответ:",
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
    is_correct = user_answer.lower().replace(" ", "") == correct.lower().replace(" ", "")

    if is_correct:
        text = f"✅ <b>Верно!</b>\n\nЗадание <code>{key}</code>"
    else:
        text = f"❌ <b>Неверно</b>\n\nЗадание <code>{key}</code>"

    await message.answer(
        text,
        reply_markup=result_keyboard(task, proto, is_correct),
        parse_mode="HTML"
    )
    await state.clear()

@dp.callback_query(F.data == "ignore")
async def ignore_callback(callback: CallbackQuery):
    await callback.answer()

# ==================== Админ ====================
@dp.message(Command("reload"))
async def cmd_reload(message: Message):
    if not is_admin(message.from_user.id):
        return
    success = await load_from_google()
    if success:
        await message.answer("✅ Ответы из Google Таблицы обновлены")
    else:
        await message.answer("❌ Не удалось загрузить таблицу")

@dp.message(Command("list"))
async def cmd_list(message: Message):
    if not is_admin(message.from_user.id):
        return
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT number, answer FROM tasks ORDER BY number") as cursor:
            rows = await cursor.fetchall()
    if not rows:
        return await message.answer("База пуста")
    text = "📋 Задания в базе:\n\n"
    for num, ans in rows:
        text += f"<b>{num}</b> → <code>{ans}</code>\n"
    for i in range(0, len(text), 4000):
        await message.answer(text[i:i+4000], parse_mode="HTML")

# ==================== Запуск ====================
async def main():
    await init_db()
    await load_from_google()
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

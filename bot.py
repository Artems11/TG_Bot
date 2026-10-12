import asyncio
import os
import aiosqlite
import pandas as pd
import aiohttp
from io import StringIO
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv
from datetime import datetime
from aiogram.types import BotCommand, BotCommandScopeDefault, BotCommandScopeChat
import os



load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()]
GOOGLE_SHEET_CSV = "https://docs.google.com/spreadsheets/d/1bHSLD_Ru9HIVtlKMBADj8DlMXyz_MdBs37nC_KlHJcE/export?format=csv&gid=0"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
DB_NAME = os.path.join("data", "homework.db")

# Базовые номера заданий (как на клавиатуре)
BASE_TASKS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12",
              "13", "14", "15", "16", "17", "18", "19-21", "22", "23", "24", "25", "26", "27"]

# Какие реальные ключи входят в «логический» номер
TASK_KEYS = {
    "1": ["1"], "2": ["2"], "3": ["3"], "4": ["4"], "5": ["5"], "6": ["6"],
    "7": ["7g", "7s"],
    "8": ["8"], "9": ["9"], "10": ["10"], "11": ["11"], "12": ["12"],
    "13": ["13"], "14": ["14"],
    "15": ["15", "15o"],
    "16": ["16"], "17": ["17"], "18": ["18"],
    "19-21": ["19", "20", "21"],
    "22": ["22"], "23": ["23"], "24": ["24"], "25": ["25m", "25d"], "26": ["26"], "27": ["27"],
}


class CheckAnswer(StatesGroup):
    choosing_task = State()
    choosing_variant = State()  # для 7, 15, 19-21
    choosing_proto = State()
    waiting_answer = State()


async def init_db():
    os.makedirs("data", exist_ok=True)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                number TEXT PRIMARY KEY,
                answer TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS progress (
                user_id INTEGER,
                task_key TEXT,
                is_correct INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, task_key)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                updated_at TEXT
            )
        """)
        await db.commit()


async def load_from_google() -> bool:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(GOOGLE_SHEET_CSV) as resp:
                if resp.status != 200:
                    print(f"Ошибка загрузки: {resp.status}")
                    return False
                text = await resp.text()

        df = pd.read_csv(StringIO(text), header=None)
        col_map = {}
        for col_idx in range(1, df.shape[1]):
            header = str(df.iloc[0, col_idx]).strip()
            if not header.startswith("№"):
                continue
            name = header.replace("№", "").strip().lower()
            if "графика" in name:
                key = "7g"
            elif "звук" in name:
                key = "7s"
            elif "отрезки" in name:
                key = "15o"
            elif "делител" in name:  # № 25 (делители)
                key = "25d"
            elif "маск" in name:  # № 25 (маски)
                key = "25m"
            else:
                key = name.split()[0]
            col_map[col_idx] = key

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("DELETE FROM tasks")
            for row_idx in range(1, df.shape[0]):
                proto = str(df.iloc[row_idx, 0]).replace("#", "").strip()
                if not proto.isdigit():
                    continue
                for col_idx, task_key in col_map.items():
                    value = df.iloc[row_idx, col_idx]
                    if pd.isna(value) or str(value).strip() == "":
                        continue
                    number = f"{task_key}_{proto}"
                    await db.execute(
                        "INSERT OR REPLACE INTO tasks (number, answer) VALUES (?, ?)",
                        (number, str(value).strip())
                    )
            await db.commit()
        print("Ответы из Google Таблицы загружены")
        return True
    except Exception as e:
        print(f"Ошибка Google Таблицы: {e}")
        return False


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


async def get_solved(user_id: int) -> set[str]:
    correct, _ = await get_progress_maps(user_id)
    return correct


async def get_progress_maps(user_id: int) -> tuple[set[str], set[str]]:
    """Возвращает (решённые верно, пробовали с ошибкой)"""
    correct, wrong = set(), set()
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
                "SELECT task_key, is_correct FROM progress WHERE user_id = ?",
                (user_id,)
        ) as cur:
            async for key, ok in cur:
                if ok:
                    correct.add(key)
                else:
                    wrong.add(key)
    return correct, wrong


async def mark_progress(user_id: int, task_key: str, is_correct: bool):
    async with aiosqlite.connect(DB_NAME) as db:
        if is_correct:
            # верный ответ всегда перекрывает предыдущий
            await db.execute(
                """
                INSERT INTO progress (user_id, task_key, is_correct)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, task_key) DO UPDATE SET is_correct = 1
                """,
                (user_id, task_key)
            )
        else:
            # ошибку пишем только если ещё не решено верно
            await db.execute(
                """
                INSERT INTO progress (user_id, task_key, is_correct)
                VALUES (?, ?, 0)
                ON CONFLICT(user_id, task_key) DO UPDATE SET
                    is_correct = CASE WHEN progress.is_correct = 1 THEN 1 ELSE 0 END
                """,
                (user_id, task_key)
            )
        await db.commit()


async def is_base_completed(user_id: int, base: str) -> bool:
    """True, только если есть хотя бы 1 прототип и ВСЕ существующие решены верно."""
    keys = TASK_KEYS.get(base, [base])
    solved = await get_solved(user_id)

    any_exists = False
    async with aiosqlite.connect(DB_NAME) as db:
        for key in keys:
            async with db.execute(
                    "SELECT number FROM tasks WHERE number LIKE ?",
                    (f"{key}_%",)
            ) as cur:
                existing = [r[0] for r in await cur.fetchall()]
            if not existing:
                continue
            any_exists = True
            if not all(n in solved for n in existing):
                return False
    return any_exists


async def next_proto(user_id: int, task_key: str, current_proto: str) -> str | None:
    """Строго следующий прототип по номеру: 5 → 6 → 7 ..."""
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
                "SELECT number FROM tasks WHERE number LIKE ?",
                (f"{task_key}_%",)
        ) as cur:
            rows = await cur.fetchall()

    if not rows:
        return None

    protos = sorted({int(n[0].split("_")[1]) for n in rows})
    try:
        cur = int(current_proto)
        for p in protos:
            if p > cur:
                return str(p)
    except ValueError:
        pass
    return None


# ==================== Клавиатуры ====================
async def main_menu_kb(user_id: int) -> InlineKeyboardMarkup:
    rows = []
    row = []
    for i, base in enumerate(BASE_TASKS):
        done = await is_base_completed(user_id, base)
        btn = InlineKeyboardButton(
            text=base,
            callback_data=f"base_{base}",
            style="success" if done else None
        )
        row.append(btn)
        if len(row) == 6 or i == len(BASE_TASKS) - 1:
            rows.append(row)
            row = []
    rows.append([InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def variant_kb_7() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="7 (графика)", callback_data="task_7g"),
            InlineKeyboardButton(text="7 (звук)", callback_data="task_7s"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="start_check"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ]
    ])


def variant_kb_15() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="15", callback_data="task_15"),
            InlineKeyboardButton(text="15 (отрезки)", callback_data="task_15o"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="start_check"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ]
    ])


def variant_kb_1921() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="19", callback_data="task_19"),
            InlineKeyboardButton(text="20", callback_data="task_20"),
            InlineKeyboardButton(text="21", callback_data="task_21"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="start_check"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ]
    ])


def variant_kb_25() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="25 (делители)", callback_data="task_25d"),
            InlineKeyboardButton(text="25 (маски)", callback_data="task_25m"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="start_check"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ]
    ])


async def proto_kb(user_id: int, task_key: str) -> InlineKeyboardMarkup:
    correct, wrong = await get_progress_maps(user_id)
    buttons = []
    row = []

    async with aiosqlite.connect(DB_NAME) as db:
        for p in range(1, 9):
            key = f"{task_key}_{p}"
            async with db.execute("SELECT 1 FROM tasks WHERE number = ?", (key,)) as cur:
                if not await cur.fetchone():
                    continue

            style = None
            if key in correct:
                style = "success"
            elif key in wrong:
                style = "danger"

            row.append(InlineKeyboardButton(
                text=f"#{p}",
                callback_data=f"proto_{task_key}_{p}",
                style=style
            ))
            if len(row) == 4:
                buttons.append(row)
                row = []

    if row:
        buttons.append(row)

    buttons.append([
        InlineKeyboardButton(text="⬅️ К заданиям", callback_data="start_check"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def after_correct_kb(task_key: str, next_p: str | None) -> InlineKeyboardMarkup:
    rows = []
    if next_p:
        rows.append([InlineKeyboardButton(
            text=f"➡️ Следующий #{next_p}",
            callback_data=f"proto_{task_key}_{next_p}",
            style="success"
        )])
    rows.append([
        InlineKeyboardButton(text="📋 К прототипам", callback_data=f"task_{task_key}"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def after_wrong_kb(task_key: str, proto: str, next_p: str | None) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text="🔄 Ещё раз",
            callback_data=f"proto_{task_key}_{proto}",
            style="danger"
        )]
    ]
    if next_p:
        rows.append([InlineKeyboardButton(
            text=f"➡️ Следующий #{next_p}",
            callback_data=f"proto_{task_key}_{next_p}"
        )])
    rows.append([
        InlineKeyboardButton(text="📋 К прототипам", callback_data=f"task_{task_key}"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ==================== Хендлеры ====================
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Привет! Бот для проверки ответов ЕГЭ по информатике.\n\n"
        "Выбери задание:",
        reply_markup=await main_menu_kb(message.from_user.id)
    )
    await save_user(message.from_user)


@dp.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "Главное меню. Выбери задание:",
        reply_markup=await main_menu_kb(callback.from_user.id)
    )
    await callback.answer()


@dp.callback_query(F.data == "start_check")
async def start_check(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CheckAnswer.choosing_task)
    await callback.message.edit_text(
        "Выбери номер задания:",
        reply_markup=await main_menu_kb(callback.from_user.id)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("base_"))
async def choose_base(callback: CallbackQuery, state: FSMContext):
    base = callback.data.split("_", 1)[1]

    if base == "7":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text("Задание 7 — выбери вариант:", reply_markup=variant_kb_7())
    elif base == "15":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text("Задание 15 — выбери вариант:", reply_markup=variant_kb_15())
    elif base == "19-21":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text("Задания 19–21 — выбери номер:", reply_markup=variant_kb_1921())
    elif base == "25":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text(
            "Задание 25 — выбери вариант:",
            reply_markup=variant_kb_25()
        )
    else:
        await state.update_data(task=base)
        await state.set_state(CheckAnswer.choosing_proto)
        await callback.message.edit_text(
            f"Задание <b>{base}</b>\nВыбери прототип:",
            reply_markup=await proto_kb(callback.from_user.id, base),
            parse_mode="HTML"
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("task_"))
async def choose_task_variant(callback: CallbackQuery, state: FSMContext):
    task = callback.data.split("_", 1)[1]  # 7g / 7s / 15 / 15o / 19 / 20 / 21
    await state.update_data(task=task)
    await state.set_state(CheckAnswer.choosing_proto)
    await callback.message.edit_text(
        f"Задание <b>{task}</b>\nВыбери прототип:",
        reply_markup=await proto_kb(callback.from_user.id, task),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("proto_"))
async def choose_proto(callback: CallbackQuery, state: FSMContext):
    _, task, proto = callback.data.split("_")
    key = f"{task}_{proto}"

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT answer FROM tasks WHERE number = ?", (key,)) as cur:
            row = await cur.fetchone()

    if not row:
        await callback.answer("Для этого прототипа ответа нет", show_alert=True)
        return

    await state.update_data(task=task, proto=proto, key=key)
    await state.set_state(CheckAnswer.waiting_answer)
    await callback.message.edit_text(
        f"Задание <b>{key}</b>\n\nНапиши свой ответ:",
        parse_mode="HTML"
    )
    await callback.answer()


@dp.message(CheckAnswer.waiting_answer)
async def process_answer(message: Message, state: FSMContext):
    await save_user(message.from_user)
    data = await state.get_data()
    key = data["key"]
    task = data["task"]
    proto = data["proto"]
    user_answer = message.text.strip()
    uid = message.from_user.id

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT answer FROM tasks WHERE number = ?", (key,)) as cur:
            row = await cur.fetchone()

    if not row:
        await message.answer("Ошибка: задание не найдено.")
        await state.clear()
        return

    correct_ans = str(row[0]).strip()
    is_correct = user_answer.lower().replace(" ", "") == correct_ans.lower().replace(" ", "")

    await mark_progress(uid, key, is_correct)
    nxt = await next_proto(uid, task, proto)

    if is_correct:
        text = f"✅ <b>Верно!</b>\nЗадание <code>{key}</code>"
        kb = after_correct_kb(task, nxt)
    else:
        text = f"❌ <b>Неверно</b>\nЗадание <code>{key}</code>"
        kb = after_wrong_kb(task, proto, nxt)

    await message.answer(text, reply_markup=kb, parse_mode="HTML")
    await state.clear()


@dp.message(Command("reload"))
async def cmd_reload(message: Message):
    if not is_admin(message.from_user.id):
        return
    ok = await load_from_google()
    await message.answer("✅ Таблица обновлена" if ok else "❌ Не удалось загрузить таблицу")


@dp.message(Command("list"))
async def cmd_list(message: Message):
    if not is_admin(message.from_user.id):
        return
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT number, answer FROM tasks ORDER BY number") as cur:
            rows = await cur.fetchall()
    if not rows:
        return await message.answer("База пуста")
    text = "📋 Задания:\n\n"
    for n, a in rows:
        text += f"<b>{n}</b> → <code>{a}</code>\n"
    for i in range(0, len(text), 4000):
        await message.answer(text[i:i + 4000], parse_mode="HTML")


async def save_user(user):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, username, full_name, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                full_name = excluded.full_name,
                updated_at = excluded.updated_at
            """,
            (
                user.id,
                user.username or "",
                (user.full_name or "").strip(),
                datetime.utcnow().isoformat(timespec="seconds")
            )
        )
        await db.commit()


@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    if not is_admin(message.from_user.id):
        return

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT u.user_id, u.username, u.full_name,
                   SUM(CASE WHEN p.is_correct = 1 THEN 1 ELSE 0 END) AS ok,
                   SUM(CASE WHEN p.is_correct = 0 THEN 1 ELSE 0 END) AS bad,
                   COUNT(p.task_key) AS total
            FROM users u
            LEFT JOIN progress p ON p.user_id = u.user_id
            GROUP BY u.user_id
            ORDER BY ok DESC, total DESC
        """) as cur:
            rows = await cur.fetchall()

    if not rows:
        return await message.answer("Пока никто не решал.")

    text = "📊 <b>Статистика учеников</b>\n\n"
    buttons = []

    for uid, username, full_name, ok, bad, total in rows:
        ok = ok or 0
        bad = bad or 0
        name = full_name or username or str(uid)
        nick = f"@{username}" if username else "—"
        text += f"• <b>{name}</b> ({nick})\n  ✅ {ok}  ❌ {bad}  всего попыток: {total}\n"
        buttons.append([InlineKeyboardButton(
            text=f"{name} ({ok}✅)",
            callback_data=f"admin_user_{uid}"
        )])

    buttons.append([InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")])
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")


@dp.message(Command("answers"))
async def cmd_answers(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "Выбери задание, чтобы посмотреть правильные ответы:",
        reply_markup=await answers_tasks_kb()
    )


async def answers_tasks_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, base in enumerate(BASE_TASKS):
        row.append(InlineKeyboardButton(text=base, callback_data=f"ans_base_{base}"))
        if len(row) == 6 or i == len(BASE_TASKS) - 1:
            rows.append(row)
            row = []
    rows.append([InlineKeyboardButton(text="🔐 Админка", callback_data="admin_panel", style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.startswith("ans_base_"))
async def admin_show_answers(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)

    base = callback.data.split("_", 2)[2]
    keys = TASK_KEYS.get(base, [base])

    lines = [f"📌 <b>Ответы: {base}</b>\n"]
    async with aiosqlite.connect(DB_NAME) as db:
        for key in keys:
            async with db.execute(
                    "SELECT number, answer FROM tasks WHERE number LIKE ? ORDER BY number",
                    (f"{key}_%",)
            ) as cur:
                rows = await cur.fetchall()
            if not rows:
                continue
            lines.append(f"\n<b>{key}</b>:")
            for num, ans in rows:
                lines.append(f"  <code>{num}</code> → <code>{ans}</code>")

    text = "\n".join(lines) if len(lines) > 1 else "Для этого задания ответов нет."

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ К списку", callback_data="admin_answers")],
        [InlineKeyboardButton(text="🔐 Админка", callback_data="admin_panel", style="primary")],
    ])

    # длинные сообщения режем
    if len(text) > 4000:
        await callback.message.edit_text(text[:4000], parse_mode="HTML")
        for i in range(4000, len(text), 4000):
            await callback.message.answer(text[i:i + 4000], parse_mode="HTML")
        await callback.message.answer("—", reply_markup=kb)
    else:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data == "admin_answers")
async def admin_answers_menu(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.message.edit_text(
        "Выбери задание, чтобы посмотреть правильные ответы:",
        reply_markup=await answers_tasks_kb()
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin_user_"))
async def admin_user_detail(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)

    uid = int(callback.data.split("_")[-1])

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
                "SELECT username, full_name FROM users WHERE user_id = ?", (uid,)
        ) as cur:
            u = await cur.fetchone()

        async with db.execute(
                """
                SELECT task_key, is_correct
                FROM progress
                WHERE user_id = ?
                ORDER BY task_key
                """,
                (uid,)
        ) as cur:
            rows = await cur.fetchall()

    if not u:
        return await callback.answer("Ученик не найден", show_alert=True)

    username, full_name = u
    name = full_name or username or str(uid)
    nick = f"@{username}" if username else "—"

    if not rows:
        text = f"👤 <b>{name}</b> ({nick})\n\nПока нет попыток."
    else:
        ok = [k for k, c in rows if c == 1]
        bad = [k for k, c in rows if c == 0]
        text = f"👤 <b>{name}</b> ({nick})\n\n"
        text += f"✅ Верно ({len(ok)}):\n"
        text += (", ".join(f"<code>{k}</code>" for k in ok) if ok else "—") + "\n\n"
        text += f"❌ Неверно / не засчитано ({len(bad)}):\n"
        text += (", ".join(f"<code>{k}</code>" for k in bad) if bad else "—")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ К списку", callback_data="admin_stats")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")],
    ])
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data == "admin_stats")
async def admin_stats_cb(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)

    # переиспользуем ту же логику, что и /stats
    class FakeMessage:
        def __init__(self, cb):
            self.from_user = cb.from_user
            self.answer = cb.message.answer
            self.edit = cb.message.edit_text

    # проще просто вызвать текст заново:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT u.user_id, u.username, u.full_name,
                   SUM(CASE WHEN p.is_correct = 1 THEN 1 ELSE 0 END) AS ok,
                   SUM(CASE WHEN p.is_correct = 0 THEN 1 ELSE 0 END) AS bad,
                   COUNT(p.task_key) AS total
            FROM users u
            LEFT JOIN progress p ON p.user_id = u.user_id
            GROUP BY u.user_id
            ORDER BY ok DESC, total DESC
        """) as cur:
            rows = await cur.fetchall()

    if not rows:
        await callback.message.edit_text("Пока никто не решал.")
        return await callback.answer()

    text = "📊 <b>Статистика учеников</b>\n\n"
    buttons = []
    for uid, username, full_name, ok, bad, total in rows:
        ok = ok or 0
        bad = bad or 0
        name = full_name or username or str(uid)
        nick = f"@{username}" if username else "—"
        text += f"• <b>{name}</b> ({nick})\n  ✅ {ok}  ❌ {bad}  всего: {total}\n"
        buttons.append([InlineKeyboardButton(
            text=f"{name} ({ok}✅)",
            callback_data=f"admin_user_{uid}"
        )])
    buttons.append([InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")])
    await callback.message.edit_text(
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data == "admin_panel")
async def admin_panel_cb(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.message.edit_text(
        "🔐 <b>Админ-панель</b>",
        reply_markup=admin_panel_kb(),
        parse_mode="HTML"
    )
    await callback.answer()


def admin_panel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика учеников", callback_data="admin_stats")],
        [InlineKeyboardButton(text="📝 Правильные ответы", callback_data="admin_answers")],
        [InlineKeyboardButton(text="🔄 Обновить ответы из таблицы", callback_data="admin_reload", style="primary")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")],
    ])


@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if not is_admin(message.from_user.id):
        return  # молча игнорируем учеников
    await message.answer(
        "🔐 <b>Админ-панель</b>\n\nВыбери действие:",
        reply_markup=admin_panel_kb(),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "admin_reload")
async def admin_reload(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)

    await callback.answer("Загружаю…")
    ok = await load_from_google()
    text = "✅ Ответы из Google Таблицы обновлены" if ok else "❌ Не удалось загрузить таблицу"
    await callback.message.edit_text(
        text,
        reply_markup=admin_panel_kb()
    )


@dp.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext):
    await state.clear()
    await save_user(message.from_user)
    await message.answer(
        "Выбери задание:",
        reply_markup=await main_menu_kb(message.from_user.id)
    )


async def setup_commands():
    # Команды для всех
    common = [
        BotCommand(command="start", description="Запуск / главное меню"),
        BotCommand(command="menu", description="Открыть меню заданий"),
    ]
    await bot.set_my_commands(common, scope=BotCommandScopeDefault())

    # Команды только для админов (в личке с ботом)
    admin_cmds = common + [
        BotCommand(command="admin", description="Админ-панель"),
        BotCommand(command="stats", description="Статистика учеников"),
        BotCommand(command="answers", description="Правильные ответы"),
        BotCommand(command="reload", description="Обновить ответы из таблицы"),
    ]
    for admin_id in ADMIN_IDS:
        try:
            await bot.set_my_commands(
                admin_cmds,
                scope=BotCommandScopeChat(chat_id=admin_id)
            )
        except Exception as e:
            print(f"Не удалось поставить команды для {admin_id}: {e}")


async def main():
    await init_db()
    await load_from_google()
    await setup_commands()
    print("Бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

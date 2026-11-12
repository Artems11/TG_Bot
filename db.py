# db.py
import os
import aiosqlite
import pandas as pd
import aiohttp
from io import StringIO
from datetime import datetime

from config import (
    DB_NAME,
    HW_SHEET_CSV,
    PROB_SHEET_CSV,
    ADMIN_IDS,
    TASK_KEYS,
)

CHAIN_1921 = ("19", "20", "21")


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


# ==================== Инициализация ====================

async def init_db():
    os.makedirs(os.path.dirname(DB_NAME) or "data", exist_ok=True)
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
                datetime.utcnow().isoformat(timespec="seconds"),
            ),
        )
        await db.commit()


# ==================== Прогресс ====================

async def get_progress_maps(user_id: int) -> tuple[set[str], set[str]]:
    """(верные ключи, ключи с ошибкой без засчёта)."""
    correct, wrong = set(), set()
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT task_key, is_correct FROM progress WHERE user_id = ?",
            (user_id,),
        ) as cur:
            async for key, ok in cur:
                (correct if ok else wrong).add(key)
    return correct, wrong


async def get_solved(user_id: int) -> set[str]:
    correct, _ = await get_progress_maps(user_id)
    return correct


async def mark_progress(user_id: int, task_key: str, is_correct: bool):
    async with aiosqlite.connect(DB_NAME) as db:
        if is_correct:
            await db.execute(
                """
                INSERT INTO progress (user_id, task_key, is_correct)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, task_key) DO UPDATE SET is_correct = 1
                """,
                (user_id, task_key),
            )
        else:
            await db.execute(
                """
                INSERT INTO progress (user_id, task_key, is_correct)
                VALUES (?, ?, 0)
                ON CONFLICT(user_id, task_key) DO UPDATE SET
                    is_correct = CASE WHEN progress.is_correct = 1 THEN 1 ELSE 0 END
                """,
                (user_id, task_key),
            )
        await db.commit()


async def is_base_completed(user_id: int, base: str) -> bool:
    """Все существующие прототипы логического номера решены верно."""
    keys = TASK_KEYS.get(base, [base])
    solved = await get_solved(user_id)
    any_exists = False
    async with aiosqlite.connect(DB_NAME) as db:
        for key in keys:
            async with db.execute(
                "SELECT number FROM tasks WHERE number LIKE ?",
                (f"{key}_%",),
            ) as cur:
                existing = [r[0] for r in await cur.fetchall()]
            if not existing:
                continue
            any_exists = True
            if not all(n in solved for n in existing):
                return False
    return any_exists


async def get_answer(number: str) -> str | None:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT answer FROM tasks WHERE number = ?", (number,)
        ) as cur:
            row = await cur.fetchone()
    return row[0] if row else None


# ==================== Следующее задание ====================

def next_task(task: str, proto: str) -> tuple[str, str] | None:
    """
    Следующая пара (task, proto) по правилам навигации.

    19–21:  19_1 → 20_1 → 21_1 → 19_2 → 20_2 → … → 21_8 → None
    остальные: 5_3 → 5_4 → … → None
    """
    try:
        p = int(proto)
    except ValueError:
        return None

    if task in CHAIN_1921:
        i = CHAIN_1921.index(task)
        if i < len(CHAIN_1921) - 1:
            return CHAIN_1921[i + 1], str(p)
        if p < 8:
            return "19", str(p + 1)
        return None

    if p < 8:
        return task, str(p + 1)
    return None


async def next_existing(task: str, proto: str) -> tuple[str, str] | None:
    """
    Следующее задание по цепочке, для которого есть ответ в БД.
    Пропускает «дыры», если какого-то прототипа нет в таблице.
    """
    cur_task, cur_proto = task, proto
    for _ in range(30):
        nxt = next_task(cur_task, cur_proto)
        if nxt is None:
            return None
        key = f"{nxt[0]}_{nxt[1]}"
        if await get_answer(key) is not None:
            return nxt
        cur_task, cur_proto = nxt
    return None


# старое имя на случай, если где-то ещё вызывается next_proto
async def next_proto(task_key: str, current_proto: str) -> str | None:
    """
    Для обычных номеров — только следующий прототип (строка "4").
    Для 19–21 лучше использовать next_existing (меняется и номер задания).
    """
    nxt = await next_existing(task_key, current_proto)
    if nxt is None:
        return None
    n_task, n_proto = nxt
    if n_task == task_key:
        return n_proto
    # смена задания (19→20) — возвращаем None здесь;
    # в хендлере домашки используй next_existing целиком
    return None


# ==================== Пробники: месяцы ====================

async def get_prob_months() -> list[str]:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT DISTINCT number FROM tasks WHERE number LIKE 'prob_%'"
        ) as cur:
            rows = await cur.fetchall()
    months = set()
    for (number,) in rows:
        parts = number.split("_")
        # prob_октябрь_1
        if len(parts) >= 3 and parts[0] == "prob":
            months.add(parts[1])
    return sorted(months)


# ==================== Загрузка Google Таблиц ====================

async def load_homework() -> bool:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(HW_SHEET_CSV) as resp:
                if resp.status != 200:
                    print(f"load_homework HTTP {resp.status}")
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
            elif "делител" in name:
                key = "25d"
            elif "маск" in name:
                key = "25m"
            else:
                key = name.split()[0]  # "1", "19", "20", "21", ...
            col_map[col_idx] = key

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("DELETE FROM tasks WHERE number NOT LIKE 'prob_%'")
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
                        (number, str(value).strip()),
                    )
            await db.commit()
        print("Домашка загружена")
        return True
    except Exception as e:
        print(f"load_homework: {e}")
        return False


async def load_probniki() -> bool:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(PROB_SHEET_CSV) as resp:
                if resp.status != 200:
                    print(f"load_probniki HTTP {resp.status}")
                    return False
                text = await resp.text()

        df = pd.read_csv(StringIO(text), header=None)

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("DELETE FROM tasks WHERE number LIKE 'prob_%'")
            for row_idx in range(1, df.shape[0]):
                month = str(df.iloc[row_idx, 0]).strip()
                if not month or month.lower() == "nan":
                    continue
                month_key = month.lower().replace(" ", "_")
                for col_idx in range(1, df.shape[1]):
                    header = str(df.iloc[0, col_idx]).strip()
                    num = header.replace("№", "").strip().split()[0]
                    if not num.isdigit():
                        continue
                    val = df.iloc[row_idx, col_idx]
                    if pd.isna(val) or str(val).strip() == "":
                        continue
                    key = f"prob_{month_key}_{num}"
                    await db.execute(
                        "INSERT OR REPLACE INTO tasks (number, answer) VALUES (?, ?)",
                        (key, str(val).strip()),
                    )
            await db.commit()
        print("Пробники загружены")
        return True
    except Exception as e:
        print(f"load_probniki: {e}")
        return False


async def load_all() -> bool:
    ok1 = await load_homework()
    ok2 = await load_probniki()
    return ok1 and ok2

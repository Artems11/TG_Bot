# handlers/admin.py
"""
Админ-панель: статистика, ответы, reload.
Нужны из db.py:
  is_admin, load_all, DB_NAME
  (DB_NAME можно и из config)
Нужны из config.py:
  BASE_TASKS, TASK_KEYS
"""

import aiosqlite
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from db import is_admin, load_all, DB_NAME
from config import BASE_TASKS, TASK_KEYS

router = Router()


# ==================== Клавиатуры ====================

def admin_panel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика учеников", callback_data="admin_stats")],
        [InlineKeyboardButton(text="📝 Правильные ответы", callback_data="admin_answers")],
        [InlineKeyboardButton(
            text="🔄 Обновить ответы из таблицы",
            callback_data="admin_reload",
            style="primary",
        )],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")],
    ])


def admin_nav_kb() -> InlineKeyboardMarkup:
    """Назад в админку + меню — на всех внутренних экранах."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")],
    ])


async def answers_tasks_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, base in enumerate(BASE_TASKS):
        row.append(InlineKeyboardButton(text=base, callback_data=f"ans_base_{base}"))
        if len(row) == 6 or i == len(BASE_TASKS) - 1:
            rows.append(row)
            row = []
    rows.append([InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ==================== /admin и панель ====================

@router.message(Command("admin"))
async def cmd_admin(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "🔐 <b>Админ-панель</b>\n\nВыбери действие:",
        reply_markup=admin_panel_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "admin_panel")
async def admin_panel_cb(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.message.edit_text(
        "🔐 <b>Админ-панель</b>\n\nВыбери действие:",
        reply_markup=admin_panel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


# ==================== Reload ====================

@router.message(Command("reload"))
async def cmd_reload(message: Message):
    if not is_admin(message.from_user.id):
        return
    ok = await load_all()
    await message.answer(
        "✅ Ответы обновлены (домашка + пробники)"
        if ok
        else "❌ Не удалось загрузить одну или обе таблицы"
    )


@router.callback_query(F.data == "admin_reload")
async def admin_reload(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)

    await callback.answer("Загружаю…")
    ok = await load_all()
    text = (
        "✅ Ответы обновлены (домашка + пробники)"
        if ok
        else "❌ Не удалось загрузить одну или обе таблицы"
    )
    await callback.message.edit_text(text, reply_markup=admin_nav_kb())


# ==================== Статистика ====================

@router.message(Command("stats"))
async def cmd_stats(message: Message):
    if not is_admin(message.from_user.id):
        return
    text, kb = await _build_stats()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "admin_stats")
async def admin_stats_cb(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)
    text, kb = await _build_stats()
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


async def _build_stats() -> tuple[str, InlineKeyboardMarkup]:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            """
            SELECT u.user_id, u.username, u.full_name,
                   SUM(CASE WHEN p.is_correct = 1 THEN 1 ELSE 0 END) AS ok,
                   SUM(CASE WHEN p.is_correct = 0 THEN 1 ELSE 0 END) AS bad,
                   COUNT(p.task_key) AS total
            FROM users u
            LEFT JOIN progress p ON p.user_id = u.user_id
            GROUP BY u.user_id
            ORDER BY ok DESC, total DESC
            """
        ) as cur:
            rows = await cur.fetchall()

    if not rows:
        return (
            "📊 Пока никто не решал.",
            admin_nav_kb(),
        )

    text = "📊 <b>Статистика учеников</b>\n\n"
    buttons = []
    for uid, username, full_name, ok, bad, total in rows:
        ok = ok or 0
        bad = bad or 0
        total = total or 0
        name = (full_name or "").strip() or (username or str(uid))
        nick = f"@{username}" if username else "—"
        text += f"• <b>{name}</b> ({nick})\n  ✅ {ok}  ❌ {bad}  всего: {total}\n"
        buttons.append([
            InlineKeyboardButton(
                text=f"{name} ({ok}✅)",
                callback_data=f"admin_user_{uid}",
            )
        ])

    buttons.append([InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")])
    buttons.append([InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")])
    return text, InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("admin_user_"))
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
            (uid,),
        ) as cur:
            rows = await cur.fetchall()

    if not u:
        await callback.answer("Ученик не найден", show_alert=True)
        return

    username, full_name = u
    name = (full_name or "").strip() or (username or str(uid))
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
        [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")],
    ])
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


# ==================== Правильные ответы ====================

@router.message(Command("answers"))
async def cmd_answers(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "Выбери задание — покажу правильные ответы из базы:",
        reply_markup=await answers_tasks_kb(),
    )


@router.callback_query(F.data == "admin_answers")
async def admin_answers_menu(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.message.edit_text(
        "Выбери задание — покажу правильные ответы из базы:",
        reply_markup=await answers_tasks_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("ans_base_"))
async def admin_show_answers(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("Нет доступа", show_alert=True)

    base = callback.data[len("ans_base_"):]  # важно: "19-21" не режем split'ом
    keys = TASK_KEYS.get(base, [base])

    lines = [f"📌 <b>Ответы: {base}</b>\n"]
    async with aiosqlite.connect(DB_NAME) as db:
        for key in keys:
            async with db.execute(
                "SELECT number, answer FROM tasks WHERE number LIKE ? ORDER BY number",
                (f"{key}_%",),
            ) as cur:
                rows = await cur.fetchall()
            if not rows:
                continue
            lines.append(f"\n<b>{key}</b>:")
            for num, ans in rows:
                # экранируем < > в ответах
                safe = str(ans).replace("<", "&lt;").replace(">", "&gt;")
                lines.append(f"  <code>{num}</code> → <code>{safe}</code>")

    text = "\n".join(lines) if len(lines) > 1 else f"Для <b>{base}</b> ответов в базе нет.\nСначала «Обновить ответы»."

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ К списку заданий", callback_data="admin_answers")],
        [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")],
    ])

    if len(text) <= 4000:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await callback.message.edit_text(text[:4000], parse_mode="HTML")
        for i in range(4000, len(text), 4000):
            await callback.message.answer(text[i:i + 4000], parse_mode="HTML")
        await callback.message.answer("—", reply_markup=kb)

    await callback.answer()
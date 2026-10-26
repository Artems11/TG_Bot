# handlers/probniki.py
"""
Пробники: выбор месяца → задания 1–27 → ввод ответа.
"""

import aiosqlite
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from handlers.common import CheckAnswer
from db import DB_NAME, get_prob_months, get_progress_maps, get_answer
from config import MONTH_TITLE

router = Router()


# ==================== Клавиатуры ====================

async def months_kb() -> InlineKeyboardMarkup:
    months = await get_prob_months()
    rows = []
    for m in months:
        title = MONTH_TITLE.get(m, m.capitalize())
        rows.append([
            InlineKeyboardButton(text=title, callback_data=f"prob_month_{m}")
        ])
    rows.append([
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def prob_tasks_kb(user_id: int, month: str) -> InlineKeyboardMarkup:
    """
    Один запрос к БД: все задания месяца.
    Ключи: prob_октябрь_1 … prob_октябрь_27
    """
    correct, wrong = await get_progress_maps(user_id)
    prefix = f"prob_{month}_"

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT number FROM tasks WHERE number LIKE ? ORDER BY number",
            (f"{prefix}%",),
        ) as cur:
            rows = await cur.fetchall()

    # number вида prob_октябрь_12 → сортируем по номеру задания числом
    def task_num(number: str) -> int:
        try:
            return int(number.rsplit("_", 1)[-1])
        except ValueError:
            return 0

    numbers = sorted((r[0] for r in rows), key=task_num)

    buttons = []
    row = []
    for full_key in numbers:
        n = full_key.rsplit("_", 1)[-1]
        style = None
        if full_key in correct:
            style = "success"
        elif full_key in wrong:
            style = "danger"
        row.append(
            InlineKeyboardButton(
                text=n,
                callback_data=f"prob_task_{month}_{n}",
                style=style,
            )
        )
        if len(row) == 7:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    if not buttons:
        # нет заданий — всё равно покажем навигацию
        buttons.append([
            InlineKeyboardButton(
                text="(нет заданий — обнови ответы)",
                callback_data="mode_prob",
            )
        ])

    buttons.append([
        InlineKeyboardButton(text="⬅️ К месяцам", callback_data="mode_prob"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def build_after_prob_kb(month: str, num: str, is_correct: bool) -> InlineKeyboardMarkup:
    """Кнопки после ответа на задание пробника."""
    try:
        cur = int(num)
    except ValueError:
        cur = 0

    nxt = None
    async with aiosqlite.connect(DB_NAME) as db:
        for n in range(cur + 1, 28):
            key = f"prob_{month}_{n}"
            async with db.execute(
                "SELECT 1 FROM tasks WHERE number = ?", (key,)
            ) as c:
                if await c.fetchone():
                    nxt = str(n)
                    break

    rows = []
    if is_correct:
        if nxt:
            rows.append([
                InlineKeyboardButton(
                    text=f"➡️ Задание {nxt}",
                    callback_data=f"prob_task_{month}_{nxt}",
                    style="success",
                )
            ])
    else:
        rows.append([
            InlineKeyboardButton(
                text="🔄 Ещё раз",
                callback_data=f"prob_task_{month}_{num}",
                style="danger",
            )
        ])
        if nxt:
            rows.append([
                InlineKeyboardButton(
                    text=f"➡️ Задание {nxt}",
                    callback_data=f"prob_task_{month}_{nxt}",
                )
            ])

    rows.append([
        InlineKeyboardButton(
            text="📋 К заданиям",
            callback_data=f"prob_month_{month}",
        ),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ==================== Хендлеры ====================

@router.callback_query(F.data == "mode_prob")
async def mode_prob(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    months = await get_prob_months()
    if not months:
        await callback.answer(
            "Пробники не загружены. Админ: Обновить ответы.",
            show_alert=True,
        )
        return
    await callback.message.edit_text(
        "Пробник — выбери месяц:",
        reply_markup=await months_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("prob_month_"))
async def prob_month(callback: CallbackQuery, state: FSMContext):
    """Открытие списка заданий месяца."""
    try:
        month = callback.data[len("prob_month_"):]  # октябрь
        if not month:
            await callback.answer("Некорректный месяц", show_alert=True)
            return

        title = MONTH_TITLE.get(month, month.capitalize())
        await state.update_data(mode="prob", month=month)

        kb = await prob_tasks_kb(callback.from_user.id, month)
        await callback.message.edit_text(
            f"Пробник: <b>{title}</b>\nВыбери номер задания:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
    except Exception as e:
        print(f"prob_month error: {e!r}")
        await callback.answer(f"Ошибка: {e}", show_alert=True)


@router.callback_query(F.data.startswith("prob_task_"))
async def prob_task(callback: CallbackQuery, state: FSMContext):
    """
    callback: prob_task_октябрь_12
    → month=октябрь, num=12, key=prob_октябрь_12
    """
    try:
        rest = callback.data[len("prob_task_"):]  # октябрь_12
        month, num = rest.rsplit("_", 1)
        key = f"prob_{month}_{num}"

        answer = await get_answer(key)
        if answer is None:
            await callback.answer(
                "Ответа нет. Админ: Обновить ответы.",
                show_alert=True,
            )
            return

        await state.update_data(
            mode="prob",
            month=month,
            task=num,
            proto=num,
            key=key,
        )
        await state.set_state(CheckAnswer.waiting_answer)

        title = MONTH_TITLE.get(month, month.capitalize())
        await callback.message.edit_text(
            f"Пробник <b>{title}</b>, задание <b>{num}</b>\n\nНапиши ответ:",
            parse_mode="HTML",
        )
        await callback.answer()
    except Exception as e:
        print(f"prob_task error: {e!r}")
        await callback.answer(f"Ошибка: {e}", show_alert=True)
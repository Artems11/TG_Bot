# handlers/homework.py
"""
Домашние задания: выбор номера, вариантов (7/15/25/19-21), прототипов, проверка.
"""

import aiosqlite
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from handlers.common import CheckAnswer
from db import (
    DB_NAME,
    is_base_completed,
    get_progress_maps,
    get_answer,
    next_proto,
)
from config import BASE_TASKS, TASK_KEYS

router = Router()


# ==================== Клавиатуры ====================

async def main_menu_kb(user_id: int) -> InlineKeyboardMarkup:
    """Номера заданий; зелёный style, если все прототипы номера решены."""
    rows = []
    row = []
    for i, base in enumerate(BASE_TASKS):
        done = await is_base_completed(user_id, base)
        row.append(
            InlineKeyboardButton(
                text=base,
                callback_data=f"base_{base}",
                style="success" if done else None,
            )
        )
        if len(row) == 6 or i == len(BASE_TASKS) - 1:
            rows.append(row)
            row = []
    rows.append([
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def variant_kb_7() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="7 (графика)", callback_data="task_7g"),
            InlineKeyboardButton(text="7 (звук)", callback_data="task_7s"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="mode_hw"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ],
    ])


def variant_kb_15() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="15", callback_data="task_15"),
            InlineKeyboardButton(text="15 (отрезки)", callback_data="task_15o"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="mode_hw"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ],
    ])


def variant_kb_25() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="25 (делители)", callback_data="task_25d"),
            InlineKeyboardButton(text="25 (маски)", callback_data="task_25m"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="mode_hw"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ],
    ])


def variant_kb_1921() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="19", callback_data="task_19"),
            InlineKeyboardButton(text="20", callback_data="task_20"),
            InlineKeyboardButton(text="21", callback_data="task_21"),
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="mode_hw"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
        ],
    ])


async def proto_kb(user_id: int, task_key: str) -> InlineKeyboardMarkup:
    """#1…#8; success = верно, danger = ошибался и ещё не засчитано."""
    correct, wrong = await get_progress_maps(user_id)
    buttons = []
    row = []

    async with aiosqlite.connect(DB_NAME) as db:
        for p in range(1, 9):
            key = f"{task_key}_{p}"
            async with db.execute(
                "SELECT 1 FROM tasks WHERE number = ?", (key,)
            ) as cur:
                if not await cur.fetchone():
                    continue

            style = None
            if key in correct:
                style = "success"
            elif key in wrong:
                style = "danger"

            row.append(
                InlineKeyboardButton(
                    text=f"#{p}",
                    callback_data=f"proto_{task_key}_{p}",
                    style=style,
                )
            )
            if len(row) == 4:
                buttons.append(row)
                row = []

    if row:
        buttons.append(row)

    buttons.append([
        InlineKeyboardButton(text="⬅️ К заданиям", callback_data="mode_hw"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def build_after_hw_kb(
    task: str,
    proto: str,
    nxt: tuple[str, str] | None,  # ("20", "1") или None
    is_correct: bool,
) -> InlineKeyboardMarkup:
    rows = []

    if is_correct:
        if nxt:
            n_task, n_proto = nxt
            rows.append([InlineKeyboardButton(
                text=f"➡️ Следующий {n_task}_{n_proto}",
                callback_data=f"proto_{n_task}_{n_proto}",
                style="success",
            )])
    else:
        rows.append([InlineKeyboardButton(
            text="🔄 Ещё раз",
            callback_data=f"proto_{task}_{proto}",
            style="danger",
        )])
        if nxt:
            n_task, n_proto = nxt
            rows.append([InlineKeyboardButton(
                text=f"➡️ Следующий {n_task}_{n_proto}",
                callback_data=f"proto_{n_task}_{n_proto}",
            )])

    # «к прототипам»: для 19–21 — к base_19-21, иначе к task_X
    if task in ("19", "20", "21"):
        back_cb = "base_19-21"
    else:
        back_cb = f"task_{task}"

    rows.append([
        InlineKeyboardButton(text="📋 К прототипам", callback_data=back_cb),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ==================== Хендлеры ====================

@router.callback_query(F.data == "mode_hw")
async def mode_hw(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CheckAnswer.choosing_task)
    await state.update_data(mode="hw")
    await callback.message.edit_text(
        "Домашка — выбери номер задания:",
        reply_markup=await main_menu_kb(callback.from_user.id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("base_"))
async def choose_base(callback: CallbackQuery, state: FSMContext):
    base = callback.data[len("base_"):]  # "19-21", "25" и т.д.

    await state.update_data(mode="hw")

    if base == "7":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text(
            "Задание 7 — выбери вариант:",
            reply_markup=variant_kb_7(),
        )
    elif base == "15":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text(
            "Задание 15 — выбери вариант:",
            reply_markup=variant_kb_15(),
        )
    elif base == "25":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text(
            "Задание 25 — выбери вариант:",
            reply_markup=variant_kb_25(),
        )
    elif base == "19-21":
        await state.set_state(CheckAnswer.choosing_variant)
        await callback.message.edit_text(
            "Задания 19–21 — выбери номер:",
            reply_markup=variant_kb_1921(),
        )
    else:
        await state.update_data(task=base)
        await state.set_state(CheckAnswer.choosing_proto)
        await callback.message.edit_text(
            f"Задание <b>{base}</b>\nВыбери прототип:",
            reply_markup=await proto_kb(callback.from_user.id, base),
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("task_"))
async def choose_task_variant(callback: CallbackQuery, state: FSMContext):
    """task_7g, task_15o, task_19, task_1, …"""
    task = callback.data[len("task_"):]
    await state.update_data(mode="hw", task=task)
    await state.set_state(CheckAnswer.choosing_proto)
    await callback.message.edit_text(
        f"Задание <b>{task}</b>\nВыбери прототип:",
        reply_markup=await proto_kb(callback.from_user.id, task),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("proto_"))
async def choose_proto(callback: CallbackQuery, state: FSMContext):
    """
    proto_1_3  → task=1, proto=3
    proto_7g_2 → task=7g, proto=2
    """
    rest = callback.data[len("proto_"):]
    task, proto = rest.rsplit("_", 1)
    key = f"{task}_{proto}"

    answer = await get_answer(key)
    if answer is None:
        await callback.answer("Для этого прототипа ответа нет", show_alert=True)
        return

    await state.update_data(mode="hw", task=task, proto=proto, key=key)
    await state.set_state(CheckAnswer.waiting_answer)
    await callback.message.edit_text(
        f"Задание <b>{key}</b>\n\nНапиши свой ответ:",
        parse_mode="HTML",
    )
    await callback.answer()

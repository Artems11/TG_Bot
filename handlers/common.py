from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from db import save_user, get_answer, mark_progress, next_proto

router = Router()


class CheckAnswer(StatesGroup):
    choosing_task = State()
    choosing_variant = State()
    choosing_proto = State()
    waiting_answer = State()


def root_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📚 Домашние задания", callback_data="mode_hw", style="primary")],
        [InlineKeyboardButton(text="📝 Пробники", callback_data="mode_prob", style="primary")],
    ])


@router.message(Command("start", "menu"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await save_user(message.from_user)
    await message.answer("Что проверяем?", reply_markup=root_menu_kb())


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Что проверяем?", reply_markup=root_menu_kb())
    await callback.answer()


@router.message(CheckAnswer.waiting_answer)
async def process_answer(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data["key"]
    task = data["task"]
    proto = data["proto"]
    mode = data.get("mode", "hw")
    uid = message.from_user.id

    await save_user(message.from_user)

    correct_ans = await get_answer(key)
    if correct_ans is None:
        await message.answer("Ошибка: задание не найдено.")
        await state.clear()
        return

    user_answer = message.text.strip()
    is_correct = (
        user_answer.lower().replace(" ", "")
        == correct_ans.lower().replace(" ", "")
    )
    await mark_progress(uid, key, is_correct)

    # ----- ЗДЕСЬ -----
    if mode == "prob":
        # логика пробников (как у тебя была)
        from handlers.probniki import build_after_prob_kb
        month = data["month"]
        num = data["proto"]
        text = (
            f"✅ <b>Верно!</b>\nПробник, задание <code>{num}</code>"
            if is_correct
            else f"❌ <b>Неверно</b>\nПробник, задание <code>{num}</code>"
        )
        kb = await build_after_prob_kb(month, num, is_correct)
    else:
        # ----- ДОМАШКА: next_existing -----
        from db import next_existing
        from handlers.homework import build_after_hw_kb

        nxt = await next_existing(task, proto)  # ("20", "1") или None

        text = (
            f"✅ <b>Верно!</b>\nЗадание <code>{key}</code>"
            if is_correct
            else f"❌ <b>Неверно</b>\nЗадание <code>{key}</code>"
        )

        # если build_after_hw_kb принимает (task, proto, next_pair, is_correct)
        kb = build_after_hw_kb(task, proto, nxt, is_correct)
    # ----- конец -----

    await message.answer(text, reply_markup=kb, parse_mode="HTML")
    await state.clear()

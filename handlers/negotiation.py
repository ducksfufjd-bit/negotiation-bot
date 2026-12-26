import html

from aiogram import Bot, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from config import MAX_DIALOG_TURNS, MIN_USER_TURNS_FOR_REVIEW
from db import db
from handlers.utils import (
    keep_typing,
    scenario_from_dict,
    scenario_from_session_row,
    scenario_to_dict,
)
from keyboards import (
    BTN_CANCEL,
    BTN_FINISH,
    BTN_HINT,
    after_review_kb,
    dialog_controls_kb,
    main_menu_kb,
)
from llm import (
    LLMServiceError,
    format_review_html,
    generate_hint,
    generate_opponent_reply,
    generate_review,
    split_text,
)
from scenarios import DIFFICULTIES, SCENARIOS, Difficulty, Scenario
from states import NegotiationStates

router = Router(name="negotiation")


async def _launch_session(
    callback: CallbackQuery,
    state: FSMContext,
    scenario: Scenario,
    difficulty: Difficulty,
) -> None:
    user = callback.from_user
    await db.upsert_user(user.id, user.username, user.full_name)

    prev_data = await state.get_data()
    prev_session_id = prev_data.get("session_id")
    if prev_session_id and await state.get_state() == NegotiationStates.in_dialog.state:
        await db.cancel_session(int(prev_session_id))

    session_id = await db.create_session(
        user_id=user.id,
        scenario_id=scenario.id,
        scenario_emoji=scenario.emoji,
        scenario_title=scenario.title,
        difficulty_id=difficulty.id,
        user_role=scenario.user_role,
        bot_role=scenario.bot_role,
        goal=scenario.goal,
        bot_persona=scenario.bot_persona,
        opening_line=scenario.opening_line,
    )

    await state.set_state(NegotiationStates.in_dialog)
    await state.set_data(
        {
            "session_id": session_id,
            "scenario": scenario_to_dict(scenario),
            "difficulty_id": difficulty.id,
            "history": [{"role": "model", "text": scenario.opening_line}],
            "user_turns": 0,
            "hints_used": 0,
            "busy": False,
        }
    )

    await callback.answer("Тренировка началась!")
    if callback.message is None:
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest:
        pass

    brief = (
        f"🎬 <b>Переговоры начались!</b>\n\n"
        f"{scenario.emoji} <b>Сценарий:</b> {html.escape(scenario.title)} "
        f"({difficulty.emoji} {html.escape(difficulty.title)})\n"
        f"👤 <b>Твоя роль:</b> {html.escape(scenario.user_role)}\n"
        f"🎯 <b>Цель:</b> {html.escape(scenario.goal)}\n\n"
        f"Отвечай обычными сообщениями. Когда будешь готов завершить — нажми "
        f"<b>«{BTN_FINISH}»</b>."
    )
    await callback.message.answer(
        brief,
        parse_mode=ParseMode.HTML,
        reply_markup=dialog_controls_kb(),
    )

    opening = (
        f"🎭 <b>{html.escape(scenario.bot_role)}:</b>\n"
        f"{html.escape(scenario.opening_line)}"
    )
    await callback.message.answer(opening, parse_mode=ParseMode.HTML)


@router.callback_query(F.data.startswith("diff:"))
async def cb_start_session(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректные параметры запуска.", show_alert=True)
        return

    _, scenario_id, diff_id = parts
    difficulty = DIFFICULTIES.get(diff_id)
    if difficulty is None:
        await callback.answer("Сложность не найдена.", show_alert=True)
        return

    if scenario_id == "custom":
        data = await state.get_data()
        custom_dict = data.get("custom_scenario")
        if not custom_dict:
            await callback.answer(
                "Свой сценарий устарел — создай его заново через меню.",
                show_alert=True,
            )
            return
        scenario = scenario_from_dict(custom_dict)
    else:
        scenario = SCENARIOS.get(scenario_id)
        if scenario is None:
            await callback.answer("Сценарий не найден.", show_alert=True)
            return

    await _launch_session(callback, state, scenario, difficulty)


@router.callback_query(F.data.startswith("repeat:"))
async def cb_repeat_session(callback: CallbackQuery, state: FSMContext) -> None:
    raw_id = callback.data.split(":", maxsplit=1)[1]
    if not raw_id.isdigit():
        await callback.answer("Некорректный ID тренировки.", show_alert=True)
        return

    row = await db.get_session_with_review(int(raw_id), callback.from_user.id)
    if not row:
        await callback.answer("Тренировка не найдена.", show_alert=True)
        return

    scenario = scenario_from_session_row(row)
    difficulty = DIFFICULTIES.get(row["difficulty_id"], DIFFICULTIES["medium"])
    await _launch_session(callback, state, scenario, difficulty)


@router.message(NegotiationStates.in_dialog, F.text == BTN_CANCEL)
@router.message(NegotiationStates.in_dialog, Command("cancel"))
async def cmd_cancel_dialog(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    session_id = data.get("session_id")
    if session_id:
        await db.cancel_session(int(session_id))

    await state.clear()
    await message.answer(
        "Тренировка отменена без разбора.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(
        "Можешь выбрать другой сценарий:",
        reply_markup=main_menu_kb(),
    )


@router.message(NegotiationStates.in_dialog, F.text == BTN_HINT)
@router.message(NegotiationStates.in_dialog, Command("hint"))
async def cmd_hint(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    if data.get("busy"):
        await message.answer("Подожди секунду, я ещё обрабатываю предыдущий запрос.")
        return

    scenario = scenario_from_dict(data["scenario"])
    difficulty = DIFFICULTIES[data["difficulty_id"]]
    history = data["history"]
    session_id = data.get("session_id")

    await state.update_data(busy=True)

    try:
        async with keep_typing(bot, message.chat.id):
            hint, _ = await generate_hint(scenario, difficulty, history)
        await state.update_data(hints_used=data.get("hints_used", 0) + 1)
        if session_id:
            await db.increment_hints(int(session_id))
    except LLMServiceError as exc:
        await message.answer(str(exc))
        return
    finally:
        await state.update_data(busy=False)

    await message.answer(
        f"💡 <b>Подсказка коуча:</b>\n\n{html.escape(hint)}",
        parse_mode=ParseMode.HTML,
    )


@router.message(NegotiationStates.in_dialog, F.text == BTN_FINISH)
@router.message(NegotiationStates.in_dialog, Command("end"))
async def cmd_finish_dialog(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    if data.get("busy"):
        await message.answer("Подожди секунду, я ещё обрабатываю предыдущий запрос.")
        return

    user_turns = data.get("user_turns", 0)
    if user_turns < MIN_USER_TURNS_FOR_REVIEW:
        await message.answer(
            f"Для полноценного разбора сделай хотя бы {MIN_USER_TURNS_FOR_REVIEW} реплики в диалоге "
            f"(сейчас: {user_turns}). Либо нажми «{BTN_CANCEL}»."
        )
        return

    scenario = scenario_from_dict(data["scenario"])
    difficulty = DIFFICULTIES[data["difficulty_id"]]
    history = data["history"]
    session_id = int(data["session_id"])

    await state.update_data(busy=True)
    wait_msg = await message.answer("⏳ Анализирую твои переговоры и готовлю разбор...")

    try:
        async with keep_typing(bot, message.chat.id):
            review, model_used = await generate_review(scenario, difficulty, history)
    except LLMServiceError as exc:
        await state.update_data(busy=False)
        try:
            await wait_msg.delete()
        except TelegramBadRequest:
            pass
        await message.answer(str(exc))
        return

    s = review.scores
    await db.finish_session(
        session_id=session_id,
        overall_score=review.overall_score,
        goal_status=review.goal_status,
        argumentation=s.argumentation,
        confidence_boundaries=s.confidence_boundaries,
        empathy_tone=s.empathy_tone,
        objection_handling=s.objection_handling,
        goal_achievement=s.goal_achievement,
        review_json=review.model_dump_json(),
        model_used=model_used,
    )

    await state.clear()
    try:
        await wait_msg.delete()
    except TelegramBadRequest:
        pass

    await message.answer(
        "🏁 Тренировка завершена и сохранена в историю!",
        reply_markup=ReplyKeyboardRemove(),
    )

    formatted = format_review_html(review, scenario, difficulty)
    chunks = split_text(formatted)
    for idx, chunk in enumerate(chunks):
        markup = after_review_kb(session_id) if idx == len(chunks) - 1 else None
        await message.answer(
            chunk,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


@router.message(NegotiationStates.in_dialog, F.text)
async def handle_dialog_message(message: Message, state: FSMContext, bot: Bot) -> None:
    user_text = message.text.strip()
    if not user_text:
        return

    data = await state.get_data()
    if data.get("busy"):
        await message.answer("Подожди секунду, собеседник ещё отвечает...")
        return

    user_turns = data.get("user_turns", 0)
    if user_turns >= MAX_DIALOG_TURNS:
        await message.answer(
            f"Достигнут лимит реплик ({MAX_DIALOG_TURNS}) в одном раунде.\n"
            f"Нажми «{BTN_FINISH}», чтобы получить разбор диалога."
        )
        return

    scenario = scenario_from_dict(data["scenario"])
    difficulty = DIFFICULTIES[data["difficulty_id"]]
    history = list(data["history"])
    session_id = data.get("session_id")
    candidate_history = history + [{"role": "user", "text": user_text}]

    await state.update_data(busy=True)

    try:
        async with keep_typing(bot, message.chat.id):
            reply, model_used = await generate_opponent_reply(scenario, difficulty, candidate_history)
    except LLMServiceError as exc:
        await message.answer(str(exc))
        return
    finally:
        await state.update_data(busy=False)

    new_history = candidate_history + [{"role": "model", "text": reply}]
    new_turns = user_turns + 1
    await state.update_data(history=new_history, user_turns=new_turns)
    if session_id:
        await db.add_exchange(int(session_id), user_text, reply, model_used)

    reply_html = f"🎭 <b>{html.escape(scenario.bot_role)}:</b>\n{html.escape(reply)}"
    if new_turns >= MAX_DIALOG_TURNS:
        reply_html += (
            f"\n\n<i>Лимит раунда ({MAX_DIALOG_TURNS} реплик) достигнут — "
            f"нажми «{BTN_FINISH}», чтобы получить оценку.</i>"
        )

    for chunk in split_text(reply_html):
        await message.answer(chunk, parse_mode=ParseMode.HTML)


@router.message(NegotiationStates.in_dialog)
async def handle_non_text_in_dialog(message: Message) -> None:
    await message.answer("Тренажёр принимает текстовые сообщения. Напиши свой ответ текстом.")


@router.message(Command("hint", "end", "cancel"))
async def cmd_outside_dialog(message: Message) -> None:
    await message.answer(
        "Сейчас нет активных переговоров. Нажми кнопку ниже, чтобы начать тренировку.",
        reply_markup=main_menu_kb(),
    )


@router.message()
async def fallback_message(message: Message) -> None:
    await message.answer(
        "Чтобы начать тренировку переговоров, выбери сценарий через меню или команду /start.",
        reply_markup=main_menu_kb(),
    )

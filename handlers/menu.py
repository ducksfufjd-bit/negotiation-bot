import html
from typing import Any

from aiogram import Bot, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from db import db
from handlers.utils import (
    format_scenario_card_html,
    keep_typing,
    scenario_from_session_row,
    scenario_to_dict,
)
from keyboards import (
    custom_scenario_prompt_kb,
    difficulties_kb,
    history_detail_kb,
    history_list_kb,
    main_menu_kb,
    scenarios_kb,
    stats_kb,
    transcript_back_kb,
)
from llm import (
    LLMServiceError,
    NegotiationReview,
    format_review_html,
    generate_custom_scenario,
    score_bar,
    split_text,
)
from scenarios import DIFFICULTIES, SCENARIOS
from states import NegotiationStates

router = Router(name="menu")

WELCOME_TEXT = (
    "👋 <b>Добро пожаловать в тренажёр переговоров!</b>\n\n"
    "Здесь ты можешь отработать сложные жизненные и рабочие диалоги "
    "против ИИ-собеседника (по готовым сценариям или по своей ситуации), "
    "а в конце получить подробный разбор от ИИ-коуча:\n"
    "• оценки по 5 критериям;\n"
    "• сильные стороны и ошибки;\n"
    "• скрытые манипуляции собеседника;\n"
    "• примеры более сильных ответов.\n\n"
    "Все тренировки сохраняются — можно отслеживать прогресс в <b>Истории</b> и <b>Статистике</b>."
)

HELP_TEXT = (
    "ℹ️ <b>Как проходит тренировка:</b>\n\n"
    "1. Выбираешь готовый сценарий или описываешь <b>свой собственный</b>.\n"
    "2. Выбираешь сложность (Лёгкий / Средний / Жёсткий).\n"
    "3. Бот входит в роль трудного собеседника и начинает разговор.\n"
    "4. Если зашёл в тупик — нажми <b>«💡 Подсказка»</b> (или /hint).\n"
    "5. Когда диалог закончен (минимум 2 твоих сообщения) — нажми "
    "<b>«🏁 Завершить и разобрать»</b> (или /end) и получи отчёт.\n\n"
    "<b>Команды:</b>\n"
    "/start — главное меню\n"
    "/history — история прошлых разборов\n"
    "/stats — твоя статистика и прогресс\n"
    "/hint — подсказка коуча в ходе диалога\n"
    "/end — завершить и разобрать диалог\n"
    "/cancel — отменить текущую тренировку\n"
    "/help — эта справка"
)

CUSTOM_PROMPT_TEXT = (
    "✨ <b>Свой сценарий переговоров</b>\n\n"
    "Опиши ситуацию в 1–3 предложениях: с кем переговоры и чего ты хочешь добиться.\n\n"
    "<i>Примеры:</i>\n"
    "• «Хочу попросить преподавателя перенести дедлайн лабораторной на 3 дня без снижения оценки»\n"
    "• «Пытаюсь вернуть бракованные наушники в магазин, а продавец отказывает без коробки»\n"
    "• «Договариваюсь с соседом по комнате о тишине после 23:00 и графике уборки»"
)


async def _safe_edit(callback: CallbackQuery, text: str, reply_markup) -> None:
    if callback.message is None:
        return
    try:
        await callback.message.edit_text(
            text=text,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
        )
    except TelegramBadRequest:
        await callback.message.answer(
            text=text,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
        )


async def _cancel_active_db_session(state: FSMContext) -> None:
    data = await state.get_data()
    session_id = data.get("session_id")
    if session_id:
        await db.cancel_session(int(session_id))


def _format_stats_html(stats: dict[str, Any]) -> str:
    totals = stats.get("totals") or {}
    avgs = stats.get("avgs") or {}
    by_scenario = stats.get("by_scenario") or []
    recent_scores = stats.get("recent_scores") or []

    finished = int(totals.get("finished_sessions") or 0)
    cancelled = int(totals.get("cancelled_sessions") or 0)
    total_turns = int(totals.get("total_turns") or 0)
    total_hints = int(totals.get("total_hints") or 0)
    reviewed = int(avgs.get("reviewed_count") or 0)

    if reviewed == 0:
        return (
            "📊 <b>Твоя статистика</b>\n\n"
            "Пока нет ни одной завершённой тренировки с разбором.\n"
            f"Начатых/отменённых попыток: {cancelled}\n\n"
            "Пройди первый сценарий и нажми «🏁 Завершить и разобрать», "
            "чтобы здесь появились оценки и прогресс!"
        )

    avg_overall = avgs["avg_overall"]
    best_score = avgs["best_score"]
    goals_ok = int(avgs.get("goals_achieved") or 0)
    goals_part = int(avgs.get("goals_partial") or 0)
    goals_fail = max(0, reviewed - goals_ok - goals_part)

    trend_line = ""
    if len(recent_scores) >= 4:
        newest = sum(recent_scores[:3]) / 3
        older_slice = recent_scores[3:]
        older = sum(older_slice) / len(older_slice)
        delta = newest - older
        if delta >= 0.4:
            trend_line = f"\n📈 <b>Динамика последних попыток:</b> +{delta:.1f} балла"
        elif delta <= -0.4:
            trend_line = f"\n📉 <b>Динамика последних попыток:</b> {delta:.1f} балла"
        else:
            trend_line = "\n➡️ <b>Динамика последних попыток:</b> стабильный уровень"

    blocks = [
        (
            "📊 <b>Твоя статистика переговоров</b>\n\n"
            f"🏁 <b>Завершено тренировок:</b> {finished} (отменено: {cancelled})\n"
            f"💬 <b>Всего твоих реплик:</b> {total_turns} | 💡 <b>Подсказок:</b> {total_hints}\n"
            f"⭐ <b>Средний балл:</b> <b>{avg_overall}/10</b> | 🏆 <b>Лучший:</b> <b>{best_score}/10</b>\n"
            f"🎯 <b>Цели:</b> достигнута — {goals_ok}, частично — {goals_part}, нет — {goals_fail}"
            f"{trend_line}"
        ),
        (
            "📈 <b>Средние оценки по критериям:</b>\n"
            f"• Аргументация: {score_bar(avgs['avg_argumentation'])} <b>{avgs['avg_argumentation']}/10</b>\n"
            f"• Уверенность и границы: {score_bar(avgs['avg_confidence'])} <b>{avgs['avg_confidence']}/10</b>\n"
            f"• Эмпатия и тон: {score_bar(avgs['avg_empathy'])} <b>{avgs['avg_empathy']}/10</b>\n"
            f"• Работа с возражениями: {score_bar(avgs['avg_objections'])} <b>{avgs['avg_objections']}/10</b>\n"
            f"• Достижение цели: {score_bar(avgs['avg_goal'])} <b>{avgs['avg_goal']}/10</b>"
        ),
    ]

    if by_scenario:
        sc_lines = [
            f"• {row['scenario_emoji']} {html.escape(row['scenario_title'])}: "
            f"{row['attempts']} раз(а), ср. <b>{row['avg_score']}/10</b>"
            for row in by_scenario
        ]
        blocks.append("🎭 <b>По сценариям:</b>\n" + "\n".join(sc_lines))

    return "\n\n".join(blocks)


def _format_history_list_html(sessions: list[dict[str, Any]]) -> str:
    if not sessions:
        return (
            "📜 <b>История тренировок</b>\n\n"
            "Здесь пока пусто. Заверши хотя бы одну тренировку с разбором, "
            "и она появится в этом списке."
        )

    lines = [
        "📜 <b>Последние тренировки</b>",
        "<i>Нажми на любую попытку, чтобы открыть полный разбор или переписку:</i>\n",
    ]
    for idx, item in enumerate(sessions, start=1):
        diff = DIFFICULTIES.get(item["difficulty_id"])
        diff_label = f"{diff.emoji} {diff.title}" if diff else item["difficulty_id"]
        date_str = (item.get("finished_at") or "")[:10]
        lines.append(
            f"{idx}. {item['scenario_emoji']} <b>{html.escape(item['scenario_title'])}</b> "
            f"({diff_label}) — <b>{item['overall_score']}/10</b> ({date_str})"
        )
    return "\n".join(lines)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    if message.from_user:
        await db.upsert_user(
            message.from_user.id,
            message.from_user.username,
            message.from_user.full_name,
        )

    current_state = await state.get_state()
    if current_state == NegotiationStates.in_dialog.state:
        await _cancel_active_db_session(state)

    await state.clear()

    if current_state == NegotiationStates.in_dialog.state:
        await message.answer(
            "Предыдущая тренировка завершена и сброшена.",
            reply_markup=ReplyKeyboardRemove(),
        )

    await message.answer(
        WELCOME_TEXT,
        reply_markup=main_menu_kb(),
        parse_mode=ParseMode.HTML,
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        HELP_TEXT,
        reply_markup=main_menu_kb(),
        parse_mode=ParseMode.HTML,
    )


@router.message(Command("history"))
async def cmd_history(message: Message) -> None:
    if not message.from_user:
        return
    sessions = await db.get_history(message.from_user.id, limit=10)
    text = _format_history_list_html(sessions)
    markup = history_list_kb(sessions) if sessions else stats_kb()
    await message.answer(text, reply_markup=markup, parse_mode=ParseMode.HTML)


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not message.from_user:
        return
    stats = await db.get_user_stats(message.from_user.id)
    await message.answer(
        _format_stats_html(stats),
        reply_markup=stats_kb(),
        parse_mode=ParseMode.HTML,
    )


@router.callback_query(F.data == "menu:home")
async def cb_menu_home(callback: CallbackQuery, state: FSMContext) -> None:
    current_state = await state.get_state()
    if current_state == NegotiationStates.in_dialog.state:
        await _cancel_active_db_session(state)
    await state.clear()
    await _safe_edit(callback, WELCOME_TEXT, main_menu_kb())
    await callback.answer()


@router.callback_query(F.data == "menu:help")
async def cb_menu_help(callback: CallbackQuery) -> None:
    await _safe_edit(callback, HELP_TEXT, main_menu_kb())
    await callback.answer()


@router.callback_query(F.data == "menu:history")
async def cb_menu_history(callback: CallbackQuery) -> None:
    sessions = await db.get_history(callback.from_user.id, limit=10)
    text = _format_history_list_html(sessions)
    markup = history_list_kb(sessions) if sessions else stats_kb()
    await _safe_edit(callback, text, markup)
    await callback.answer()


@router.callback_query(F.data == "menu:stats")
async def cb_menu_stats(callback: CallbackQuery) -> None:
    stats = await db.get_user_stats(callback.from_user.id)
    await _safe_edit(callback, _format_stats_html(stats), stats_kb())
    await callback.answer()


@router.callback_query(F.data.startswith("history:"))
async def cb_history_detail(callback: CallbackQuery) -> None:
    raw_id = callback.data.split(":", maxsplit=1)[1]
    if not raw_id.isdigit():
        await callback.answer("Некорректный ID тренировки.", show_alert=True)
        return

    session_id = int(raw_id)
    row = await db.get_session_with_review(session_id, callback.from_user.id)
    if not row or not row.get("review_json"):
        await callback.answer("Разбор для этой тренировки не найден.", show_alert=True)
        return

    scenario = scenario_from_session_row(row)
    difficulty = DIFFICULTIES.get(row["difficulty_id"], DIFFICULTIES["medium"])
    review = NegotiationReview.model_validate_json(row["review_json"])
    formatted = format_review_html(review, scenario, difficulty)

    await callback.answer()
    if callback.message is None:
        return

    chunks = split_text(formatted)
    if len(chunks) == 1:
        await _safe_edit(callback, chunks[0], history_detail_kb(session_id))
    else:
        for idx, chunk in enumerate(chunks):
            markup = history_detail_kb(session_id) if idx == len(chunks) - 1 else None
            await callback.message.answer(
                chunk,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )


@router.callback_query(F.data.startswith("transcript:"))
async def cb_transcript(callback: CallbackQuery) -> None:
    raw_id = callback.data.split(":", maxsplit=1)[1]
    if not raw_id.isdigit():
        await callback.answer("Некорректный ID тренировки.", show_alert=True)
        return

    session_id = int(raw_id)
    row = await db.get_session_with_review(session_id, callback.from_user.id)
    if not row:
        await callback.answer("Тренировка не найдена.", show_alert=True)
        return

    messages = await db.get_session_messages(session_id, callback.from_user.id)
    if not messages:
        await callback.answer("Переписка не найдена.", show_alert=True)
        return

    header = (
        f"💬 <b>Переписка тренировки</b>\n"
        f"{row['scenario_emoji']} <b>{html.escape(row['scenario_title'])}</b>\n"
    )
    body_lines: list[str] = [header]
    bot_role = html.escape(row["bot_role"])
    for msg in messages:
        if msg["role"] == "user":
            body_lines.append(f"👤 <b>Ты:</b>\n{html.escape(msg['text'])}")
        else:
            body_lines.append(f"🎭 <b>{bot_role}:</b>\n{html.escape(msg['text'])}")

    full_text = "\n\n".join(body_lines)
    chunks = split_text(full_text)

    await callback.answer()
    if callback.message is None:
        return

    if len(chunks) == 1:
        await _safe_edit(callback, chunks[0], transcript_back_kb(session_id))
    else:
        for idx, chunk in enumerate(chunks):
            markup = transcript_back_kb(session_id) if idx == len(chunks) - 1 else None
            await callback.message.answer(
                chunk,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )


@router.callback_query(F.data == "menu:start")
async def cb_choose_scenario(callback: CallbackQuery, state: FSMContext) -> None:
    current_state = await state.get_state()
    if current_state == NegotiationStates.in_dialog.state:
        await _cancel_active_db_session(state)

    await state.set_state(NegotiationStates.choosing_scenario)
    lines = ["🎯 <b>Выбери сценарий переговоров:</b>\n"]
    for sc in SCENARIOS.values():
        lines.append(f"{sc.emoji} <b>{html.escape(sc.title)}</b> — {html.escape(sc.short_desc)}")
    lines.append("✨ <b>Свой сценарий</b> — опиши любую жизненную или рабочую ситуацию")
    await _safe_edit(callback, "\n".join(lines), scenarios_kb())
    await callback.answer()


@router.callback_query(F.data == "scenario:custom")
async def cb_custom_scenario_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NegotiationStates.entering_custom_scenario)
    await state.update_data(busy=False)
    await _safe_edit(callback, CUSTOM_PROMPT_TEXT, custom_scenario_prompt_kb())
    await callback.answer()


@router.message(NegotiationStates.entering_custom_scenario, Command("cancel"))
async def handle_custom_scenario_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Создание своего сценария отменено.",
        reply_markup=main_menu_kb(),
    )


@router.message(NegotiationStates.entering_custom_scenario, F.text, ~F.text.startswith("/"))
async def handle_custom_scenario_text(message: Message, state: FSMContext, bot: Bot) -> None:
    description = message.text.strip()
    if len(description) < 10:
        await message.answer(
            "Опиши ситуацию чуть подробнее (хотя бы 1–2 предложения: с кем переговоры и какая у тебя цель).",
            reply_markup=custom_scenario_prompt_kb(),
        )
        return
    if len(description) > 800:
        await message.answer(
            "Описание слишком длинное — уложись, пожалуйста, в 800 символов.",
            reply_markup=custom_scenario_prompt_kb(),
        )
        return

    data = await state.get_data()
    if data.get("busy"):
        await message.answer("Уже создаю сценарий, подожди пару секунд...")
        return

    await state.update_data(busy=True)
    wait_msg = await message.answer("⏳ Создаю сценарий и продумываю характер собеседника...")

    try:
        async with keep_typing(bot, message.chat.id):
            scenario, _ = await generate_custom_scenario(description)
    except LLMServiceError as exc:
        await state.update_data(busy=False)
        try:
            await wait_msg.delete()
        except TelegramBadRequest:
            pass
        await message.answer(str(exc), reply_markup=custom_scenario_prompt_kb())
        return

    try:
        await wait_msg.delete()
    except TelegramBadRequest:
        pass

    await state.set_state(NegotiationStates.choosing_difficulty)
    await state.update_data(
        busy=False,
        scenario_id="custom",
        custom_scenario=scenario_to_dict(scenario),
    )

    await message.answer(
        format_scenario_card_html(scenario),
        reply_markup=difficulties_kb("custom"),
        parse_mode=ParseMode.HTML,
    )


@router.message(NegotiationStates.entering_custom_scenario)
async def handle_custom_scenario_non_text(message: Message) -> None:
    await message.answer(
        "Опиши, пожалуйста, свой сценарий текстом.",
        reply_markup=custom_scenario_prompt_kb(),
    )


@router.callback_query(F.data.startswith("scenario:"))
async def cb_choose_difficulty(callback: CallbackQuery, state: FSMContext) -> None:
    scenario_id = callback.data.split(":", maxsplit=1)[1]
    scenario = SCENARIOS.get(scenario_id)
    if scenario is None:
        await callback.answer("Сценарий не найден.", show_alert=True)
        return

    await state.set_state(NegotiationStates.choosing_difficulty)
    await state.update_data(scenario_id=scenario.id, custom_scenario=None)

    await _safe_edit(callback, format_scenario_card_html(scenario), difficulties_kb(scenario.id))
    await callback.answer()

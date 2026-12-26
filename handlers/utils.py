import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
import html
from typing import Any

from aiogram import Bot
from aiogram.enums import ChatAction

from scenarios import DIFFICULTIES, SCENARIOS, Scenario


@asynccontextmanager
async def keep_typing(bot: Bot, chat_id: int):
    """Поддерживает индикатор 'печатает...' в Telegram на всё время генерации ответа."""

    async def _typing_loop() -> None:
        while True:
            try:
                await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            except Exception:
                pass
            await asyncio.sleep(4)

    task = asyncio.create_task(_typing_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def scenario_to_dict(scenario: Scenario) -> dict[str, str]:
    return asdict(scenario)


def scenario_from_dict(data: dict[str, Any]) -> Scenario:
    return Scenario(
        id=str(data["id"]),
        emoji=str(data["emoji"]),
        title=str(data["title"]),
        short_desc=str(data.get("short_desc", "")),
        user_role=str(data["user_role"]),
        bot_role=str(data["bot_role"]),
        goal=str(data["goal"]),
        bot_persona=str(data["bot_persona"]),
        opening_line=str(data["opening_line"]),
    )


def scenario_from_session_row(row: dict[str, Any]) -> Scenario:
    preset = SCENARIOS.get(row["scenario_id"])
    if preset is not None:
        return preset
    return Scenario(
        id=row["scenario_id"],
        emoji=row["scenario_emoji"],
        title=row["scenario_title"],
        short_desc=row["scenario_title"],
        user_role=row["user_role"],
        bot_role=row["bot_role"],
        goal=row["goal"],
        bot_persona=row["bot_persona"],
        opening_line=row["opening_line"],
    )


def format_scenario_card_html(scenario: Scenario) -> str:
    diff_lines = [
        f"{d.emoji} <b>{d.title}</b> — {html.escape(d.description)}"
        for d in DIFFICULTIES.values()
    ]
    return (
        f"{scenario.emoji} <b>{html.escape(scenario.title)}</b>\n\n"
        f"👤 <b>Твоя роль:</b> {html.escape(scenario.user_role)}\n"
        f"🎭 <b>Собеседник:</b> {html.escape(scenario.bot_role)}\n"
        f"🎯 <b>Твоя цель:</b> {html.escape(scenario.goal)}\n\n"
        f"<b>Выбери уровень сложности:</b>\n" + "\n".join(diff_lines)
    )

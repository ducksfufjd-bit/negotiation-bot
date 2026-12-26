from typing import Any  # Подсказка типа «любое значение» (используется для словаря строки из БД: dict[str, Any])

from aiogram.types import (  # Классы Telegram-клавиатур и кнопок из aiogram
    InlineKeyboardButton,  # Одна inline-кнопка (прикрепляется прямо под сообщением)
    InlineKeyboardMarkup,  # Вся сетка inline-кнопок под сообщением
    KeyboardButton,  # Одна обычная reply-кнопка (под полем ввода)
    ReplyKeyboardMarkup,  # Вся нижняя панель reply-кнопок
)

from scenarios import DIFFICULTIES, SCENARIOS  # Наши словари сценариев и сложностей для автогенерации кнопок

# Вынесли тексты Reply-кнопок в константы, чтобы и здесь, и в обработчиках (negotiation.py) сравнивать одну и ту же строку
BTN_HINT = "💡 Подсказка"  # Текст кнопки запроса подсказки у коуча
BTN_FINISH = "🏁 Завершить и разобрать"  # Текст кнопки завершения переговоров и запуска разбора
BTN_CANCEL = "❌ Отменить"  # Текст кнопки отмены тренировки без оценки


def main_menu_kb() -> InlineKeyboardMarkup:  # Главная клавиатура под приветственным сообщением
    return InlineKeyboardMarkup(
        inline_keyboard=[  # Список рядов: каждый вложенный список [...] — одна горизонтальная строка кнопок
            [InlineKeyboardButton(text="🎯 Начать тренировку", callback_data="menu:start")],  # Ряд 1: 1 широкая кнопка
            [  # Ряд 2: 2 кнопки рядом в одной строке
                InlineKeyboardButton(text="📜 История", callback_data="menu:history"),  # callback_data — скрытый сигнал боту при нажатии
                InlineKeyboardButton(text="📊 Статистика", callback_data="menu:stats"),
            ],
            [InlineKeyboardButton(text="ℹ️ Как это работает", callback_data="menu:help")],  # Ряд 3: справка
        ]
    )


def scenarios_kb() -> InlineKeyboardMarkup:  # Клавиатура выбора сценария (строится динамически из словаря SCENARIOS)
    rows = [  # Генератор списка: создаёт по одному ряду с кнопкой для каждого готового сценария
        [
            InlineKeyboardButton(
                text=f"{sc.emoji} {sc.title}",  # Надпись на кнопке, например "🏠 Торг за аренду квартиры"
                callback_data=f"scenario:{sc.id}",  # Скрытый код, например "scenario:rent"
            )
        ]
        for sc in SCENARIOS.values()  # Перебираем все объекты Scenario из словаря SCENARIOS
    ]
    rows.append([InlineKeyboardButton(text="✨ Свой сценарий", callback_data="scenario:custom")])  # Добавляем кнопку генерации своего сценария
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu:home")])  # Кнопка возврата в главное меню
    return InlineKeyboardMarkup(inline_keyboard=rows)


def custom_scenario_prompt_kb() -> InlineKeyboardMarkup:  # Кнопка «Назад» на шаге ввода описания своего сценария
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ К сценариям", callback_data="menu:start")],
        ]
    )


def difficulties_kb(scenario_id: str) -> InlineKeyboardMarkup:  # Клавиатура выбора сложности для конкретного scenario_id
    rows = [  # Генерируем 3 ряда (Лёгкий / Средний / Жёсткий) из словаря DIFFICULTIES
        [
            InlineKeyboardButton(
                text=f"{diff.emoji} {diff.title}",
                callback_data=f"diff:{scenario_id}:{diff.id}",  # Кодируем сразу и сценарий, и сложность, например "diff:rent:hard"
            )
        ]
        for diff in DIFFICULTIES.values()
    ]
    if scenario_id == "custom":  # Если это сгенерированный «Свой сценарий» — добавляем кнопку переписать описание
        rows.append(
            [InlineKeyboardButton(text="✏️ Изменить описание", callback_data="scenario:custom")]
        )
    rows.append([InlineKeyboardButton(text="⬅️ К сценариям", callback_data="menu:start")])  # Кнопка возврата к списку сценариев
    return InlineKeyboardMarkup(inline_keyboard=rows)


def dialog_controls_kb() -> ReplyKeyboardMarkup:  # Нижняя панель управления, которая висит под полем ввода во время диалога
    return ReplyKeyboardMarkup(
        keyboard=[  # При нажатии Reply-кнопки Telegram просто отправляет её текст как обычное сообщение от пользователя
            [KeyboardButton(text=BTN_HINT), KeyboardButton(text=BTN_FINISH)],  # Верхний ряд: Подсказка и Завершить
            [KeyboardButton(text=BTN_CANCEL)],  # Нижний ряд: Отменить
        ],
        resize_keyboard=True,  # Уменьшает высоту клавиатуры под размер кнопок (иначе она займёт пол-экрана)
        input_field_placeholder="Напиши свой ответ собеседнику...",  # Серая подсказка внутри пустой строки ввода
    )


def after_review_kb(session_id: int) -> InlineKeyboardMarkup:  # Кнопки под итоговым разбором завершённой тренировки
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Повторить этот сценарий",
                    callback_data=f"repeat:{session_id}",  # Передаём ID сессии из БД, чтобы повторить даже «Свой сценарий»
                )
            ],
            [
                InlineKeyboardButton(
                    text="💬 Показать переписку",
                    callback_data=f"transcript:{session_id}",  # Откроет все сохранённые реплики этой сессии
                )
            ],
            [InlineKeyboardButton(text="🎯 Другой сценарий", callback_data="menu:start")],
            [
                InlineKeyboardButton(text="📜 История", callback_data="menu:history"),
                InlineKeyboardButton(text="📊 Статистика", callback_data="menu:stats"),
            ],
        ]
    )


def history_list_kb(sessions: list[dict[str, Any]]) -> InlineKeyboardMarkup:  # Список кликабельных кнопок прошлых тренировок
    rows: list[list[InlineKeyboardButton]] = []  # Сюда будем складывать по одному ряду на каждую тренировку
    for item in sessions:  # Проходим по строкам, пришедшим из SQLite (db.get_history)
        diff = DIFFICULTIES.get(item["difficulty_id"])  # Ищем объект сложности, чтобы взять цветной кружок (🟢/🟡/🔴)
        diff_emoji = diff.emoji if diff else ""  # Защита: если сложность не найдена, просто пустая строка
        title = item["scenario_title"]  # Название сценария (может быть длинным у пользовательских сценариев)
        if len(title) > 26:  # Если название длиннее 26 символов — аккуратно обрезаем с многоточием, чтобы влезло в кнопку
            title = title[:25].rstrip() + "…"
        label = f"{item['scenario_emoji']} {title} ({diff_emoji} {item['overall_score']}/10)"  # Итоговая подпись кнопки
        rows.append([InlineKeyboardButton(text=label, callback_data=f"history:{item['id']}")])  # При нажатии откроется разбор этой сессии

    rows.append(  # Нижний навигационный ряд
        [
            InlineKeyboardButton(text="📊 Статистика", callback_data="menu:stats"),
            InlineKeyboardButton(text="🏠 В меню", callback_data="menu:home"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def history_detail_kb(session_id: int) -> InlineKeyboardMarkup:  # Кнопки под открытым разбором из раздела «История»
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💬 Показать переписку",
                    callback_data=f"transcript:{session_id}",  # Переключает на полную переписку этой сессии
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Повторить этот сценарий",
                    callback_data=f"repeat:{session_id}",  # Запускает новую попытку того же сценария и сложности
                )
            ],
            [
                InlineKeyboardButton(text="⬅️ К истории", callback_data="menu:history"),
                InlineKeyboardButton(text="🏠 В меню", callback_data="menu:home"),
            ],
        ]
    )


def transcript_back_kb(session_id: int) -> InlineKeyboardMarkup:  # Кнопки под открытой перепиской (возврат к разбору/истории)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Вернуться к разбору", callback_data=f"history:{session_id}")],
            [
                InlineKeyboardButton(text="📜 История", callback_data="menu:history"),
                InlineKeyboardButton(text="🏠 В меню", callback_data="menu:home"),
            ],
        ]
    )


def stats_kb() -> InlineKeyboardMarkup:  # Кнопки под экраном статистики
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎯 Начать тренировку", callback_data="menu:start")],
            [
                InlineKeyboardButton(text="📜 История", callback_data="menu:history"),
                InlineKeyboardButton(text="🏠 В меню", callback_data="menu:home"),
            ],
        ]
    )

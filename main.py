import asyncio # Импорт библиотеки для асинхронного программирования в Python
import logging # Импорт стандартного модуля для ведения логов программы

from aiogram import Bot, Dispatcher  # Классы бота (общение с Telegram API) и диспетчера (маршрутизация событий)
from aiogram.fsm.storage.memory import MemoryStorage  # Хранилище состояний диалога (FSM) в оперативной памяти
from aiogram.types import BotCommand  # Класс для описания одной команды в меню "/" Telegram

from config import BOT_TOKEN, DB_PATH, GEMINI_MODELS  # Токен бота, путь к БД и цепочка моделей Gemini из config.py
from db import db  # Готовый экземпляр класса Database для работы с SQLite
from handlers import menu_router, negotiation_router  # Роутеры с обработчиками меню и самого диалога переговоров

logging.basicConfig(  # Глобальная настройка формата и уровня логирования для всего проекта
    level=logging.INFO,  # Выводить сообщения уровня INFO и выше (WARNING, ERROR, CRITICAL)
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",  # Формат строки: время [уровень] модуль: текст
)
logger = logging.getLogger(__name__)  # Создаём логгер с именем текущего файла (__main__ при прямом запуске)


async def set_bot_commands(bot: Bot) -> None:  # Асинхронная функция настройки списка команд в меню Telegram
    await bot.set_my_commands(  # Отправляем список команд на серверы Telegram (появляются в кнопке «Меню»)
        [
            BotCommand(command="start", description="Главное меню и выбор сценария"),  # Команда /start
            BotCommand(command="history", description="История тренировок и прошлые разборы"),  # Команда /history
            BotCommand(command="stats", description="Статистика и прогресс по критериям"),  # Команда /stats
            BotCommand(command="hint", description="Подсказка коуча в ходе диалога"),  # Команда /hint
            BotCommand(command="end", description="Завершить диалог и получить разбор"),  # Команда /end
            BotCommand(command="cancel", description="Отменить текущую тренировку"),  # Команда /cancel
            BotCommand(command="help", description="Как работает тренажёр"),  # Команда /help
        ]
    )


async def main() -> None:  # Главная асинхронная функция запуска бота
    await db.init()  # Создаём таблицы в SQLite (users, sessions, messages, reviews), если их ещё нет
    logger.info("База данных SQLite готова: %s", DB_PATH)  # Пишем в лог путь к готовому файлу базы данных

    bot = Bot(token=BOT_TOKEN)  # Создаём объект бота, авторизованный нашим токеном от @BotFather
    dp = Dispatcher(storage=MemoryStorage())  # Создаём диспетчер и привязываем к нему хранилище FSM в ОЗУ

    dp.include_router(menu_router)  # Подключаем роутер меню первым, чтобы команды /start, /history, /stats ловились раньше
    dp.include_router(negotiation_router)  # Подключаем роутер самого процесса переговоров и общего перехватчика текста

    await set_bot_commands(bot)  # Регистрируем список команд в интерфейсе Telegram
    logger.info(  # Выводим в консоль сообщение о старте и активную цепочку резервных моделей
        "Запускаю тренажёр переговоров (цепочка моделей: %s)...",
        " -> ".join(GEMINI_MODELS),  # Склеиваем список моделей в строку вида "model1 -> model2 -> ..."
    )

    try:  # Блок try/finally нужен, чтобы при остановке бота гарантированно освободить сетевые ресурсы
        await dp.start_polling(bot)  # Запускаем бесконечный цикл Long Polling (бот сам опрашивает Telegram о новых сообщениях)
    finally:  # Выполнится всегда при завершении работы (например, при нажатии Stop или Ctrl+C)
        await bot.session.close()  # Корректно закрываем HTTP-сессию aiohttp без утечек соединений


if __name__ == "__main__":  # Код ниже выполнится только при прямом запуске main.py (а не при его импорте в другой файл)
    asyncio.run(main())  # Создаёт цикл событий asyncio, запускает корутину main() и корректно завершает его при выходе

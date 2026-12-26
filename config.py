import os  # Стандартный модуль для работы с переменными окружения ОС (os.getenv)
from pathlib import Path  # Современный удобный класс для работы с путями к файлам и папкам
from dotenv import load_dotenv  # Функция из пакета python-dotenv, читающая файл .env

load_dotenv()  # Загружает пары КЛЮЧ=ЗНАЧЕНИЕ из файла .env в переменные окружения процесса

BASE_DIR = Path(__file__).resolve().parent  # Абсолютный путь к папке проекта (__file__ — путь к этому config.py, .parent — его папка)

BOT_TOKEN = os.getenv("BOT_TOKEN")  # Читаем токен Telegram-бота из окружения (вернёт None, если не задан)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")  # Читаем API-ключ Google Gemini из окружения

DEFAULT_MODEL_CHAIN = [  # Цепочка моделей по умолчанию: при ошибке 429/503 бот сам переключится на следующую
    "gemini-3.5-flash-lite",  # 1-я (основная): быстрая и экономная модель
    "gemini-3.5-flash",  # 2-я (резерв)
    "gemini-3.8-flash",  # 3-я (резерв)
    "gemini-3.7-flash",  # 4-я (резерв)
    "gemini-3.1-flash-lite",  # 5-я (резерв)
]


def _build_model_chain() -> list[str]:  # Собирает итоговый список моделей с учётом настроек в .env (подчёркивание _ — внутренняя функция)
    custom_chain = os.getenv("GEMINI_MODELS", "").strip()  # Если в .env задан явный список GEMINI_MODELS через запятую, убираем пробелы по краям
    if custom_chain:  # Если строка не пустая
        models = [m.strip() for m in custom_chain.split(",") if m.strip()]  # Разбиваем по запятой, очищаем пробелы и отбрасываем пустые элементы
        if models:  # Если получился непустой список
            return models  # Возвращаем пользовательскую цепочку моделей

    primary = os.getenv("GEMINI_MODEL", "").strip()  # Если в .env указана одна приоритетная модель GEMINI_MODEL
    chain = list(DEFAULT_MODEL_CHAIN)  # Делаем копию списка по умолчанию, чтобы не менять оригинал
    if primary:  # Если приоритетная модель задана
        chain = [primary] + [m for m in chain if m != primary]  # Ставим её на первое место и убираем дубликат из хвоста списка
    return chain  # Возвращаем готовую цепочку моделей


GEMINI_MODELS: list[str] = _build_model_chain()  # Итоговый список моделей
GEMINI_MODEL: str = GEMINI_MODELS[0]  # Самая первая (приоритетная) модель из цепочки

DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "bot_data.db")))  # Путь к файлу SQLite: либо из .env, либо bot_data.db рядом с проектом

if not BOT_TOKEN:  # Проверка на старте: если BOT_TOKEN пустой или None
    raise RuntimeError("Не найден BOT_TOKEN в файле .env")  # Сразу останавливаем запуск с понятной ошибкой (fail-fast)
if not GEMINI_API_KEY:  # То же самое для ключа Gemini
    raise RuntimeError("Не найден GEMINI_API_KEY в файле .env")  # Лучше упасть сразу при старте, чем на первом сообщении пользователя

TELEGRAM_MAX_LEN = 4096  # Жёсткий лимит Telegram на длину одного текстового сообщения (в символах)
MAX_DIALOG_TURNS = 20  # Максимум реплик пользователя в одной тренировке (защита от бесконечного роста контекста и токенов)
MIN_USER_TURNS_FOR_REVIEW = 2  # Минимум реплик пользователя, чтобы коуч мог сделать осмысленный разбор диалога

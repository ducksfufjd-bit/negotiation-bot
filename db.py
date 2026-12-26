import asyncio  # Для asyncio.to_thread: выносим синхронные вызовы SQLite в фоновый поток
from contextlib import contextmanager  # Декоратор для создания контекстного менеджера _connect() (работает с with)
from datetime import datetime, timezone  # Для записи даты и времени событий в UTC
from pathlib import Path  # Удобная работа с путём к файлу базы данных
import sqlite3  # Встроенная библиотека Python для работы с локальной БД SQLite
from typing import Any, Iterator  # Подсказки типов (Any — любое значение, Iterator — для contextmanager)

from config import DB_PATH  # Путь к файлу bot_data.db из config.py


def _utc_now() -> str:  # Вспомогательная функция: возвращает текущее время в UTC строкой "ГГГГ-ММ-ДД ЧЧ:ММ:СС"
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class Database:
    """Асинхронная обёртка над локальной SQLite для хранения сессий, переписок и разборов."""

    def __init__(self, path: Path = DB_PATH) -> None:  # Конструктор: запоминает путь к файлу БД
        self.path = Path(path)

    @contextmanager  # Превращает метод в контекстный менеджер, чтобы использовать: with self._connect() as conn:
    def _connect(self) -> Iterator[sqlite3.Connection]:  # Открывает соединение, коммитит изменения и ГАРАНТИРОВАННО закрывает файл
        conn = sqlite3.connect(self.path)  # Открываем файл SQLite
        conn.row_factory = sqlite3.Row  # Позволяет обращаться к столбцам по имени (row["id"]), а не по индексу (row[0])
        conn.execute("PRAGMA foreign_keys = ON;")  # Включаем проверку внешних ключей (в SQLite по умолчанию она выключена!)
        try:
            yield conn  # Отдаём открытое соединение внутрь блока with
            conn.commit()  # Если внутри with не было ошибок — сохраняем транзакцию на диск
        except Exception:
            conn.rollback()  # Если случилась ошибка — откатываем незавершённые изменения
            raise  # Пробрасываем ошибку дальше, чтобы не скрывать баги
        finally:
            conn.close()  # Всегда закрываем соединение (важно для Windows, чтобы файл БД не оставался заблокированным)

    def _init_sync(self) -> None:  # Синхронное создание таблиц и индексов при старте бота
        self.path.parent.mkdir(parents=True, exist_ok=True)  # Создаём родительскую папку, если её ещё нет
        with self._connect() as conn:  # Открываем соединение и выполняем SQL-скрипт создания схемы
            conn.executescript(  # executescript позволяет выполнить несколько CREATE TABLE за один вызов
                """
                CREATE TABLE IF NOT EXISTS users (
                    tg_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(tg_id),
                    scenario_id TEXT NOT NULL,
                    scenario_emoji TEXT NOT NULL,
                    scenario_title TEXT NOT NULL,
                    difficulty_id TEXT NOT NULL,
                    user_role TEXT NOT NULL,
                    bot_role TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    bot_persona TEXT NOT NULL,
                    opening_line TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    user_turns INTEGER NOT NULL DEFAULT 0,
                    hints_used INTEGER NOT NULL DEFAULT 0,
                    model_used TEXT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL UNIQUE REFERENCES sessions(id) ON DELETE CASCADE,
                    overall_score INTEGER NOT NULL,
                    goal_status TEXT NOT NULL,
                    argumentation INTEGER NOT NULL,
                    confidence_boundaries INTEGER NOT NULL,
                    empathy_tone INTEGER NOT NULL,
                    objection_handling INTEGER NOT NULL,
                    goal_achievement INTEGER NOT NULL,
                    review_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
                """
            )

    async def init(self) -> None:  # Асинхронная обёртка: запускает _init_sync в отдельном потоке, не блокируя event loop
        await asyncio.to_thread(self._init_sync)

    def _upsert_user_sync(self, tg_id: int, username: str | None, full_name: str) -> None:  # Upsert = INSERT или UPDATE при совпадении tg_id
        with self._connect() as conn:
            conn.execute(  # Знаки ? — параметризованный запрос (защита от SQL-инъекций)
                """
                INSERT INTO users (tg_id, username, full_name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(tg_id) DO UPDATE SET
                    username = excluded.username,
                    full_name = excluded.full_name
                """,
                (tg_id, username, full_name, _utc_now()),
            )

    async def upsert_user(self, tg_id: int, username: str | None, full_name: str) -> None:  # Сохраняет нового пользователя или обновляет его имя/ник
        await asyncio.to_thread(self._upsert_user_sync, tg_id, username, full_name)

    def _create_session_sync(  # Создаёт новую тренировку в sessions и сразу пишет стартовую реплику бота в messages
        self,
        user_id: int,
        scenario_id: str,
        scenario_emoji: str,
        scenario_title: str,
        difficulty_id: str,
        user_role: str,
        bot_role: str,
        goal: str,
        bot_persona: str,
        opening_line: str,
    ) -> int:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sessions (
                    user_id, scenario_id, scenario_emoji, scenario_title, difficulty_id,
                    user_role, bot_role, goal, bot_persona, opening_line,
                    status, started_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (
                    user_id,
                    scenario_id,
                    scenario_emoji,
                    scenario_title,
                    difficulty_id,
                    user_role,
                    bot_role,
                    goal,
                    bot_persona,
                    opening_line,
                    now,
                ),
            )
            session_id = int(cur.lastrowid)  # Получаем автоматически сгенерированный ID только что созданной сессии
            conn.execute(  # Записываем первую (вступительную) реплику собеседника в таблицу messages
                """
                INSERT INTO messages (session_id, role, text, created_at)
                VALUES (?, 'model', ?, ?)
                """,
                (session_id, opening_line, now),
            )
            return session_id  # Возвращаем ID сессии, чтобы сохранить его в FSM пользователя

    async def create_session(  # Асинхронный запуск новой сессии (вызывается из negotiation.py)
        self,
        user_id: int,
        scenario_id: str,
        scenario_emoji: str,
        scenario_title: str,
        difficulty_id: str,
        user_role: str,
        bot_role: str,
        goal: str,
        bot_persona: str,
        opening_line: str,
    ) -> int:
        return await asyncio.to_thread(
            self._create_session_sync,
            user_id,
            scenario_id,
            scenario_emoji,
            scenario_title,
            difficulty_id,
            user_role,
            bot_role,
            goal,
            bot_persona,
            opening_line,
        )

    def _add_exchange_sync(  # В одной транзакции сохраняет реплику пользователя, ответ бота и увеличивает счётчик ходов
        self,
        session_id: int,
        user_text: str,
        model_text: str,
        model_used: str,
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(  # 1. Сохраняем сообщение пользователя
                "INSERT INTO messages (session_id, role, text, created_at) VALUES (?, 'user', ?, ?)",
                (session_id, user_text, now),
            )
            conn.execute(  # 2. Сохраняем ответ ИИ-собеседника
                "INSERT INTO messages (session_id, role, text, created_at) VALUES (?, 'model', ?, ?)",
                (session_id, model_text, now),
            )
            conn.execute(  # 3. Увеличиваем счётчик ходов user_turns и запоминаем сработавшую модель Gemini
                """
                UPDATE sessions
                SET user_turns = user_turns + 1, model_used = ?
                WHERE id = ?
                """,
                (model_used, session_id),
            )

    async def add_exchange(  # Асинхронная запись пары сообщений «пользователь → модель»
        self,
        session_id: int,
        user_text: str,
        model_text: str,
        model_used: str,
    ) -> None:
        await asyncio.to_thread(self._add_exchange_sync, session_id, user_text, model_text, model_used)

    def _increment_hints_sync(self, session_id: int) -> None:  # Увеличивает счётчик использованных подсказок коуча на 1
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET hints_used = hints_used + 1 WHERE id = ?",
                (session_id,),
            )

    async def increment_hints(self, session_id: int) -> None:  # Асинхронная обёртка для счётчика подсказок
        await asyncio.to_thread(self._increment_hints_sync, session_id)

    def _cancel_session_sync(self, session_id: int) -> None:  # Помечает активную сессию как 'cancelled' (если пользователь нажал Отменить или /start)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET status = 'cancelled', finished_at = ?
                WHERE id = ? AND status = 'active'
                """,
                (_utc_now(), session_id),
            )

    async def cancel_session(self, session_id: int) -> None:  # Асинхронная отмена сессии
        await asyncio.to_thread(self._cancel_session_sync, session_id)

    def _finish_session_sync(  # Завершает тренировку: ставит status='finished' и сохраняет оценки + полный JSON-разбор в reviews
        self,
        session_id: int,
        overall_score: int,
        goal_status: str,
        argumentation: int,
        confidence_boundaries: int,
        empathy_tone: int,
        objection_handling: int,
        goal_achievement: int,
        review_json: str,
        model_used: str,
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET status = 'finished', finished_at = ?, model_used = ?
                WHERE id = ?
                """,
                (now, model_used, session_id),
            )
            conn.execute(
                """
                INSERT INTO reviews (
                    session_id, overall_score, goal_status,
                    argumentation, confidence_boundaries, empathy_tone,
                    objection_handling, goal_achievement, review_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    overall_score = excluded.overall_score,
                    goal_status = excluded.goal_status,
                    argumentation = excluded.argumentation,
                    confidence_boundaries = excluded.confidence_boundaries,
                    empathy_tone = excluded.empathy_tone,
                    objection_handling = excluded.objection_handling,
                    goal_achievement = excluded.goal_achievement,
                    review_json = excluded.review_json,
                    created_at = excluded.created_at
                """,
                (
                    session_id,
                    overall_score,
                    goal_status,
                    argumentation,
                    confidence_boundaries,
                    empathy_tone,
                    objection_handling,
                    goal_achievement,
                    review_json,
                    now,
                ),
            )

    async def finish_session(  # Асинхронное сохранение финального разбора
        self,
        session_id: int,
        overall_score: int,
        goal_status: str,
        argumentation: int,
        confidence_boundaries: int,
        empathy_tone: int,
        objection_handling: int,
        goal_achievement: int,
        review_json: str,
        model_used: str,
    ) -> None:
        await asyncio.to_thread(
            self._finish_session_sync,
            session_id,
            overall_score,
            goal_status,
            argumentation,
            confidence_boundaries,
            empathy_tone,
            objection_handling,
            goal_achievement,
            review_json,
            model_used,
        )

    def _get_history_sync(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:  # Последние N завершённых тренировок (JOIN sessions + reviews)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    s.id,
                    s.scenario_id,
                    s.scenario_emoji,
                    s.scenario_title,
                    s.difficulty_id,
                    s.user_turns,
                    s.finished_at,
                    r.overall_score,
                    r.goal_status
                FROM sessions s
                JOIN reviews r ON r.session_id = s.id
                WHERE s.user_id = ? AND s.status = 'finished'
                ORDER BY s.id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]  # Превращаем объекты sqlite3.Row в обычные Python-словари

    async def get_history(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:  # Асинхронное чтение списка истории для /history
        return await asyncio.to_thread(self._get_history_sync, user_id, limit)

    def _get_session_with_review_sync(  # Загружает одну сессию и её разбор (проверяет user_id, чтобы нельзя было открыть чужую)
        self, session_id: int, user_id: int
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(  # LEFT JOIN: вернёт сессию даже если разбора ещё нет (например, для повтора)
                """
                SELECT
                    s.*,
                    r.overall_score,
                    r.goal_status,
                    r.review_json
                FROM sessions s
                LEFT JOIN reviews r ON r.session_id = s.id
                WHERE s.id = ? AND s.user_id = ?
                """,
                (session_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    async def get_session_with_review(  # Асинхронное чтение одной сессии (для открытия разбора и кнопки «Повторить»)
        self, session_id: int, user_id: int
    ) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get_session_with_review_sync, session_id, user_id)

    def _get_session_messages_sync(  # Загружает всю переписку конкретной сессии в хронологическом порядке (ORDER BY id ASC)
        self, session_id: int, user_id: int
    ) -> list[dict[str, str]]:
        with self._connect() as conn:
            owner = conn.execute(  # Сначала проверяем, что эта сессия действительно принадлежит данному пользователю
                "SELECT 1 FROM sessions WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
            if not owner:  # Если сессия чужая или не существует — возвращаем пустой список
                return []
            rows = conn.execute(
                """
                SELECT role, text
                FROM messages
                WHERE session_id = ?
                ORDER BY id ASC
                """,
                (session_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    async def get_session_messages(  # Асинхронное чтение переписки для кнопки «Показать переписку»
        self, session_id: int, user_id: int
    ) -> list[dict[str, str]]:
        return await asyncio.to_thread(self._get_session_messages_sync, session_id, user_id)

    def _get_user_stats_sync(self, user_id: int) -> dict[str, Any]:  # Собирает всю аналитику для /stats четырьмя SQL-запросами
        with self._connect() as conn:
            # Запрос 1: общие счётчики тренировок, реплик и подсказок (COALESCE превращает NULL в 0)
            totals = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_sessions,
                    SUM(CASE WHEN status = 'finished' THEN 1 ELSE 0 END) AS finished_sessions,
                    SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_sessions,
                    COALESCE(SUM(user_turns), 0) AS total_turns,
                    COALESCE(SUM(hints_used), 0) AS total_hints
                FROM sessions
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()

            # Запрос 2: средние баллы (AVG), лучший балл (MAX) и подсчёт достигнутых целей
            avgs = conn.execute(
                """
                SELECT
                    COUNT(*) AS reviewed_count,
                    ROUND(AVG(r.overall_score), 1) AS avg_overall,
                    MAX(r.overall_score) AS best_score,
                    ROUND(AVG(r.argumentation), 1) AS avg_argumentation,
                    ROUND(AVG(r.confidence_boundaries), 1) AS avg_confidence,
                    ROUND(AVG(r.empathy_tone), 1) AS avg_empathy,
                    ROUND(AVG(r.objection_handling), 1) AS avg_objections,
                    ROUND(AVG(r.goal_achievement), 1) AS avg_goal,
                    SUM(CASE WHEN LOWER(r.goal_status) = 'достигнута' THEN 1 ELSE 0 END) AS goals_achieved,
                    SUM(CASE WHEN LOWER(r.goal_status) LIKE 'частично%' THEN 1 ELSE 0 END) AS goals_partial
                FROM reviews r
                JOIN sessions s ON s.id = r.session_id
                WHERE s.user_id = ?
                """,
                (user_id,),
            ).fetchone()

            # Запрос 3: группировка (GROUP BY) по сценариям — сколько раз пройден и средний балл
            by_scenario = conn.execute(
                """
                SELECT
                    s.scenario_emoji,
                    s.scenario_title,
                    COUNT(*) AS attempts,
                    ROUND(AVG(r.overall_score), 1) AS avg_score
                FROM sessions s
                JOIN reviews r ON r.session_id = s.id
                WHERE s.user_id = ? AND s.status = 'finished'
                GROUP BY s.scenario_id, s.scenario_title
                ORDER BY attempts DESC, avg_score DESC
                LIMIT 6
                """,
                (user_id,),
            ).fetchall()

            # Запрос 4: последние 6 оценок — нужны в menu.py для расчёта динамики (рост/спад)
            recent_scores = conn.execute(
                """
                SELECT r.overall_score
                FROM reviews r
                JOIN sessions s ON s.id = r.session_id
                WHERE s.user_id = ?
                ORDER BY s.id DESC
                LIMIT 6
                """,
                (user_id,),
            ).fetchall()

            return {
                "totals": dict(totals) if totals else {},
                "avgs": dict(avgs) if avgs else {},
                "by_scenario": [dict(row) for row in by_scenario],
                "recent_scores": [row["overall_score"] for row in recent_scores],
            }

    async def get_user_stats(self, user_id: int) -> dict[str, Any]:  # Асинхронное получение статистики для /stats
        return await asyncio.to_thread(self._get_user_stats_sync, user_id)


db = Database()  # Создаём один общий экземпляр БД на весь проект (импортируется в main.py и handlers)

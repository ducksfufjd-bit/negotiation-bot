from aiogram.fsm.state import State, StatesGroup  # Классы для описания состояний конечного автомата (FSM) в aiogram


class NegotiationStates(StatesGroup):  # Группа состояний пользователя — на каком шаге он сейчас находится
    choosing_scenario = State()  # Шаг 1: пользователь смотрит список и выбирает сценарий
    entering_custom_scenario = State()  # Шаг 1б: пользователь нажал «Свой сценарий» и вводит описание ситуации текстом
    choosing_difficulty = State()  # Шаг 2: сценарий выбран (или создан), пользователь выбирает сложность
    in_dialog = State()  # Шаг 3: идут активные переговоры — все текстовые сообщения летят в Gemini как реплики

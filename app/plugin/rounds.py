from html import escape
from threading import Lock, RLock
from uuid import uuid4

from telebot import apihelper, types

from config import Messages
from plugin.bot_instance import bot
from plugin.roles import admin_ids, is_admin
from plugin.shuffle import Shuffle
from plugin.user import User


class RoundState:
    """In-memory collection, roster and history; transport never holds lock."""

    def __init__(self):
        self.lock = RLock()
        # Serialize control publication so a slower join cannot display an older count.
        self.publication_lock = Lock()
        self.phase = "idle"
        self.token = None
        self.participant_ids = set()
        self.previous_pairs = set()
        self.controls = {}
        self.distributing = False


round_state = RoundState()


def _organizers():
    return sorted({user_id for user_id in admin_ids() if isinstance(user_id, int) and user_id > 0})


def _private_actor(message, actor):
    return (
        message is not None and actor is not None
        and message.chat.type == "private" and message.chat.id == actor.id
        and actor.id > 0
    )


def _admin_message(message):
    if _private_actor(message, message.from_user) and is_admin(message.from_user.id):
        return True
    bot.send_message(message.chat.id, "У вас нет прав для выполнения этой команды.")
    return False


def _eligible(user):
    return (
        user.user_id > 0 and not is_admin(user.user_id) and user.registered
        and isinstance(user.interesting_fact, str)
        and 1 <= len(user.interesting_fact.strip()) <= 500
    )


def _controls(token, phase):
    markup = types.InlineKeyboardMarkup(row_width=1)
    if phase == "collecting":
        markup.add(
            types.InlineKeyboardButton("Обновить количество", callback_data=f"round_refresh:{token}"),
            types.InlineKeyboardButton("Начать раунд", callback_data=f"round_start:{token}"),
        )
    elif phase == "started":
        markup.add(types.InlineKeyboardButton("Следующий раунд", callback_data=f"round_reroll:{token}"))
    return markup


def _publish_controls():
    """Called with publication_lock; snapshot state before any Telegram I/O."""
    with round_state.lock:
        phase = round_state.phase
        token = round_state.token
        count = len(round_state.participant_ids)
        controls = dict(round_state.controls)
    if phase == "idle":
        text = "Сбор участников ещё не открыт. Используйте /random."
    elif phase == "collecting":
        text = (
            f"Регистрация в раунд открыта. Подтвердило участие: {count} человек.\n\n"
            "/update — обновить количество\n/end_random — завершить сбор и начать раунд"
        )
    else:
        text = f"Регистрация завершена. Участников: {count}.\n/random_again — следующий раунд"
    markup = _controls(token, phase)
    for organizer in _organizers():
        previous = controls.get(organizer)
        if previous is not None and previous[1] == text:
            continue
        if previous is not None:
            try:
                bot.edit_message_text(text, organizer, previous[0], reply_markup=markup)
            except apihelper.ApiTelegramException as error:
                if error.error_code != 400 or "message is not modified" not in error.description.lower():
                    raise
        if previous is None:
            message = bot.send_message(organizer, text, reply_markup=markup)
            if message is None:
                continue
            message_id = message.message_id
        else:
            message_id = previous[0]
        with round_state.lock:
            round_state.controls[organizer] = (message_id, text)


def _open_collection(chat_id):
    with round_state.publication_lock:
        with round_state.lock:
            if round_state.phase == "collecting":
                error = "Сбор участников уже открыт. Используйте /update или /end_random."
            elif round_state.distributing:
                error = "Дождитесь завершения распределения."
            else:
                error = None
                round_state.phase = "collecting"
                round_state.token = uuid4().hex
                round_state.participant_ids.clear()
                round_state.previous_pairs.clear()
                round_state.controls.clear()
                token = round_state.token
        if error:
            bot.send_message(chat_id, error)
            return
        _publish_controls()
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("я здесь", callback_data=f"round_join:{token}"))
        for user in User.get_all():
            if user.user_id > 0 and user.registered:
                User.send_to_participant(user.user_id, Messages.MATCHING_START, reply_markup=markup)


def open_collection(message):
    if _admin_message(message):
        _open_collection(message.chat.id)


def show_count(message):
    if _admin_message(message):
        with round_state.publication_lock:
            _publish_controls()
            with round_state.lock:
                count = len(round_state.participant_ids)
            bot.send_message(message.chat.id, f"Подтвердило участие: {count} человек")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("round_join:"))
def join_round(call):
    if not _private_actor(call.message, call.from_user):
        bot.answer_callback_query(call.id, "Подтвердить участие можно только в личном чате.")
        return
    user_id = call.from_user.id
    if is_admin(user_id):
        bot.answer_callback_query(call.id, "Эта кнопка доступна участникам.")
        return
    token = call.data.partition(":")[2]
    with round_state.publication_lock:
        with round_state.lock:
            if token != round_state.token:
                error = "Это приглашение устарело. Дождитесь нового приглашения."
            elif round_state.phase != "collecting":
                error = "Сбор участников уже завершён."
            else:
                user = User(user_id)
                if not user.registered:
                    error = "Сначала пройди регистрацию через /start."
                elif not _eligible(user):
                    error = "Добавь интересный факт в профиль через /start."
                elif user_id in round_state.participant_ids:
                    error = "Ты уже в списке участников!"
                else:
                    error = None
                    round_state.participant_ids.add(user_id)
        if error:
            bot.answer_callback_query(call.id, error)
            return
        bot.answer_callback_query(call.id, "Ты в списке участников!")
        bot.edit_message_text(
            "Вы добавлены в список участников! Пожалуйста, подождите, пока все зарегистрируются",
            call.message.chat.id, call.message.message_id, reply_markup=None,
        )
        _publish_controls()


def _html_chunks(text, limit=3900):
    """Split plain text by Telegram's UTF-16 limit before escaping HTML."""
    chunk = []
    length = 0
    for character in text:
        units = 2 if ord(character) > 0xFFFF else 1
        if length + units > limit:
            yield escape("".join(chunk))
            chunk = []
            length = 0
        chunk.append(character)
        length += units
    if chunk:
        yield escape("".join(chunk))


def _deliver(pairs):
    roster = []
    table = 0
    for first, second in pairs:
        if second is None:
            User.send_to_participant(
                first.user_id,
                "✨Счастливый билет✨\n\nПодойди к организаторам мероприятия, "
                "они подберут идеальную пару для тебя!",
            )
            roster.append(f"Без пары: {first.name or '—'} — нужна помощь организаторов")
            continue
        table += 1
        User.send_to_participant(
            first.user_id,
            f"🪑 Ты остаёшься за столом. Номер стола: {table}\n\n"
            f"Твоя пара: {escape(second.name or '—')}\n"
            f"Интересный факт: {escape(second.interesting_fact)}\n\nХорошего знакомства 🥰",
        )
        User.send_to_participant(
            second.user_id,
            f"🚶 Подойди к своей паре: {escape(first.name or '—')}\n"
            f"Интересный факт: {escape(first.interesting_fact)}\n\nХорошего знакомства 🥰",
        )
        roster.append(f"🪑{first.name or '—'} {table} {second.name or '—'} 🚶")
    for organizer in _organizers():
        for text in _html_chunks("\n".join(roster)):
            bot.send_message(organizer, text)


def _distribute(chat_id, reroll=False, token=None):
    with round_state.lock:
        if token is not None and token != round_state.token:
            error = "Эта кнопка устарела."
        elif round_state.distributing:
            error = "Распределение уже выполняется."
        elif reroll and round_state.phase != "started":
            error = "Сначала завершите сбор участников через /end_random."
        elif not reroll and round_state.phase != "collecting":
            error = "Нет открытого сбора участников. Используйте /random."
        else:
            participants = [User(user_id) for user_id in sorted(round_state.participant_ids)]
            participants = [user for user in participants if _eligible(user)]
            if len(participants) < 2:
                error = (
                    "Для нового раунда нужно хотя бы 2 участника с заполненным профилем."
                    if reroll else
                    "Нужно хотя бы 2 участника с заполненным профилем. Сбор пока не завершён."
                )
            else:
                error = None
                round_state.distributing = True
                round_state.phase = "started"
                if not reroll:
                    round_state.participant_ids = {user.user_id for user in participants}
                history = set(round_state.previous_pairs)
    if error:
        bot.send_message(chat_id, error)
        return
    try:
        pairs = Shuffle(participants, history)
        with round_state.lock:
            round_state.previous_pairs.update(
                frozenset((first.user_id, second.user_id))
                for first, second in pairs if second is not None
            )
        with round_state.publication_lock:
            _publish_controls()
            _deliver(pairs)
    finally:
        with round_state.lock:
            round_state.distributing = False


def start_round(message):
    if _admin_message(message):
        _distribute(message.chat.id)


def reroll_round(message):
    if _admin_message(message):
        _distribute(message.chat.id, reroll=True)


@bot.callback_query_handler(func=lambda call: bool(call.data) and (
    call.data.startswith(("round_refresh:", "round_start:", "round_reroll:"))
    or call.data in ("round_new", "round_count", "round_reroll")
))
def round_control_callback(call):
    if not _private_actor(call.message, call.from_user) or not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "У вас нет прав для выполнения этой команды.")
        return
    action, _, token = call.data.partition(":")
    if token:
        with round_state.lock:
            stale = token != round_state.token
        if stale:
            bot.answer_callback_query(call.id, "Эта кнопка устарела.")
            return
    bot.answer_callback_query(call.id)
    chat_id = call.from_user.id
    if action == "round_new":
        _open_collection(chat_id)
    elif action == "round_start":
        _distribute(chat_id, token=token)
    elif action == "round_reroll":
        _distribute(chat_id, reroll=True, token=token or None)
    else:
        with round_state.publication_lock:
            with round_state.lock:
                if token and token != round_state.token:
                    return
            _publish_controls()

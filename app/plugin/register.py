import re
from html import escape
from unicodedata import normalize

from telebot import types

from config import Messages
from plugin.bot_instance import bot
from plugin.roles import is_admin
from plugin.user import User


def registration_summary(name, age, gender, faculty, course, interesting_fact, agree_upload):
    return Messages.REGISTRATION_CONFIRM.format(
        escape(name or "—"),
        age if age is not None else "—",
        {"man": "Парень", "woman": "Девушка"}.get(gender, "—"),
        escape(faculty or "—"),
        course if course is not None else "—",
        escape(interesting_fact or "—"),
        {True: "Да", False: "Нет"}.get(agree_upload, "—"),
    )


def ask(message, prompt, handler, **kwargs):
    if is_admin(message.chat.id):
        return
    bot.send_message(message.chat.id, prompt, **kwargs)
    bot.register_next_step_handler(message, handler)


def begin_registration(message: types.Message):
    if not User.begin_registration(message.chat.id):
        return
    bot.clear_step_handler_by_chat_id(message.chat.id)
    ask(message, Messages.ENTER_NAME, start_reg_name)


def advance(message, step, next_step, **fields):
    if is_admin(message.chat.id):
        return False
    if User.advance_registration(message.chat.id, step, next_step, **fields):
        return True
    bot.send_message(message.chat.id, "Открой /start, чтобы продолжить регистрацию.")
    return False


def start_reg_name(message: types.Message):
    words = normalize("NFC", message.text or "").split()
    name = " ".join(words)
    if len(words) != 2 or len(name) > 200 or not all(
        part.isalpha() for word in words for part in re.split(r"[-‐‑'’]", word)
    ):
        ask(
            message,
            "Введи фамилию и имя двумя словами. Например, Иванов-Петров Иван.",
            start_reg_name,
        )
    elif advance(message, "name", "age", name=name):
        ask(message, Messages.ENTER_AGE, start_reg_age)


def start_reg_age(message: types.Message):
    age = positive_number(message.text)
    if age is None:
        ask(message, "Введи возраст целым положительным числом.", start_reg_age)
        return
    if not advance(message, "age", "gender", age=age):
        return

    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton(Messages.GENDER_WOMAN, callback_data="gender_woman"),
        types.InlineKeyboardButton(Messages.GENDER_MAN, callback_data="gender_man"),
    )
    bot.send_message(message.chat.id, Messages.ENTER_GENDER, reply_markup=markup)


def positive_number(text):
    text = (text or "").strip()
    if text.isdecimal() and len(text) <= 3:
        return int(text) or None
    return None


def private_callback(call):
    if not call.message or call.message.chat.id != call.from_user.id:
        return False
    if is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Эта кнопка доступна участникам.")
        return False
    return True


def close_button(call):
    bot.answer_callback_query(call.id)
    bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)


@bot.callback_query_handler(func=lambda call: call.data in ("gender_woman", "gender_man"))
def start_reg_gender(call: types.CallbackQuery):
    if not private_callback(call):
        return
    gender = call.data.split("_", 1)[1]
    if not User.advance_registration(call.from_user.id, "gender", "faculty", gender=gender):
        bot.answer_callback_query(call.id, "Открой /start, чтобы продолжить регистрацию.")
        return
    close_button(call)
    ask(call.message, Messages.ENTER_FACULTY, start_reg_faculty)


def start_reg_faculty(message: types.Message):
    faculty = (message.text or "").strip()
    if not faculty or len(faculty) > 200:
        ask(message, Messages.ENTER_FACULTY, start_reg_faculty)
    elif advance(message, "faculty", "course", faculty=faculty):
        ask(message, Messages.ENTER_COURSE, start_reg_course)


def start_reg_course(message: types.Message):
    course = positive_number(message.text)
    if course is None:
        ask(message, "Введи номер курса целым положительным числом.", start_reg_course)
        return
    if advance(message, "course", "interesting_fact", course=course):
        ask(message, Messages.ENTER_INTERESTING_FACT, start_reg_interesting_fact)


def start_reg_interesting_fact(message: types.Message):
    interesting_fact = (message.text or "").strip()
    if not interesting_fact or len(interesting_fact) > 500:
        ask(message, Messages.ENTER_INTERESTING_FACT, start_reg_interesting_fact)
        return
    if not advance(message, "interesting_fact", "consent", interesting_fact=interesting_fact):
        return

    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("Согласен", callback_data="upload_agree"),
        types.InlineKeyboardButton("Не согласен", callback_data="upload_skip"),
    )
    bot.send_message(message.chat.id, Messages.ENTER_AGREE_UPLOAD, reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data in ("upload_agree", "upload_skip"))
def start_agree_upload(call: types.CallbackQuery):
    if not private_callback(call):
        return
    updated = User.advance_registration(
        call.from_user.id, "consent", "confirm", agree_upload=call.data == "upload_agree"
    )
    if not updated:
        bot.answer_callback_query(call.id, "Открой /start, чтобы продолжить регистрацию.")
        return
    close_button(call)
    draft = updated["registration"]
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("Всё верно!", callback_data="registration_confirm"),
        types.InlineKeyboardButton("Изменить", callback_data="registration_change"),
    )
    bot.send_message(
        call.message.chat.id,
        registration_summary(
            draft["name"], draft["age"], draft["gender"], draft["faculty"],
            draft["course"], draft.get("interesting_fact"), draft["agree_upload"],
        ),
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda call: call.data in ("registration_change", "registration_skip"))
def handle_registration_menu(call: types.CallbackQuery):
    if private_callback(call):
        close_button(call)
        if call.data == "registration_change":
            begin_registration(call.message)


@bot.callback_query_handler(func=lambda call: call.data == "registration_confirm")
def confirm_registration(call: types.CallbackQuery):
    """Confirm registration, then send the event invitation separately."""
    if not private_callback(call):
        return
    if not User.finish_registration(call.from_user.id):
        bot.answer_callback_query(call.id, "Открой /start, чтобы проверить регистрацию.")
        return
    close_button(call)
    bot.send_message(call.message.chat.id, Messages.REGISTRATION_FINISHED)
    bot.send_message(call.message.chat.id, Messages.REGISTRATION_INVITATION)


@bot.callback_query_handler(func=lambda call: (call.data or "").startswith("test_"))
def outdated_registration_button(call: types.CallbackQuery):
    if private_callback(call):
        bot.answer_callback_query(call.id, "Продолжи регистрацию через /start.")

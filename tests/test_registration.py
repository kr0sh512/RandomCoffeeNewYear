from html import escape
from itertools import count

import pytest
from openpyxl import load_workbook
from telebot import types


_event_ids = count(1)
USER_ID = 101


def message(text, user_id=USER_ID):
    payload = {
        "message_id": next(_event_ids),
        "date": 0,
        "chat": {"id": user_id, "type": "private"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Участник"},
    }
    if text is not None:
        payload["text"] = text
    return types.Message.de_json(payload)


def callback(data, user_id=USER_ID):
    return types.CallbackQuery.de_json({
        "id": str(next(_event_ids)),
        "from": {"id": user_id, "is_bot": False, "first_name": "Участник"},
        "chat_instance": "registration-test",
        "message": {
            "message_id": next(_event_ids),
            "date": 0,
            "chat": {"id": user_id, "type": "private"},
            "from": {"id": 999999, "is_bot": True, "first_name": "Бот"},
            "text": "Анкета",
        },
        "data": data,
    })


def through_course(app, *, start=True, name="Иванов-Петров Иван", user_id=USER_ID):
    if start:
        app.main.start_message(message("/start", user_id))
    app.register.start_reg_name(message(name, user_id))
    app.register.start_reg_age(message("21", user_id))
    app.register.start_reg_gender(callback("gender_man", user_id))
    app.register.start_reg_faculty(message("ВМК", user_id))
    app.register.start_reg_course(message("3", user_id))


def profile(**overrides):
    return {
        "name": "Петров Пётр",
        "age": 24,
        "gender": "man",
        "faculty": "Физический",
        "course": 5,
        "interesting_fact": "Играю на скрипке",
        "agree_upload": False,
        "registered": True,
        "appearance": 1,
        **overrides,
    }


@pytest.mark.parametrize("name, expected", [
    ("Иванов Иван", "Иванов Иван"),
    ("  Иванов-Петров   Иван  ", "Иванов-Петров Иван"),
    ("Иванов Анна-Мария", "Иванов Анна-Мария"),
    ("Иванов‐Петров Анна‑Мария", "Иванов‐Петров Анна‑Мария"),
])
def test_two_part_names_advance_to_age(bot_app, name, expected):
    bot_app.main.start_message(message("/start"))

    bot_app.register.start_reg_name(message(name))

    draft = bot_app.db["Users"].find_one({"_id": USER_ID})["registration"]
    assert draft == {"step": "age", "name": expected}


@pytest.mark.parametrize("name", [
    None, "", "  ", "Иванов", "Иванов Иван Иванович", "Иванов Иван2",
    "Иванов- Иван", "-Иванов Иван", "Иванов--Петров Иван", "<b>Иванов</b> Иван",
    "И" * 200 + " Иван",
])
def test_malformed_names_reprompt_without_advancing(bot_app, name):
    bot_app.main.start_message(message("/start"))

    bot_app.register.start_reg_name(message(name))

    assert bot_app.db["Users"].find_one({"_id": USER_ID})["registration"] == {"step": "name"}
    assert not bot_app.User(USER_ID).registered


@pytest.mark.parametrize("fact", [None, "", " \n\t ", "я" * 501])
def test_interesting_fact_is_mandatory_and_invalid_input_reprompts(bot_app, fact):
    through_course(bot_app)
    record = bot_app.db["Users"].find_one({"_id": USER_ID})
    assert record["registration"]["step"] == "interesting_fact"

    bot_app.register.start_reg_interesting_fact(message(fact))

    record = bot_app.db["Users"].find_one({"_id": USER_ID})
    assert record["registration"]["step"] == "interesting_fact"
    assert "interesting_fact" not in record["registration"]
    bot_app.register.start_agree_upload(callback("upload_agree"))
    bot_app.register.confirm_registration(callback("registration_confirm"))
    assert not bot_app.User(USER_ID).registered
    assert "interesting_fact" not in bot_app.db["Users"].find_one({"_id": USER_ID})
    assert "/start" in bot_app.callbacks[-1].text


@pytest.mark.parametrize("fact", ["Умею жонглировать", "я" * 500])
def test_fact_is_trimmed_saved_in_draft_then_confirmed_profile(bot_app, fact):
    through_course(bot_app)

    bot_app.register.start_reg_interesting_fact(message(" \n" + fact + "\t "))

    record = bot_app.db["Users"].find_one({"_id": USER_ID})
    assert record["registration"]["step"] == "consent"
    assert record["registration"]["interesting_fact"] == fact
    assert "interesting_fact" not in record
    assert not bot_app.User(USER_ID).registered
    bot_app.register.start_agree_upload(callback("upload_skip"))
    assert fact in bot_app.sent[-1].text
    assert "registration_confirm" in {
        button.callback_data
        for row in bot_app.sent[-1].reply_markup.keyboard
        for button in row
    }

    bot_app.register.confirm_registration(callback("registration_confirm"))

    user = bot_app.User(USER_ID)
    assert user.registered
    assert user.interesting_fact == fact
    assert user.name == "Иванов-Петров Иван"
    assert user.agree_upload is False
    assert "registration" not in bot_app.db["Users"].find_one({"_id": USER_ID})


@pytest.mark.parametrize("fact_fields", [{}, {"interesting_fact": None},
    {"interesting_fact": " \n "}, {"interesting_fact": "я" * 501}])
def test_old_incomplete_confirmation_cannot_register(bot_app, fact_fields):
    draft = {key: value for key, value in profile().items()
             if key not in ("registered", "appearance", "interesting_fact")}
    draft.update(step="confirm", **fact_fields)
    bot_app.db["Users"].insert_one({"_id": USER_ID, "registered": False, "registration": draft})

    bot_app.register.confirm_registration(callback("registration_confirm"))

    record = bot_app.db["Users"].find_one({"_id": USER_ID})
    assert record == {"_id": USER_ID, "registered": False, "registration": draft}
    assert not bot_app.User(USER_ID).registered
    assert "/start" in bot_app.callbacks[-1].text


def test_update_keeps_old_profile_until_final_confirmation(bot_app):
    old = profile()
    bot_app.db["Users"].insert_one({"_id": USER_ID, **old})
    bot_app.main.start_message(message("/start"))
    assert old["interesting_fact"] in bot_app.sent[-1].text
    actions = {
        button.callback_data
        for row in bot_app.sent[-1].reply_markup.keyboard
        for button in row
    }
    assert actions == {"registration_skip", "registration_change"}
    bot_app.register.handle_registration_menu(callback("registration_skip"))
    assert bot_app.db["Users"].find_one({"_id": USER_ID}) == {"_id": USER_ID, **old}

    bot_app.register.handle_registration_menu(callback("registration_change"))
    through_course(bot_app, start=False)
    bot_app.register.start_reg_interesting_fact(message("Новый факт"))
    bot_app.register.start_agree_upload(callback("upload_agree"))

    before_confirmation = bot_app.db["Users"].find_one({"_id": USER_ID})
    assert {key: before_confirmation[key] for key in old} == old
    assert before_confirmation["registration"]["interesting_fact"] == "Новый факт"
    assert "Новый факт" in bot_app.sent[-1].text

    bot_app.register.confirm_registration(callback("registration_confirm"))

    user = bot_app.User(USER_ID)
    assert user.name == "Иванов-Петров Иван"
    assert user.interesting_fact == "Новый факт"
    assert user.agree_upload is True
    assert user.appearance == old["appearance"]
    assert "registration" not in bot_app.db["Users"].find_one({"_id": USER_ID})
    bot_app.main.start_message(message("/start"))
    assert "Новый факт" in bot_app.sent[-1].text
    assert old["interesting_fact"] not in bot_app.sent[-1].text


def test_legacy_profile_starts_required_update_without_erasing_old_data(bot_app):
    old = profile()
    del old["interesting_fact"]
    bot_app.db["Users"].insert_one({"_id": USER_ID, **old})

    bot_app.main.start_message(message("/start"))

    record = bot_app.db["Users"].find_one({"_id": USER_ID})
    assert {key: record[key] for key in old} == old
    assert record["registration"] == {"step": "name"}
    assert bot_app.User(USER_ID).registered
    assert bot_app.User(USER_ID).interesting_fact is None

    through_course(bot_app, start=False)
    bot_app.register.start_reg_interesting_fact(message("Выращиваю кактусы"))
    bot_app.register.start_agree_upload(callback("upload_agree"))
    bot_app.register.confirm_registration(callback("registration_confirm"))

    assert bot_app.User(USER_ID).interesting_fact == "Выращиваю кактусы"
    bot_app.main.start_message(message("/start"))
    assert "Выращиваю кактусы" in bot_app.sent[-1].text
    assert bot_app.sent[-1].reply_markup is not None


def test_fact_is_html_escaped_in_summary_and_exported_as_literal_excel_text(bot_app):
    from plugin.export import users_workbook

    fact = '=HYPERLINK("https://example.test","<b>Мой & факт</b>")'
    through_course(bot_app)
    bot_app.register.start_reg_interesting_fact(message(fact))
    bot_app.register.start_agree_upload(callback("upload_agree"))

    assert escape(fact) in bot_app.sent[-1].text
    assert fact not in bot_app.sent[-1].text
    bot_app.register.confirm_registration(callback("registration_confirm"))
    bot_app.main.start_message(message("/start"))
    assert escape(fact) in bot_app.sent[-1].text

    workbook = load_workbook(users_workbook(), data_only=False)
    sheet = workbook.active
    headers = [cell.value for cell in sheet[1]]
    fact_column = headers.index("Интересный факт") + 1
    fact_cell = sheet.cell(2, fact_column)
    assert fact_cell.value == fact
    assert fact_cell.data_type == "s"
    assert sheet.cell(2, 1).value == str(USER_ID)

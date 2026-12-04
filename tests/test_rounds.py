import re

from concurrent.futures import ThreadPoolExecutor
from html import unescape
from itertools import count
from threading import Event

import pytest
from telebot import types


_sequence = count(1)
ADMIN = 900000


def message(user_id, text="", chat_id=None, chat_type="private"):
    return types.Message.de_json({
        "message_id": next(_sequence), "date": 0,
        "chat": {"id": user_id if chat_id is None else chat_id, "type": chat_type},
        "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
        "text": text,
    })


def command(app, text, user_id=ADMIN, **kwargs):
    app.bot.process_new_messages([message(user_id, text, **kwargs)])


def callback(app, data, user_id, chat_id=None, chat_type="private"):
    call = types.CallbackQuery(
        str(next(_sequence)), types.User(user_id, False, "Test"), json_string={}, data=data,
        chat_instance="test", message=message(user_id, chat_id=chat_id, chat_type=chat_type),
    )
    app.bot.process_new_callback_query([call])
    return call


def person(app, user_id, name=None, fact="Люблю кофе", **fields):
    app.User._db.collection.insert_one({
        "_id": user_id, "registered": True, "name": name or f"Фамилия Имя-{user_id}",
        "gender": "man" if user_id % 2 else "woman", "age": 20,
        "interesting_fact": fact, **fields,
    })


def invitations(app):
    return [
        sent for sent in app.sent
        if sent.reply_markup and any(
            button.callback_data.startswith("round_join:")
            for row in sent.reply_markup.keyboard for button in row
        )
    ]


def join(app, user_id, token=None):
    token = token or app.rounds.round_state.token
    return callback(app, f"round_join:{token}", user_id)


def open_and_join(app, ids):
    command(app, "/random")
    for user_id in ids:
        join(app, user_id)


def deliveries(app):
    return [sent for sent in app.sent if sent.text.startswith(("🪑 ", "🚶 ", "✨Счастливый билет"))]


def test_invitations_once_unique_live_count_and_primary_admin(bot_app):
    app = bot_app
    person(app, 1)
    person(app, 2)
    person(app, 3, fact=None)  # Legacy registered profiles can receive invitations.
    person(app, 4, registered=False)
    person(app, ADMIN)
    app.Admin._db.collection.insert_one({"user_id": 900001, "name": "second"})
    app.Admin._db.collection.insert_one({"user_id": -99, "name": "not private"})
    command(app, "/random")
    original_token = app.rounds.round_state.token
    assert {sent.chat_id for sent in invitations(app)} == {1, 2, 3}
    assert all(sent.reply_markup.keyboard[0][0].text == "я здесь" for sent in invitations(app))
    controls = [sent for sent in app.sent if sent.chat_id in (ADMIN, 900001)]
    assert {sent.chat_id for sent in controls} == {ADMIN, 900001}
    assert not any(sent.chat_id <= 0 for sent in app.sent)
    assert {button.callback_data.split(":")[0] for row in controls[0].reply_markup.keyboard for button in row} == {"round_refresh", "round_start"}
    command(app, "/random")
    assert len(invitations(app)) == 3
    assert app.rounds.round_state.token == original_token
    join(app, 1)
    edit_count = len(app.edits)
    join(app, 1)
    assert len(app.edits) == edit_count
    assert app.rounds.round_state.participant_ids == {1}
    join(app, 2)
    live = [edit for edit in app.edits if edit.chat_id in (ADMIN, 900001)]
    assert all(re.search(r"\b2\b", edit.text) for edit in live[-2:])
    command(app, "/update")
    assert re.search(r"\b2\b", app.sent[-1].text)
    callback(app, f"round_refresh:{original_token}", ADMIN)


def test_invalid_participants_and_late_stale_invitations(bot_app):
    app = bot_app
    for user_id in (1, 2):
        person(app, user_id)
    person(app, 3, fact=None)
    person(app, 4, registered=False)
    command(app, "/random")
    token = app.rounds.round_state.token
    for user_id in (3, 4, 5):
        join(app, user_id)
    join(app, ADMIN)
    callback(app, f"round_join:{token}", 1, chat_id=-1, chat_type="group")
    assert not app.rounds.round_state.participant_ids
    join(app, 1)
    join(app, 2)
    command(app, "/end_random")
    join(app, 1)
    assert app.rounds.round_state.phase == "started"
    assert app.rounds.round_state.participant_ids == {1, 2}
    command(app, "/random")
    assert app.rounds.round_state.token != token
    join(app, 1, token)
    callback(app, f"round_start:{token}", ADMIN)
    assert app.rounds.round_state.phase == "collecting"
    assert not app.rounds.round_state.participant_ids
    assert not app.rounds.round_state.previous_pairs


def test_start_requires_two_and_refreshes_profiles(bot_app):
    app = bot_app
    person(app, 1)
    person(app, 2)
    person(app, 3)
    person(app, 4)
    open_and_join(app, (1, 2, 3, 4))
    app.User._db.collection.delete_one({"_id": 2})
    app.Admin._db.collection.insert_one({"user_id": 3, "name": "promoted"})
    app.User._db.collection.update_one({"_id": 4}, {"$set": {"interesting_fact": ""}})
    command(app, "/end_random")
    assert app.rounds.round_state.phase == "collecting"
    assert not deliveries(app)
    app.User._db.collection.update_one({"_id": 4}, {"$set": {"interesting_fact": "Новый факт"}})
    command(app, "/end_random")
    assert app.rounds.round_state.phase == "started"
    assert {sent.chat_id for sent in deliveries(app)} == {1, 4}
    assert app.rounds.round_state.participant_ids == {1, 4}
    assert any("Новый факт" in sent.text for sent in deliveries(app))


def test_roles_facts_escaping_roster_and_duplicate_start(bot_app):
    app = bot_app
    person(app, 1, name="Первый <Имя>", fact="Факт <b>один</b> & кофе")
    person(app, 2, name="Второй &Имя", fact="Факт >два<")
    open_and_join(app, (1, 2))
    token = app.rounds.round_state.token
    callback(app, f"round_start:{token}", ADMIN)
    sent = deliveries(app)
    assert len(sent) == 2
    seated = next(item for item in sent if item.text.startswith("🪑"))
    walking = next(item for item in sent if item.text.startswith("🚶"))
    assert re.search(r"\b1\b", seated.text.split("\n\n")[0])
    assert "Номер" not in walking.text and "стола" not in walking.text
    for item in sent:
        partner = app.User(2 if item.chat_id == 1 else 1)
        assert partner.name in unescape(item.text)
        assert partner.interesting_fact in unescape(item.text)
        assert "<Имя>" not in item.text and "<b>" not in item.text
    rows = [item for item in app.sent if item.chat_id == ADMIN and item.text.startswith("🪑")]
    assert len(rows) == 1
    assert unescape(rows[0].text) == f"🪑{app.User(seated.chat_id).name} 1 {app.User(walking.chat_id).name} 🚶"
    assert not app.documents
    before = len(deliveries(app))
    command(app, "/end_random")
    callback(app, f"round_start:{token}", ADMIN)
    assert len(deliveries(app)) == before


def test_odd_person_does_not_consume_table_number(bot_app):
    app = bot_app
    for user_id in range(1, 6):
        person(app, user_id)
    open_and_join(app, range(1, 6))
    command(app, "/end_random")
    singleton = [item for item in deliveries(app) if item.text.startswith("✨")]
    assert len(singleton) == 1
    seated = [item for item in deliveries(app) if item.text.startswith("🪑")]
    assert {re.search(r"\b\d+\b", item.text.split("\n\n")[0]).group() for item in seated} == {"1", "2"}
    roster = "\n".join(item.text for item in app.sent if item.chat_id == ADMIN and "🪑" in item.text)
    assert f"Без пары: {app.User(singleton[0].chat_id).name}" in unescape(roster)
    assert " 3 " not in roster


def test_reroll_reuses_roster_and_avoids_previous_pairs(bot_app):
    app = bot_app
    for user_id in range(1, 5):
        person(app, user_id)
    command(app, "/random_again")
    assert app.rounds.round_state.phase == "idle"
    assert not deliveries(app)
    open_and_join(app, range(1, 5))
    command(app, "/end_random")
    previous = set(app.rounds.round_state.previous_pairs)
    token = app.rounds.round_state.token
    invitation_count = len(invitations(app))
    person(app, 5)
    command(app, "/random_again")
    current = app.rounds.round_state.previous_pairs - previous
    assert len(current) == 2
    assert current.isdisjoint(previous)
    assert app.rounds.round_state.participant_ids == {1, 2, 3, 4}
    assert app.rounds.round_state.token == token
    assert len(invitations(app)) == invitation_count
    assert len(deliveries(app)) == 8
    assert {item.chat_id for item in deliveries(app)[4:]} == {1, 2, 3, 4}


@pytest.mark.parametrize("text", ["/random", "/update", "/end_random", "/random_again"])
def test_private_admin_permissions(bot_app, text):
    app = bot_app
    command(app, text, user_id=1)
    command(app, text, chat_id=-100, chat_type="group")
    assert app.rounds.round_state.phase == "idle"
    callback(app, "round_new", 1)
    callback(app, "round_new", ADMIN, chat_id=-100, chat_type="group")
    assert app.rounds.round_state.phase == "idle"


def test_admin_menu_operates_collection_and_counts(bot_app):
    app = bot_app
    person(app, 1)
    callback(app, "round_new", ADMIN)
    assert len(invitations(app)) == 1
    callback(app, "round_count", ADMIN)
    callback(app, "round_reroll", ADMIN)
    assert app.rounds.round_state.phase == "collecting"
    assert not deliveries(app)


def test_concurrent_close_reroll_and_late_join_deliver_once(bot_app, monkeypatch):
    app = bot_app
    for user_id in (1, 2, 3):
        person(app, user_id)
    open_and_join(app, (1, 2))
    entered = Event()
    release = Event()
    original_send = app.bot.send_message

    def gated_send(chat_id, text, *args, **kwargs):
        if text.startswith("🪑 "):
            entered.set()
            assert release.wait(5)
        return original_send(chat_id, text, *args, **kwargs)

    monkeypatch.setattr(app.bot, "send_message", gated_send)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(command, app, "/end_random")
        try:
            assert entered.wait(5)
            command(app, "/end_random")
            command(app, "/random_again")
            late = pool.submit(join, app, 3)
        finally:
            release.set()
        first.result(timeout=5)
        late.result(timeout=5)
    assert len(deliveries(app)) == 2
    assert app.rounds.round_state.participant_ids == {1, 2}


@pytest.mark.parametrize("name_part", ["<&>" * 80, "\U00010400" * 180])
def test_long_roster_splits_without_breaking_html_entities(bot_app, name_part):
    app = bot_app
    for user_id in range(1, 25):
        person(app, user_id, name=f"Фамилия-{user_id} " + name_part)
    open_and_join(app, range(1, 25))
    command(app, "/end_random")
    chunks = [item.text for item in app.sent if item.chat_id == ADMIN and ("🪑" in item.text or "&lt;" in item.text)]
    assert len(chunks) > 1
    assert all(len(unescape(chunk).encode("utf-16-le")) // 2 <= 4096 for chunk in chunks)
    raw = "".join(unescape(chunk) for chunk in chunks)
    assert raw.count("🪑") == 12
    assert raw.count("🚶") == 12
    for chunk in chunks:
        assert chunk.replace("&lt;", "").replace("&gt;", "").replace("&amp;", "").find("&") == -1


def test_concurrent_rerolls_only_distribute_once(bot_app, monkeypatch):
    app = bot_app
    for user_id in range(1, 5):
        person(app, user_id)
    open_and_join(app, range(1, 5))
    command(app, "/end_random")
    entered = Event()
    release = Event()
    original_send = app.bot.send_message

    def gated_send(chat_id, text, *args, **kwargs):
        if text.startswith("🪑 ") and not entered.is_set():
            entered.set()
            assert release.wait(5)
        return original_send(chat_id, text, *args, **kwargs)

    monkeypatch.setattr(app.bot, "send_message", gated_send)
    with ThreadPoolExecutor(max_workers=1) as pool:
        reroll = pool.submit(command, app, "/random_again")
        try:
            assert entered.wait(5)
            command(app, "/random_again")
        finally:
            release.set()
        reroll.result(timeout=5)
    assert len(deliveries(app)) == 8
    assert len(invitations(app)) == 4

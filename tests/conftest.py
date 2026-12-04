import importlib
from pathlib import Path
from types import SimpleNamespace

import mongomock
import pytest
from telebot import types


@pytest.fixture(scope="session")
def app_modules():
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "app"))
        patch.setenv("API_TOKEN", "123456789:local-test-token")
        patch.setenv("ADMIN_ID", "900000")
        patch.setenv("ENV", "PROD")
        patch.setenv("DB_HOST", "127.0.0.1")
        db = importlib.import_module("db")
        client = mongomock.MongoClient()
        patch.setattr(db.DB, "client", client)
        patch.setattr(db.DB, "db", client["rc_coffee_test"])
        main = importlib.import_module("main")
        yield SimpleNamespace(
            db=db.DB.db,
            main=main,
            register=importlib.import_module("plugin.register"),
            rounds=importlib.import_module("plugin.rounds"),
            User=main.User,
            Admin=main.Admin,
            bot=main.bot,
        )
        client.close()


@pytest.fixture
def bot_app(app_modules, monkeypatch):
    app = SimpleNamespace(**vars(app_modules), sent=[], edits=[], callbacks=[], documents=[])
    for name in app.db.list_collection_names():
        app.db[name].delete_many({})
    app.bot.next_step_backend.handlers.clear()
    monkeypatch.setattr(app.rounds, "round_state", app.rounds.RoundState())
    monkeypatch.setattr(app.bot, "threaded", False)
    monkeypatch.setattr(
        app.bot, "_user",
        types.User(id=123456789, is_bot=True, first_name="Test", username="rcny_test_bot"),
    )

    def message(chat_id, text=None):
        return types.Message.de_json({
            "message_id": len(app.sent) + len(app.edits) + len(app.documents) + 1,
            "date": 0,
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": 123456789, "is_bot": True, "first_name": "Test"},
            "text": text or "",
        })

    def send_message(chat_id, text, reply_markup=None, **kwargs):
        result = message(chat_id, text)
        app.sent.append(SimpleNamespace(
            chat_id=chat_id, text=text, reply_markup=reply_markup,
            message_id=result.message_id,
        ))
        return result

    def edit_message_text(text, chat_id=None, message_id=None, reply_markup=None, **kwargs):
        app.edits.append(SimpleNamespace(
            chat_id=chat_id, text=text, reply_markup=reply_markup, message_id=message_id,
        ))
        return message(chat_id, text)

    def edit_message_reply_markup(chat_id=None, message_id=None, reply_markup=None, **kwargs):
        app.edits.append(SimpleNamespace(
            chat_id=chat_id, text=None, reply_markup=reply_markup, message_id=message_id,
        ))
        return message(chat_id)

    def answer_callback_query(callback_query_id, text=None, **kwargs):
        app.callbacks.append(SimpleNamespace(id=callback_query_id, text=text))
        return True

    def send_document(chat_id, document, **kwargs):
        app.documents.append(SimpleNamespace(chat_id=chat_id, document=document, **kwargs))
        return message(chat_id)

    monkeypatch.setattr(app.bot, "send_message", send_message)
    monkeypatch.setattr(app.bot, "edit_message_text", edit_message_text)
    monkeypatch.setattr(app.bot, "edit_message_reply_markup", edit_message_reply_markup)
    monkeypatch.setattr(app.bot, "answer_callback_query", answer_callback_query)
    monkeypatch.setattr(app.bot, "send_document", send_document)
    return app

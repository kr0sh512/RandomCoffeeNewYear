from typing import List

from pymongo import ReturnDocument
from telebot import types

from config import Messages
from db import DB
from plugin.bot_instance import bot
from plugin.roles import admin_ids, is_admin

users_reg: List["User"] = []


def confirmed_participants():
    excluded = set(admin_ids())
    return [user for user in users_reg if user.user_id not in excluded]


class User:
    _db = DB("Users")

    def __init__(self, user_id, data=None):
        if data is None:
            data = self._db.find_one({"_id": user_id}) or {}
        self.user_id = user_id
        self.name = data.get("name")
        self.age = data.get("age")
        self.gender = data.get("gender")
        self.faculty = data.get("faculty")
        self.course = data.get("course")
        self.interesting_fact = data.get("interesting_fact")
        self.agree_upload = data.get("agree_upload")
        self.appearance = data.get("appearance", 0)
        self.registered = data.get("registered", len(data.get("type") or "") == 4)

    @classmethod
    def get_all(cls) -> list["User"]:
        records = cls._db.find({"_id": {"$nin": admin_ids()}})
        return [cls(data["_id"], data) for data in records]

    @classmethod
    def private_chat_ids(cls):
        return sorted(cls._db.collection.distinct("_id", {"_id": {"$gt": 0, "$nin": admin_ids()}}))

    @classmethod
    def remember(cls, user_id):
        if is_admin(user_id):
            return False
        cls._db.collection.update_one(
            {"_id": user_id},
            {"$setOnInsert": {"appearance": 0, "registered": False}},
            upsert=True,
        )
        return True

    @classmethod
    def initialize_appearance(cls):
        cls._db.collection.update_many(
            {"_id": {"$nin": admin_ids()}, "appearance": {"$exists": False}},
            {"$set": {"appearance": 0}},
        )

    @classmethod
    def mark_appearance(cls, user_id):
        result = cls._db.collection.update_one(
            {"_id": user_id}, {"$set": {"appearance": 1}}
        )
        return result.matched_count > 0

    @classmethod
    def begin_registration(cls, user_id):
        if not cls.remember(user_id):
            return False
        cls._db.update({"_id": user_id}, {"registration": {"step": "name"}})
        return True

    @classmethod
    def advance_registration(cls, user_id, step, next_step, **fields):
        changes = {f"registration.{key}": value for key, value in fields.items()}
        changes["registration.step"] = next_step
        return cls._db.collection.find_one_and_update(
            {"_id": user_id, "registration.step": step},
            {"$set": changes},
            projection={"registration": 1},
            return_document=ReturnDocument.AFTER,
        )

    @classmethod
    def finish_registration(cls, user_id):
        query = {"_id": user_id, "registration.step": "confirm"}
        data = cls._db.find_one(query)
        if data is None:
            return False
        draft = data["registration"]
        required_fields = ("name", "age", "gender", "faculty", "course", "agree_upload")
        interesting_fact = draft.get("interesting_fact")
        if (
            any(key not in draft for key in required_fields)
            or not isinstance(interesting_fact, str)
            or not 1 <= len(interesting_fact.strip()) <= 500
        ):
            return False
        fields = {key: draft[key] for key in required_fields}
        fields["interesting_fact"] = interesting_fact.strip()
        result = cls._db.collection.update_one(
            {"_id": user_id, "registration": draft},
            {"$set": {**fields, "registered": True}, "$unset": {"registration": ""}},
        )
        return result.modified_count > 0

    def delete(self):
        self._db.delete({"_id": self.user_id})

    @staticmethod
    def send_to_participant(user_id, text, **kwargs):
        if not is_admin(user_id):
            bot.send_message(user_id, text, **kwargs)

    @staticmethod
    def start_shuffle_reg():
        users_reg.clear()
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("Я тут!", callback_data="shuffle_agree"))

        for user in User.get_all():
            if user.registered:
                User.send_to_participant(user.user_id, Messages.MATCHING_START, reply_markup=markup)

    @staticmethod
    @bot.callback_query_handler(func=lambda call: call.data == "shuffle_agree")
    def add_user_to_reg(call: types.CallbackQuery):
        if not call.message or call.message.chat.id != call.from_user.id:
            return
        if is_admin(call.from_user.id):
            bot.answer_callback_query(call.id, "Эта кнопка доступна участникам.")
            return
        user = User(call.from_user.id)
        if not user.registered:
            bot.answer_callback_query(call.id, "Сначала пройди регистрацию через /start.")
            return
        if not any(member.user_id == user.user_id for member in users_reg):
            users_reg.append(user)

        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            "Вы добавлены в список участников! Пожалуйста, подождите, пока все зарегистрируются",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=None,
        )

    def __str__(self):
        return "\n".join(f"{key}: {value}" for key, value in vars(self).items())

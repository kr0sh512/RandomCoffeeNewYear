import os
from collections import Counter
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from requests.exceptions import RequestException
from telebot import apihelper, types, util

from config import config
from plugin.bot_instance import bot
from plugin.broadcast import enqueue
from plugin.export import users_workbook
from plugin.roles import admins, is_admin
from plugin.rounds import open_collection, reroll_round, show_count, start_round
from plugin.user import User

MOSCOW = ZoneInfo("Europe/Moscow")

"""
логика: есть первый админ, который получается из config.ADMIN_ID все остальные админы добавляются только если есть свободная запись, сгенерированная другим админом - уникальный ключ. У админов есть свои команды для telebot, которые могут запускать только они
"""


class Admin:
    _db = admins
    is_admin = staticmethod(is_admin)

    def __init__(self, user_id):
        self.user_id = user_id
        self._load()

        return

    def _load(self):
        data = self._db.find_one({"user_id": self.user_id})
        if data:
            self.name = data["name"]
            self.added_by = data.get("added_by")
        else:
            raise ValueError("Admin not found")

        return

    @staticmethod
    def get_all_admins():
        return [
            Admin(data["user_id"]) for data in Admin._db.find({}) if "user_id" in data
        ]

    @staticmethod
    def add_admin(new_user_id, name, unique_key) -> int:
        key_data = Admin._db.find_one({"unique_key": unique_key})

        if new_user_id == config.ADMIN_ID:
            Admin._db.insert({"user_id": new_user_id, "name": name})

            return new_user_id

        if not key_data:
            raise ValueError("Unique key not found")

        if not Admin.is_admin(new_user_id):
            Admin._db.insert(
                {
                    "user_id": new_user_id,
                    "name": name,
                    "added_by": key_data["generated_by"],
                }
            )

            if key_data:
                Admin._db.delete({"unique_key": unique_key})

                return key_data["generated_by"]
        else:
            raise ValueError("Admin already exists")

        return

    @staticmethod
    def remove_admin(current_user_id, target_user_id):
        if target_user_id == config.ADMIN_ID:
            raise PermissionError("Cannot remove the first admin")

        if Admin.is_admin(current_user_id):
            if Admin.is_admin(target_user_id):
                Admin._db.delete({"user_id": target_user_id})
            else:
                raise ValueError("Admin not found")
        else:
            raise PermissionError("No permission to remove admin")

        return

    @staticmethod
    def generate_unique_key(admin_user_id):
        if Admin.is_admin(admin_user_id):
            import uuid

            unique_key = str(uuid.uuid4())
            while Admin._db.find_one({"unique_key": unique_key}):
                unique_key = str(uuid.uuid4())

            Admin._db.insert({"unique_key": unique_key, "generated_by": admin_user_id})

            return unique_key
        else:
            raise PermissionError("Only admins can generate unique keys")

        return

    # ----------------- TELEBOT ----------------- #

    def admin_only(func):

        def wrapper(message, *args, **kwargs):
            if (
                message.from_user
                and message.chat.id == message.from_user.id
                and Admin.is_admin(message.chat.id)
            ):
                return func(message, *args, **kwargs)
            else:
                bot.send_message(
                    message.chat.id, "У вас нет прав для выполнения этой команды."
                )

        return wrapper

    @bot.message_handler(commands=["admin_reg"])
    def add_admin_command(message):
        bot.send_message(message.chat.id, "Введите unique_key")
        bot.register_next_step_handler(message, Admin.add_admin_step)

        return

    def add_admin_step(message):
        try:
            admin_id = Admin.add_admin(
                message.chat.id, message.from_user.username, message.text
            )
            bot.send_message(message.chat.id, "Вы добавлены в админы!")
            bot.send_message(
                admin_id,
                "По вашему ключу {} был добавлен новый админ {}".format(
                    message.text, message.from_user.username
                ),
            )
        except Exception as e:
            bot.send_message(message.chat.id, str(e))

        return

    @bot.message_handler(commands=["generate_key"])
    @admin_only
    def generate_key_command(message):
        try:
            key = Admin.generate_unique_key(message.chat.id)
            bot.send_message(
                message.chat.id,
                "Ваш ключ: <code>{}</code>".format(key),
            )
        except Exception as e:
            bot.send_message(message.chat.id, str(e))

        return

    @bot.message_handler(commands=["remove_admin"])
    @admin_only
    def remove_admin_command(message):
        bot.send_message(message.chat.id, "Введите user_id")
        bot.register_next_step_handler(message, Admin.remove_admin_step)

        return

    def remove_admin_step(message):
        try:
            Admin.remove_admin(message.chat.id, int(message.text))
            bot.send_message(message.chat.id, "Админ удален!")
        except Exception as e:
            bot.send_message(message.chat.id, str(e))

        return

    @bot.message_handler(commands=["delete_user"])
    @admin_only
    def delete_user_command(message):
        bot.send_message(message.chat.id, "Введите user_id")
        bot.register_next_step_handler(message, Admin.delete_user_step)

        return

    def delete_user_step(message):
        try:
            User(int(message.text)).delete()
            bot.send_message(message.chat.id, "Пользователь удален!")
        except Exception as e:
            bot.send_message(message.chat.id, str(e))

        return

    @bot.message_handler(commands=["stats"])
    @admin_only
    def stats_command(message):
        users = User.get_all()
        genders = Counter(user.gender for user in users)
        arrived = sum(user.appearance == 1 for user in users)
        bot.send_message(
            message.chat.id,
            "Информация о юзерах\n"
            f"Количество: {len(users)}\n"
            f"Кол-во man: {genders['man']}\n"
            f"Кол-во woman: {genders['woman']}\n"
            f"Кол-во пришедших: {arrived}",
        )

        admin_names = {
            record["user_id"]: record.get("name")
            for record in Admin._db.find({"user_id": {"$gt": 0}})
        }
        if config.ADMIN_ID > 0:
            admin_names.setdefault(config.ADMIN_ID, None)

        lines = ["Информация об админах"]
        for user_id, stored_username in sorted(admin_names.items()):
            if user_id == message.from_user.id:
                username = message.from_user.username
            else:
                try:
                    username = bot.get_chat(user_id).username
                except (apihelper.ApiException, RequestException):
                    username = stored_username

            if username:
                lines.append("@" + escape(username.lstrip("@")))
            else:
                lines.append(f"ID {user_id} (username недоступен)")

        for content in util.smart_split("\n".join(lines), chars_per_string=4000):
            bot.send_message(message.chat.id, content)

    @bot.message_handler(commands=["export_users"])
    @admin_only
    def export_users_command(message):
        Admin.send_users_workbook(message.chat.id)

    @staticmethod
    def send_users_workbook(chat_id):
        with users_workbook() as workbook:
            bot.send_document(chat_id, workbook, visible_file_name="users.xlsx")

    @bot.message_handler(commands=["send_message"])
    @admin_only
    def send_message_command(message):
        Admin.ask_broadcast_text(message)

    @bot.message_handler(commands=["send_attendance"])
    @admin_only
    def send_attendance_command(message):
        Admin.ask_broadcast_text(message, attendance=True)

    @bot.message_handler(commands=["schedule_message"])
    @admin_only
    def schedule_message_command(message):
        Admin.ask_broadcast_date(message)

    @staticmethod
    def ask_broadcast_date(message, error=""):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        bot.send_message(
            message.chat.id,
            error + "Введи дату и время по Москве в формате ДД.ММ.ГГГГ ЧЧ:ММ. "
            "/cancel — отменить.",
        )
        bot.register_next_step_handler(message, Admin.schedule_date_step)

    @admin_only
    def schedule_date_step(message):
        if message.text == "/cancel":
            bot.send_message(message.chat.id, "Рассылка отменена.")
            return
        try:
            send_at = datetime.strptime((message.text or "").strip(), "%d.%m.%Y %H:%M")
        except ValueError:
            Admin.ask_broadcast_date(message, "Не удалось прочитать дату и время. ")
            return
        send_at = send_at.replace(tzinfo=MOSCOW)
        if send_at <= datetime.now(MOSCOW):
            Admin.ask_broadcast_date(message, "Выбери время в будущем. ")
            return
        Admin.ask_broadcast_text(message, send_at=send_at)

    @staticmethod
    def ask_broadcast_text(message, send_at=None, attendance=False, error=""):
        if attendance:
            prompt = "Введи текст для всех пользователей. Под сообщением появится кнопка «я пришёл»."
        elif send_at:
            prompt = f"Введи текст для рассылки {send_at:%d.%m.%Y в %H:%M} по Москве."
        else:
            prompt = "Введи текст для немедленной рассылки всем пользователям."
        bot.clear_step_handler_by_chat_id(message.chat.id)
        bot.send_message(message.chat.id, error + prompt + " /cancel — отменить.")
        bot.register_next_step_handler(message, Admin.broadcast_text_step, send_at, attendance)

    @admin_only
    def broadcast_text_step(message, send_at, attendance):
        text = (message.text or "").strip()
        if text == "/cancel":
            bot.send_message(message.chat.id, "Рассылка отменена.")
            return
        if not text or len(text.encode("utf-16-le")) // 2 > 4096:
            Admin.ask_broadcast_text(message, send_at, attendance, "Отправь текст до 4096 символов. ")
            return
        if send_at and send_at <= datetime.now(MOSCOW):
            Admin.ask_broadcast_date(message, "Выбранное время уже прошло. ")
            return

        enqueue(message.chat.id, message.message_id, text, send_at, attendance)
        if send_at:
            bot.send_message(message.chat.id, f"Рассылка запланирована на {send_at:%d.%m.%Y в %H:%M} по Москве.")
        else:
            bot.send_message(message.chat.id, "Рассылка поставлена в очередь.")

    @bot.callback_query_handler(func=lambda call: call.data in (
        "admin_export_users", "admin_schedule_message", "admin_send_attendance",
    ))
    def admin_menu_callback(call):
        if not call.message or call.message.chat.id != call.from_user.id:
            return
        chat_id = call.from_user.id
        if not Admin.is_admin(chat_id):
            bot.answer_callback_query(call.id, "У вас нет прав для выполнения этой команды.")
            return
        bot.answer_callback_query(call.id)
        if call.data == "admin_export_users":
            Admin.send_users_workbook(chat_id)
        elif call.data == "admin_schedule_message":
            Admin.ask_broadcast_date(call.message)
        else:
            Admin.ask_broadcast_text(call.message, attendance=True)

    @bot.message_handler(commands=["clear_all"])
    @admin_only
    def clear_all_command(message):
        bot.send_message(
            message.chat.id,
            "Отправьте <code>delete all</code> для подтверждения. \n\nВнимание, вы вряд ли хотите это делать.",
        )

        return

    def clear_all_command_step(message):
        if message.text != "delete all":
            bot.send_message(message.chat.id, "Отменено")

        users = User.get_all()
        for user in users:
            user.delete()

        bot.send_message(message.chat.id, "Все пользователи удалены!")

        return

    @bot.message_handler(commands=["random"])
    @admin_only
    def random_command(message):
        open_collection(message)

    @bot.message_handler(commands=["update"])
    @admin_only
    def update_random_command(message):
        show_count(message)

    @bot.message_handler(commands=["end_random"])
    @admin_only
    def end_random_command(message):
        start_round(message)

    @bot.message_handler(commands=["random_again"])
    @admin_only
    def random_again_command(message):
        reroll_round(message)

    @bot.message_handler(commands=["r", "restart"])
    @admin_only
    def restart_command(message):
        # os.system("python3 main.py")
        os._exit(0)

        return


class AdminMessages:
    ADMIN_HELP = (
        "Вы администратор! Вот что вы можете сделать:\n\n"
        "/remove_admin - удалить админа\n\n"
        "/generate_key - сгенерировать уникальный ключ (<code>admin_reg</code> - чтобы админ добавился)\n\n"
        "/delete_user - удалить пользователя\n\n"
        "/stats - статистика\n\n"
        "/send_message — отправить сообщение всем сейчас\n"
        "/schedule_message — запланировать рассылку\n"
        "/send_attendance — разослать кнопку «я пришёл»\n"
        "/export_users — выгрузить пользователей в Excel\n\n"
        "/random — открыть сбор участников и отправить приглашения\n"
        "/update — количество подтвердивших участие\n"
        "/end_random — завершить сбор и начать раунд\n"
        "/random_again — следующий раунд без новых приглашений\n\n"
        "<code>clear_all</code> - удаляет ВСЕХ пользователей для их повторной регистрации\n\n"
        "/restart - перезапуск бота\n\n"
        "/source - исходный код бота на Github"
    )

    @staticmethod
    def menu():
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("Открыть сбор участников", callback_data="round_new"),
            types.InlineKeyboardButton("Количество участников", callback_data="round_count"),
            types.InlineKeyboardButton("Следующий раунд", callback_data="round_reroll"),
            types.InlineKeyboardButton("Выгрузить Excel", callback_data="admin_export_users"),
            types.InlineKeyboardButton("Запланировать рассылку", callback_data="admin_schedule_message"),
            types.InlineKeyboardButton("Разослать «я пришёл»", callback_data="admin_send_attendance"),
        )
        return markup

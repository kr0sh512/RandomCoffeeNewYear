from threading import Thread

from telebot import types

from config import Messages
from plugin.admin import Admin, AdminMessages
from plugin.bot_instance import BotCommands, bot
from plugin.broadcast import run_scheduler
from plugin.register import begin_registration, registration_summary
from plugin.user import User


@bot.message_handler(commands=BotCommands.Start)
def start_message(message: types.Message):
    if message.chat.type != "private":
        return
    user_id = message.chat.id
    User.remember(user_id)
    if Admin.is_admin(user_id):
        help_message(message)
        return

    user = User(user_id)
    if user.registered and not (user.interesting_fact or "").strip():
        bot.send_message(user_id, Messages.PROFILE_UPDATE_REQUIRED)
        begin_registration(message)
        return
    if user.registered:
        markup = types.InlineKeyboardMarkup()
        markup.add(
            types.InlineKeyboardButton("Оставить как есть", callback_data="registration_skip"),
            types.InlineKeyboardButton("Обновить анкету", callback_data="registration_change"),
        )
        bot.send_message(user_id, Messages.ALREADY_REGISTERED)
        bot.send_message(
            user_id,
            registration_summary(
                user.name, user.age, user.gender, user.faculty, user.course,
                user.interesting_fact, user.agree_upload,
            ),
            reply_markup=markup,
        )
        return

    for text in Messages.WELCOME_LIST:
        bot.send_message(user_id, text)
    begin_registration(message)


@bot.message_handler(commands=BotCommands.Help)
def help_message(message: types.Message):
    if message.chat.type == "private":
        User.remember(message.chat.id)
    if Admin.is_admin(message.chat.id):
        bot.send_message(message.chat.id, AdminMessages.ADMIN_HELP, reply_markup=AdminMessages.menu())
    else:
        for text in Messages.HELPS:
            bot.send_message(message.chat.id, text)


@bot.message_handler(commands=BotCommands.Source)
def source(message: types.Message):
    if message.chat.type == "private":
        User.remember(message.chat.id)
    bot.send_message(
        message.chat.id,
        (
            "<a href='https://github.com/kr0sh512/rc-tgbot'>Страничка бота на Github!</a>"
            "\n\nСтарался раб профкомский <a href='https://t.me/kr0sh_512'>Дмитрий</a>. mewow."
        ),
    )


@bot.message_handler(func=lambda message: True)
def handle_all_messages(message: types.Message):
    help_message(message)


if __name__ == "__main__":
    User.initialize_appearance()
    print("Database connection successful.")
    Thread(target=bot.infinity_polling, name="bot_infinity_polling", daemon=True).start()
    run_scheduler()

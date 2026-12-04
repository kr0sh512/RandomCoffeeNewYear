import os
from sshtunnel import SSHTunnelForwarder
from dotenv import load_dotenv

load_dotenv()


class config:
    API_TOKEN = os.environ.get("API_TOKEN")
    ADMIN_ID = int(os.environ.get("ADMIN_ID"))
    ENV = os.getenv("ENV", "PROD")

    DB_HOST = os.getenv("DB_HOST", "mongo")
    DB_PORT = int(os.getenv("DB_PORT", 27017))
    if ENV == "DEV":
        server = SSHTunnelForwarder(
            (os.environ.get("SSH_HOST"), 22),
            ssh_private_key=os.getenv("SSH_KEY", None),
            ssh_username=os.environ.get("SSH_USER"),
            ssh_password=os.getenv("SSH_PASSWORD", None),
            remote_bind_address=("localhost", DB_PORT),
        )
        server.start()

        DB_PORT = server.local_bind_port


class Messages:
    WELCOME_LIST = [
        (
            "Привет! Это бот <b>Random Coffee</b>."
            "\n\nЧтобы зарегистрироваться, ответь на следующие вопросы ⬇️"
        )  # несколько сообщений подряд
    ]
    HELPS = [
        (
            "Доступные команды:"
            "\n/start - начать регистрацию"
            "\n/help - помощь"
            "\n/source - исходный код бота на Github"
            "\n\nCreated by АйТи блок ВМК with love ❤️"
        )
    ]

    ERROR = "Произошла ошибка"
    ENTER_NAME = "Как тебя зовут? Введи фамилию и имя (без отчества)."
    ENTER_AGE = "Сколько тебе лет?"
    ENTER_GENDER = "Выбери пол"
    GENDER_WOMAN = "Я девушка"  # кнопки выбора
    GENDER_MAN = "Я парень"  # кнопки выбора
    ENTER_FACULTY = "С какого ты факультета?"
    ENTER_COURSE = "На каком ты курсе? Напиши номер курса."
    ENTER_INTERESTING_FACT = "Расскажи интересный факт о себе (от 1 до 500 символов)."
    ENTER_AGREE_UPLOAD = (
        "Согласен ли ты на сохранение своих данных в общую базу для подбора пар?"
    )
    REGISTRATION_CONFIRM = "<u>Твои данные:</u>\
        \n\n<b>Фамилия и имя:</b> {}\
        \n<b>Возраст:</b> {}\
        \n<b>Пол:</b> {}\
        \n<b>Факультет:</b> {}\
        \n<b>Курс:</b> {}\
        \n<b>Интересный факт:</b> {}\
        \n<b>Согласие на сохранение данных:</b> {}\
        \n\nВсё верно?"
    ALREADY_REGISTERED = "Ты уже зарегистрирован. Хочешь изменить данные?"
    PROFILE_UPDATE_REQUIRED = (
        "В анкете теперь обязателен интересный факт о себе. "
        "Пожалуйста, обнови анкету, чтобы участвовать в подборе пар. "
        "Прежние данные сохранятся до подтверждения новой анкеты."
    )
    MATCHING_START = (
        "Открыт сбор участников раунда 🤩"
        "\nПодтверди своё нахождение в аудитории кнопкой «я здесь»."
    )
    REGISTRATION_FINISHED = "🎉 Готово! Ты зарегистрирован."
    REGISTRATION_INVITATION = (
        "Ждём тебя 11 декабря в 18:00 во втором учебном корпусе в аудитории П-8! ❤️"
    )

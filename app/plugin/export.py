from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

from plugin.user import User


def users_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Пользователи"
    sheet.append(
        ("Telegram ID", "Фамилия и имя", "Возраст", "Пол", "Факультет", "Курс",
         "Интересный факт", "Согласие на сохранение", "Регистрация завершена", "appearance")
    )
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    users = sorted(User.get_all(), key=lambda user: user.user_id)
    for row_number, user in enumerate(users, start=2):
        row = (
            str(user.user_id), user.name, user.age,
            {"man": "Парень", "woman": "Девушка"}.get(user.gender),
            user.faculty, user.course, user.interesting_fact,
            {True: "Да", False: "Нет"}.get(user.agree_upload),
            "Да" if user.registered else "Нет", user.appearance,
        )
        for column, value in enumerate(row, start=1):
            if isinstance(value, str):
                cell = sheet.cell(row_number, column, ILLEGAL_CHARACTERS_RE.sub("", value))
                cell.data_type = "s"
            else:
                sheet.cell(row_number, column, value)

    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, width in zip("ABCDEFGHIJ", (22, 38, 12, 14, 32, 12, 60, 26, 26, 16)):
        sheet.column_dimensions[column].width = width

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output

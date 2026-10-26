import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()]

DB_NAME = os.path.join("data", "homework.db")

HW_SHEET_CSV = (
    "https://docs.google.com/spreadsheets/d/"
    "1bHSLD_Ru9HIVtlKMBADj8DlMXyz_MdBs37nC_KlHJcE/export?format=csv&gid=0"
)
PROB_SHEET_CSV = (
    "https://docs.google.com/spreadsheets/d/"
    "1bHSLD_Ru9HIVtlKMBADj8DlMXyz_MdBs37nC_KlHJcE/"
    "gviz/tq?tqx=out:csv&sheet=%D0%9F%D1%80%D0%BE%D0%B1%D0%BD%D0%B8%D0%BA%D0%B8"
)

MONTH_TITLE = {
    "октябрь": "Октябрь", "ноябрь": "Ноябрь", "декабрь": "Декабрь",
    "январь": "Январь", "февраль": "Февраль", "март": "Март",
    "апрель": "Апрель", "май": "Май", "июнь": "Июнь",
}

BASE_TASKS = [
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12",
    "13", "14", "15", "16", "17", "18", "19-21", "22", "23", "24", "25", "26", "27",
]

TASK_KEYS = {
    "1": ["1"], "2": ["2"], "3": ["3"], "4": ["4"], "5": ["5"], "6": ["6"],
    "7": ["7g", "7s"],
    "8": ["8"], "9": ["9"], "10": ["10"], "11": ["11"], "12": ["12"],
    "13": ["13"], "14": ["14"],
    "15": ["15", "15o"],
    "16": ["16"], "17": ["17"], "18": ["18"],
    "19-21": ["19", "20", "21"],
    "22": ["22"], "23": ["23"], "24": ["24"],
    "25": ["25d", "25m"],
    "26": ["26"], "27": ["27"],
}

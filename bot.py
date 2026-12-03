import asyncio
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand, BotCommandScopeDefault, BotCommandScopeChat
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN, ADMIN_IDS
from db import init_db, load_all
from teacher_db import init_teacher
from handlers.teacher import reminders
from handlers import setup_routers

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


async def setup_commands():
    common = [
        BotCommand(command="start", description="Запуск"),
        BotCommand(command="menu", description="Меню"),
    ]
    await bot.set_my_commands(common, scope=BotCommandScopeDefault())
    admin_cmds = common + [
        BotCommand(command="teacher", description="Кабинет преподавателя"),
        BotCommand(command="admin", description="Админ-панель"),
        BotCommand(command="stats", description="Статистика"),
        BotCommand(command="reload", description="Обновить ответы"),
    ]
    for aid in ADMIN_IDS:
        try:
            await bot.set_my_commands(admin_cmds, scope=BotCommandScopeChat(chat_id=aid))
        except Exception as e:
            print(f"commands for {aid}: {e}")


async def main():
    await init_db()
    await init_teacher()
    await load_all()
    await setup_commands()
    dp.include_router(setup_routers())
    print("Бот запущен")
    task = asyncio.create_task(reminders(bot))
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
import logging
import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import settings
from database import Database
from github_service import GitHubService
from webhook_server import create_webhook_app
from bot_handlers import build_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("controller")


async def main() -> None:
    settings.validate()

    db = Database(settings.db_path)
    await db.connect()

    gh = GitHubService(
        pat=settings.gh_pat,
        owner=settings.gh_owner,
        repo_prefix=settings.repo_prefix,
    )
    owner = await gh.init_owner()
    logger.info("Authenticated GitHub owner: %s", owner)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(build_router(settings, db, gh))

    app = create_webhook_app(bot, db)
    uv_config = uvicorn.Config(
        app=app,
        host=settings.host,
        port=settings.port,
        log_level="warning",
    )
    server = uvicorn.Server(uv_config)

    logger.info(
        "Starting Controller Bot + Webhook Server on %s:%s (callback: %s)",
        settings.host,
        settings.port,
        settings.callback_url,
    )

    server_task = asyncio.create_task(server.serve())
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        server.should_exit = True
        await server_task
        await bot.session.close()
        await gh.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())

import html
import re
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from database import Database

CF_URL_PATTERN = re.compile(r"^https://[a-z0-9-]+\.trycloudflare\.com$")


class CallbackPayload(BaseModel):
    token: str
    url: str
    user: str
    password: str = Field(..., alias="pass")
    run_id: int


def create_webhook_app(bot: Bot, db: Database) -> FastAPI:
    app = FastAPI(title="TG Hosting Controller Webhook")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/callback")
    async def receive_terminal_callback(payload: CallbackPayload):
        pending = await db.consume_pending_token(payload.token)
        if not pending:
            raise HTTPException(status_code=403, detail="Invalid or expired token")

        if not CF_URL_PATTERN.match(payload.url):
            raise HTTPException(status_code=400, detail="Invalid tunnel URL")

        await db.save_active_session(
            user_id=pending["user_id"],
            repo_name=pending["repo_name"],
            project_name=pending["project_name"],
            run_id=payload.run_id,
            tunnel_url=payload.url,
            term_user=payload.user,
        )

        safe_project = html.escape(pending["project_name"])
        safe_url = html.escape(payload.url)
        safe_user = html.escape(payload.user)
        safe_pass = html.escape(payload.password)

        text = (
            f"<b>Terminal Ready</b> (<code>{safe_project}</code>)\n\n"
            f"<b>Link:</b> {safe_url}\n"
            f"<b>Username:</b> <code>{safe_user}</code>\n"
            f"<b>Password:</b> <code>{safe_pass}</code>\n"
            f"<b>Run ID:</b> <code>{payload.run_id}</code>\n\n"
            "<i>Validity: ~5 hrs 35 mins. Close browser safely — tmux keeps background scripts alive.</i>"
        )

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Open Terminal", url=payload.url)],
                [
                    InlineKeyboardButton(
                        text="Stop This Session",
                        callback_data=f"stop:{pending['repo_name']}:{payload.run_id}",
                    )
                ],
            ]
        )

        try:
            await bot.send_message(
                chat_id=pending["chat_id"],
                text=text,
                reply_markup=kb,
                disable_web_page_preview=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Telegram notify failed: {exc}")

        return {"status": "delivered"}

    return app

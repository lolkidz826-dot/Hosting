import html
import re
import secrets
from typing import Optional
from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from config import Config
from database import Database
from github_service import GitHubService

PROJECT_CLEANER = re.compile(r"[^a-zA-Z0-9_-]")


def sanitize_project_name(raw: str) -> str:
    cleaned = PROJECT_CLEANER.sub("", raw.strip())[:24]
    return cleaned or "main"


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Launch New Terminal", callback_data="launch:main")],
            [
                InlineKeyboardButton(text="My Active Sessions", callback_data="sessions"),
                InlineKeyboardButton(text="Stop All", callback_data="stop_all"),
            ],
            [InlineKeyboardButton(text="Help & Commands", callback_data="help")],
        ]
    )


def build_router(cfg: Config, db: Database, gh: GitHubService) -> Router:
    router = Router()

    async def _check_allowed(user_id: int, username: Optional[str]) -> bool:
        await db.upsert_user(user_id, username)
        user = await db.get_user(user_id)
        return not (user and user["is_banned"])

    async def _launch_project(
        user_id: int, chat_id: int, username: Optional[str], project_name: str, reply_fn
    ) -> None:
        if not await _check_allowed(user_id, username):
            await reply_fn("Aapka access ban kar diya gaya hai.")
            return

        safe_project = sanitize_project_name(project_name)
        status_msg = await reply_fn(
            f"Setting up isolated workspace for <code>{html.escape(safe_project)}</code>...\n"
            "Repo aur Action ready hone me 25-50 seconds lag sakte hain."
        )

        try:
            repo_info = await gh.ensure_user_repo(user_id)
            repo_name = repo_info["repo_name"]
            branch = repo_info["default_branch"]
            await db.set_user_repo(user_id, repo_name)

            active_runs = await gh.list_active_runs(repo_name)
            if len(active_runs) >= cfg.max_sessions_per_user:
                await status_msg.edit_text(
                    f"Aapke already <b>{len(active_runs)}</b> active sessions chal rahe hain "
                    f"(limit: {cfg.max_sessions_per_user}).\n"
                    "Naya terminal chalane se pehle purana session stop karein.",
                    reply_markup=main_menu_keyboard(),
                )
                return

            session_token = secrets.token_urlsafe(24)
            await db.create_pending_token(
                token=session_token,
                user_id=user_id,
                chat_id=chat_id,
                repo_name=repo_name,
                project_name=safe_project,
            )

            await gh.trigger_terminal(
                repo_name=repo_name,
                branch=branch,
                session_token=session_token,
                callback_url=cfg.callback_url,
                project_name=safe_project,
            )

            await status_msg.edit_text(
                f"Action trigger ho gaya (<b>{html.escape(safe_project)}</b>).\n"
                "Jaise hi TryCloudflare link generate hoga, aapko yahan DM me mil jayega.",
                reply_markup=main_menu_keyboard(),
            )
        except Exception as exc:
            await status_msg.edit_text(
                f"Workspace launch fail ho gaya:\n<code>{html.escape(str(exc))}</code>",
                reply_markup=main_menu_keyboard(),
            )

    @router.message(CommandStart())
    async def cmd_start(message: Message):
        user = message.from_user
        if not await _check_allowed(user.id, user.username):
            await message.answer("Aapka access ban kar diya gaya hai.")
            return

        text = (
            f"<b>Cloud Terminal Hosting Bot</b>\n\n"
            f"Welcome, {html.escape(user.first_name)}!\n"
            "Har user ko apna alag isolated GitHub repo aur non-root Ubuntu terminal milta hai "
            "(TryCloudflare + tmux).\n\n"
            "• Default terminal ke liye <b>Launch New Terminal</b> dabayein\n"
            "• Custom project ke liye <code>/new projectname</code> bhejein"
        )
        await message.answer(text, reply_markup=main_menu_keyboard())

    @router.message(Command("new"))
    async def cmd_new(message: Message):
        parts = (message.text or "").split(maxsplit=1)
        project = parts[1] if len(parts) > 1 else "main"
        await _launch_project(
            user_id=message.from_user.id,
            chat_id=message.chat.id,
            username=message.from_user.username,
            project_name=project,
            reply_fn=message.answer,
        )

    @router.callback_query(F.data.startswith("launch:"))
    async def cb_launch(callback: CallbackQuery):
        await callback.answer("Launching...")
        project = callback.data.split(":", 1)[1]
        await _launch_project(
            user_id=callback.from_user.id,
            chat_id=callback.message.chat.id,
            username=callback.from_user.username,
            project_name=project,
            reply_fn=callback.message.answer,
        )

    @router.callback_query(F.data == "sessions")
    async def cb_sessions(callback: CallbackQuery):
        await callback.answer()
        user = await db.get_user(callback.from_user.id)
        if not user or not user["repo_name"]:
            await callback.message.answer(
                "Abhi koi workspace repo bana nahi hai. Pehle terminal launch karein.",
                reply_markup=main_menu_keyboard(),
            )
            return

        repo_name = user["repo_name"]
        runs = await gh.list_active_runs(repo_name)
        if not runs:
            await db.mark_user_sessions_stopped(callback.from_user.id)
            await callback.message.answer(
                "Abhi koi active terminal session nahi chal raha.",
                reply_markup=main_menu_keyboard(),
            )
            return

        lines = ["<b>Active Terminal Sessions</b>\n"]
        buttons = []
        for run in runs:
            rid = run["id"]
            st = run["status"]
            lines.append(f"• Run <code>{rid}</code> — <b>{html.escape(st)}</b>")
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=f"Stop Run {rid}", callback_data=f"stop:{repo_name}:{rid}"
                    )
                ]
            )
        buttons.append([InlineKeyboardButton(text="Back to Menu", callback_data="menu")])

        await callback.message.answer(
            "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )

    @router.callback_query(F.data.startswith("stop:"))
    async def cb_stop_single(callback: CallbackQuery):
        parts = callback.data.split(":")
        if len(parts) != 3:
            await callback.answer("Invalid request", show_alert=True)
            return
        repo_name, run_id_str = parts[1], parts[2]
        user = await db.get_user(callback.from_user.id)
        is_admin = callback.from_user.id in cfg.admin_ids
        if not is_admin and (not user or user["repo_name"] != repo_name):
            await callback.answer("Not authorized for this session.", show_alert=True)
            return

        run_id = int(run_id_str)
        ok = await gh.cancel_run(repo_name, run_id)
        if ok:
            await db.mark_session_stopped(run_id)
            await callback.answer("Session stop signal bhej diya gaya.", show_alert=True)
            await callback.message.answer(
                f"Run <code>{run_id}</code> stop kar diya gaya hai.",
                reply_markup=main_menu_keyboard(),
            )
        else:
            await callback.answer(
                "Session already stopped ya cancel fail ho gaya.", show_alert=True
            )

    @router.callback_query(F.data == "stop_all")
    async def cb_stop_all(callback: CallbackQuery):
        await callback.answer("Stopping all sessions...")
        user = await db.get_user(callback.from_user.id)
        if not user or not user["repo_name"]:
            await callback.message.answer(
                "Koi active workspace nahi mila.", reply_markup=main_menu_keyboard()
            )
            return
        count = await gh.cancel_all_runs(user["repo_name"])
        await db.mark_user_sessions_stopped(callback.from_user.id)
        await callback.message.answer(
            f"Total <b>{count}</b> active session(s) stop kar diye gaye.",
            reply_markup=main_menu_keyboard(),
        )

    @router.callback_query(F.data == "menu")
    async def cb_menu(callback: CallbackQuery):
        await callback.answer()
        await callback.message.answer(
            "<b>Main Menu</b>", reply_markup=main_menu_keyboard()
        )

    @router.callback_query(F.data == "help")
    async def cb_help(callback: CallbackQuery):
        await callback.answer()
        text = (
            "<b>Commands & Tips</b>\n\n"
            "• <code>/start</code> — Main dashboard\n"
            "• <code>/new mybot</code> — Custom project folder + tmux session start karein\n"
            "• Terminal me <code>pip install --user ...</code> ya <code>python3 -m venv venv</code> use karein (sudo disabled hai)\n"
            "• Max session duration ~5h 35m hoti hai (GitHub Actions limit)\n"
            "• Mining, DDoS, ya scanning scripts chalane par session auto-kill ho jata hai."
        )
        await callback.message.answer(text, reply_markup=main_menu_keyboard())

    # ---------------- Admin Commands ----------------

    @router.message(Command("stats"))
    async def cmd_stats(message: Message):
        if message.from_user.id not in cfg.admin_ids:
            return
        stats = await db.get_stats()
        await message.answer(
            "<b>Admin Stats</b>\n\n"
            f"• Total Users: <b>{stats['total_users']}</b>\n"
            f"• Provisioned Repos: <b>{stats['total_repos']}</b>\n"
            f"• Running Sessions (DB): <b>{stats['running_sessions']}</b>\n"
            f"• Lifetime Sessions: <b>{stats['total_sessions']}</b>"
        )

    @router.message(Command("ban"))
    async def cmd_ban(message: Message):
        if message.from_user.id not in cfg.admin_ids:
            return
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Usage: <code>/ban USER_ID</code>")
            return
        target_id = int(parts[1])
        await db.set_banned(target_id, True)
        target = await db.get_user(target_id)
        stopped = 0
        if target and target["repo_name"]:
            stopped = await gh.cancel_all_runs(target["repo_name"])
        await message.answer(
            f"User <code>{target_id}</code> banned. Active runs stopped: <b>{stopped}</b>."
        )

    @router.message(Command("unban"))
    async def cmd_unban(message: Message):
        if message.from_user.id not in cfg.admin_ids:
            return
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Usage: <code>/unban USER_ID</code>")
            return
        target_id = int(parts[1])
        await db.set_banned(target_id, False)
        await message.answer(f"User <code>{target_id}</code> unbanned.")

    @router.message(Command("wipe"))
    async def cmd_wipe(message: Message):
        if message.from_user.id not in cfg.admin_ids:
            return
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Usage: <code>/wipe USER_ID</code>")
            return
        target_id = int(parts[1])
        target = await db.get_user(target_id)
        if not target or not target["repo_name"]:
            await message.answer("Is user ka koi repo nahi mila.")
            return
        deleted = await gh.delete_repo(target["repo_name"])
        if deleted:
            await db.set_user_repo(target_id, None)
            await db.mark_user_sessions_stopped(target_id)
            await message.answer(
                f"Repo <code>{html.escape(target['repo_name'])}</code> permanently delete kar diya gaya."
            )
        else:
            await message.answer(
                "Repo delete nahi ho paya (check karein ki GH_PAT me delete_repo scope hai ya nahi)."
            )

    return router

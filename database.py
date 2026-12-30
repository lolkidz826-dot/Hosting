import time
from typing import Any, Dict, List, Optional
import aiosqlite


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                repo_name TEXT,
                is_banned INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_tokens (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                repo_name TEXT NOT NULL,
                project_name TEXT NOT NULL,
                expires_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                repo_name TEXT NOT NULL,
                project_name TEXT NOT NULL,
                run_id INTEGER,
                tunnel_url TEXT,
                term_user TEXT,
                status TEXT NOT NULL DEFAULT 'starting',
                created_at REAL NOT NULL
            );
            """
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    async def upsert_user(
        self, user_id: int, username: Optional[str], repo_name: Optional[str] = None
    ) -> None:
        now = time.time()
        await self._conn.execute(
            """
            INSERT INTO users (user_id, username, repo_name, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                repo_name = COALESCE(excluded.repo_name, users.repo_name)
            """,
            (user_id, username, repo_name, now),
        )
        await self._conn.commit()

    async def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        async with self._conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def set_user_repo(self, user_id: int, repo_name: Optional[str]) -> None:
        await self._conn.execute(
            "UPDATE users SET repo_name = ? WHERE user_id = ?", (repo_name, user_id)
        )
        await self._conn.commit()

    async def set_banned(self, user_id: int, banned: bool) -> None:
        await self._conn.execute(
            "UPDATE users SET is_banned = ? WHERE user_id = ?",
            (1 if banned else 0, user_id),
        )
        await self._conn.commit()

    async def create_pending_token(
        self,
        token: str,
        user_id: int,
        chat_id: int,
        repo_name: str,
        project_name: str,
        ttl_seconds: int = 240,
    ) -> None:
        expires_at = time.time() + ttl_seconds
        await self._conn.execute(
            """
            INSERT INTO pending_tokens (token, user_id, chat_id, repo_name, project_name, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (token, user_id, chat_id, repo_name, project_name, expires_at),
        )
        await self._conn.commit()

    async def consume_pending_token(self, token: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        await self._conn.execute(
            "DELETE FROM pending_tokens WHERE expires_at < ?", (now,)
        )
        async with self._conn.execute(
            "SELECT * FROM pending_tokens WHERE token = ?", (token,)
        ) as cursor:
            row = await cursor.fetchone()
        if not row:
            await self._conn.commit()
            return None
        await self._conn.execute(
            "DELETE FROM pending_tokens WHERE token = ?", (token,)
        )
        await self._conn.commit()
        data = dict(row)
        if data["expires_at"] < now:
            return None
        return data

    async def save_active_session(
        self,
        user_id: int,
        repo_name: str,
        project_name: str,
        run_id: int,
        tunnel_url: str,
        term_user: str,
    ) -> None:
        await self._conn.execute(
            """
            INSERT INTO sessions (user_id, repo_name, project_name, run_id, tunnel_url, term_user, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'running', ?)
            """,
            (user_id, repo_name, project_name, run_id, tunnel_url, term_user, time.time()),
        )
        await self._conn.commit()

    async def mark_session_stopped(self, run_id: int) -> None:
        await self._conn.execute(
            "UPDATE sessions SET status = 'stopped' WHERE run_id = ?", (run_id,)
        )
        await self._conn.commit()

    async def mark_user_sessions_stopped(self, user_id: int) -> None:
        await self._conn.execute(
            "UPDATE sessions SET status = 'stopped' WHERE user_id = ? AND status = 'running'",
            (user_id,),
        )
        await self._conn.commit()

    async def get_user_sessions(self, user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        async with self._conn.execute(
            """
            SELECT * FROM sessions
            WHERE user_id = ? AND status = 'running'
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (user_id, limit),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def get_stats(self) -> Dict[str, int]:
        async with self._conn.execute("SELECT COUNT(*) FROM users") as c1:
            total_users = (await c1.fetchone())[0]
        async with self._conn.execute(
            "SELECT COUNT(*) FROM users WHERE repo_name IS NOT NULL"
        ) as c2:
            total_repos = (await c2.fetchone())[0]
        async with self._conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE status = 'running'"
        ) as c3:
            running_sessions = (await c3.fetchone())[0]
        async with self._conn.execute("SELECT COUNT(*) FROM sessions") as c4:
            total_sessions = (await c4.fetchone())[0]
        return {
            "total_users": total_users,
            "total_repos": total_repos,
            "running_sessions": running_sessions,
            "total_sessions": total_sessions,
        }

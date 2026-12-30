import os
from dataclasses import dataclass, field
from typing import Set
from dotenv import load_dotenv

load_dotenv()


def _parse_admin_ids(raw: str) -> Set[int]:
    ids: Set[int] = set()
    for item in raw.split(","):
        item = item.strip()
        if item.isdigit():
            ids.add(int(item))
    return ids


@dataclass
class Config:
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip())
    gh_pat: str = field(default_factory=lambda: os.getenv("GH_PAT", "").strip())
    gh_owner: str = field(default_factory=lambda: os.getenv("GH_OWNER", "").strip())
    callback_url: str = field(
        default_factory=lambda: os.getenv("CALLBACK_URL", "").strip().rstrip("/")
    )
    admin_ids: Set[int] = field(
        default_factory=lambda: _parse_admin_ids(os.getenv("ADMIN_IDS", ""))
    )
    repo_prefix: str = field(
        default_factory=lambda: os.getenv("REPO_PREFIX", "host-ws").strip()
    )
    max_sessions_per_user: int = field(
        default_factory=lambda: int(os.getenv("MAX_SESSIONS_PER_USER", "2"))
    )
    host: str = field(default_factory=lambda: os.getenv("HOST", "0.0.0.0").strip())
    port: int = field(default_factory=lambda: int(os.getenv("PORT", "8080")))
    db_path: str = field(
        default_factory=lambda: os.getenv("DB_PATH", "hosting_bot.db").strip()
    )

    def validate(self) -> None:
        missing = []
        if not self.bot_token:
            missing.append("BOT_TOKEN")
        if not self.gh_pat:
            missing.append("GH_PAT")
        if not self.callback_url:
            missing.append("CALLBACK_URL")
        if missing:
            raise ValueError(
                f"Missing required environment variables: {', '.join(missing)}"
            )


settings = Config()

import asyncio
import base64
from pathlib import Path
from typing import Any, Dict, List, Optional
import httpx

WORKFLOW_PATH = ".github/workflows/terminal.yml"
TEMPLATE_FILE = Path(__file__).parent / "templates" / "terminal.yml"


class GitHubService:
    def __init__(self, pat: str, owner: str = "", repo_prefix: str = "host-ws"):
        self.pat = pat
        self.owner = owner
        self.repo_prefix = repo_prefix
        self.api_base = "https://api.github.com"
        self._client = httpx.AsyncClient(
            base_url=self.api_base,
            timeout=25.0,
            headers={
                "Authorization": f"Bearer {self.pat}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def init_owner(self) -> str:
        if self.owner:
            return self.owner
        resp = await self._client.get("/user")
        resp.raise_for_status()
        self.owner = resp.json()["login"]
        return self.owner

    def build_repo_name(self, user_id: int) -> str:
        return f"{self.repo_prefix}-{user_id}"

    async def ensure_user_repo(self, user_id: int) -> Dict[str, Any]:
        owner = await self.init_owner()
        repo_name = self.build_repo_name(user_id)

        resp = await self._client.get(f"/repos/{owner}/{repo_name}")
        created_new = False
        if resp.status_code == 404:
            create_resp = await self._client.post(
                "/user/repos",
                json={
                    "name": repo_name,
                    "description": "Isolated workspace runtime",
                    "private": False,
                    "auto_init": True,
                    "has_issues": False,
                    "has_projects": False,
                    "has_wiki": False,
                },
            )
            create_resp.raise_for_status()
            repo_data = create_resp.json()
            created_new = True
            await asyncio.sleep(2.0)
        else:
            resp.raise_for_status()
            repo_data = resp.json()

        default_branch = repo_data.get("default_branch", "main")
        await self._sync_workflow(owner, repo_name, default_branch)
        if created_new:
            await asyncio.sleep(2.0)

        return {
            "owner": owner,
            "repo_name": repo_name,
            "default_branch": default_branch,
            "created_new": created_new,
        }

    async def _sync_workflow(
        self, owner: str, repo_name: str, branch: str
    ) -> None:
        workflow_bytes = TEMPLATE_FILE.read_bytes()
        encoded_content = base64.b64encode(workflow_bytes).decode("utf-8")

        sha: Optional[str] = None
        existing = await self._client.get(
            f"/repos/{owner}/{repo_name}/contents/{WORKFLOW_PATH}",
            params={"ref": branch},
        )
        if existing.status_code == 200:
            data = existing.json()
            remote_clean = "".join(data.get("content", "").splitlines())
            if remote_clean == encoded_content:
                return
            sha = data.get("sha")

        payload: Dict[str, Any] = {
            "message": "Sync workspace runtime workflow",
            "content": encoded_content,
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha

        for attempt in range(3):
            put_resp = await self._client.put(
                f"/repos/{owner}/{repo_name}/contents/{WORKFLOW_PATH}",
                json=payload,
            )
            if put_resp.status_code in (200, 201):
                return
            if attempt < 2:
                await asyncio.sleep(1.5)
            else:
                put_resp.raise_for_status()

    async def trigger_terminal(
        self,
        repo_name: str,
        branch: str,
        session_token: str,
        callback_url: str,
        project_name: str = "main",
    ) -> None:
        owner = await self.init_owner()
        url = f"/repos/{owner}/{repo_name}/actions/workflows/terminal.yml/dispatches"
        payload = {
            "ref": branch,
            "inputs": {
                "session_token": session_token,
                "callback_url": callback_url,
                "project_name": project_name,
            },
        }
        for attempt in range(4):
            resp = await self._client.post(url, json=payload)
            if resp.status_code == 204:
                return
            if resp.status_code == 404 and attempt < 3:
                await asyncio.sleep(2.0)
                continue
            resp.raise_for_status()

    async def list_active_runs(self, repo_name: str) -> List[Dict[str, Any]]:
        owner = await self.init_owner()
        active: List[Dict[str, Any]] = []
        for status in ("queued", "in_progress"):
            resp = await self._client.get(
                f"/repos/{owner}/{repo_name}/actions/runs",
                params={"status": status, "per_page": 10},
            )
            if resp.status_code == 200:
                active.extend(resp.json().get("workflow_runs", []))
        return active

    async def cancel_run(self, repo_name: str, run_id: int) -> bool:
        owner = await self.init_owner()
        resp = await self._client.post(
            f"/repos/{owner}/{repo_name}/actions/runs/{run_id}/cancel"
        )
        return resp.status_code in (202, 200)

    async def cancel_all_runs(self, repo_name: str) -> int:
        runs = await self.list_active_runs(repo_name)
        cancelled = 0
        for run in runs:
            if await self.cancel_run(repo_name, run["id"]):
                cancelled += 1
        return cancelled

    async def delete_repo(self, repo_name: str) -> bool:
        owner = await self.init_owner()
        resp = await self._client.delete(f"/repos/{owner}/{repo_name}")
        return resp.status_code == 204

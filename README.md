# Telegram Cloud Terminal Hosting Bot (Zero-Secret Architecture)

Har Telegram user ko uska apna isolated GitHub repo aur non-root Ubuntu web terminal (`ttyd` + `tmux` + `TryCloudflare`) dene wala multi-tenant hosting bot.

## Architecture Highlights
- **Zero Secrets in User Repos:** `BOT_TOKEN` aur `GH_PAT` sirf Controller Bot ke paas rehte hain. User ke public repo me koi secret nahi hota.
- **One-Time Callback Tokens:** Har terminal launch par ek short-lived random token generate hota hai. User Action link + credentials Controller ke `/callback` par bhejta hai aur token turant expire ho jata hai.
- **Silent Public Logs:** User ke `terminal.yml` me stdout/stderr mute rehta hai aur sabhi credentials `::add-mask::` se chhupaye jaate hain.
- **Non-Root Sandbox + Watchdog:** Terminal `sandbox` user (bina `sudo`) aur wiped env (`env -i`) me chalta hai. Crypto miners ya scanners chalne par session auto-kill ho jata hai.

## Project Structure
```text
tg-gh-hosting-bot/
├── main.py                         # Async entrypoint (aiogram + FastAPI/uvicorn)
├── config.py                       # .env configuration loader
├── database.py                     # Async SQLite persistence (users, tokens, sessions)
├── github_service.py               # Auto repo creation, workflow sync & run controls
├── webhook_server.py               # FastAPI /callback & /health server
├── bot_handlers.py                 # Telegram UI, inline buttons & admin commands
├── templates/
│   └── terminal.yml                # Silent zero-secret workflow pushed to user repos
├── .github/
│   └── workflows/
│       └── controller.yml          # Host the Controller Bot itself on GitHub Actions
├── Dockerfile
├── requirements.txt
└── .env.example
```

## Required GitHub PAT Scopes (Classic Token)
1. `repo` (user repos create aur workflow files sync karne ke liye)
2. `workflow` (`.github/workflows/terminal.yml` push aur dispatch karne ke liye)
3. `delete_repo` (optional — sirf admin `/wipe` command ke liye)

## Option 1: Host Controller Bot on GitHub Actions (Recommended Private Repo)
1. Apne GitHub account par ek **Private** repo banayein aur is zip ki saari files push kar dein.
2. Repo ke **Settings -> Secrets and variables -> Actions** me ye 3 secrets add karein:
   - `BOT_TOKEN`
   - `GH_PAT`
   - `ADMIN_IDS` (apna numeric Telegram user ID)
3. **Actions -> Run Hosting Controller Bot -> Run workflow** par click karein.
   - Ye workflow khud apna TryCloudflare webhook URL banata hai aur 5h 40m baad auto-restart kar leta hai.

## Option 2: Host on VPS / Render / Docker
1. `.env.example` ko `.env` me copy karein aur saari values (including public `CALLBACK_URL`) bharein.
2. Run karein:
```bash
pip install -r requirements.txt
python main.py
```
Ya Docker se:
```bash
docker build -t tg-hosting-bot .
docker run --env-file .env -p 8080:8080 tg-hosting-bot
```

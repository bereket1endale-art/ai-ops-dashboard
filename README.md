# AI Ops Dashboard — SaaS

A multi-user productivity tracking SaaS built with Flask.

## Features
- ✅ Multi-user auth (register / login / logout)
- ✅ Per-user data isolation
- ✅ Smart task prioritizer (high / medium / low)
- ✅ Daily reflection & AI-style feedback
- ✅ Productivity score (0–100)
- ✅ Score trend chart (embedded base64, no file-system race conditions)
- ✅ Session history per user
- ✅ Dark-themed, responsive UI

## Quick Start

```bash
# 1. Create virtual environment
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run dev server
python app.py
# Open http://localhost:5000
```

## Production (Gunicorn)

```bash
SECRET_KEY=your_secret_key gunicorn -w 4 -b 0.0.0.0:8000 app:app
```

## Environment Variables

| Variable   | Default           | Description                        |
|------------|-------------------|------------------------------------|
| SECRET_KEY | random (insecure) | Flask session secret — set in prod |
| DB_PATH    | instance/app.db   | SQLite database path               |

## Deploy to Railway / Render / Fly.io

1. Set `SECRET_KEY` as an environment variable
2. Start command: `gunicorn app:app`
3. The SQLite DB lives in `instance/app.db` — for production consider PostgreSQL

## Known Issues Fixed
- app.py was empty on disk (git pack corruption) ✅
- All routes/services/templates were empty ✅
- No per-user data isolation ✅
- Chart read from history.txt but data in SQLite ✅
- Login/register had no styling ✅
- History returned raw HTML string instead of template ✅
- Missing SECRET_KEY management ✅
- No logout button in dashboard ✅
- No flash messages / user feedback ✅
- No password confirmation on register ✅

import os
import sqlite3
import secrets
import io
import base64
import json
import urllib.request
import urllib.error
from datetime import datetime
from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash, g, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# ─── Config ──────────────────────────────────────────────────────────────────

DB = os.path.join(os.path.dirname(__file__), "instance", "app.db")
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", secrets.token_hex(32))

# Google Gemini free API — get yours FREE at https://aistudio.google.com/app/apikey
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"

# ─── DB helpers ──────────────────────────────────────────────────────────────

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db:
        db.close()

def init_db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    db = sqlite3.connect(DB)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT UNIQUE NOT NULL,
            email         TEXT UNIQUE,
            password_hash TEXT NOT NULL,
            created_at    TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS records (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            tasks       TEXT,
            reflection  TEXT,
            score       INTEGER,
            feedback    TEXT,
            plan        TEXT,
            ai_coach    TEXT,
            created_at  TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    db.commit()
    db.close()

init_db()

# ─── Auth helpers ────────────────────────────────────────────────────────────

def current_user():
    return session.get("user_id")

def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user():
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

# ─── Gemini AI helper ────────────────────────────────────────────────────────

def call_gemini(prompt: str, max_tokens: int = 400) -> str:
    if not GEMINI_API_KEY:
        return "AI Coach unavailable — add GEMINI_API_KEY to environment variables."

    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.7}
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{GEMINI_URL}?key={GEMINI_API_KEY}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        if "429" in str(e.code) or "quota" in body.lower():
            return "AI rate-limited right now. Try again in a minute."
        return f"AI error ({e.code}): {body[:150]}"
    except Exception as e:
        return f"AI unavailable: {str(e)[:100]}"


def ai_coach(tasks: str, reflection: str, score: int) -> str:
    prompt = f"""You are a no-nonsense productivity coach. Be direct, specific, motivating.
Analyze this person's day in 3-4 sentences. Give ONE concrete action for tomorrow.

Tasks: {tasks or 'None listed'}
Reflection: {reflection or 'None written'}
Score: {score}/100

Plain text only. No markdown."""
    return call_gemini(prompt, max_tokens=200)


def ai_prioritize(tasks: str) -> str:
    prompt = f"""You are a productivity expert. Organize these tasks:

{tasks}

Group into: HIGH PRIORITY, MEDIUM PRIORITY, LOW PRIORITY.
Add a one-line reason for each. Plain text only."""
    return call_gemini(prompt, max_tokens=300)


def ai_chat_response(message: str, username: str, history: list) -> str:
    context = "\n".join([f"{h['role']}: {h['text']}" for h in history[-6:]])
    prompt = f"""You are a sharp productivity coach for {username}.
Max 80 words. Direct and practical. No fluff.

Recent conversation:
{context}

User: {message}

Reply:"""
    return call_gemini(prompt, max_tokens=150)

# ─── Business logic ──────────────────────────────────────────────────────────

def smart_planner(tasks: str) -> str:
    task_list = [t.strip() for t in tasks.split("\n") if t.strip()]
    if not task_list:
        return "No tasks provided."
    high, medium, low = [], [], []
    for task in task_list:
        t = task.lower()
        if any(kw in t for kw in ("urgent", "asap", "now", "critical", "important")):
            high.append(task)
        elif any(kw in t for kw in ("later", "someday", "maybe", "low")):
            low.append(task)
        else:
            medium.append(task)
    plan = ""
    if high:
        plan += "FIRE HIGH PRIORITY\n" + "\n".join(f"  - {t}" for t in high) + "\n\n"
    if medium:
        plan += "BOLT MEDIUM PRIORITY\n" + "\n".join(f"  - {t}" for t in medium) + "\n\n"
    if low:
        plan += "SNOWFLAKE LOW PRIORITY\n" + "\n".join(f"  - {t}" for t in low)
    return plan.strip()


def analyze_reflection(text: str) -> str:
    t = text.lower()
    if any(kw in t for kw in ("nothing", "waste", "scroll", "lazy")):
        return "Low productivity detected. Adjust tomorrow."
    if "busy" in t and "done" not in t:
        return "Activity without output — being busy is not progress."
    if any(kw in t for kw in ("done", "finished", "completed", "shipped")):
        return "Execution detected — great work."
    return "Neutral day. No clear signal."


def calculate_score(tasks: str, reflection: str) -> int:
    score = 50
    t = (reflection or "").lower()
    if any(kw in t for kw in ("done", "finished", "completed", "shipped")):
        score += 20
    if any(kw in t for kw in ("nothing", "waste", "scroll", "lazy")):
        score -= 20
    if "busy" in t and "done" not in t:
        score -= 10
    task_count = len([x for x in tasks.split("\n") if x.strip()])
    if task_count >= 5:
        score += 10
    if task_count >= 10:
        score += 5
    return max(0, min(100, score))


def generate_chart_b64(user_id: int):
    db = get_db()
    rows = db.execute(
        "SELECT score, created_at FROM records WHERE user_id=? ORDER BY id DESC LIMIT 30",
        (user_id,)
    ).fetchall()
    if not rows:
        return None
    rows = list(reversed(rows))
    scores = [r["score"] for r in rows]
    fig, ax = plt.subplots(figsize=(8, 3), facecolor="#1f2937")
    ax.set_facecolor("#111827")
    ax.plot(scores, color="#60a5fa", linewidth=2, marker="o", markersize=5)
    ax.fill_between(range(len(scores)), scores, alpha=0.15, color="#60a5fa")
    ax.set_title("Productivity Trend", color="white", fontsize=13)
    ax.set_ylabel("Score", color="#9ca3af")
    ax.set_xlabel("Session", color="#9ca3af")
    ax.tick_params(colors="#9ca3af")
    ax.set_ylim(0, 100)
    for spine in ax.spines.values():
        spine.set_edgecolor("#374151")
    fig.tight_layout()
    buf = io.BytesIO()
    plt.savefig(buf, format="png", dpi=100)
    plt.close(fig)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode()

# ─── Auth routes ─────────────────────────────────────────────────────────────

@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email    = request.form.get("email", "").strip() or None
        password = request.form.get("password", "")
        confirm  = request.form.get("confirm", "")
        if not username or not password:
            flash("Username and password are required.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
        else:
            try:
                db = get_db()
                db.execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (?,?,?,?)",
                    (username, email, generate_password_hash(password), datetime.now().isoformat())
                )
                db.commit()
                flash("Account created! Please log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Username or email already taken.", "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            session.clear()
            session["user_id"]  = row["id"]
            session["username"] = row["username"]
            flash(f"Welcome back, {row['username']}!", "success")
            return redirect(url_for("index"))
        else:
            flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))

# ─── Dashboard ───────────────────────────────────────────────────────────────

@app.route("/", methods=["GET", "POST"])
@login_required
def index():
    user_id  = current_user()
    username = session.get("username")
    db = get_db()
    plan = feedback = coach_msg = ""
    score = None
    last = db.execute(
        "SELECT tasks FROM records WHERE user_id=? ORDER BY id DESC LIMIT 1",
        (user_id,)
    ).fetchone()
    saved_tasks = last["tasks"] if last else ""

    if request.method == "POST":
        tasks      = request.form.get("tasks", "")
        reflection = request.form.get("reflection", "")
        score      = calculate_score(tasks, reflection)
        plan       = smart_planner(tasks)
        feedback   = analyze_reflection(reflection) if reflection else ""
        if tasks or reflection:
            coach_msg = ai_coach(tasks, reflection, score)
        db.execute(
            "INSERT INTO records (user_id, tasks, reflection, score, feedback, plan, ai_coach, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (user_id, tasks, reflection, score, feedback, plan, coach_msg, datetime.now().isoformat())
        )
        db.commit()
        saved_tasks = tasks
        flash("Session saved!", "success")

    chart_b64      = generate_chart_b64(user_id)
    total_sessions = db.execute("SELECT COUNT(*) FROM records WHERE user_id=?", (user_id,)).fetchone()[0]
    avg_row        = db.execute("SELECT AVG(score) FROM records WHERE user_id=?", (user_id,)).fetchone()[0]

    return render_template(
        "index.html",
        username=username,
        plan=plan,
        feedback=feedback,
        score=score,
        tasks=saved_tasks,
        chart_b64=chart_b64,
        total_sessions=total_sessions,
        avg_score=round(avg_row, 1) if avg_row else None,
        coach_msg=coach_msg,
        ai_enabled=bool(GEMINI_API_KEY),
    )


@app.route("/history")
@login_required
def history():
    user_id = current_user()
    db = get_db()
    rows = db.execute(
        "SELECT tasks, reflection, score, feedback, ai_coach, created_at FROM records WHERE user_id=? ORDER BY id DESC",
        (user_id,)
    ).fetchall()
    return render_template("history.html", rows=rows, username=session.get("username"))

# ─── AI API endpoints ────────────────────────────────────────────────────────

@app.route("/api/chat", methods=["POST"])
@login_required
def api_chat():
    data    = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    history = data.get("history") or []
    if not message:
        return jsonify({"error": "Empty message"}), 400
    reply = ai_chat_response(message, session.get("username", "user"), history)
    return jsonify({"reply": reply})


@app.route("/api/prioritize", methods=["POST"])
@login_required
def api_prioritize():
    data  = request.get_json(silent=True) or {}
    tasks = (data.get("tasks") or "").strip()
    if not tasks:
        return jsonify({"error": "No tasks provided"}), 400
    return jsonify({"result": ai_prioritize(tasks)})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

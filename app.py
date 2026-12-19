import os
import sqlite3
from datetime import date
from functools import wraps
from flask import Flask, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from services.nutrition import (
    calculate_bmr,
    calculate_calories_from_macros,
    calculate_net_carbs,
    calculate_tdee,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me-in-prod")

DATA_DIR = os.path.join(app.root_path, "data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.environ.get("DB_PATH", os.path.join(DATA_DIR, "calorie.db"))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    cur = db.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_profile (
            user_id INTEGER PRIMARY KEY,
            gender TEXT NOT NULL DEFAULT 'female',
            height_cm REAL NOT NULL DEFAULT 165,
            weight_kg REAL NOT NULL DEFAULT 58,
            age INTEGER NOT NULL DEFAULT 22,
            activity_level TEXT NOT NULL DEFAULT 'light',
            bmr REAL NOT NULL DEFAULT 1350,
            tdee REAL NOT NULL DEFAULT 1856,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS nutrition_goal (
            user_id INTEGER PRIMARY KEY,
            goal_type TEXT NOT NULL DEFAULT 'fat_loss',
            calorie_target REAL NOT NULL DEFAULT 1550,
            protein_ratio REAL NOT NULL DEFAULT 0.30,
            carbs_ratio REAL NOT NULL DEFAULT 0.40,
            fat_ratio REAL NOT NULL DEFAULT 0.30,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS food_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            serving_g REAL NOT NULL DEFAULT 100,
            calories REAL NOT NULL,
            protein_g REAL NOT NULL,
            carbs_g REAL NOT NULL,
            fiber_g REAL NOT NULL DEFAULT 0,
            sugar_g REAL NOT NULL DEFAULT 0,
            fat_g REAL NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS food_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            log_date TEXT NOT NULL,
            meal_type TEXT NOT NULL,
            food_name TEXT NOT NULL,
            grams REAL NOT NULL,
            calories REAL NOT NULL,
            protein_g REAL NOT NULL,
            carbs_g REAL NOT NULL,
            fiber_g REAL NOT NULL DEFAULT 0,
            sugar_g REAL NOT NULL DEFAULT 0,
            fat_g REAL NOT NULL,
            net_carbs_g REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)

    sample_foods = [
        ("白飯", 100, 183, 3.5, 40.0, 0.5, 0.0, 0.3),
        ("雞胸肉(水煮)", 100, 117, 24.0, 0.0, 0.0, 0.0, 1.9),
        ("水煮蛋", 100, 145, 12.6, 1.1, 0.0, 1.1, 9.9),
        ("地瓜", 100, 124, 1.6, 28.5, 2.4, 5.0, 0.2),
    ]
    for item in sample_foods:
        cur.execute(
            """
            INSERT OR IGNORE INTO food_items
            (name, serving_g, calories, protein_g, carbs_g, fiber_g, sugar_g, fat_g)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            item,
        )

    db.commit()
    db.close()


init_db()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if len(username) < 2 or len(password) < 4:
            error = "帳號至少 2 個字元、密碼至少 4 個字元。"
        else:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()
            if existing:
                error = "這個帳號已經被註冊過了。"
            else:
                pw_hash = generate_password_hash(password)
                cur = db.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, pw_hash),
                )
                user_id = cur.lastrowid
                db.execute("INSERT INTO user_profile (user_id) VALUES (?)", (user_id,))
                db.execute("INSERT INTO nutrition_goal (user_id) VALUES (?)", (user_id,))
                db.commit()

                session["user_id"] = user_id
                session["username"] = username
                return redirect(url_for("dashboard"))

    return render_template("auth.html", mode="register", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            error = "帳號或密碼錯誤。"
        else:
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))

    return render_template("auth.html", mode="login", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    db = get_db()
    user_id = session["user_id"]
    selected_date = request.args.get("date") or date.today().isoformat()

    profile = db.execute(
        "SELECT * FROM user_profile WHERE user_id = ?", (user_id,)
    ).fetchone()
    goal = db.execute(
        "SELECT * FROM nutrition_goal WHERE user_id = ?", (user_id,)
    ).fetchone()
    foods = db.execute("SELECT * FROM food_items ORDER BY name").fetchall()
    logs = db.execute(
        "SELECT * FROM food_logs WHERE user_id = ? AND log_date = ? ORDER BY id DESC",
        (user_id, selected_date),
    ).fetchall()

    totals = {
        "calories": round(sum(r["calories"] for r in logs), 1),
        "protein_g": round(sum(r["protein_g"] for r in logs), 1),
        "carbs_g": round(sum(r["carbs_g"] for r in logs), 1),
        "fiber_g": round(sum(r["fiber_g"] for r in logs), 1),
        "sugar_g": round(sum(r["sugar_g"] for r in logs), 1),
        "fat_g": round(sum(r["fat_g"] for r in logs), 1),
        "net_carbs_g": round(sum(r["net_carbs_g"] for r in logs), 1),
    }
    remaining_kcal = round(goal["calorie_target"] - totals["calories"], 1)

    macro_targets = {
        "protein_g": round((goal["calorie_target"] * goal["protein_ratio"]) / 4, 1),
        "carbs_g": round((goal["calorie_target"] * goal["carbs_ratio"]) / 4, 1),
        "fat_g": round((goal["calorie_target"] * goal["fat_ratio"]) / 9, 1),
    }

    return render_template(
        "dashboard.html",
        selected_date=selected_date,
        profile=profile,
        goal=goal,
        foods=foods,
        logs=logs,
        totals=totals,
        remaining_kcal=remaining_kcal,
        macro_targets=macro_targets,
    )


@app.route("/logs/add", methods=["POST"])
@login_required
def add_log():
    db = get_db()
    user_id = session["user_id"]
    log_date = request.form.get("log_date") or date.today().isoformat()
    meal_type = request.form.get("meal_type", "午餐")
    food_id = request.form.get("food_id")
    grams = float(request.form.get("grams", 100))

    if food_id:
        item = db.execute("SELECT * FROM food_items WHERE id = ?", (food_id,)).fetchone()
        ratio = grams / (item["serving_g"] or 100)
        food_name = item["name"]
        protein_g = round(item["protein_g"] * ratio, 1)
        carbs_g = round(item["carbs_g"] * ratio, 1)
        fiber_g = round(item["fiber_g"] * ratio, 1)
        sugar_g = round(item["sugar_g"] * ratio, 1)
        fat_g = round(item["fat_g"] * ratio, 1)
        calories = round(item["calories"] * ratio, 1)
    else:
        food_name = request.form["food_name"].strip()
        protein_g = float(request.form.get("protein_g", 0))
        carbs_g = float(request.form.get("carbs_g", 0))
        fiber_g = float(request.form.get("fiber_g", 0))
        sugar_g = float(request.form.get("sugar_g", 0))
        fat_g = float(request.form.get("fat_g", 0))
        raw_cal = request.form.get("calories")
        calories = (
            float(raw_cal)
            if raw_cal
            else calculate_calories_from_macros(protein_g, carbs_g, fat_g)
        )

    net_carbs_g = calculate_net_carbs(carbs_g, fiber_g)

    db.execute(
        """
        INSERT INTO food_logs
        (user_id, log_date, meal_type, food_name, grams, calories, protein_g, carbs_g, fiber_g, sugar_g, fat_g, net_carbs_g)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            log_date,
            meal_type,
            food_name,
            grams,
            calories,
            protein_g,
            carbs_g,
            fiber_g,
            sugar_g,
            fat_g,
            net_carbs_g,
        ),
    )
    db.commit()
    return redirect(url_for("dashboard", date=log_date))


@app.route("/logs/<int:log_id>/delete", methods=["POST"])
@login_required
def delete_log(log_id):
    db = get_db()
    user_id = session["user_id"]
    row = db.execute(
        "SELECT log_date FROM food_logs WHERE id = ? AND user_id = ?",
        (log_id, user_id),
    ).fetchone()
    log_date = row["log_date"] if row else date.today().isoformat()
    db.execute(
        "DELETE FROM food_logs WHERE id = ? AND user_id = ?",
        (log_id, user_id),
    )
    db.commit()
    return redirect(url_for("dashboard", date=log_date))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    user_id = session["user_id"]
    if request.method == "POST":
        gender = request.form["gender"]
        height_cm = float(request.form["height_cm"])
        weight_kg = float(request.form["weight_kg"])
        age = int(request.form["age"])
        activity_level = request.form["activity_level"]

        bmr = calculate_bmr(gender, weight_kg, height_cm, age)
        tdee = calculate_tdee(bmr, activity_level)

        db.execute(
            """
            UPDATE user_profile
            SET gender=?, height_cm=?, weight_kg=?, age=?, activity_level=?, bmr=?, tdee=?
            WHERE user_id=?
            """,
            (gender, height_cm, weight_kg, age, activity_level, bmr, tdee, user_id),
        )
        db.commit()
        return redirect(url_for("profile"))

    user = db.execute(
        "SELECT * FROM user_profile WHERE user_id = ?", (user_id,)
    ).fetchone()
    return render_template("profile.html", user=user)


@app.route("/goal", methods=["GET", "POST"])
@login_required
def goal():
    db = get_db()
    user_id = session["user_id"]
    profile = db.execute(
        "SELECT * FROM user_profile WHERE user_id = ?", (user_id,)
    ).fetchone()
    if request.method == "POST":
        goal_type = request.form["goal_type"]
        calorie_target = float(request.form["calorie_target"])
        protein_ratio = float(request.form["protein_ratio"])
        carbs_ratio = float(request.form["carbs_ratio"])
        fat_ratio = float(request.form["fat_ratio"])

        db.execute(
            """
            UPDATE nutrition_goal
            SET goal_type=?, calorie_target=?, protein_ratio=?, carbs_ratio=?, fat_ratio=?
            WHERE user_id=?
            """,
            (goal_type, calorie_target, protein_ratio, carbs_ratio, fat_ratio, user_id),
        )
        db.commit()
        return redirect(url_for("goal"))

    current_goal = db.execute(
        "SELECT * FROM nutrition_goal WHERE user_id = ?", (user_id,)
    ).fetchone()
    return render_template("goal.html", profile=profile, goal=current_goal)


@app.route("/admin", methods=["GET", "POST"])
@login_required
def admin():
    db = get_db()
    if request.method == "POST":
        name = request.form["name"].strip()
        serving_g = float(request.form["serving_g"])
        calories = float(request.form["calories"])
        protein_g = float(request.form["protein_g"])
        carbs_g = float(request.form["carbs_g"])
        fiber_g = float(request.form.get("fiber_g", 0))
        sugar_g = float(request.form.get("sugar_g", 0))
        fat_g = float(request.form["fat_g"])

        db.execute(
            """
            INSERT INTO food_items (name, serving_g, calories, protein_g, carbs_g, fiber_g, sugar_g, fat_g)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                serving_g=excluded.serving_g,
                calories=excluded.calories,
                protein_g=excluded.protein_g,
                carbs_g=excluded.carbs_g,
                fiber_g=excluded.fiber_g,
                sugar_g=excluded.sugar_g,
                fat_g=excluded.fat_g
            """,
            (name, serving_g, calories, protein_g, carbs_g, fiber_g, sugar_g, fat_g),
        )
        db.commit()
        return redirect(url_for("admin"))

    foods = db.execute("SELECT * FROM food_items ORDER BY id DESC").fetchall()
    return render_template("admin.html", foods=foods)


if __name__ == "__main__":
    app.run(debug=True)
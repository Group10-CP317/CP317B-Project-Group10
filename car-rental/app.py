"""Meridian Car Rental - final version (Group 10, CP317B).

Customer side: create account, log in, search, reserve, cancel, rental history and personal data.
Manager side: role-protected fleet management and the daily, usage and preference reports.
"""
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# I keep the settings up here so they are easy to change later
CAR_TYPES = ["SUV", "Sedan", "Compact", "Truck"]
MAX_FAILED_LOGINS = 3   # wrong passwords allowed before the account locks
LOCK_MINUTES = 5        # how long a locked account has to wait
SESSION_MINUTES = 15    # logged out after this much inactivity
# simple email check: something@something.something with no spaces
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# starter fleet so the search page has data to show
SEED_CARS = [
    ("Toyota", "RAV4", "SUV", 5, 79.0), ("Honda", "CR-V", "SUV", 5, 76.0),
    ("Ford", "Escape", "SUV", 5, 74.0), ("Honda", "Civic", "Sedan", 5, 55.0),
    ("Toyota", "Corolla", "Sedan", 5, 52.0), ("Hyundai", "Elantra", "Sedan", 5, 50.0),
    ("Toyota", "Yaris", "Compact", 4, 40.0), ("Kia", "Rio", "Compact", 4, 38.0),
    ("Ford", "F-150", "Truck", 3, 95.0),
]

LICENCE_RE = re.compile(r"[A-Za-z0-9\- ]{5,20}")


# spaces and dashes do not matter, so A1234-56789 and a123456789 are treated as the same licence
def normalise_licence(text):
    return re.sub(r"[\s-]", "", text).upper()


# I use an app factory so the tests can create a fresh app with a temporary database
def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        # the secret key signs the session cookie; a real deployment would set its own
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.path.join(BASE_DIR, "carrental.db"),
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=SESSION_MINUTES),
        SESSION_COOKIE_HTTPONLY=True,   # JavaScript cannot read the cookie
        SESSION_COOKIE_SAMESITE="Lax",  # cookie is not sent on cross-site posts
    )
    if test_config:
        app.config.update(test_config)

    # Final feedback: customers should see the car. If a real photo named like toyota-rav4.jpg is in
    # static/cars it is used, otherwise the page draws an illustration of that body style
    def car_photo(car):
        slug = re.sub(r"[^a-z0-9]+", "-", f"{car['make']} {car['model']}".lower()).strip("-")
        for ext in ("jpg", "jpeg", "png", "webp"):
            if os.path.exists(os.path.join(BASE_DIR, "static", "cars", f"{slug}.{ext}")):
                return url_for("static", filename=f"cars/{slug}.{ext}")
        return None

    app.jinja_env.globals["car_photo"] = car_photo

    # ---------- database ----------
    def get_db():
        # one connection per request, stored on Flask's g object
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row  # lets me read columns by name
            g.db.execute("PRAGMA foreign_keys = ON")  # SQLite skips foreign keys unless I turn this on
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db():
        # creates the tables and seeds the demo data the first time the app runs
        db = get_db()
        with open(os.path.join(BASE_DIR, "schema.sql")) as f:
            db.executescript(f.read())
        # Sprint 3: older databases do not have the active column yet, so I add it once
        if "active" not in [r["name"] for r in db.execute("PRAGMA table_info(cars)")]:
            db.execute("ALTER TABLE cars ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
        # Final feedback: licence numbers are no longer stored as plain text. Older databases get
        # two new columns, and any licence number saved earlier is converted to a hash and wiped
        user_cols = [r["name"] for r in db.execute("PRAGMA table_info(users)")]
        if "licence_hash" not in user_cols:
            db.execute("ALTER TABLE users ADD COLUMN licence_hash TEXT")
            db.execute("ALTER TABLE users ADD COLUMN licence_last4 TEXT")
        for u in db.execute("SELECT id, licence_no FROM users WHERE licence_hash IS NULL "
                            "AND licence_no NOT IN ('', 'N/A')").fetchall():
            norm = normalise_licence(u["licence_no"])
            db.execute("UPDATE users SET licence_hash=?, licence_last4=?, licence_no='' WHERE id=?",
                       (generate_password_hash(norm), norm[-4:], u["id"]))
        # only add the demo manager if there is not one already
        if not db.execute("SELECT 1 FROM users WHERE role='manager'").fetchone():
            db.execute(
                "INSERT INTO users (full_name,email,phone,licence_no,password_hash,role)"
                " VALUES (?,?,?,?,?,'manager')",
                ("Demo Manager", "manager@carrental.com", "5195550100", "",
                 generate_password_hash("Manager123!")))
        if not db.execute("SELECT 1 FROM cars").fetchone():
            db.executemany(
                "INSERT INTO cars (make,model,car_type,seats,daily_rate) VALUES (?,?,?,?,?)",
                SEED_CARS)
            # I add two bookings so I can test that search hides cars that are taken
            mgr = db.execute("SELECT id FROM users WHERE role='manager'").fetchone()["id"]
            today = date.today()
            for car_id, a, b in ((1, 3, 6), (4, 2, 4)):
                db.execute(
                    "INSERT INTO reservations (user_id,car_id,start_date,end_date) VALUES (?,?,?,?)",
                    (mgr, car_id, (today + timedelta(days=a)).isoformat(),
                     (today + timedelta(days=b)).isoformat()))
        db.commit()

    app.init_db = init_db
    with app.app_context():
        init_db()

    # ---------- security helpers ----------
    # CSRF protection: every form carries a random token that must match the one in my session
    def csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_hex(16)
        return session["_csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("_csrf", "")
            # compare_digest avoids leaking information through timing differences
            if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
                abort(400, "Invalid form token. Reload the page and try again.")

    # runs before every request: looks up who is logged in (if anyone)
    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("user_id")
        if uid is not None:
            g.user = get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            session.permanent = True  # restarts the 15 minute inactivity timer on each request

    # a few safe default headers on every response
    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # decorator: sends people who are not logged in to the login page
    def login_required(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if g.user is None:
                flash("Please log in to continue.", "error")
                return redirect(url_for("login"))
            return view(*a, **kw)
        return wrapped

    # decorator for ADM-2: the role is checked on the server, so typing the URL does not bypass it
    def manager_required(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if g.user["role"] != "manager":
                abort(403)  # logged in but not a manager
            return view(*a, **kw)
        return wrapped

    # decorator for the customer-only pages (reserve, history, my data); managers do not rent cars
    def customer_required(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if g.user["role"] != "customer":
                return render_template("error.html", code=403, title="Access denied",
                                       msg="This page is for customer accounts."), 403
            return view(*a, **kw)
        return wrapped

    # ---------- Sprint 2 helpers ----------
    # checks the pickup and return dates the same way for the search and the reservation
    def parse_dates(pickup, ret):
        errors, d1, d2 = {}, None, None
        try:
            d1 = date.fromisoformat(pickup)
            if d1 < date.today():
                errors["pickup"] = "Pickup date cannot be in the past."
        except ValueError:
            errors["pickup"] = "Choose a pickup date."
        try:
            d2 = date.fromisoformat(ret)
        except ValueError:
            errors["return"] = "Choose a return date."
        if d1 and d2 and d2 < d1:
            errors["return"] = "Return date must be on or after the pickup date."
        return d1, d2, errors

    # the same overlap rule the search uses: a car is taken if a confirmed booking overlaps the dates
    def car_is_free(db, car_id, d1, d2):
        taken = db.execute(
            """SELECT 1 FROM reservations WHERE car_id = ? AND status = 'confirmed'
               AND start_date <= ? AND end_date >= ?""",
            (car_id, d2.isoformat(), d1.isoformat())).fetchone()
        return taken is None

    # the return date counts as a rental day, so 3rd to 5th is 3 days
    def rental_days(d1, d2):
        return (d2 - d1).days + 1

    # turns a reservation row into a dict with the extra things the pages need
    def describe(row):
        b = dict(row)
        today = date.today().isoformat()
        if b["status"] == "cancelled":
            b["label"] = "Cancelled"
        elif b["end_date"] < today:
            b["label"] = "Completed"
        elif b["start_date"] > today:
            b["label"] = "Upcoming"
        else:
            b["label"] = "Current"
        b["days"] = rental_days(date.fromisoformat(b["start_date"]), date.fromisoformat(b["end_date"]))
        b["total"] = b["days"] * b["daily_rate"]
        b["can_cancel"] = b["label"] == "Upcoming"  # only bookings that have not started
        return b

    RES_SQL = """SELECT r.*, c.make, c.model, c.car_type, c.daily_rate, c.seats
                 FROM reservations r JOIN cars c ON c.id = r.car_id"""

    # a customer can only open their own reservations (someone else's gives a 404)
    def my_reservation(db, res_id):
        row = db.execute(RES_SQL + " WHERE r.id = ? AND r.user_id = ?",
                         (res_id, g.user["id"])).fetchone()
        if row is None:
            abort(404)
        return describe(row)

    # managers and customers land on different pages after login
    def home_for(user):
        return url_for("manager_home") if user["role"] == "manager" else url_for("search")

    # ---------- routes ----------
    @app.route("/")
    def index():
        return redirect(home_for(g.user)) if g.user else redirect(url_for("login"))

    # UI-1 Create Account
    @app.route("/register", methods=["GET", "POST"])
    def register():
        form, errors = {}, {}
        if request.method == "POST":
            form = {k: request.form.get(k, "").strip() for k in
                    ("full_name", "email", "phone")}
            password = request.form.get("password", "")
            confirm = request.form.get("confirm", "")
            form["email"] = form["email"].lower()  # so Test@x.com and test@x.com are the same account
            if len(form["full_name"]) < 2:
                errors["full_name"] = "Enter your full name."
            if not EMAIL_RE.match(form["email"]):
                errors["email"] = "Enter a valid email address, like name@example.com."
            digits = re.sub(r"\D", "", form["phone"])  # strip dashes/spaces and keep only the digits
            if len(digits) < 10 or len(digits) > 15:
                errors["phone"] = "Enter a phone number with at least 10 digits."
            # password rule: 8+ characters with at least one letter and one number
            if len(password) < 8 or not re.search(r"\d", password) or not re.search(r"[A-Za-z]", password):
                errors["password"] = "Use at least 8 characters, with letters and numbers."
            if password != confirm:
                errors["confirm"] = "The passwords do not match."
            if not request.form.get("consent"):
                errors["consent"] = "You must agree to how we use your data to create an account."
            db = get_db()
            # only check for a duplicate if the email itself looked valid
            if "email" not in errors and db.execute(
                    "SELECT 1 FROM users WHERE email=?", (form["email"],)).fetchone():
                errors["email"] = "An account with this email already exists."
            if not errors:
                # "?" placeholders keep user input out of the SQL string (prevents SQL injection)
                # and I store a hash of the password, never the password itself
                db.execute(
                    "INSERT INTO users (full_name,email,phone,licence_no,password_hash)"
                    " VALUES (?,?,?,'',?)",   # licence_no stays empty: the licence is asked for at booking
                    (form["full_name"], form["email"], digits, generate_password_hash(password)))
                db.commit()
                flash("Account created. You can log in now.", "success")
                return redirect(url_for("login"))
        return render_template("register.html", form=form, errors=errors)

    # UI-6 Log In / Log Out
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(home_for(g.user))
        email = ""
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            db = get_db()
            user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            now = datetime.now()
            # step 1: if the account is locked, refuse even a correct password
            if user and user["locked_until"] and datetime.fromisoformat(user["locked_until"]) > now:
                mins = int((datetime.fromisoformat(user["locked_until"]) - now).total_seconds() // 60) + 1
                flash(f"Too many failed attempts. Try again in {mins} minute(s).", "error")
            # step 2: correct password, so reset the failure counter and start the session
            elif user and check_password_hash(user["password_hash"], password):
                db.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?",
                           (user["id"],))
                db.commit()
                session.clear()  # drop any old session data first (prevents session fixation)
                session["user_id"] = user["id"]
                session.permanent = True
                return redirect(home_for(user))
            # step 3: wrong password, so count the failure and lock after the limit
            else:
                if user:
                    attempts = user["failed_attempts"] + 1
                    locked = None
                    if attempts >= MAX_FAILED_LOGINS:
                        locked = (now + timedelta(minutes=LOCK_MINUTES)).isoformat()
                        attempts = 0  # counter restarts once the lock is set
                    db.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                               (attempts, locked, user["id"]))
                    db.commit()
                # same message whether or not the email exists, so nobody can guess which emails are registered
                flash("Incorrect email or password.", "error")
        return render_template("login.html", email=email)

    # logout is a POST so another site cannot log someone out with a plain link
    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("login"))

    # ADM-2 Manager Access
    @app.route("/manager")
    @manager_required
    def manager_home():
        db = get_db()
        # simple counts for the manager home page
        stats = {
            "customers": db.execute("SELECT COUNT(*) FROM users WHERE role='customer'").fetchone()[0],
            "cars": db.execute("SELECT COUNT(*) FROM cars WHERE active = 1").fetchone()[0],
            "reservations": db.execute(
                "SELECT COUNT(*) FROM reservations WHERE status='confirmed'").fetchone()[0],
        }
        return render_template("manager_home.html", stats=stats)

    # ---------- Sprint 3: fleet management and reports (manager only) ----------
    def check_car_form(form):
        # shared by add and edit: returns the cleaned values and any error messages
        errors = {}
        vals = {"make": form.get("make", "").strip(), "model": form.get("model", "").strip(),
                "car_type": form.get("car_type", ""), "seats": form.get("seats", "").strip(),
                "daily_rate": form.get("daily_rate", "").strip()}
        if not vals["make"]:
            errors["make"] = "Enter the make, like Toyota."
        if not vals["model"]:
            errors["model"] = "Enter the model, like Corolla."
        if vals["car_type"] not in CAR_TYPES:
            errors["car_type"] = "Choose a car type."
        try:
            if not 1 <= int(vals["seats"]) <= 15:
                raise ValueError
        except ValueError:
            errors["seats"] = "Seats must be a whole number from 1 to 15."
        try:
            rate = round(float(vals["daily_rate"]), 2)
            if not 0 < rate <= 2000:
                raise ValueError
            vals["daily_rate"] = rate
        except ValueError:
            errors["daily_rate"] = "Enter a daily rate above 0, like 54.00."
        return vals, errors

    # ADM-1 Manage Fleet: list every car
    @app.route("/manager/cars")
    @manager_required
    def fleet():
        cars = get_db().execute(
            """SELECT c.*, (SELECT COUNT(*) FROM reservations r WHERE r.car_id = c.id
                            AND r.status = 'confirmed' AND r.end_date >= ?) AS open_bookings
               FROM cars c ORDER BY c.active DESC, c.make, c.model""",
            (date.today().isoformat(),)).fetchall()
        return render_template("manager_fleet.html", cars=cars)

    # ADM-1 add a car
    @app.route("/manager/cars/new", methods=["GET", "POST"])
    @manager_required
    def car_new():
        form, errors = {}, {}
        if request.method == "POST":
            form, errors = check_car_form(request.form)
            if not errors:
                db = get_db()
                db.execute("INSERT INTO cars (make, model, car_type, seats, daily_rate) VALUES (?,?,?,?,?)",
                           (form["make"], form["model"], form["car_type"], int(form["seats"]),
                            form["daily_rate"]))
                db.commit()
                flash("Car added to the fleet.", "success")
                return redirect(url_for("fleet"))
        return render_template("manager_car_form.html", form=form, errors=errors, car=None,
                               car_types=CAR_TYPES)


    # ADM-1.4: edit a car

    @app.route("/manager/cars/<int:car_id>/edit", methods=["GET", "POST"])
    @manager_required
    def car_edit(car_id):
        db = get_db()
        car = db.execute("SELECT * FROM cars WHERE id = ? AND active = 1", (car_id,)).fetchone()
        if car is None:
            abort(404)
        form, errors = dict(car), {}
        if request.method == "POST":
            form, errors = check_car_form(request.form)
            if not errors:
                db.execute("UPDATE cars SET make=?, model=?, car_type=?, seats=?, daily_rate=? WHERE id=?",
                           (form["make"], form["model"], form["car_type"], int(form["seats"]),
                            form["daily_rate"], car_id))
                db.commit()
                flash("Car updated.", "success")
                return redirect(url_for("fleet"))
        return render_template("manager_car_form.html", form=form, errors=errors, car=car,
                               car_types=CAR_TYPES)

    # ADM-1.5: retire the car so past reservations retain its details
    @app.route("/manager/cars/<int:car_id>/remove", methods=["POST"])
    @manager_required
    def car_remove(car_id):
        db = get_db()
        car = db.execute("SELECT * FROM cars WHERE id = ? AND active = 1", (car_id,)).fetchone()
        if car is None:
            abort(404)
        open_bookings = db.execute(
            "SELECT COUNT(*) FROM reservations WHERE car_id = ? AND status = 'confirmed' AND end_date >= ?",
            (car_id, date.today().isoformat())).fetchone()[0]
        if open_bookings:
            flash(f"The {car['make']} {car['model']} has {open_bookings} current or upcoming "
                  f"booking(s), so it cannot be removed yet.", "error")
        else:
            db.execute("UPDATE cars SET active = 0 WHERE id = ?", (car_id,))
            db.commit()
            flash(f"The {car['make']} {car['model']} was removed from the fleet.", "success")
        return redirect(url_for("fleet"))

    # REP-1 Daily Rentals: who has a car on a chosen day
    @app.route("/manager/daily")
    @manager_required
    def daily_rentals():
        raw = request.args.get("date", "")
        error = ""
        try:
            day = date.fromisoformat(raw) if raw else date.today()
        except ValueError:
            day, error = date.today(), "That date is not valid, so today is shown."
        rows = get_db().execute(
            """SELECT r.id, r.start_date, r.end_date, u.full_name, u.phone, c.make, c.model, c.car_type
               FROM reservations r JOIN users u ON u.id = r.user_id JOIN cars c ON c.id = r.car_id
               WHERE r.status = 'confirmed' AND r.start_date <= ? AND r.end_date >= ?
               ORDER BY c.make, c.model, r.start_date""", (day.isoformat(), day.isoformat())).fetchall()
        rentals = []
        for r in rows:
            note = ("Pickup today" if r["start_date"] == day.isoformat()
                    else "Return today" if r["end_date"] == day.isoformat() else "On rental")
            rentals.append({**dict(r), "note": note})
        return render_template("manager_daily.html", day=day, rentals=rentals, error=error)

    # REP-2 Car Usage Report: days rented per car in a date range
    @app.route("/manager/usage")
    @manager_required
    def usage_report():
        today = date.today()
        errors = {}
        try:
            start = date.fromisoformat(request.args.get("from", "")) if request.args.get("from") \
                else today - timedelta(days=29)
        except ValueError:
            start, errors["from"] = today - timedelta(days=29), "Enter a valid start date."
        try:
            end = date.fromisoformat(request.args.get("to", "")) if request.args.get("to") else today
        except ValueError:
            end, errors["to"] = today, "Enter a valid end date."
        if not errors and end < start:
            errors["to"] = "The end date must be on or after the start date."
            start, end = today - timedelta(days=29), today
        period = (end - start).days + 1
        rows = []
        for c in get_db().execute("SELECT * FROM cars ORDER BY make, model").fetchall():
            booked = 0
            n = 0
            for r in get_db().execute(
                    "SELECT start_date, end_date FROM reservations WHERE car_id = ? AND status = 'confirmed' "
                    "AND start_date <= ? AND end_date >= ?", (c["id"], end.isoformat(), start.isoformat())):
                # only count the days that fall inside the chosen range
                s = max(date.fromisoformat(r["start_date"]), start)
                e = min(date.fromisoformat(r["end_date"]), end)
                booked += (e - s).days + 1
                n += 1
            if c["active"] or n:  # a retired car only appears if it was rented in this range
                rows.append({"car": c, "bookings": n, "days": booked,
                             "pct": round(100 * booked / period)})
        rows.sort(key=lambda x: (-x["days"], x["car"]["make"]))
        return render_template("manager_usage.html", rows=rows, start=start, end=end, period=period,
                               errors=errors, total_days=sum(x["days"] for x in rows))

    # REP-3 Customer Preferences: which cars and car types customers choose
    @app.route("/manager/preferences")
    @manager_required
    def preferences():
        db = get_db()
        by_type = db.execute(
            """SELECT c.car_type, COUNT(*) AS bookings,
                      AVG(julianday(r.end_date) - julianday(r.start_date) + 1) AS avg_days
               FROM reservations r JOIN cars c ON c.id = r.car_id
               WHERE r.status = 'confirmed' GROUP BY c.car_type ORDER BY bookings DESC, c.car_type""").fetchall()
        by_car = db.execute(
            """SELECT c.make, c.model, c.car_type, COUNT(*) AS bookings
               FROM reservations r JOIN cars c ON c.id = r.car_id
               WHERE r.status = 'confirmed' GROUP BY c.id ORDER BY bookings DESC, c.make LIMIT 5""").fetchall()
        total = sum(t["bookings"] for t in by_type)
        types = [{"car_type": t["car_type"], "bookings": t["bookings"],
                  "share": round(100 * t["bookings"] / total), "avg_days": round(t["avg_days"], 1)}
                 for t in by_type]
        return render_template("manager_preferences.html", types=types, cars=by_car, total=total)

    # UI-2 Search Cars. Final feedback: the page now shows the whole fleet before any search, and
    # every filter is optional. No filters = every car. A type = every car of that type.
    # Dates = only the cars that are free on those dates (with or without a type).
    @app.route("/search")
    @login_required
    def search():
        if g.user["role"] == "manager":
            return redirect(url_for("manager_home"))  # managers do not rent cars
        car_type = request.args.get("car_type", "").strip()
        pickup = request.args.get("pickup", "").strip()
        ret = request.args.get("return", "").strip()
        submitted = bool(request.args)   # true once the Search button was pressed
        errors, d1, d2 = {}, None, None
        if car_type and car_type not in CAR_TYPES:
            errors["car_type"] = "Choose a car type from the list."
        if pickup or ret:   # dates are checked only when the customer typed at least one of them
            d1, d2, date_errors = parse_dates(pickup, ret)
            errors.update(date_errors)
        cars = []
        if not errors:
            sql, params = "SELECT * FROM cars c WHERE c.active = 1", []
            if car_type:
                sql += " AND c.car_type = ?"
                params.append(car_type)
            if d1 and d2:
                # Availability: a car is free if it has NO confirmed booking that overlaps the dates.
                # Two ranges overlap when start <= other end AND end >= other start.
                sql += """ AND NOT EXISTS (SELECT 1 FROM reservations r
                           WHERE r.car_id = c.id AND r.status = 'confirmed'
                             AND r.start_date <= ? AND r.end_date >= ?)"""
                params += [d2.isoformat(), d1.isoformat()]
            cars = get_db().execute(sql + " ORDER BY c.daily_rate, c.id", params).fetchall()
            if not car_type:   # whole fleet: group by body style so it is easy to scan
                cars = sorted(cars, key=lambda c: (CAR_TYPES.index(c["car_type"]) if c["car_type"] in CAR_TYPES else 9,
                                                   c["daily_rate"]))
        return render_template("search.html", car_types=CAR_TYPES, cars=cars, errors=errors,
                               submitted=submitted, car_type=car_type, pickup=pickup, ret=ret,
                               has_dates=bool(d1 and d2 and not errors), today=date.today().isoformat())

    # UI-3 Reserve Car, step 1: the customer reviews the booking before confirming it
    @app.route("/reserve/review")
    @customer_required
    def reserve_review():
        db = get_db()
        car = db.execute("SELECT * FROM cars WHERE id = ? AND active = 1",
                         (request.args.get("car_id", type=int),)).fetchone()
        d1, d2, errors = parse_dates(request.args.get("pickup", ""), request.args.get("return", ""))
        if car is None or errors:
            flash("Choose a car and valid dates to reserve.", "error")
            return redirect(url_for("search"))
        if not car_is_free(db, car["id"], d1, d2):
            flash("Sorry, that car is no longer available for those dates.", "error")
            return redirect(url_for("search", car_type=car["car_type"], pickup=d1.isoformat(),
                                    **{"return": d2.isoformat()}))
        return render_review(car, d1, d2, {})

    def render_review(car, d1, d2, errors):
        days = rental_days(d1, d2)
        return render_template("reserve_review.html", car=car, pickup=d1, ret=d2, days=days,
                               total=days * car["daily_rate"], errors=errors)

    # UI-3 Reserve Car, step 2: save the booking
    @app.route("/reserve", methods=["POST"])
    @customer_required
    def reserve():
        db = get_db()
        car = db.execute("SELECT * FROM cars WHERE id = ? AND active = 1",
                         (request.form.get("car_id", type=int),)).fetchone()
        d1, d2, errors = parse_dates(request.form.get("pickup", ""), request.form.get("return", ""))
        if car is None or errors:
            flash("That booking could not be made. Please search again.", "error")
            return redirect(url_for("search"))
        # Final feedback: the driver licence is asked for here, at booking, and only if we do not
        # already have it. It is saved as a salted hash, never as plain text.
        licence_hash = licence_last4 = None
        if not g.user["licence_hash"]:
            raw = request.form.get("licence_no", "").strip()
            if not LICENCE_RE.fullmatch(raw):
                return render_review(car, d1, d2, {
                    "licence_no": "Enter your driver licence number (5 to 20 letters or numbers)."})
            norm = normalise_licence(raw)
            licence_hash, licence_last4 = generate_password_hash(norm), norm[-4:]
        # BEGIN IMMEDIATE locks the database for writing, so if two customers confirm the same
        # car at the same moment the second one sees the first booking and is turned away
        db.execute("BEGIN IMMEDIATE")
        if not car_is_free(db, car["id"], d1, d2):
            db.rollback()
            flash("Sorry, that car was just booked for those dates. Please choose another.", "error")
            return redirect(url_for("search", car_type=car["car_type"], pickup=d1.isoformat(),
                                    **{"return": d2.isoformat()}))
        if licence_hash:
            db.execute("UPDATE users SET licence_hash = ?, licence_last4 = ? WHERE id = ?",
                       (licence_hash, licence_last4, g.user["id"]))
        cur = db.execute(
            "INSERT INTO reservations (user_id, car_id, start_date, end_date) VALUES (?,?,?,?)",
            (g.user["id"], car["id"], d1.isoformat(), d2.isoformat()))
        db.commit()
        flash("Your reservation is confirmed.", "success")
        return redirect(url_for("reservation_detail", res_id=cur.lastrowid))

    # confirmation page shown after a booking (also used to look at a booking later)
    @app.route("/reservations/<int:res_id>")
    @customer_required
    def reservation_detail(res_id):
        return render_template("reservation_detail.html", b=my_reservation(get_db(), res_id))

    # UI-5 Rental History: current and upcoming bookings first, then past and cancelled ones
    @app.route("/reservations")
    @customer_required
    def reservations():
        rows = get_db().execute(RES_SQL + " WHERE r.user_id = ?", (g.user["id"],)).fetchall()
        bookings = [describe(r) for r in rows]
        active = sorted([b for b in bookings if b["label"] in ("Current", "Upcoming")],
                        key=lambda b: (b["start_date"], b["id"]))
        past = sorted([b for b in bookings if b["label"] in ("Completed", "Cancelled")],
                      key=lambda b: (b["start_date"], b["id"]), reverse=True)
        return render_template("reservations.html", active=active, past=past)

    # UI-4 Cancel Reservation: only the owner can cancel, and only before the pickup date
    @app.route("/reservations/<int:res_id>/cancel", methods=["POST"])
    @customer_required
    def cancel_reservation(res_id):
        db = get_db()
        b = my_reservation(db, res_id)
        if not b["can_cancel"]:
            flash("Only upcoming bookings can be cancelled.", "error")
        else:
            # search only blocks 'confirmed' bookings, so this frees the car straight away
            db.execute("UPDATE reservations SET status = 'cancelled' WHERE id = ?", (res_id,))
            db.commit()
            flash("Booking cancelled. The car is available again for those dates.", "success")
        return redirect(url_for("reservations"))

    # UI-7 Personal Data Control: view what is stored
    @app.route("/account")
    @customer_required
    def account():
        return render_template("account.html")

    # UI-7: delete personal data. I keep the user row because old reservations point to it,
    # but every personal detail is wiped, so the kept rental records no longer identify anyone
    @app.route("/account/delete", methods=["POST"])
    @customer_required
    def delete_account():
        if not request.form.get("understand"):
            flash("Tick the box to confirm you want to delete your data.", "error")
            return redirect(url_for("account"))
        # asking for the password again stops someone using a logged-in screen to delete the account
        if not check_password_hash(g.user["password_hash"], request.form.get("password", "")):
            flash("Incorrect password. Your data was not deleted.", "error")
            return redirect(url_for("account"))
        db, uid = get_db(), g.user["id"]
        # upcoming bookings are cancelled because we can no longer contact the customer
        db.execute("UPDATE reservations SET status = 'cancelled' WHERE user_id = ? "
                   "AND status = 'confirmed' AND start_date > ?", (uid, date.today().isoformat()))
        db.execute(
            """UPDATE users SET full_name = 'Deleted customer', email = ?, phone = '',
               licence_no = '', licence_hash = NULL, licence_last4 = NULL,
               password_hash = '!', failed_attempts = 0, locked_until = NULL
               WHERE id = ?""", (f"deleted-{uid}@deleted.invalid", uid))  # '!' can never match a password
        db.commit()
        session.clear()
        flash("Your personal data has been deleted.", "success")
        return redirect(url_for("login"))

    # friendly pages for errors instead of the default plain ones
    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", code=403, title="Access denied",
                               msg="This page is for rental managers only."), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, title="Page not found",
                               msg="We could not find that page."), 404

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, title="Something went wrong",
                               msg=getattr(e, "description", "Bad request.")), 400

    return app


if __name__ == "__main__":
    create_app().run(debug=True)

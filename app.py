"""Leave Manager: a small Flask web application."""
import csv
import io
import sys
from datetime import date, datetime
from functools import wraps

from flask import (Flask, abort, flash, g, make_response, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from charts import monthly_chart, status_chart
from database import close_db, create_user, get_db, init_db
from leave_rules import count_leave_days, validate_request

MAX_ATTEMPTS = 3

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key"  # signs the session cookie
app.config["DATABASE"] = "leave_manager_accounts.db"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # uploads up to 2 MB
app.teardown_appcontext(close_db)


@app.before_request
def load_current_user():
    """Look up the logged-in user before every request."""
    g.user = None
    if "user_id" in session:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()


@app.after_request
def disable_caching(response):
    """Stop the Back button showing private pages after logout."""
    response.headers["Cache-Control"] = "no-store"
    return response


def login_required(role=None):
    """Decorator: allow only logged-in users, optionally of one role."""
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                flash("Please log in first.", "error")
                return redirect(url_for("login"))
            if role and g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped_view
    return decorator


@app.route("/", methods=["GET"])
@login_required()
def home():
    """Home page: show the dashboard that matches the user's role."""
    if g.user["role"] == "manager":
        return manager_dashboard()
    return employee_dashboard()


@app.route("/register", methods=["GET", "POST"])
def register():
    """Create a new employee account."""
    if request.method == "POST":
        fields = ("full_name", "email", "department", "username")
        details = {name: request.form.get(name, "").strip() for name in fields}
        password = request.form.get("password", "")
        db = get_db()

        if not all(details.values()):
            flash("Please fill in every field.", "error")
        elif len(password) < 6:
            flash("The password must have at least 6 characters.", "error")
        elif password != request.form.get("confirm_password", ""):
            flash("The passwords do not match.", "error")
        elif db.execute("SELECT 1 FROM users WHERE lower(username) = lower(?)",
                        (details["username"],)).fetchone():
            flash("That username is already taken.", "error")
        else:
            create_user(db, password=password, **details)
            db.commit()
            flash("Account created. Please sign in.", "success")
            return redirect(url_for("login"))
    return render_template("register.html", form=request.form)


@app.route("/login", methods=["GET", "POST"])
def login():
    """Check the credentials and block after three failed attempts."""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "")  # chosen on the login page
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user is None:
            flash("Wrong username, password or role.", "error")
        elif user["failed_attempts"] >= MAX_ATTEMPTS:
            flash("This account is blocked after 3 failed attempts.", "error")
        elif (check_password_hash(user["password_hash"], password)
              and user["role"] == role):
            db.execute("UPDATE users SET failed_attempts = 0 WHERE id = ?",
                       (user["id"],))
            db.commit()
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("home"))
        else:
            attempts = user["failed_attempts"] + 1
            db.execute("UPDATE users SET failed_attempts = ? WHERE id = ?",
                       (attempts, user["id"]))
            db.commit()
            if attempts >= MAX_ATTEMPTS:
                flash("This account is blocked after 3 failed attempts.", "error")
            else:
                flash(f"Wrong username, password or role. "
                      f"{MAX_ATTEMPTS - attempts} attempt(s) left.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    """End the session."""
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/employee")
@login_required("employee")
def employee_dashboard():
    """Show the leave balance and request history."""
    leave_requests = get_db().execute(
        "SELECT * FROM leave_requests WHERE user_id = ? ORDER BY id DESC",
        (g.user["id"],),
    ).fetchall()
    counts = {status: 0 for status in ("Pending", "Approved", "Rejected")}
    for leave in leave_requests:
        counts[leave["status"]] += 1
    return render_template("employee.html", leave_requests=leave_requests,
                           counts=counts,
                           status_bars=status_chart(get_db(), g.user["id"]),
                           month_bars=monthly_chart(get_db(), g.user["id"]),
                           today=date.today().isoformat())


@app.route("/apply", methods=["POST"])
@login_required("employee")
def apply_leave():
    """Validate and save a new leave request."""
    try:
        from_date = date.fromisoformat(request.form.get("from_date", ""))
        to_date = date.fromisoformat(request.form.get("to_date", ""))
    except ValueError:
        flash("Please enter valid dates.", "error")
        return redirect(url_for("employee_dashboard"))

    reason = request.form.get("reason", "").strip()
    db = get_db()
    error = validate_request(db, g.user["id"], from_date, to_date,
                             reason, date.today())
    if error:
        flash(error, "error")
    else:
        db.execute(
            "INSERT INTO leave_requests (user_id, from_date, to_date, reason, days) "
            "VALUES (?, ?, ?, ?, ?)",
            (g.user["id"], from_date.isoformat(), to_date.isoformat(), reason,
             count_leave_days(from_date, to_date)),
        )
        db.commit()
        flash("Leave request submitted.", "success")
    return redirect(url_for("employee_dashboard"))


@app.route("/manager")
@login_required("manager")
def manager_dashboard():
    """Show all pending requests with employee name and number of days."""
    pending = get_db().execute(
        "SELECT r.*, u.full_name, u.department, u.balance FROM leave_requests r "
        "JOIN users u ON u.id = r.user_id "
        "WHERE r.status = 'Pending' ORDER BY r.from_date"
    ).fetchall()
    summary = get_db().execute(
        "SELECT (SELECT COUNT(*) FROM users WHERE role = 'employee') AS employees, "
        "(SELECT COUNT(*) FROM leave_requests WHERE status = 'Approved') AS approved, "
        "(SELECT COUNT(*) FROM leave_requests WHERE status = 'Rejected') AS rejected"
    ).fetchone()
    return render_template("manager.html", pending=pending, summary=summary,
                           status_bars=status_chart(get_db()),
                           month_bars=monthly_chart(get_db()))


@app.route("/requests/<int:request_id>/<action>", methods=["POST"])
@login_required("manager")
def decide_request(request_id, action):
    """Approve or reject one pending request."""
    if action not in ("approve", "reject"):
        abort(404)
    db = get_db()
    leave = db.execute(
        "SELECT r.*, u.balance FROM leave_requests r "
        "JOIN users u ON u.id = r.user_id "
        "WHERE r.id = ? AND r.status = 'Pending'", (request_id,)
    ).fetchone()

    if leave is None:
        flash("That request is not pending any more.", "error")
    elif action == "reject":
        db.execute("UPDATE leave_requests SET status = 'Rejected' WHERE id = ?",
                   (request_id,))
        db.commit()
        flash("Request rejected.", "success")
    elif leave["days"] > leave["balance"]:
        flash("Approval blocked: the days exceed the employee's balance.", "error")
    else:
        # Both updates are committed together (one transaction).
        db.execute("UPDATE leave_requests SET status = 'Approved' WHERE id = ?",
                   (request_id,))
        db.execute("UPDATE users SET balance = balance - ? WHERE id = ?",
                   (leave["days"], leave["user_id"]))
        db.commit()
        flash("Request approved and balance updated.", "success")
    return redirect(url_for("manager_dashboard"))


@app.route("/requests/<int:request_id>/withdraw", methods=["POST"])
@login_required("employee")
def withdraw_request(request_id):
    """Let an employee delete their own request while it is still pending."""
    db = get_db()
    result = db.execute(
        "DELETE FROM leave_requests WHERE id = ? AND user_id = ? "
        "AND status = 'Pending'", (request_id, g.user["id"]))
    db.commit()
    if result.rowcount:
        flash("Request withdrawn.", "success")
    else:
        flash("Only your own pending requests can be withdrawn.", "error")
    return redirect(url_for("home"))


@app.route("/history")
@login_required("manager")
def history():
    """Show every request, optionally filtered by status."""
    status = request.args.get("status", "")
    records = get_db().execute(
        "SELECT r.*, u.full_name, u.department FROM leave_requests r "
        "JOIN users u ON u.id = r.user_id "
        "WHERE ? = '' OR r.status = ? ORDER BY r.id DESC", (status, status)
    ).fetchall()
    return render_template("history.html", records=records, status=status)


@app.route("/employees")
@login_required("manager")
def employees():
    """List all employees with their leave balance."""
    people = get_db().execute(
        "SELECT * FROM users WHERE role = 'employee' ORDER BY full_name"
    ).fetchall()
    return render_template("employees.html", people=people,
                           max_attempts=MAX_ATTEMPTS)


@app.route("/employees/<username>/unlock", methods=["POST"])
@login_required("manager")
def unlock_employee(username):
    """Let the manager unblock an account."""
    unlock_user(username)
    flash(f"{username} has been unblocked.", "success")
    return redirect(url_for("employees"))


@app.route("/profile", methods=["GET", "POST"])
@login_required()
def profile():
    """Show account details and change the password."""
    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        if not check_password_hash(g.user["password_hash"],
                                   request.form.get("current_password", "")):
            flash("The current password is wrong.", "error")
        elif len(new_password) < 6:
            flash("The new password must have at least 6 characters.", "error")
        else:
            db = get_db()
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                       (generate_password_hash(new_password), g.user["id"]))
            db.commit()
            flash("Password changed.", "success")
        return redirect(url_for("profile"))
    return render_template("profile.html")


@app.template_filter("nice_date")
def nice_date(value):
    """Show a stored date such as 2026-12-07 as 07 Dec 2026."""
    return date.fromisoformat(value).strftime("%d %b %Y")


@app.context_processor
def photo_status():
    """Tell every template whether the logged-in user has a photo."""
    has_photo = g.get("user") is not None and get_db().execute(
        "SELECT 1 FROM photos WHERE user_id = ?", (g.user["id"],)
    ).fetchone() is not None
    return {"has_photo": has_photo}


def image_type(data):
    """Recognise PNG or JPEG from the first bytes, not the file name."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


@app.route("/profile/photo", methods=["GET", "POST"])
@login_required()
def photo():
    """Show (GET) or save (POST) the logged-in user's own photo."""
    db = get_db()
    if request.method == "POST":
        upload = request.files.get("photo")
        data = upload.read() if upload else b""
        mimetype = image_type(data)
        if mimetype is None:
            flash("Please choose a JPG or PNG image.", "error")
        else:
            db.execute("INSERT OR REPLACE INTO photos VALUES (?, ?, ?)",
                       (g.user["id"], mimetype, data))
            db.commit()
            flash("Profile photo updated.", "success")
        return redirect(url_for("profile"))
    row = db.execute("SELECT * FROM photos WHERE user_id = ?",
                     (g.user["id"],)).fetchone()
    if row is None:
        abort(404)
    return app.response_class(row["image"], mimetype=row["mimetype"])


@app.errorhandler(413)
def file_too_large(error):
    """Friendly message for uploads over the size limit."""
    flash("The photo must be smaller than 2 MB.", "error")
    return redirect(url_for("profile"))


def delete_employee(user_id):
    """Remove an employee with their requests and photo (never a manager)."""
    db = get_db()
    employee = db.execute(
        "SELECT id FROM users WHERE id = ? AND role = 'employee'", (user_id,)
    ).fetchone()
    if employee:
        db.execute("DELETE FROM leave_requests WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM photos WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        db.commit()


@app.route("/profile/edit", methods=["POST"])
@login_required()
def edit_profile():
    """Update the name, email and department of the logged-in user."""
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip()
    department = request.form.get("department", "").strip()
    if not full_name or not department:
        flash("Name and department cannot be empty.", "error")
    elif g.user["role"] == "employee" and "@" not in email:
        flash("Please enter a valid email address.", "error")
    else:
        db = get_db()
        db.execute("UPDATE users SET full_name = ?, email = ?, department = ? "
                   "WHERE id = ?", (full_name, email, department, g.user["id"]))
        db.commit()
        flash("Profile updated.", "success")
    return redirect(url_for("profile"))


@app.route("/profile/delete", methods=["POST"])
@login_required("employee")
def delete_my_account():
    """Delete your own account after confirming the password."""
    if not check_password_hash(g.user["password_hash"],
                               request.form.get("password", "")):
        flash("Wrong password. The account was not deleted.", "error")
        return redirect(url_for("profile"))
    delete_employee(g.user["id"])
    session.clear()
    flash("Your account has been deleted.", "success")
    return redirect(url_for("login"))


@app.route("/employees/<int:user_id>/delete", methods=["POST"])
@login_required("manager")
def remove_employee(user_id):
    """Let the manager delete an employee account."""
    delete_employee(user_id)
    flash("Employee account deleted.", "success")
    return redirect(url_for("employees"))


def unlock_user(username):
    """Reset the failed attempts of a blocked account."""
    db = get_db()
    db.execute("UPDATE users SET failed_attempts = 0 WHERE username = ?",
               (username,))
    db.commit()


with app.app_context():
    init_db()

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "unlock":
        with app.app_context():
            unlock_user(sys.argv[2])
        print("Unlocked", sys.argv[2])
    else:
        app.run(debug=True)

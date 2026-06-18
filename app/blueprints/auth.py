"""Optional username/password auth for exposed instances."""
from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not current_app.config.get("AUTH_PASSWORD"):
        return redirect(url_for("main.index"))

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if (
            username == current_app.config["AUTH_USERNAME"]
            and password == current_app.config["AUTH_PASSWORD"]
        ):
            session["authed"] = True
            session.permanent = True
            nxt = request.args.get("next") or url_for("main.index")
            return redirect(nxt)
        flash("Invalid credentials", "error")

    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))

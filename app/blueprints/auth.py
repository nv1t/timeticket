"""Optional username/password auth for exposed instances."""
import hmac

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
from werkzeug.security import check_password_hash

bp = Blueprint("auth", __name__)


def _auth_enabled() -> bool:
    cfg = current_app.config
    return bool(cfg.get("AUTH_PASSWORD") or cfg.get("AUTH_PASSWORD_HASH"))


def _check_credentials(username: str, password: str) -> bool:
    """Constant-time username check + hashed (preferred) or plaintext password."""
    cfg = current_app.config
    if not hmac.compare_digest(username, cfg.get("AUTH_USERNAME") or ""):
        return False
    pw_hash = cfg.get("AUTH_PASSWORD_HASH")
    if pw_hash:
        return check_password_hash(pw_hash, password)
    pw = cfg.get("AUTH_PASSWORD")
    return bool(pw) and hmac.compare_digest(password, pw)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not _auth_enabled():
        return redirect(url_for("main.index"))

    if request.method == "POST":
        if _check_credentials(request.form.get("username", ""), request.form.get("password", "")):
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

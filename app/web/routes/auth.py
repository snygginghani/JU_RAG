"""Admin authentication blueprint (login / logout)."""

from __future__ import annotations

from urllib.parse import urlsplit

from flask import (Blueprint, flash, redirect, render_template, request,
                   url_for)

from ...core import auth as auth_service
from ..security import csrf_protect
from ..ratelimit import allow, client_ip

bp = Blueprint("auth", __name__, url_prefix="/admin")
bp.before_request(csrf_protect)  # CSRF-guard all unsafe requests to this blueprint


@bp.route("/login", methods=["GET", "POST"])
def login():
    if auth_service.is_authenticated():
        return redirect(url_for("admin.dashboard"))
    if request.method == "POST":
        if not allow("admin-login:" + client_ip(), limits=[(5, 60), (30, 3600)]):
            return render_template("login.html"), 429, {"Retry-After": "60"}
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if auth_service.login(username, password):
            nxt = request.args.get("next") or url_for("admin.dashboard")
            # A redirect must remain an absolute path on this application.
            if (not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt
                    or any(ord(c) < 32 for c in nxt) or urlsplit(nxt).netloc):
                nxt = url_for("admin.dashboard")
            return redirect(nxt)
        flash("اسم المستخدم أو كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    auth_service.logout()
    flash("تم تسجيل الخروج بنجاح.", "success")
    return redirect(url_for("auth.login"))

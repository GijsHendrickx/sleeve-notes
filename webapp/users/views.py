from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from users.services import JobRunning, delete_account


@login_required
@require_http_methods(["GET"])
def account(request):
    return render(request, "users/account.html")


@login_required
@require_http_methods(["POST"])
def account_delete(request):
    try:
        delete_account(request.user.pk)
    except JobRunning:
        return render(request, "users/account.html", {"job_running": True}, status=409)
    logout(request)
    return redirect("landing")

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def verified_required(view):
    """Exige login e e-mail verificado (RF-005)."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.email_verified:
            messages.warning(request, "Confirme seu e-mail para usar esta função.")
            return redirect("accounts:verification-pending")
        return view(request, *args, **kwargs)

    return wrapper

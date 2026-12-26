from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def approved_member_required(view_func):
    """Block unapproved or rejected registrations from member-only portal pages."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_approved_member:
            return redirect('accounts:pending_approval')
        return view_func(request, *args, **kwargs)

    return _wrapped


def estate_admin_required(view_func):
    """Restrict access to Super Admin and Second Super Admin (Estate Chairman)."""

    @approved_member_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_estate_admin:
            messages.error(request, 'Administrator access (Super Admin or Estate Chairman) is required for that action.')
            return redirect('portal:dashboard')
        return view_func(request, *args, **kwargs)

    return _wrapped


def financial_reviewer_required(view_func):
    """Allow Super Admin, Estate Chairman, or designated Financial Officers."""

    @approved_member_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.can_review_finances:
            messages.error(request, 'Authorised financial officer or administrator privileges are required.')
            return redirect('portal:dashboard')
        return view_func(request, *args, **kwargs)

    return _wrapped


def security_officer_required(view_func):
    """Allow Estate Admins, Security Committee Head, or designated Security Personnel."""

    @approved_member_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.can_access_security:
            messages.error(request, 'Security personnel or administrator privileges are required.')
            return redirect('portal:dashboard')
        return view_func(request, *args, **kwargs)

    return _wrapped

from django.db.models import Q

from accounts.models import User
from portal.models import PortalNotification


def notify_user(recipient, *, title: str, message: str, link_url: str = ''):
    """Create an in-app notification for a single portal user."""
    if not recipient or not getattr(recipient, 'pk', None):
        return None
    return PortalNotification.objects.create(
        recipient=recipient,
        title=title[:160],
        message=message[:280],
        link_url=link_url[:240],
    )


def notify_users(recipients, *, title: str, message: str, link_url: str = '', exclude_user=None):
    """Bulk-create in-app notifications for a deduplicated collection of users."""
    exclude_id = getattr(exclude_user, 'pk', None)
    seen = set()
    rows = []
    safe_title = title[:160]
    safe_message = message[:280]
    safe_link = link_url[:240]
    for user in recipients:
        uid = getattr(user, 'pk', None)
        if not uid or uid == exclude_id or uid in seen:
            continue
        seen.add(uid)
        rows.append(
            PortalNotification(
                recipient_id=uid,
                title=safe_title,
                message=safe_message,
                link_url=safe_link,
            )
        )
    if rows:
        PortalNotification.objects.bulk_create(rows)
    return len(rows)


def notify_admins(*, title: str, message: str, link_url: str = '', exclude_user=None):
    """Notify all active Estate Administrators (Super Admin & Estate Chairman)."""
    admins = User.objects.filter(
        Q(role__in=[User.Role.SUPER_ADMIN, User.Role.ESTATE_CHAIRMAN]) | Q(is_superuser=True),
        is_active=True,
    )
    return notify_users(admins, title=title, message=message, link_url=link_url, exclude_user=exclude_user)


def notify_financial_officers(*, title: str, message: str, link_url: str = '', exclude_user=None):
    """Notify all active approved Financial Officers and Estate Administrators."""
    officers = User.objects.filter(
        Q(is_financial_officer=True)
        | Q(role__in=[User.Role.SUPER_ADMIN, User.Role.ESTATE_CHAIRMAN])
        | Q(is_superuser=True),
        approval_status=User.ApprovalStatus.APPROVED,
        is_active=True,
    )
    return notify_users(officers, title=title, message=message, link_url=link_url, exclude_user=exclude_user)


def notify_approved_members(*, title: str, message: str, link_url: str = '', exclude_user=None, predicate=None):
    """Notify all active approved estate members (optionally filtered by a callable)."""
    members = User.objects.filter(
        approval_status=User.ApprovalStatus.APPROVED,
        is_active=True,
    )
    if predicate is not None:
        members = [m for m in members if predicate(m)]
    return notify_users(members, title=title, message=message, link_url=link_url, exclude_user=exclude_user)

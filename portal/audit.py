from .models import AuditLog


def get_client_ip(request):
    if not request:
        return None
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def record_audit(
    *,
    request=None,
    actor=None,
    action: str,
    category: str,
    target_type: str,
    target_id='',
    summary: str,
    details: str = '',
):
    """Create an immutable audit trail entry for key portal actions."""
    user = actor or (request.user if request and getattr(request, 'user', None) and request.user.is_authenticated else None)
    actor_name = user.full_name if user else 'System / Applicant'
    actor_role = user.role_summary if user else 'Public Registration'

    return AuditLog.objects.create(
        actor=user,
        actor_name=actor_name,
        actor_role=actor_role,
        action=action,
        category=category,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else '',
        summary=summary[:300],
        details=details,
        ip_address=get_client_ip(request),
    )

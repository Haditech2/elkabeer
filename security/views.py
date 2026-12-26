from datetime import timedelta
import re
import secrets
from urllib.parse import parse_qs, urlparse

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import approved_member_required, security_officer_required
from accounts.models import User
from payments.services import generate_receipt_qr_data_uri
from portal.audit import record_audit
from portal.models import AuditLog, Committee
from portal.notifications import notify_admins, notify_user
from .forms import (
    GateAccessCodeForm,
    GateShiftLogForm,
    SecurityIncidentForm,
    SecurityIncidentUpdateForm,
)
from .models import GateAccessCode, GateShiftLog, SecurityIncident


def _generate_unique_gate_code() -> str:
    for _ in range(20):
        digits = ''.join(secrets.choice('0123456789') for _ in range(6))
        candidate = f'EK-{digits}'
        if not GateAccessCode.objects.filter(code=candidate).exists():
            return candidate
    return f'EK-{secrets.token_hex(3).upper()}'


def _normalize_gate_code_input(raw_value: str) -> str:
    """Accept plain EK-XXXXXX codes, 6 digits, or full QR verification URLs."""
    text = (raw_value or '').strip()
    if not text:
        return ''
    if '://' in text or 'code=' in text.lower():
        parsed = urlparse(text)
        params = parse_qs(parsed.query)
        code_param = (params.get('code') or [''])[0].strip()
        if code_param:
            text = code_param
    match = re.search(r'(EK-[A-Z0-9]+)', text.upper())
    if match:
        return match.group(1)
    upper = text.upper()
    if upper.isdigit():
        return f'EK-{upper}'
    return upper


@security_officer_required
def security_dashboard_view(request):
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    active_codes = GateAccessCode.objects.filter(
        status=GateAccessCode.Status.ACTIVE,
        valid_until__gte=now,
    ).select_related('member')[:12]

    checked_in_today = GateAccessCode.objects.filter(
        verified_at__gte=today_start,
    ).count()

    open_incidents = SecurityIncident.objects.exclude(
        status=SecurityIncident.Status.RESOLVED,
    ).select_related('reported_by')[:8]

    shift_logs = GateShiftLog.objects.select_related('officer')[:6]

    metrics = {
        'active_codes_count': GateAccessCode.objects.filter(
            status=GateAccessCode.Status.ACTIVE,
            valid_until__gte=now,
        ).count(),
        'checked_in_today': checked_in_today,
        'open_incidents_count': SecurityIncident.objects.exclude(
            status=SecurityIncident.Status.RESOLVED,
        ).count(),
        'critical_incidents_count': SecurityIncident.objects.filter(
            severity__in=[SecurityIncident.Severity.HIGH, SecurityIncident.Severity.CRITICAL],
        )
        .exclude(status=SecurityIncident.Status.RESOLVED)
        .count(),
    }

    return render(
        request,
        'security/dashboard.html',
        {
            'm': metrics,
            'active_codes': active_codes,
            'open_incidents': open_incidents,
            'shift_logs': shift_logs,
            'incident_form': SecurityIncidentForm(),
            'shift_form': GateShiftLogForm(),
        },
    )


@approved_member_required
def gate_codes_view(request):
    messages.info(request, 'Gate access codes are temporarily disabled.')
    if request.user.can_access_security:
        return redirect('security:dashboard')
    return redirect('portal:dashboard')


@approved_member_required
def gate_pass_view(request, code):
    messages.info(request, 'Gate access codes are temporarily disabled.')
    if request.user.can_access_security:
        return redirect('security:dashboard')
    return redirect('portal:dashboard')


@approved_member_required
@require_POST
def gate_code_revoke_view(request, code):
    messages.info(request, 'Gate access codes are temporarily disabled.')
    return redirect('portal:dashboard')


@security_officer_required
def gate_code_verify_view(request):
    messages.info(request, 'Gate access code verification is temporarily disabled.')
    return redirect('security:dashboard')


@security_officer_required
def incidents_view(request):
    status_filter = request.GET.get('status', '')
    severity_filter = request.GET.get('severity', '')

    incidents = SecurityIncident.objects.select_related('reported_by', 'resolved_by').all()
    if status_filter:
        incidents = incidents.filter(status=status_filter)
    if severity_filter:
        incidents = incidents.filter(severity=severity_filter)

    shift_logs = GateShiftLog.objects.select_related('officer')[:12]

    return render(
        request,
        'security/incidents.html',
        {
            'incidents': incidents,
            'shift_logs': shift_logs,
            'incident_form': SecurityIncidentForm(),
            'shift_form': GateShiftLogForm(),
            'status_filter': status_filter,
            'severity_filter': severity_filter,
            'IncidentModel': SecurityIncident,
        },
    )


@security_officer_required
@require_POST
def incident_create_view(request):
    form = SecurityIncidentForm(request.POST)
    if form.is_valid():
        incident = form.save(commit=False)
        incident.reported_by = request.user
        incident.save()
        record_audit(
            request=request,
            action='security_incident_logged',
            category=AuditLog.Category.GATE_ACCESS,
            target_type='SecurityIncident',
            target_id=incident.incident_code,
            summary=f'Logged security incident {incident.incident_code}: {incident.title} ({incident.get_severity_display()})',
            details=f'Location: {incident.location}',
        )
        if incident.severity in (SecurityIncident.Severity.HIGH, SecurityIncident.Severity.CRITICAL):
            notify_admins(
                title=f'{incident.get_severity_display()} security incident: {incident.incident_code}',
                message=f'{incident.title} at {incident.location}',
                link_url=reverse('security:incidents'),
                exclude_user=request.user,
            )
            sec_comm = Committee.objects.filter(name__iexact='Security').select_related('head').first()
            if sec_comm and sec_comm.head and sec_comm.head_id != request.user.pk and not sec_comm.head.is_estate_admin:
                notify_user(
                    sec_comm.head,
                    title=f'{incident.get_severity_display()} security incident: {incident.incident_code}',
                    message=f'{incident.title} at {incident.location}',
                    link_url=reverse('security:incidents'),
                )
        messages.success(request, f'Security incident {incident.incident_code} logged.')
    else:
        messages.error(request, 'Please fill in all required incident fields.')
    return redirect(request.POST.get('next') or 'security:incidents')


@security_officer_required
def incident_update_view(request, pk):
    incident = get_object_or_404(SecurityIncident.objects.select_related('reported_by'), pk=pk)
    form = SecurityIncidentUpdateForm(request.POST or None, instance=incident)
    if request.method == 'POST' and form.is_valid():
        updated = form.save(commit=False)
        if updated.status == SecurityIncident.Status.RESOLVED and not updated.resolved_at:
            updated.resolved_by = request.user
            updated.resolved_at = timezone.now()
        updated.save()
        record_audit(
            request=request,
            action='security_incident_updated',
            category=AuditLog.Category.GATE_ACCESS,
            target_type='SecurityIncident',
            target_id=updated.incident_code,
            summary=f'Updated incident {updated.incident_code} status to {updated.get_status_display()}',
            details=updated.resolution_notes,
        )
        if updated.status == SecurityIncident.Status.RESOLVED and updated.reported_by and updated.reported_by_id != request.user.pk:
            notify_user(
                updated.reported_by,
                title=f'Security incident resolved: {updated.incident_code}',
                message=f'"{updated.title}" was marked resolved by {request.user.full_name}.',
                link_url=reverse('security:incidents'),
            )
        messages.success(request, f'Incident {updated.incident_code} updated.')
        return redirect('security:incidents')
    return render(request, 'security/incident_update.html', {'incident': incident, 'form': form})


@security_officer_required
@require_POST
def shift_log_create_view(request):
    form = GateShiftLogForm(request.POST)
    if form.is_valid():
        log = form.save(commit=False)
        log.officer = request.user
        log.save()
        record_audit(
            request=request,
            action='security_shift_logged',
            category=AuditLog.Category.GATE_ACCESS,
            target_type='GateShiftLog',
            target_id=log.pk,
            summary=f'Logged {log.get_shift_type_display()} handover note',
            details=log.checkpoint_summary,
        )
        messages.success(request, 'Shift handover note recorded.')
    else:
        messages.error(request, 'Enter a shift summary before submitting.')
    return redirect(request.POST.get('next') or 'security:dashboard')


@security_officer_required
@require_POST
def gate_code_checkout_view(request, code):
    messages.info(request, 'Gate access codes are temporarily disabled.')
    return redirect('security:dashboard')


@security_officer_required
def resident_lookup_view(request):
    query = request.GET.get('q', '').strip()
    residents = User.objects.none()
    if query:
        residents = User.objects.filter(
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        ).filter(
            Q(full_name__icontains=query)
            | Q(street_name__icontains=query)
            | Q(house_number__icontains=query)
            | Q(phone_number__icontains=query)
        ).order_by('street_name', 'house_number', 'full_name')[:50]

    return render(
        request,
        'security/resident_lookup.html',
        {'query': query, 'residents': residents},
    )

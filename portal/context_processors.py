from django.db.models import Q

from accounts.models import User
from payments.models import MemberPayment
from portal.mobile_api import get_android_apk_info, get_ios_profile_info
from portal.models import EnquiryReport, FundingRequest, PortalNotification
from security.models import SecurityIncident


def estate_context(request):
    ctx = {
        'ESTATE_NAME': 'El-Kabir Police Housing Estate',
        'ESTATE_LOCATION': 'Keffi, Nasarawa State',
        'pending_members_count': 0,
        'pending_funding_count': 0,
        'assigned_funding_count': 0,
        'unreconciled_payments_count': 0,
        'open_enquiries_count': 0,
        'open_security_incidents_count': 0,
        'unread_notifications_count': 0,
        'latest_unread_notifications': [],
        'can_verify_gate': False,
        'android_apk_info': None,
        'ios_profile_info': None,
    }
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return ctx
    ctx['android_apk_info'] = get_android_apk_info(request)
    ctx['ios_profile_info'] = get_ios_profile_info(request)
    if not user.is_approved_member:
        return ctx

    unread_qs = PortalNotification.objects.filter(recipient=user, is_read=False)
    ctx['unread_notifications_count'] = unread_qs.count()
    ctx['latest_unread_notifications'] = list(unread_qs[:3])
    ctx['can_verify_gate'] = user.can_access_security
    if user.can_access_security:
        ctx['open_security_incidents_count'] = SecurityIncident.objects.exclude(
            status=SecurityIncident.Status.RESOLVED
        ).count()

    if user.is_estate_admin:
        ctx['pending_members_count'] = User.objects.filter(
            approval_status__in=[User.ApprovalStatus.PENDING, User.ApprovalStatus.NEEDS_CORRECTION]
        ).count()
        ctx['pending_funding_count'] = FundingRequest.objects.filter(
            status__in=[
                FundingRequest.Status.SUBMITTED,
                FundingRequest.Status.UNDER_REVIEW,
                FundingRequest.Status.FORWARDED,
                FundingRequest.Status.FINANCIAL_REVIEW,
                FundingRequest.Status.AWAITING_FINAL,
            ]
        ).count()
        ctx['open_enquiries_count'] = EnquiryReport.objects.filter(
            status__in=[
                EnquiryReport.Status.OPEN,
                EnquiryReport.Status.IN_REVIEW,
                EnquiryReport.Status.ASSIGNED,
                EnquiryReport.Status.IN_PROGRESS,
            ]
        ).count()
    elif user.headed_committees.exists():
        ctx['open_enquiries_count'] = EnquiryReport.objects.filter(
            committee__in=user.headed_committees.all(),
            status__in=[
                EnquiryReport.Status.OPEN,
                EnquiryReport.Status.IN_REVIEW,
                EnquiryReport.Status.ASSIGNED,
                EnquiryReport.Status.IN_PROGRESS,
            ],
        ).count()

    if user.can_review_finances:
        ctx['unreconciled_payments_count'] = MemberPayment.objects.filter(
            status=MemberPayment.Status.SUCCESS,
            is_reconciled=False,
        ).count()
        ctx['assigned_funding_count'] = FundingRequest.objects.filter(
            Q(assigned_officer=user)
            & Q(status__in=[FundingRequest.Status.FORWARDED, FundingRequest.Status.FINANCIAL_REVIEW])
        ).count()

    return ctx

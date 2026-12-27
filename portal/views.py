import csv
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.core.mail import EmailMessage
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from accounts.decorators import approved_member_required, estate_admin_required
from accounts.models import User
from payments.models import EstateCharge, MemberPayment
from security.models import GateAccessCode
from .audit import record_audit
from .mobile_api import get_android_apk_info, get_ios_profile_info
from .forms import (
    AdminEmailForm,
    AnnouncementForm,
    ChatMessageForm,
    CommitteeInfoForm,
    EnquiryReportForm,
    EnquiryResponseForm,
    FundingRequestForm,
    FundingSpendingUpdateForm,
    PortalSettingsForm,
    get_financial_officer_choices,
)
from .models import (
    Announcement,
    AuditLog,
    ChatMessage,
    Committee,
    EnquiryReport,
    EstateEmailLog,
    FundingRequest,
    FundingSpendingUpdate,
    FundingWorkflowLog,
    PortalNotification,
    PortalSettings,
)
from .notifications import notify_admins, notify_approved_members, notify_financial_officers, notify_user


def _build_admin_dashboard_payload():
    now = timezone.now()
    approved_qs = User.objects.filter(approval_status=User.ApprovalStatus.APPROVED)
    approved_count = approved_qs.count()
    owners_count = approved_qs.filter(property_relationship=User.PropertyRelationship.RESIDENT_OWNER).count()
    landlords_count = approved_qs.filter(
        property_relationship=User.PropertyRelationship.NON_RESIDENT_LANDLORD
    ).count()
    tenants_count = approved_qs.filter(property_relationship=User.PropertyRelationship.TENANT).count()

    def pct(part, whole):
        return round((part / whole) * 100) if whole else 0

    pending_statuses = [
        FundingRequest.Status.SUBMITTED,
        FundingRequest.Status.UNDER_REVIEW,
        FundingRequest.Status.FORWARDED,
        FundingRequest.Status.FINANCIAL_REVIEW,
        FundingRequest.Status.AWAITING_FINAL,
    ]
    approved_statuses = [
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
        FundingRequest.Status.CLOSED,
    ]
    successful_payments = MemberPayment.objects.filter(status=MemberPayment.Status.SUCCESS)
    metrics = {
        'total_members': User.objects.count(),
        'pending_members': User.objects.filter(
            approval_status__in=[User.ApprovalStatus.PENDING, User.ApprovalStatus.NEEDS_CORRECTION]
        ).count(),
        'approved_members': approved_count,
        'owners_count': owners_count,
        'landlords_count': landlords_count,
        'tenants_count': tenants_count,
        'owners_pct': pct(owners_count, approved_count),
        'landlords_pct': pct(landlords_count, approved_count),
        'tenants_pct': pct(tenants_count, approved_count),
        'total_collected': successful_payments.aggregate(total=Sum('base_amount'))['total'] or Decimal('0.00'),
        'unreconciled_payments': successful_payments.filter(is_reconciled=False).count(),
        'reconciled_payments': successful_payments.filter(is_reconciled=True).count(),
        'pending_funding': FundingRequest.objects.filter(status__in=pending_statuses).count(),
        'approved_funding_total': (
            FundingRequest.objects.filter(status__in=approved_statuses).aggregate(total=Sum('amount_approved'))['total']
            or Decimal('0.00')
        ),
        'open_enquiries': EnquiryReport.objects.filter(
            status__in=[
                EnquiryReport.Status.OPEN,
                EnquiryReport.Status.IN_REVIEW,
                EnquiryReport.Status.ASSIGNED,
                EnquiryReport.Status.IN_PROGRESS,
            ]
        ).count(),
        'active_gate_codes': GateAccessCode.objects.filter(
            status=GateAccessCode.Status.ACTIVE,
            valid_until__gte=now,
        ).count(),
        'committees_count': Committee.objects.count(),
    }

    charge_totals = (
        EstateCharge.objects.annotate(
            collected=Sum(
                'payments__base_amount',
                filter=Q(payments__status=MemberPayment.Status.SUCCESS),
            )
        )
        .order_by('-collected', 'title')
    )
    revenue_by_charge = {
        'labels': [c.title for c in charge_totals],
        'values': [float(c.collected or 0) for c in charge_totals],
    }

    committee_rows = []
    for c in Committee.objects.prefetch_related('funding_requests__spending_updates').all():
        reqs = list(c.funding_requests.exclude(status=FundingRequest.Status.DRAFT))
        if not reqs:
            continue
        req_sum = sum((r.amount_requested for r in reqs), Decimal('0.00'))
        app_sum = sum(
            ((r.amount_approved if r.amount_approved is not None else Decimal('0.00')) for r in reqs if r.status in approved_statuses),
            Decimal('0.00'),
        )
        spent_sum = sum((r.total_spent for r in reqs if r.status in approved_statuses), Decimal('0.00'))
        committee_rows.append((c.name, float(req_sum), float(app_sum), float(spent_sum)))

    committee_funding_summary = {
        'labels': [row[0] for row in committee_rows],
        'requested': [row[1] for row in committee_rows],
        'approved': [row[2] for row in committee_rows],
        'spent': [row[3] for row in committee_rows],
    }

    funding_status_chart = {
        'labels': ['Pending / Review', 'Returned', 'Approved / Active', 'Rejected'],
        'values': [
            FundingRequest.objects.filter(status__in=pending_statuses).count(),
            FundingRequest.objects.filter(status=FundingRequest.Status.RETURNED).count(),
            FundingRequest.objects.filter(status__in=approved_statuses).count(),
            FundingRequest.objects.filter(status=FundingRequest.Status.REJECTED).count(),
        ],
    }

    return {
        'm': metrics,
        'revenue_by_charge': revenue_by_charge,
        'committee_funding_summary': committee_funding_summary,
        'funding_status_chart': funding_status_chart,
        'residence_mix': {
            'labels': ['Resident house owners', 'Non-resident landlords', 'Tenants'],
            'values': [owners_count, landlords_count, tenants_count],
        },
        'pending_members_list': User.objects.filter(
            approval_status__in=[User.ApprovalStatus.PENDING, User.ApprovalStatus.NEEDS_CORRECTION]
        )[:6],
        'funding_queue': (
            FundingRequest.objects.filter(
                status__in=pending_statuses + [FundingRequest.Status.RETURNED]
            ).select_related('committee', 'requested_by', 'assigned_officer')[:6]
        ),
        'recent_payments': MemberPayment.objects.select_related('member', 'charge').all()[:8],
        'open_enquiries_list': (
            EnquiryReport.objects.filter(
                status__in=[
                    EnquiryReport.Status.OPEN,
                    EnquiryReport.Status.IN_REVIEW,
                    EnquiryReport.Status.ASSIGNED,
                    EnquiryReport.Status.IN_PROGRESS,
                ]
            ).select_related('member', 'committee')[:5]
        ),
        'latest_announcements': Announcement.objects.filter(is_published=True, is_archived=False)[:3],
        'upcoming_activities': Announcement.objects.filter(
            is_published=True,
            is_archived=False,
            category=Announcement.Category.ACTIVITY,
        ).order_by('event_date', '-created_at')[:3],
        'recent_audit': AuditLog.objects.all()[:6],
    }


def dashboard_view(request):
    if not request.user.is_authenticated or request.GET.get('choose') == '1':
        estate_settings = PortalSettings.get_solo()
        return render(
            request,
            'portal/welcome_choose.html',
            {
                'estate_settings': estate_settings,
                'apk_info': get_android_apk_info(request),
                'ios_info': get_ios_profile_info(request),
            },
        )
    if not request.user.is_approved_member:
        return redirect('accounts:pending_approval')

    user = request.user
    view_mode = request.GET.get('view', '')

    if user.is_estate_admin and view_mode != 'member':
        payload = _build_admin_dashboard_payload()
        return render(request, 'portal/admin_dashboard.html', payload)

    now = timezone.now()
    published_base = Announcement.objects.filter(is_published=True, is_archived=False).filter(
        Q(publish_at__isnull=True) | Q(publish_at__lte=now)
    )
    announcements = published_base[:4]
    upcoming_activities = published_base.filter(
        category=Announcement.Category.ACTIVITY,
    ).order_by('event_date', '-created_at')[:4]

    approved_funding_statuses = [
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
        FundingRequest.Status.CLOSED,
    ]
    approved_funding_qs = FundingRequest.objects.filter(status__in=approved_funding_statuses).select_related('committee')
    approved_funding_projects = list(approved_funding_qs[:5])
    approved_funding_total = approved_funding_qs.aggregate(total=Sum('amount_approved'))['total'] or Decimal('0.00')
    recent_spending_updates = list(
        FundingSpendingUpdate.objects.filter(
            funding_request__status__in=approved_funding_statuses,
        )
        .select_related('funding_request', 'funding_request__committee', 'posted_by')
        .order_by('-spent_date', '-created_at')[:6]
    )
    approved_spent_total = (
        FundingSpendingUpdate.objects.filter(funding_request__status__in=approved_funding_statuses).aggregate(
            total=Sum('amount_spent')
        )['total']
        or Decimal('0.00')
    )
    committees_overview = list(Committee.objects.select_related('head').all()[:6])

    active_charges = [c for c in EstateCharge.objects.filter(is_active=True) if c.applies_to(user)]
    paid_ids = set(
        MemberPayment.objects.filter(
            member=user,
            status=MemberPayment.Status.SUCCESS,
        ).values_list('charge_id', flat=True)
    )
    unpaid_charges = [c for c in active_charges if c.pk not in paid_ids]
    my_payments_total = (
        MemberPayment.objects.filter(member=user, status=MemberPayment.Status.SUCCESS).aggregate(total=Sum('base_amount'))[
            'total'
        ]
        or Decimal('0.00')
    )

    headed_committees = Committee.objects.filter(head=user)
    my_enquiries = EnquiryReport.objects.filter(member=user)[:4]

    linked_tenants = []
    co_tenants = []
    approved_tenants_qs = User.objects.filter(
        property_relationship=User.PropertyRelationship.TENANT,
        approval_status=User.ApprovalStatus.APPROVED,
        is_active=True,
    ).select_related('assigned_room', 'landlord_user')
    estate_tenants_count = approved_tenants_qs.count()
    estate_tenants_preview = list(approved_tenants_qs.exclude(pk=user.pk).order_by('street_name', 'house_number', 'full_name')[:6])

    if user.is_landlord_or_owner:
        linked_tenants = approved_tenants_qs.filter(
            Q(landlord_user=user)
            | Q(street_name__iexact=user.street_name, house_number__iexact=user.house_number)
            | Q(landlord_phone=user.phone_number)
        )
    elif user.property_relationship == User.PropertyRelationship.TENANT:
        co_q = Q(street_name__iexact=user.street_name, house_number__iexact=user.house_number)
        if user.landlord_user_id:
            co_q |= Q(landlord_user_id=user.landlord_user_id)
        if user.landlord_phone:
            co_q |= Q(landlord_phone=user.landlord_phone)
        co_tenants = list(approved_tenants_qs.filter(co_q).exclude(pk=user.pk).order_by('full_name'))

    forwarded_to_me = []
    if user.can_review_finances:
        forwarded_to_me = FundingRequest.objects.filter(
            assigned_officer=user,
            status=FundingRequest.Status.FORWARDED,
        ).select_related('committee', 'requested_by')[:5]

    committee_funding = []
    committee_head_stats = None
    if headed_committees.exists():
        ch_qs = FundingRequest.objects.filter(committee__in=headed_committees).select_related('committee')
        committee_funding = ch_qs[:5]
        approved_list = list(
            ch_qs.filter(
                status__in=[
                    FundingRequest.Status.APPROVED,
                    FundingRequest.Status.SPENDING_IN_PROGRESS,
                    FundingRequest.Status.COMPLETED,
                    FundingRequest.Status.CLOSED,
                ]
            )
        )
        committee_head_stats = {
            'total_requests': ch_qs.count(),
            'pending_requests': ch_qs.filter(
                status__in=[
                    FundingRequest.Status.DRAFT,
                    FundingRequest.Status.SUBMITTED,
                    FundingRequest.Status.UNDER_REVIEW,
                    FundingRequest.Status.FORWARDED,
                    FundingRequest.Status.FINANCIAL_REVIEW,
                    FundingRequest.Status.AWAITING_FINAL,
                ]
            ).count(),
            'approved_requests': len(approved_list),
            'returned_or_rejected': ch_qs.filter(
                status__in=[FundingRequest.Status.RETURNED, FundingRequest.Status.REJECTED]
            ).count(),
            'approved_total': sum((r.amount_approved or r.amount_requested for r in approved_list), Decimal('0.00')),
        }

    return render(
        request,
        'portal/dashboard.html',
        {
            'announcements': announcements,
            'upcoming_activities': upcoming_activities,
            'committees_overview': committees_overview,
            'approved_funding_projects': approved_funding_projects,
            'recent_spending_updates': recent_spending_updates,
            'approved_funding_total': approved_funding_total,
            'approved_spent_total': approved_spent_total,
            'unpaid_charges': unpaid_charges,
            'my_payments_total': my_payments_total,
            'headed_committees': headed_committees,
            'my_enquiries': my_enquiries,
            'linked_tenants': linked_tenants,
            'co_tenants': co_tenants,
            'estate_tenants_count': estate_tenants_count,
            'estate_tenants_preview': estate_tenants_preview,
            'forwarded_to_me': forwarded_to_me,
            'committee_funding': committee_funding,
            'committee_head_stats': committee_head_stats,
            'is_admin_preview': user.is_estate_admin,
        },
    )


@approved_member_required
def announcements_view(request):
    category = request.GET.get('category', '')
    show_archived = request.GET.get('archived') == '1'
    now = timezone.now()

    if request.user.is_estate_admin and request.GET.get('all') == '1':
        items = Announcement.objects.all()
    else:
        items = Announcement.objects.filter(is_published=True, is_archived=show_archived).filter(
            Q(publish_at__isnull=True) | Q(publish_at__lte=now)
        )
    if category:
        items = items.filter(category=category)

    return render(
        request,
        'portal/announcements.html',
        {
            'items': items,
            'category': category,
            'show_archived': show_archived,
            'AnnouncementModel': Announcement,
        },
    )


@estate_admin_required
def announcement_create_view(request):
    form = AnnouncementForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.created_by = request.user
        obj.save()
        record_audit(
            request=request,
            action='announcement_created',
            category=AuditLog.Category.COMMUNICATION,
            target_type='Announcement',
            target_id=obj.pk,
            summary=f'Published {obj.get_category_display()}: "{obj.title}"',
        )
        if obj.is_published and not obj.is_archived and (obj.publish_at is None or obj.publish_at <= timezone.now()):
            event_extra = f' ({obj.event_date:%d %b %Y, %H:%M})' if obj.event_date else ''
            notify_approved_members(
                title=f'New {obj.get_category_display()}: {obj.title}',
                message=f'{obj.body[:200]}{event_extra}',
                link_url=reverse('portal:announcements'),
                exclude_user=request.user,
            )
        messages.success(request, 'Announcement has been saved.')
        return redirect('portal:announcements')
    return render(request, 'portal/announcement_form.html', {'form': form, 'is_edit': False})


@estate_admin_required
def announcement_edit_view(request, pk):
    obj = get_object_or_404(Announcement, pk=pk)
    form = AnnouncementForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        updated = form.save()
        record_audit(
            request=request,
            action='announcement_updated',
            category=AuditLog.Category.COMMUNICATION,
            target_type='Announcement',
            target_id=updated.pk,
            summary=f'Updated {updated.get_category_display()}: "{updated.title}"',
        )
        messages.success(request, 'Announcement updated.')
        return redirect('portal:announcements')
    return render(request, 'portal/announcement_form.html', {'form': form, 'is_edit': True, 'announcement': obj})


@estate_admin_required
@require_POST
def announcement_archive_view(request, pk):
    obj = get_object_or_404(Announcement, pk=pk)
    obj.is_archived = not obj.is_archived
    obj.save(update_fields=['is_archived'])
    state = 'archived' if obj.is_archived else 'restored'
    record_audit(
        request=request,
        action='announcement_archived',
        category=AuditLog.Category.COMMUNICATION,
        target_type='Announcement',
        target_id=obj.pk,
        summary=f'{state.title()} notice: "{obj.title}"',
    )
    messages.info(request, f'Notice "{obj.title}" {state}.')
    return redirect('portal:announcements')


@estate_admin_required
@require_POST
def announcement_delete_view(request, pk):
    obj = get_object_or_404(Announcement, pk=pk)
    title = obj.title
    obj.delete()
    record_audit(
        request=request,
        action='announcement_deleted',
        category=AuditLog.Category.COMMUNICATION,
        target_type='Announcement',
        target_id=pk,
        summary=f'Removed notice/activity: "{title}"',
    )
    messages.info(request, f'Removed "{title}".')
    return redirect('portal:announcements')


@approved_member_required
def committees_view(request):
    approved_statuses = [
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
        FundingRequest.Status.CLOSED,
    ]
    committees = list(
        Committee.objects.select_related('head')
        .prefetch_related('members', 'funding_requests__spending_updates')
        .all()
    )
    for c in committees:
        approved_reqs = [fr for fr in c.funding_requests.all() if fr.status in approved_statuses]
        c.approved_count = len(approved_reqs)
        c.approved_total = sum(
            (fr.amount_approved if fr.amount_approved is not None else fr.amount_requested for fr in approved_reqs),
            Decimal('0.00'),
        )
        c.total_spent = sum((fr.total_spent for fr in approved_reqs), Decimal('0.00'))
    return render(request, 'portal/committees.html', {'committees': committees})


@approved_member_required
def committee_detail_view(request, slug):
    committee = get_object_or_404(Committee.objects.select_related('head').prefetch_related('members'), slug=slug)
    can_edit = request.user.is_estate_admin or committee.head_id == request.user.pk
    approved_statuses = [
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
        FundingRequest.Status.CLOSED,
    ]

    if can_edit or request.user.can_review_finances:
        funding_requests = committee.funding_requests.select_related('requested_by')[:12]
    else:
        funding_requests = committee.funding_requests.filter(
            status__in=approved_statuses
        ).select_related('requested_by')[:12]

    spending_updates = FundingSpendingUpdate.objects.filter(
        funding_request__committee=committee,
        funding_request__status__in=approved_statuses,
    ).select_related('funding_request', 'posted_by')[:15]

    if can_edit:
        enquiries = committee.enquiries.select_related('member')[:8]
    else:
        enquiries = committee.enquiries.filter(member=request.user).select_related('member')[:8]

    return render(
        request,
        'portal/committee_detail.html',
        {
            'committee': committee,
            'can_edit': can_edit,
            'funding_requests': funding_requests,
            'spending_updates': spending_updates,
            'enquiries': enquiries,
        },
    )


def _sync_committee_head_roles(committee, old_head, request):
    """Promote newly assigned committee heads, clean up replaced heads, and notify new leadership."""
    new_head = committee.head
    if old_head and old_head != new_head and old_head.role == User.Role.COMMITTEE_HEAD:
        if not old_head.headed_committees.exists():
            old_head.role = User.Role.MEMBER
            old_head.save(update_fields=['role'])

    if new_head and old_head != new_head:
        if new_head.role == User.Role.MEMBER:
            new_head.role = User.Role.COMMITTEE_HEAD
            new_head.save(update_fields=['role'])
        notify_user(
            new_head,
            title=f'Appointed Head of {committee.name} Committee',
            message=f'{request.user.full_name} assigned you as Committee Head for {committee.name}.',
            link_url=reverse('portal:committee_detail', args=[committee.slug]),
        )


@estate_admin_required
def committee_create_view(request):
    form = CommitteeInfoForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        committee = form.save(commit=False)
        committee.slug = slugify(committee.name)
        committee.save()
        form.save_m2m()
        _sync_committee_head_roles(committee, None, request)
        record_audit(
            request=request,
            action='committee_created',
            category=AuditLog.Category.COMMITTEE,
            target_type='Committee',
            target_id=committee.pk,
            summary=f'Created {committee.name} Committee',
            details=f'Head: {committee.head.full_name if committee.head else "Unassigned"}',
        )
        messages.success(request, f'{committee.name} Committee has been created.')
        return redirect('portal:committee_detail', slug=committee.slug)

    return render(
        request,
        'portal/committee_edit.html',
        {'committee': None, 'form': form, 'is_create': True},
    )


@approved_member_required
def committee_edit_view(request, slug):
    committee = get_object_or_404(Committee, slug=slug)
    if not (request.user.is_estate_admin or committee.head_id == request.user.pk):
        messages.error(request, 'Only the Committee Head or an Estate Administrator can update this committee.')
        return redirect('portal:committee_detail', slug=committee.slug)

    old_head = committee.head
    form = CommitteeInfoForm(request.POST or None, instance=committee, user=request.user)
    if request.method == 'POST' and form.is_valid():
        updated = form.save(commit=False)
        if request.user.is_estate_admin and 'name' in form.cleaned_data:
            updated.slug = slugify(updated.name)
        updated.save()
        form.save_m2m()
        _sync_committee_head_roles(updated, old_head, request)
        record_audit(
            request=request,
            action='committee_updated',
            category=AuditLog.Category.COMMITTEE,
            target_type='Committee',
            target_id=updated.pk,
            summary=f'Updated committee information for {updated.name}',
            details=f'Head: {updated.head.full_name if updated.head else "Unassigned"}',
        )
        messages.success(request, f'{updated.name} Committee information updated.')
        return redirect('portal:committee_detail', slug=updated.slug)

    return render(
        request,
        'portal/committee_edit.html',
        {'committee': committee, 'form': form, 'is_create': False},
    )


@estate_admin_required
@require_POST
def committee_delete_view(request, slug):
    committee = get_object_or_404(Committee, slug=slug)
    if committee.funding_requests.exists() or committee.enquiries.exists():
        messages.error(
            request,
            f'Cannot delete {committee.name} Committee because it has linked funding requests or enquiries.',
        )
        return redirect('portal:committee_detail', slug=committee.slug)

    name = committee.name
    old_head = committee.head
    pk = committee.pk
    committee.delete()
    if old_head and old_head.role == User.Role.COMMITTEE_HEAD and not old_head.headed_committees.exists():
        old_head.role = User.Role.MEMBER
        old_head.save(update_fields=['role'])

    record_audit(
        request=request,
        action='committee_deleted',
        category=AuditLog.Category.COMMITTEE,
        target_type='Committee',
        target_id=pk,
        summary=f'Deleted committee: {name}',
    )
    messages.success(request, f'{name} Committee removed.')
    return redirect('portal:committees')


@approved_member_required
def enquiries_view(request):
    user = request.user
    if user.is_estate_admin:
        enquiries = EnquiryReport.objects.select_related('member', 'committee', 'responded_by').all()
    elif user.headed_committees.exists():
        enquiries = EnquiryReport.objects.select_related('member', 'committee', 'responded_by').filter(
            Q(member=user) | Q(committee__in=user.headed_committees.all())
        )
    else:
        enquiries = EnquiryReport.objects.select_related('member', 'committee', 'responded_by').filter(member=user)

    status_filter = request.GET.get('status', '')
    if status_filter:
        enquiries = enquiries.filter(status=status_filter)

    paginator = Paginator(enquiries, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    form = EnquiryReportForm()
    return render(
        request,
        'portal/enquiries.html',
        {
            'enquiries': page_obj.object_list,
            'page_obj': page_obj,
            'form': form,
            'status_filter': status_filter,
            'EnquiryModel': EnquiryReport,
        },
    )


@approved_member_required
@require_POST
def enquiry_create_view(request):
    form = EnquiryReportForm(request.POST, request.FILES)
    if form.is_valid():
        enquiry = form.save(commit=False)
        enquiry.member = request.user
        enquiry.save()
        target_label = enquiry.committee.name if enquiry.committee else 'General Estate Management'
        record_audit(
            request=request,
            action='enquiry_submitted',
            category=AuditLog.Category.ENQUIRY,
            target_type='EnquiryReport',
            target_id=enquiry.pk,
            summary=f'Submitted {enquiry.get_enquiry_type_display()}: "{enquiry.subject}" -> {target_label}',
        )
        if enquiry.committee and enquiry.committee.head and enquiry.committee.head_id != request.user.pk:
            notify_user(
                enquiry.committee.head,
                title=f'New {enquiry.get_enquiry_type_display()} for {enquiry.committee.name}',
                message=f'{request.user.full_name}: "{enquiry.subject}"',
                link_url=reverse('portal:enquiry_respond', args=[enquiry.pk]),
            )
        notify_admins(
            title=f'New resident {enquiry.get_enquiry_type_display().lower()}: {enquiry.subject}',
            message=f'Submitted by {request.user.full_name} ({target_label}).',
            link_url=reverse('portal:enquiry_respond', args=[enquiry.pk]),
            exclude_user=request.user,
        )
        messages.success(request, 'Your enquiry/issue report has been submitted.')
    else:
        messages.error(request, 'Please fill in both subject and message.')
    return redirect('portal:enquiries')


@approved_member_required
def enquiry_respond_view(request, pk):
    enquiry = get_object_or_404(EnquiryReport.objects.select_related('member', 'committee'), pk=pk)
    can_respond = request.user.is_estate_admin or (
        enquiry.committee and enquiry.committee.head_id == request.user.pk
    )
    if not can_respond:
        messages.error(request, 'Only Estate Administrators or the target Committee Head can respond to this report.')
        return redirect('portal:enquiries')

    form = EnquiryResponseForm(request.POST or None, instance=enquiry, user=request.user)
    if request.method == 'POST' and form.is_valid():
        updated = form.save(commit=False)
        updated.responded_by = request.user
        updated.responded_at = timezone.now()
        updated.save()
        record_audit(
            request=request,
            action='enquiry_updated',
            category=AuditLog.Category.ENQUIRY,
            target_type='EnquiryReport',
            target_id=updated.pk,
            summary=f'Updated enquiry "{updated.subject}" status to {updated.get_status_display()}',
            details=updated.response,
        )
        notify_user(
            updated.member,
            title=f'Enquiry updated: {updated.get_status_display()}',
            message=f'"{updated.subject}" was updated by {request.user.full_name}.',
            link_url=reverse('portal:enquiries'),
        )
        messages.success(request, 'Response saved and status updated.')
        return redirect('portal:enquiries')

    return render(request, 'portal/enquiry_respond.html', {'enquiry': enquiry, 'form': form})


@approved_member_required
def funding_list_view(request):
    user = request.user
    status_filter = request.GET.get('status', '')
    committee_filter = request.GET.get('committee', '')

    approved_statuses = [
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
        FundingRequest.Status.CLOSED,
    ]
    pending_statuses = [
        FundingRequest.Status.SUBMITTED,
        FundingRequest.Status.UNDER_REVIEW,
        FundingRequest.Status.FORWARDED,
        FundingRequest.Status.FINANCIAL_REVIEW,
        FundingRequest.Status.AWAITING_FINAL,
    ]

    qs = FundingRequest.objects.select_related('committee', 'requested_by', 'assigned_officer', 'reviewed_by')
    if not (user.is_estate_admin or user.can_review_finances):
        if user.headed_committees.exists():
            qs = qs.filter(Q(committee__in=user.headed_committees.all()) | Q(status__in=approved_statuses))
        else:
            qs = qs.filter(status__in=approved_statuses)

    if status_filter:
        qs = qs.filter(status=status_filter)
    if committee_filter:
        qs = qs.filter(committee_id=committee_filter)

    can_submit = user.is_estate_admin or user.headed_committees.exists()
    show_review_queue_stats = user.is_estate_admin or user.can_review_finances or user.headed_committees.exists()
    committees = Committee.objects.all()

    approved_qs = FundingRequest.objects.filter(status__in=approved_statuses)
    approved_total = approved_qs.aggregate(total=Sum('amount_approved'))['total'] or Decimal('0.00')
    approved_spent_total = sum((fr.total_spent for fr in approved_qs), Decimal('0.00'))

    recent_spending_qs = FundingSpendingUpdate.objects.filter(
        funding_request__status__in=approved_statuses,
    ).select_related('funding_request', 'funding_request__committee', 'posted_by')
    if committee_filter:
        recent_spending_qs = recent_spending_qs.filter(funding_request__committee_id=committee_filter)
    recent_spending = recent_spending_qs[:20]

    summary = {
        'submitted': FundingRequest.objects.filter(status__in=[FundingRequest.Status.SUBMITTED, FundingRequest.Status.UNDER_REVIEW]).count(),
        'forwarded': FundingRequest.objects.filter(status__in=[FundingRequest.Status.FORWARDED, FundingRequest.Status.FINANCIAL_REVIEW, FundingRequest.Status.AWAITING_FINAL]).count(),
        'returned': FundingRequest.objects.filter(status=FundingRequest.Status.RETURNED).count(),
        'approved_total': approved_total,
        'approved_count': approved_qs.count(),
        'approved_spent_total': approved_spent_total,
    }

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'portal/funding_list.html',
        {
            'requests': page_obj.object_list,
            'page_obj': page_obj,
            'recent_spending': recent_spending,
            'can_submit': can_submit,
            'show_review_queue_stats': show_review_queue_stats,
            'committees': committees,
            'status_filter': status_filter,
            'committee_filter': committee_filter,
            'summary': summary,
            'FundingModel': FundingRequest,
        },
    )


@approved_member_required
def funding_create_view(request):
    user = request.user
    if not (user.is_estate_admin or user.headed_committees.exists()):
        messages.error(request, 'Only Committee Heads or Estate Administrators can submit funding requests.')
        return redirect('portal:funding_list')

    initial = {}
    headed = user.headed_committees.first()
    if headed:
        initial['committee'] = headed

    form = FundingRequestForm(request.POST or None, request.FILES or None, user=user, initial=initial)
    if request.method == 'POST' and form.is_valid():
        save_mode = request.POST.get('save_mode', 'submit')
        fr = form.save(commit=False)
        fr.requested_by = user
        fr.status = FundingRequest.Status.DRAFT if save_mode == 'draft' else FundingRequest.Status.SUBMITTED
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.DRAFTED if save_mode == 'draft' else FundingWorkflowLog.Action.SUBMITTED,
            previous_status='',
            new_status=fr.status,
            comment='Saved as draft.' if save_mode == 'draft' else f'Funding request submitted for ₦{fr.amount_requested:,.2f}.',
        )
        record_audit(
            request=request,
            action='funding_drafted' if save_mode == 'draft' else 'funding_submitted',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'{fr.committee.name} Committee {"saved draft" if save_mode == "draft" else "submitted"} {fr.request_code}: "{fr.title}" (₦{fr.amount_requested:,.2f})',
        )
        if save_mode != 'draft':
            notify_financial_officers(
                title=f'New funding request: {fr.request_code}',
                message=f'{fr.committee.name} Committee requested ₦{fr.amount_requested:,.2f} for "{fr.title}".',
                link_url=reverse('portal:funding_detail', args=[fr.pk]),
                exclude_user=user,
            )
        messages.success(
            request,
            f'Draft {fr.request_code} saved.' if save_mode == 'draft' else f'Funding request {fr.request_code} submitted for review.',
        )
        return redirect('portal:funding_detail', pk=fr.pk)

    return render(request, 'portal/funding_form.html', {'form': form, 'is_edit': False})


@approved_member_required
def funding_detail_view(request, pk):
    fr = get_object_or_404(
        FundingRequest.objects.select_related('committee', 'committee__head', 'requested_by', 'assigned_officer', 'reviewed_by'),
        pk=pk,
    )
    user = request.user
    is_committee_head = fr.committee.head_id == user.pk or fr.requested_by_id == user.pk
    approved_states = (
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
        FundingRequest.Status.CLOSED,
    )

    if fr.status not in approved_states and not (
        user.is_estate_admin or user.can_review_finances or is_committee_head
    ):
        messages.error(request, 'You do not have permission to view this pending funding request.')
        return redirect('portal:funding_list')

    can_resubmit = is_committee_head and fr.status in (FundingRequest.Status.RETURNED, FundingRequest.Status.DRAFT)
    can_add_spending = (is_committee_head or user.is_estate_admin) and fr.status in (
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
    )
    can_close_spending = (is_committee_head or user.is_estate_admin) and fr.status in (
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
        FundingRequest.Status.COMPLETED,
    )
    reviewable_states = (
        FundingRequest.Status.SUBMITTED,
        FundingRequest.Status.UNDER_REVIEW,
        FundingRequest.Status.FORWARDED,
        FundingRequest.Status.FINANCIAL_REVIEW,
        FundingRequest.Status.AWAITING_FINAL,
    )
    can_review = (user.is_estate_admin or user.can_review_finances) and fr.status in reviewable_states
    can_final_decide = user.is_estate_admin and fr.status in reviewable_states

    officer_choices = get_financial_officer_choices(exclude_user=user)
    spending_form = FundingSpendingUpdateForm()

    return render(
        request,
        'portal/funding_detail.html',
        {
            'fr': fr,
            'workflow_logs': fr.workflow_logs.select_related('actor', 'forwarded_to').all(),
            'spending_updates': fr.spending_updates.select_related('posted_by').all(),
            'can_resubmit': can_resubmit,
            'can_add_spending': can_add_spending,
            'can_close_spending': can_close_spending,
            'can_review': can_review,
            'can_final_decide': can_final_decide,
            'officer_choices': officer_choices,
            'spending_form': spending_form,
        },
    )


@approved_member_required
def funding_edit_view(request, pk):
    fr = get_object_or_404(FundingRequest, pk=pk)
    is_owner = fr.committee.head_id == request.user.pk or fr.requested_by_id == request.user.pk
    if not (is_owner or request.user.is_estate_admin) or fr.status not in (
        FundingRequest.Status.RETURNED,
        FundingRequest.Status.DRAFT,
    ):
        messages.error(request, 'Only draft or returned funding requests can be edited and submitted.')
        return redirect('portal:funding_detail', pk=fr.pk)

    prev_status = fr.status
    form = FundingRequestForm(request.POST or None, request.FILES or None, instance=fr, user=request.user)
    if request.method == 'POST' and form.is_valid():
        save_mode = request.POST.get('save_mode', 'submit')
        updated = form.save(commit=False)
        updated.status = FundingRequest.Status.DRAFT if save_mode == 'draft' else FundingRequest.Status.SUBMITTED
        updated.assigned_officer = None
        resubmit_note = (request.POST.get('resubmit_note') or '').strip() or (
            'Updated draft.' if save_mode == 'draft' else 'Corrections completed and submitted.'
        )
        updated.current_comment = resubmit_note
        updated.save()

        FundingWorkflowLog.objects.create(
            funding_request=updated,
            actor=request.user,
            actor_role=request.user.role_summary,
            action=FundingWorkflowLog.Action.DRAFTED if save_mode == 'draft' else FundingWorkflowLog.Action.RESUBMITTED,
            previous_status=prev_status,
            new_status=updated.status,
            comment=resubmit_note,
        )
        record_audit(
            request=request,
            action='funding_resubmitted',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=updated.request_code,
            summary=f'Updated and {"saved draft" if save_mode == "draft" else "resubmitted"} {updated.request_code} (₦{updated.amount_requested:,.2f})',
            details=resubmit_note,
        )
        if save_mode != 'draft':
            notify_financial_officers(
                title=f'Funding request resubmitted: {updated.request_code}',
                message=f'{updated.committee.name} Committee resubmitted "{updated.title}" (₦{updated.amount_requested:,.2f}).',
                link_url=reverse('portal:funding_detail', args=[updated.pk]),
                exclude_user=request.user,
            )
        messages.success(request, f'Funding request {updated.request_code} updated.')
        return redirect('portal:funding_detail', pk=updated.pk)

    return render(request, 'portal/funding_form.html', {'form': form, 'is_edit': True, 'fr': fr})


@approved_member_required
@require_POST
def funding_action_view(request, pk):
    fr = get_object_or_404(FundingRequest, pk=pk)
    user = request.user
    decision = request.POST.get('decision', '').strip()
    comment = (request.POST.get('comment') or '').strip()
    prev_status = fr.status

    if decision in ('complete', 'close'):
        is_owner = fr.committee.head_id == user.pk or fr.requested_by_id == user.pk
        if not (is_owner or user.is_estate_admin):
            messages.error(request, 'You are not authorised to close this funding request.')
            return redirect('portal:funding_detail', pk=fr.pk)
        if decision == 'close' and not user.is_estate_admin:
            messages.error(request, 'Only Estate Administrators can close a completed funding request.')
            return redirect('portal:funding_detail', pk=fr.pk)
        new_st = FundingRequest.Status.COMPLETED if decision == 'complete' else FundingRequest.Status.CLOSED
        fr.status = new_st
        fr.current_comment = comment or f'Marked as {fr.get_status_display()}.'
        fr.save()
        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.COMPLETED if decision == 'complete' else FundingWorkflowLog.Action.CLOSED,
            previous_status=prev_status,
            new_status=new_st,
            comment=fr.current_comment,
        )
        record_audit(
            request=request,
            action=f'funding_{decision}',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'Marked {fr.request_code} as {fr.get_status_display()}',
            details=fr.current_comment,
        )
        messages.success(request, f'Funding request {fr.request_code} marked as {fr.get_status_display()}.')
        return redirect('portal:funding_detail', pk=fr.pk)

    if not (user.is_estate_admin or user.can_review_finances):
        messages.error(request, 'You are not authorised to review funding requests.')
        return redirect('portal:funding_detail', pk=fr.pk)

    reviewable = (
        FundingRequest.Status.SUBMITTED,
        FundingRequest.Status.UNDER_REVIEW,
        FundingRequest.Status.FORWARDED,
        FundingRequest.Status.FINANCIAL_REVIEW,
        FundingRequest.Status.AWAITING_FINAL,
    )
    if fr.status not in reviewable:
        messages.warning(request, 'This funding request is not currently awaiting review.')
        return redirect('portal:funding_detail', pk=fr.pk)

    if decision == 'approve':
        if not user.is_estate_admin:
            messages.error(request, 'Only Super Admin or the Estate Chairman can grant final funding approval.')
            return redirect('portal:funding_detail', pk=fr.pk)

        raw_amt = (request.POST.get('amount_approved') or '').strip()
        try:
            approved_amt = Decimal(raw_amt) if raw_amt else fr.amount_requested
            if approved_amt <= 0:
                raise InvalidOperation()
        except InvalidOperation:
            messages.error(request, 'Enter a valid approved amount.')
            return redirect('portal:funding_detail', pk=fr.pk)

        fr.status = FundingRequest.Status.APPROVED
        fr.amount_approved = approved_amt
        fr.assigned_officer = None
        fr.reviewed_by = user
        fr.reviewed_at = timezone.now()
        fr.current_comment = comment or f'Approved for ₦{approved_amt:,.2f}.'
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.APPROVED,
            previous_status=prev_status,
            new_status=fr.status,
            comment=fr.current_comment,
        )
        record_audit(
            request=request,
            action='funding_approved',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'Approved funding request {fr.request_code} ({fr.committee.name}) for ₦{approved_amt:,.2f}',
            details=fr.current_comment,
        )
        notify_user(
            fr.requested_by,
            title=f'Funding approved: {fr.request_code}',
            message=f'{fr.title} was approved for ₦{approved_amt:,.2f} by {user.full_name}.',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
        )
        notify_approved_members(
            title=f'Committee budget approved: {fr.committee.name}',
            message=f'"{fr.title}" approved for ₦{approved_amt:,.2f}. View project details and spending updates.',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
            exclude_user=fr.requested_by,
        )
        messages.success(request, f'Funding request {fr.request_code} approved for ₦{approved_amt:,.2f}.')

    elif decision == 'reject':
        if not user.is_estate_admin:
            messages.error(request, 'Only Super Admin or the Estate Chairman can reject a funding request.')
            return redirect('portal:funding_detail', pk=fr.pk)
        if not comment:
            messages.error(request, 'Please provide a reason for rejecting this funding request.')
            return redirect('portal:funding_detail', pk=fr.pk)

        fr.status = FundingRequest.Status.REJECTED
        fr.assigned_officer = None
        fr.reviewed_by = user
        fr.reviewed_at = timezone.now()
        fr.current_comment = comment
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.REJECTED,
            previous_status=prev_status,
            new_status=fr.status,
            comment=comment,
        )
        record_audit(
            request=request,
            action='funding_rejected',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'Rejected funding request {fr.request_code} ({fr.committee.name})',
            details=comment,
        )
        notify_user(
            fr.requested_by,
            title=f'Funding rejected: {fr.request_code}',
            message=f'{fr.title} was rejected by {user.full_name}.',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
        )
        messages.warning(request, f'Funding request {fr.request_code} has been rejected.')

    elif decision == 'return':
        if not comment:
            messages.error(request, 'Please specify what needs to be corrected before returning this request.')
            return redirect('portal:funding_detail', pk=fr.pk)

        fr.status = FundingRequest.Status.RETURNED
        fr.assigned_officer = None
        fr.reviewed_by = user
        fr.reviewed_at = timezone.now()
        fr.current_comment = comment
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.RETURNED,
            previous_status=prev_status,
            new_status=fr.status,
            comment=comment,
        )
        record_audit(
            request=request,
            action='funding_returned',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'Returned funding request {fr.request_code} for correction',
            details=comment,
        )
        notify_user(
            fr.requested_by,
            title=f'Funding returned for correction: {fr.request_code}',
            message=f'{fr.title} requires correction: {comment[:120]}',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
        )
        messages.info(request, f'Funding request {fr.request_code} returned to {fr.committee.name} Committee for correction.')

    elif decision == 'forward':
        target_id = request.POST.get('forward_to')
        target_officer = get_financial_officer_choices(exclude_user=user).filter(pk=target_id).first()
        if not target_officer:
            messages.error(request, 'Select a valid financial officer to forward this request to.')
            return redirect('portal:funding_detail', pk=fr.pk)

        fr.status = FundingRequest.Status.FORWARDED
        fr.assigned_officer = target_officer
        fr.current_comment = comment or f'Forwarded to {target_officer.full_name} for financial review and comment.'
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.FORWARDED,
            previous_status=prev_status,
            new_status=fr.status,
            forwarded_to=target_officer,
            comment=fr.current_comment,
        )
        record_audit(
            request=request,
            action='funding_forwarded',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'Forwarded {fr.request_code} to {target_officer.full_name} for comment',
            details=fr.current_comment,
        )
        notify_user(
            target_officer,
            title=f'Funding forwarded for comment: {fr.request_code}',
            message=f'{user.full_name} forwarded {fr.committee.name} request "{fr.title}" to you.',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
        )
        messages.success(request, f'Forwarded {fr.request_code} to {target_officer.full_name} for comment.')

    elif decision == 'recommend':
        fr.assigned_officer = None
        fr.status = FundingRequest.Status.AWAITING_FINAL
        fr.current_comment = comment or f'Financial review completed by {user.full_name}; forwarded for final approval.'
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.RECOMMENDED,
            previous_status=prev_status,
            new_status=fr.status,
            comment=fr.current_comment,
        )
        record_audit(
            request=request,
            action='funding_recommended',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'{user.full_name} forwarded {fr.request_code} for final approval',
            details=fr.current_comment,
        )
        notify_admins(
            title=f'Funding awaiting final approval: {fr.request_code}',
            message=f'{user.full_name} recommended "{fr.title}" ({fr.committee.name}) for final approval.',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
            exclude_user=user,
        )
        messages.success(request, f'Funding request {fr.request_code} forwarded for final approval.')

    elif decision == 'comment':
        if not comment:
            messages.error(request, 'Enter your financial review comment before submitting.')
            return redirect('portal:funding_detail', pk=fr.pk)

        fr.current_comment = comment
        fr.status = FundingRequest.Status.FINANCIAL_REVIEW
        if fr.assigned_officer_id == user.pk:
            fr.assigned_officer = None
        fr.save()

        FundingWorkflowLog.objects.create(
            funding_request=fr,
            actor=user,
            actor_role=user.role_summary,
            action=FundingWorkflowLog.Action.COMMENTED,
            previous_status=prev_status,
            new_status=fr.status,
            comment=comment,
        )
        record_audit(
            request=request,
            action='funding_commented',
            category=AuditLog.Category.FUNDING,
            target_type='FundingRequest',
            target_id=fr.request_code,
            summary=f'Added financial officer comment on {fr.request_code}',
            details=comment,
        )
        messages.success(request, 'Financial review comment recorded.')
    else:
        messages.error(request, 'Unknown funding workflow action.')

    return redirect('portal:funding_detail', pk=fr.pk)


@approved_member_required
@require_POST
def spending_add_view(request, pk):
    fr = get_object_or_404(FundingRequest, pk=pk)
    is_owner = fr.committee.head_id == request.user.pk or fr.requested_by_id == request.user.pk
    if not (is_owner or request.user.is_estate_admin) or fr.status not in (
        FundingRequest.Status.APPROVED,
        FundingRequest.Status.SPENDING_IN_PROGRESS,
    ):
        messages.error(request, 'Spending updates can only be added to approved requests by the Committee Head or Admin.')
        return redirect('portal:funding_detail', pk=fr.pk)

    form = FundingSpendingUpdateForm(request.POST, request.FILES)
    if form.is_valid():
        update = form.save(commit=False)
        update.funding_request = fr
        update.posted_by = request.user
        update.save()
        if fr.status == FundingRequest.Status.APPROVED:
            fr.status = FundingRequest.Status.SPENDING_IN_PROGRESS
            fr.save(update_fields=['status'])
        record_audit(
            request=request,
            action='spending_updated',
            category=AuditLog.Category.FUNDING,
            target_type='FundingSpendingUpdate',
            target_id=fr.request_code,
            summary=f'Posted spending update on {fr.request_code}: "{update.title}" (₦{update.amount_spent:,.2f})',
            details=f'Vendor: {update.vendor_or_payee or "N/A"} | Ref: {update.receipt_reference or "N/A"}',
        )
        notify_approved_members(
            title=f'Committee spending update: {fr.committee.name}',
            message=f'{update.title} — ₦{update.amount_spent:,.2f} spent on "{fr.title}".',
            link_url=reverse('portal:funding_detail', args=[fr.pk]),
            exclude_user=request.user,
        )
        messages.success(request, 'Spending update recorded.')
    else:
        messages.error(request, 'Please check the spending update fields and try again.')

    return redirect('portal:funding_detail', pk=fr.pk)


@estate_admin_required
def audit_trail_view(request):
    category = request.GET.get('category', '')
    search = request.GET.get('q', '').strip()

    logs = AuditLog.objects.select_related('actor').all()
    if category:
        logs = logs.filter(category=category)
    if search:
        logs = logs.filter(
            Q(actor_name__icontains=search)
            | Q(summary__icontains=search)
            | Q(details__icontains=search)
            | Q(target_id__icontains=search)
        )

    paginator = Paginator(logs, 30)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'portal/audit_trail.html',
        {
            'logs': page_obj.object_list,
            'page_obj': page_obj,
            'category': category,
            'search': search,
            'AuditModel': AuditLog,
        },
    )


@estate_admin_required
def export_audit_csv_view(request):
    category = request.GET.get('category', '')
    search = request.GET.get('q', '').strip()
    logs = AuditLog.objects.all()
    if category:
        logs = logs.filter(category=category)
    if search:
        logs = logs.filter(
            Q(actor_name__icontains=search)
            | Q(summary__icontains=search)
            | Q(details__icontains=search)
            | Q(target_id__icontains=search)
        )

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="El-Kabir-Audit-Trail-{timezone.now():%Y%m%d}.csv"'
    writer = csv.writer(response)
    writer.writerow(['Timestamp', 'Actor', 'Role', 'Category', 'Action', 'Target', 'Summary', 'Details'])
    for log in logs[:1000]:
        writer.writerow([
            log.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            log.actor_name,
            log.actor_role,
            log.get_category_display(),
            log.action,
            f'{log.target_type} #{log.target_id}' if log.target_id else log.target_type,
            log.summary,
            log.details,
        ])
    return response


@estate_admin_required
def export_admin_excel_view(request):
    from .exports import build_admin_excel_workbook
    payload = _build_admin_dashboard_payload()
    workbook_io = build_admin_excel_workbook(
        metrics=payload['m'],
        members=User.objects.all().order_by('street_name', 'house_number', 'full_name'),
        payments=MemberPayment.objects.select_related('member', 'charge').all(),
        funding_requests=FundingRequest.objects.select_related('committee', 'requested_by').all(),
        enquiries=EnquiryReport.objects.select_related('member', 'committee').all(),
        gate_codes=GateAccessCode.objects.select_related('member').all(),
    )
    stamp = timezone.now().strftime('%Y%m%d')
    filename = f'El-Kabir-Estate-Report-{stamp}.xlsx'

    record_audit(
        request=request,
        action='admin_report_exported',
        category=AuditLog.Category.PAYMENT,
        target_type='ExcelExport',
        target_id=stamp,
        summary=f'Exported estate administration Excel workbook ({filename})',
    )

    response = HttpResponse(
        workbook_io.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@estate_admin_required
def export_admin_pdf_view(request):
    from .exports import build_admin_pdf_report
    payload = _build_admin_dashboard_payload()
    pdf_io = build_admin_pdf_report(
        metrics=payload['m'],
        revenue_by_charge=payload['revenue_by_charge'],
        committee_funding_summary=payload['committee_funding_summary'],
        recent_payments=payload['recent_payments'],
        funding_queue=payload['funding_queue'],
        generated_by=f"{request.user.full_name} ({request.user.role_summary}) — {timezone.now():%d %b %Y, %H:%M}",
    )
    stamp = timezone.now().strftime('%Y%m%d')
    filename = f'El-Kabir-Estate-Report-{stamp}.pdf'

    record_audit(
        request=request,
        action='admin_report_exported',
        category=AuditLog.Category.PAYMENT,
        target_type='PDFExport',
        target_id=stamp,
        summary=f'Exported estate administration PDF report ({filename})',
    )

    response = HttpResponse(pdf_io.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@approved_member_required
def notifications_view(request):
    items = PortalNotification.objects.filter(recipient=request.user)[:60]
    return render(request, 'portal/notifications.html', {'notifications_list': items})


@approved_member_required
@require_POST
def notifications_mark_read_view(request):
    PortalNotification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')
    next_url = (request.POST.get('next') or '').strip()
    if next_url.startswith('/'):
        return redirect(next_url)
    return redirect('portal:notifications')


@approved_member_required
def notification_open_view(request, pk):
    notif = get_object_or_404(PortalNotification, pk=pk, recipient=request.user)
    if not notif.is_read:
        notif.is_read = True
        notif.save(update_fields=['is_read'])
    if notif.link_url and notif.link_url.startswith('/'):
        return redirect(notif.link_url)
    return redirect('portal:notifications')


@approved_member_required
def guidelines_view(request):
    committees = Committee.objects.select_related('head').all()
    portal_settings = PortalSettings.get_solo()
    return render(request, 'portal/guidelines.html', {'committees': committees, 'portal_settings': portal_settings})


@estate_admin_required
def portal_settings_view(request):
    settings_obj = PortalSettings.get_solo()
    is_super = request.user.role == User.Role.SUPER_ADMIN or request.user.is_superuser
    form = PortalSettingsForm(request.POST or None, instance=settings_obj)
    if request.method == 'POST':
        if not is_super:
            messages.error(request, 'Only a Super Admin can modify Portal Settings.')
            return redirect('portal:portal_settings')
        if form.is_valid():
            updated = form.save(commit=False)
            updated.updated_by = request.user
            updated.save()
            record_audit(
                request=request,
                action='portal_settings_updated',
                category=AuditLog.Category.COMMITTEE,
                target_type='PortalSettings',
                target_id=updated.pk,
                summary='Updated estate portal settings and governance configuration',
            )
            messages.success(request, 'Portal settings updated.')
            return redirect('portal:portal_settings')
    elif not is_super:
        for f in form.fields.values():
            f.disabled = True
    return render(request, 'portal/portal_settings.html', {'form': form, 'is_super': is_super, 'settings_obj': settings_obj})


@approved_member_required
def chatroom_view(request):
    topic_filter = request.GET.get('topic', '')
    form = ChatMessageForm(request.POST or None)

    if request.method == 'POST' and form.is_valid():
        msg = form.save(commit=False)
        msg.author = request.user
        msg.save()
        record_audit(
            request=request,
            action='chat_message_posted',
            category=AuditLog.Category.COMMUNICATION,
            target_type='ChatMessage',
            target_id=msg.pk,
            summary=f'{request.user.full_name} posted in Community Chatroom ({msg.get_topic_display()})',
            details=msg.message[:200],
        )
        if msg.topic == ChatMessage.Topic.ALERT:
            notify_approved_members(
                title=f'Member alert from {request.user.full_name}',
                message=msg.message[:240],
                link_url=reverse('portal:chatroom'),
                exclude_user=request.user,
            )
        messages.success(request, 'Your message has been posted to the estate chatroom.')
        if topic_filter:
            return redirect(f"{reverse('portal:chatroom')}?topic={topic_filter}")
        return redirect('portal:chatroom')

    qs = ChatMessage.objects.select_related('author').all()
    if topic_filter:
        qs = qs.filter(topic=topic_filter)

    pinned_messages = qs.filter(is_pinned=True)
    recent_messages = list(qs.filter(is_pinned=False).order_by('-created_at')[:80])
    recent_messages.reverse()

    if request.GET.get('format') == 'json':
        def serialize(m):
            return {
                'id': m.pk,
                'author': m.author.full_name,
                'residence': m.author.residence_label,
                'relationship': m.author.get_property_relationship_display(),
                'topic': m.get_topic_display(),
                'topic_code': m.topic,
                'message': m.message,
                'is_pinned': m.is_pinned,
                'is_mine': m.author_id == request.user.pk,
                'created_at': timezone.localtime(m.created_at).strftime('%d %b %Y, %H:%M'),
            }

        return JsonResponse(
            {
                'pinned': [serialize(m) for m in pinned_messages],
                'messages': [serialize(m) for m in recent_messages],
            }
        )

    return render(
        request,
        'portal/chatroom.html',
        {
            'form': form,
            'pinned_messages': pinned_messages,
            'chat_messages': recent_messages,
            'topic_filter': topic_filter,
            'ChatModel': ChatMessage,
        },
    )


@approved_member_required
@require_POST
def chat_message_delete_view(request, pk):
    msg = get_object_or_404(ChatMessage, pk=pk)
    if msg.author_id != request.user.pk and not request.user.is_estate_admin:
        messages.error(request, 'You can only delete your own chatroom messages.')
        return redirect('portal:chatroom')
    msg.delete()
    record_audit(
        request=request,
        action='chat_message_deleted',
        category=AuditLog.Category.COMMUNICATION,
        target_type='ChatMessage',
        target_id=pk,
        summary=f'Removed chatroom message #{pk}',
    )
    messages.info(request, 'Message removed from chatroom.')
    return redirect('portal:chatroom')


@estate_admin_required
@require_POST
def chat_message_pin_view(request, pk):
    msg = get_object_or_404(ChatMessage, pk=pk)
    msg.is_pinned = not msg.is_pinned
    msg.save(update_fields=['is_pinned'])
    state = 'Pinned' if msg.is_pinned else 'Unpinned'
    messages.success(request, f'{state} chatroom message.')
    return redirect('portal:chatroom')


@estate_admin_required
def email_center_view(request):
    preselected_member = None
    member_id = request.GET.get('member')
    initial = {}
    if member_id:
        preselected_member = User.objects.filter(pk=member_id, is_active=True).first()
        if preselected_member:
            initial = {
                'dispatch_mode': EstateEmailLog.DispatchMode.SINGLE,
                'recipient_member': preselected_member.pk,
                'custom_email': preselected_member.email,
            }

    form = AdminEmailForm(request.POST or None, initial=initial)

    if request.method == 'POST' and form.is_valid():
        mode = form.cleaned_data['dispatch_mode']
        member = form.cleaned_data['recipient_member']
        custom_email = (form.cleaned_data['custom_email'] or '').strip()
        subject = form.cleaned_data['subject'].strip()
        body = form.cleaned_data['message'].strip()
        also_notify = form.cleaned_data['also_notify_in_app']

        approved_active = User.objects.filter(
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        target_users = []
        recipient_emails = []
        recipient_user = None
        recipient_summary = ''

        if mode == EstateEmailLog.DispatchMode.SINGLE:
            target_email = custom_email or (member.email if member else '')
            recipient_emails = [target_email] if target_email else []
            recipient_user = member
            if member:
                target_users = [member]
                recipient_summary = f'{member.full_name} <{target_email}>'
            else:
                recipient_summary = target_email
        else:
            if mode == EstateEmailLog.DispatchMode.ALL_APPROVED:
                qs = approved_active
            elif mode == EstateEmailLog.DispatchMode.COMMITTEE_HEADS:
                qs = approved_active.filter(role=User.Role.COMMITTEE_HEAD)
            else:
                qs = approved_active.filter(property_relationship=mode)
            target_users = list(qs)
            recipient_emails = sorted({u.email.strip() for u in target_users if u.email and u.email.strip()})
            recipient_summary = f'{dict(EstateEmailLog.DispatchMode.choices).get(mode)} ({len(recipient_emails)} with email)'

        status = 'sent'
        error_msg = ''
        if not recipient_emails and not (also_notify and target_users):
            messages.warning(
                request,
                'None of the selected members have an email address on record. Add email addresses or enable in-app notifications.',
            )
            return redirect('portal:email_center')

        if recipient_emails:
            try:
                if mode == EstateEmailLog.DispatchMode.SINGLE:
                    mail = EmailMessage(
                        subject=f'[El-Kabir Estate] {subject}',
                        body=body,
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        to=recipient_emails,
                    )
                else:
                    mail = EmailMessage(
                        subject=f'[El-Kabir Estate] {subject}',
                        body=body,
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        to=[settings.DEFAULT_FROM_EMAIL],
                        bcc=recipient_emails,
                    )
                mail.send(fail_silently=False)
            except Exception as exc:
                status = 'failed'
                error_msg = str(exc)[:250]
        else:
            status = 'in_app_only'

        if also_notify and target_users and status != 'failed':
            for u in target_users:
                notify_user(
                    u,
                    title=subject[:160],
                    message=body[:280],
                    link_url=reverse('portal:notifications'),
                )

        email_log = EstateEmailLog.objects.create(
            sender=request.user,
            dispatch_mode=mode,
            recipient_user=recipient_user,
            recipient_summary=recipient_summary,
            recipients_count=len(recipient_emails),
            subject=subject,
            body=body,
            also_notify_in_app=also_notify,
            status=status,
            error_message=error_msg,
        )
        record_audit(
            request=request,
            action='admin_email_sent',
            category=AuditLog.Category.COMMUNICATION,
            target_type='EstateEmailLog',
            target_id=email_log.pk,
            summary=f'Dispatched {email_log.get_dispatch_mode_display()} email "{subject}" ({len(recipient_emails)} recipients)',
            details=f'Summary: {recipient_summary} | Status: {status}',
        )

        if status == 'failed':
            messages.error(request, f'Email delivery failed: {error_msg}')
        elif status == 'in_app_only':
            messages.info(request, f'No email addresses on file for target group; sent in-app portal notifications to {len(target_users)} member(s).')
        else:
            extra = f' and notified {len(target_users)} member(s) in-app' if also_notify and target_users else ''
            messages.success(request, f'Email "{subject}" dispatched to {len(recipient_emails)} address(es){extra}.')
        return redirect('portal:email_center')

    logs_qs = EstateEmailLog.objects.select_related('sender', 'recipient_user').all()
    paginator = Paginator(logs_qs, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'portal/email_center.html',
        {
            'form': form,
            'logs': page_obj,
            'page_obj': page_obj,
            'preselected_member': preselected_member,
            'email_ready_count': User.objects.filter(
                approval_status=User.ApprovalStatus.APPROVED,
                is_active=True,
            )
            .exclude(email='')
            .count(),
            'smtp_configured': bool(settings.EMAIL_HOST),
        },
    )

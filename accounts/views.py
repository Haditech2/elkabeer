import csv
import json
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from portal.audit import record_audit
from portal.models import AuditLog, Committee
from portal.notifications import notify_admins, notify_user
from .decorators import approved_member_required, estate_admin_required
from .forms import (
    AdminMemberCreateForm,
    AdminMemberUpdateForm,
    EstateLoginForm,
    EstatePasswordChangeForm,
    MemberProfileUpdateForm,
    MemberRegistrationForm,
    PropertyRoomForm,
)
from .models import PropertyRoom, User


def login_view(request):
    if request.user.is_authenticated:
        if request.user.is_approved_member:
            if request.user.is_security_officer and not request.user.is_estate_admin:
                return redirect('security:dashboard')
            return redirect('portal:dashboard')
        return redirect('accounts:pending_approval')

    form = EstateLoginForm(request=request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        login(request, user)
        if form.cleaned_data.get('remember_me'):
            request.session.set_expiry(getattr(settings, 'SESSION_COOKIE_AGE', 60 * 60 * 24 * 90))
        else:
            request.session.set_expiry(0)  # Expire on browser close

        if not user.is_approved_member:
            return redirect('accounts:pending_approval')
        messages.success(request, f'Welcome back, {user.full_name}.')
        next_url = request.GET.get('next')
        if next_url:
            return redirect(next_url)
        if user.is_security_officer and not user.is_estate_admin:
            return redirect('security:dashboard')
        return redirect('portal:dashboard')

    return render(request, 'accounts/login.html', {'form': form})


def _available_rooms_for_landlord(landlord):
    rooms = []
    for r in PropertyRoom.objects.filter(landlord=landlord, is_available=True).order_by('room_name'):
        if r.active_tenant is None:
            rooms.append(r)
    return rooms


@require_GET
def landlord_rooms_api_view(request):
    """Return available rooms belonging to the selected verified landlord."""
    landlord_id = (request.GET.get('landlord_id') or '').strip()
    if not landlord_id or not landlord_id.isdigit():
        return JsonResponse({'ok': False, 'error': 'Select a valid landlord.', 'rooms': []}, status=400)

    landlord = User.objects.filter(
        pk=int(landlord_id),
        approval_status=User.ApprovalStatus.APPROVED,
        is_active=True,
        property_relationship__in=[
            User.PropertyRelationship.RESIDENT_OWNER,
            User.PropertyRelationship.NON_RESIDENT_LANDLORD,
        ],
    ).first()
    if not landlord:
        return JsonResponse({'ok': False, 'error': 'Landlord not found.', 'rooms': []}, status=404)

    rooms = _available_rooms_for_landlord(landlord)
    return JsonResponse(
        {
            'ok': True,
            'landlord': {
                'id': landlord.pk,
                'full_name': landlord.full_name,
                'residence_label': landlord.residence_label,
            },
            'rooms': [
                {
                    'id': r.pk,
                    'room_name': r.room_name,
                    'street_name': r.street_name,
                    'house_number': r.house_number,
                    'description': r.description,
                    'label': f"{r.room_name} — House {r.house_number}, {r.street_name}"
                    + (f" ({r.description})" if r.description else ''),
                }
                for r in rooms
            ],
        }
    )


def register_view(request):
    if request.user.is_authenticated:
        if request.user.is_approved_member:
            return redirect('portal:dashboard')
        return redirect('accounts:pending_approval')

    form = MemberRegistrationForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        room_detail = f', Room: {user.assigned_room.room_name}' if user.assigned_room_id else ''
        record_audit(
            request=request,
            actor=user,
            action='registration_submitted',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=user.pk,
            summary=f'New registration submitted for {user.full_name} ({user.residence_label})',
            details=f'Relationship: {user.get_property_relationship_display()}, Phone: {user.phone_number}{room_detail}',
        )
        notify_admins(
            title=f'New signup awaiting approval: {user.full_name}',
            message=f'{user.get_property_relationship_display()} at {user.residence_label} ({user.phone_number}) registered.',
            link_url=reverse('accounts:member_directory') + '?status=pending',
            exclude_user=user,
        )
        if user.property_relationship == User.PropertyRelationship.TENANT and user.landlord_user_id:
            room_text = f' ({user.assigned_room.room_name})' if user.assigned_room_id else ''
            notify_user(
                user.landlord_user,
                title='New tenant registered on your property',
                message=f'{user.full_name} ({user.phone_number}) selected {user.residence_label}{room_text} and awaits verification.',
                link_url=reverse('accounts:profile'),
            )
        notify_user(
            user,
            title='Signup received',
            message=f'Your registration for {user.residence_label} is awaiting Estate Administrator verification.',
            link_url=reverse('portal:dashboard'),
        )
        login(request, user, backend='accounts.backends.PhoneOrEmailBackend')
        messages.info(
            request,
            'Registration received. An Estate Administrator will verify your residence details before activating portal access.',
        )
        return redirect('accounts:pending_approval')

    streets = sorted(
        set(User.objects.values_list('street_name', flat=True))
        | {'Command Close', 'Peace Avenue', 'Unity Crescent', 'Harmony Street', 'Crescent A', 'Gatehouse Road'}
    )
    verified_landlords = list(
        User.objects.filter(
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
            property_relationship__in=[
                User.PropertyRelationship.RESIDENT_OWNER,
                User.PropertyRelationship.NON_RESIDENT_LANDLORD,
            ],
        ).order_by('full_name')
    )
    available_rooms = [
        r
        for r in PropertyRoom.objects.filter(
            is_available=True,
            landlord__in=verified_landlords,
        )
        .select_related('landlord')
        .order_by('room_name')
        if r.active_tenant is None
    ]
    rooms_by_landlord = {}
    for r in available_rooms:
        rooms_by_landlord.setdefault(str(r.landlord_id), []).append(
            {
                'id': r.pk,
                'room_name': r.room_name,
                'street_name': r.street_name,
                'house_number': r.house_number,
                'description': r.description,
                'label': f'{r.room_name} — House {r.house_number}, {r.street_name}'
                + (f' ({r.description})' if r.description else ''),
            }
        )
    for ll in verified_landlords:
        ll.available_rooms_count = len(rooms_by_landlord.get(str(ll.pk), []))

    return render(
        request,
        'accounts/register.html',
        {
            'form': form,
            'streets': streets,
            'verified_landlords': verified_landlords,
            'rooms_by_landlord_json': json.dumps(rooms_by_landlord),
        },
    )


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, 'You have been signed out safely.')
    return redirect('accounts:login')


@login_required
def pending_approval_view(request):
    if request.user.is_approved_member:
        return redirect('portal:dashboard')

    form = MemberProfileUpdateForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        updated = form.save(commit=False)
        updated.approval_status = User.ApprovalStatus.PENDING
        updated.rejection_reason = ''
        updated.save()
        record_audit(
            request=request,
            action='registration_resubmitted',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=updated.pk,
            summary=f'Updated and resubmitted pending registration for {updated.full_name} ({updated.residence_label})',
        )
        notify_admins(
            title=f'Signup details resubmitted: {updated.full_name}',
            message=f'{updated.full_name} ({updated.residence_label}) updated their registration for verification.',
            link_url=reverse('accounts:member_directory') + '?status=pending',
            exclude_user=updated,
        )
        messages.success(request, 'Residence details updated and resubmitted for administrator verification.')
        return redirect('accounts:pending_approval')

    return render(request, 'accounts/pending_approval.html', {'member': request.user, 'form': form})


@approved_member_required
def change_password_view(request):
    form = EstatePasswordChangeForm(user=request.user, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        record_audit(
            request=request,
            action='password_changed',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=user.pk,
            summary=f'{user.full_name} updated their portal password',
        )
        messages.success(request, 'Your password has been updated.')
        return redirect('accounts:profile')
    return render(request, 'accounts/change_password.html', {'form': form})


@approved_member_required
def profile_view(request):
    old_snapshot = (
        f'{request.user.full_name} | {request.user.phone_number} | '
        f'{request.user.residence_label} | {request.user.get_property_relationship_display()}'
    )
    form = MemberProfileUpdateForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        updated_user = form.save()
        new_snapshot = (
            f'{updated_user.full_name} | {updated_user.phone_number} | '
            f'{updated_user.residence_label} | {updated_user.get_property_relationship_display()}'
        )
        record_audit(
            request=request,
            action='profile_updated',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=updated_user.pk,
            summary=f'Updated profile and residence details for {updated_user.full_name}',
            details=f'Before: {old_snapshot}\nAfter: {new_snapshot}',
        )
        messages.success(request, 'Your profile and residence record have been updated.')
        return redirect('accounts:profile')

    headed_committees = Committee.objects.filter(head=request.user)
    linked_tenants = []
    co_tenants = []
    my_rooms = []
    room_form = None
    if request.user.is_landlord_or_owner:
        linked_tenants = User.objects.filter(
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        ).filter(
            Q(landlord_user=request.user)
            | Q(street_name__iexact=request.user.street_name, house_number__iexact=request.user.house_number)
            | Q(landlord_phone=request.user.phone_number)
        )
        my_rooms = PropertyRoom.objects.filter(landlord=request.user).prefetch_related('tenants')
        room_form = PropertyRoomForm(landlord=request.user)
    elif request.user.property_relationship == User.PropertyRelationship.TENANT:
        co_q = Q(street_name__iexact=request.user.street_name, house_number__iexact=request.user.house_number)
        if request.user.landlord_user_id:
            co_q |= Q(landlord_user_id=request.user.landlord_user_id)
        if request.user.landlord_phone:
            co_q |= Q(landlord_phone=request.user.landlord_phone)
        co_tenants = list(
            User.objects.filter(
                property_relationship=User.PropertyRelationship.TENANT,
                approval_status=User.ApprovalStatus.APPROVED,
                is_active=True,
            )
            .filter(co_q)
            .exclude(pk=request.user.pk)
            .select_related('assigned_room', 'landlord_user')
            .order_by('full_name')
        )
    return render(
        request,
        'accounts/profile.html',
        {
            'form': form,
            'headed_committees': headed_committees,
            'linked_tenants': linked_tenants,
            'co_tenants': co_tenants,
            'my_rooms': my_rooms,
            'room_form': room_form,
        },
    )


@approved_member_required
def tenant_directory_view(request):
    """Read-only directory allowing tenants and verified residents to see fellow estate tenants."""
    search = request.GET.get('q', '').strip()
    street_filter = request.GET.get('street', '').strip()
    scope = request.GET.get('scope', '').strip()

    base_qs = (
        User.objects.filter(
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        .select_related('assigned_room', 'landlord_user')
        .order_by('street_name', 'house_number', 'full_name')
    )

    co_tenant_ids = set()
    if request.user.property_relationship == User.PropertyRelationship.TENANT:
        co_q = Q(street_name__iexact=request.user.street_name, house_number__iexact=request.user.house_number)
        if request.user.landlord_user_id:
            co_q |= Q(landlord_user_id=request.user.landlord_user_id)
        if request.user.landlord_phone:
            co_q |= Q(landlord_phone=request.user.landlord_phone)
        co_tenant_ids = set(base_qs.filter(co_q).exclude(pk=request.user.pk).values_list('pk', flat=True))
    elif request.user.is_landlord_or_owner:
        ll_q = Q(street_name__iexact=request.user.street_name, house_number__iexact=request.user.house_number) | Q(
            landlord_user=request.user
        ) | Q(landlord_phone=request.user.phone_number)
        co_tenant_ids = set(base_qs.filter(ll_q).values_list('pk', flat=True))

    tenants_qs = base_qs
    if scope == 'mine' and co_tenant_ids:
        tenants_qs = tenants_qs.filter(pk__in=co_tenant_ids)
    elif scope == 'mine':
        tenants_qs = tenants_qs.none()

    if street_filter:
        tenants_qs = tenants_qs.filter(street_name__iexact=street_filter)
    if search:
        tenants_qs = tenants_qs.filter(
            Q(full_name__icontains=search)
            | Q(street_name__icontains=search)
            | Q(house_number__icontains=search)
            | Q(landlord_name__icontains=search)
            | Q(assigned_room__room_name__icontains=search)
        )

    streets = sorted(set(base_qs.values_list('street_name', flat=True)))
    paginator = Paginator(tenants_qs, 24)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'accounts/tenant_directory.html',
        {
            'tenants': page_obj.object_list,
            'page_obj': page_obj,
            'total_tenants': base_qs.count(),
            'co_tenant_ids': co_tenant_ids,
            'co_tenants_count': len(co_tenant_ids),
            'streets': streets,
            'street_filter': street_filter,
            'search': search,
            'scope': scope,
        },
    )


@approved_member_required
@require_POST
def room_create_view(request):
    landlord_id = request.POST.get('landlord_id')
    if landlord_id and request.user.is_estate_admin:
        landlord = get_object_or_404(
            User,
            pk=landlord_id,
            property_relationship__in=[
                User.PropertyRelationship.RESIDENT_OWNER,
                User.PropertyRelationship.NON_RESIDENT_LANDLORD,
            ],
        )
        redirect_to = request.POST.get('next') or reverse('accounts:property_registry')
    else:
        if not request.user.is_landlord_or_owner:
            messages.error(request, 'Only verified landlords or property owners can add rooms.')
            return redirect('accounts:profile')
        landlord = request.user
        redirect_to = request.POST.get('next') or reverse('accounts:profile')

    form = PropertyRoomForm(request.POST, landlord=landlord)
    if form.is_valid():
        room = form.save()
        record_audit(
            request=request,
            action='property_room_added',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='PropertyRoom',
            target_id=room.pk,
            summary=f'Added room "{room.room_name}" for {landlord.full_name} ({room.residence_label})',
        )
        if landlord.pk != request.user.pk:
            notify_user(
                landlord,
                title='New property room listed',
                message=f'{request.user.full_name} added "{room.room_name}" ({room.residence_label}) to your property.',
                link_url=reverse('accounts:profile'),
            )
        messages.success(request, f'Room "{room.room_name}" added and listed for tenant registration.')
    else:
        err = next((errs[0] for errs in form.errors.values() if errs), 'Could not add room.')
        messages.error(request, err)
    return redirect(redirect_to)


@approved_member_required
@require_POST
def room_toggle_view(request, pk):
    room = get_object_or_404(PropertyRoom.objects.select_related('landlord'), pk=pk)
    if room.landlord_id != request.user.pk and not request.user.is_estate_admin:
        messages.error(request, 'You do not have permission to update this room.')
        return redirect('accounts:profile')

    redirect_to = request.POST.get('next') or (
        reverse('accounts:property_registry') if request.user.is_estate_admin and room.landlord_id != request.user.pk else reverse('accounts:profile')
    )
    if not room.is_available and room.active_tenant is not None:
        messages.error(
            request,
            f'"{room.room_name}" is currently assigned to {room.active_tenant.full_name} and cannot be marked available.',
        )
        return redirect(redirect_to)

    room.is_available = not room.is_available
    room.save(update_fields=['is_available', 'updated_at'])
    state = 'available' if room.is_available else 'unavailable'
    messages.info(request, f'Room "{room.room_name}" marked as {state}.')
    return redirect(redirect_to)


@approved_member_required
@require_POST
def room_delete_view(request, pk):
    room = get_object_or_404(PropertyRoom.objects.select_related('landlord'), pk=pk)
    if room.landlord_id != request.user.pk and not request.user.is_estate_admin:
        messages.error(request, 'You do not have permission to remove this room.')
        return redirect('accounts:profile')

    redirect_to = request.POST.get('next') or (
        reverse('accounts:property_registry') if request.user.is_estate_admin and room.landlord_id != request.user.pk else reverse('accounts:profile')
    )
    if room.active_tenant is not None:
        messages.error(request, f'Cannot remove "{room.room_name}" while it is occupied by {room.active_tenant.full_name}.')
        return redirect(redirect_to)

    room_name = room.room_name
    room.delete()
    messages.info(request, f'Removed room "{room_name}".')
    return redirect(redirect_to)


@estate_admin_required
def export_members_csv_view(request):
    members = User.objects.all().order_by('street_name', 'house_number', 'full_name')
    status_filter = request.GET.get('status', '')
    relationship_filter = request.GET.get('relationship', '')
    if status_filter:
        members = members.filter(approval_status=status_filter)
    if relationship_filter:
        members = members.filter(property_relationship=relationship_filter)

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="El-Kabir-Members-{timezone.now():%Y%m%d}.csv"'
    writer = csv.writer(response)
    writer.writerow([
        'Full Name', 'Phone Number', 'Email', 'Street Name', 'House Number',
        'Property Relationship', 'Landlord Name', 'Landlord Phone', 'Household Size', 'Role', 'Approval Status',
    ])
    for m in members:
        writer.writerow([
            m.full_name, m.phone_number, m.email or '', m.street_name, m.house_number,
            m.get_property_relationship_display(), m.landlord_name, m.landlord_phone,
            m.household_size if m.household_size is not None else '',
            m.role_summary, m.get_approval_status_display(),
        ])
    return response


@estate_admin_required
def member_directory_view(request):
    status_filter = request.GET.get('status', '')
    relationship_filter = request.GET.get('relationship', '')
    role_filter = request.GET.get('role', '')
    search = request.GET.get('q', '').strip()

    members = User.objects.all()
    if status_filter:
        members = members.filter(approval_status=status_filter)
    if relationship_filter:
        members = members.filter(property_relationship=relationship_filter)
    if role_filter:
        members = members.filter(role=role_filter)
    if search:
        members = members.filter(
            Q(full_name__icontains=search)
            | Q(phone_number__icontains=search)
            | Q(street_name__icontains=search)
            | Q(house_number__icontains=search)
            | Q(email__icontains=search)
        )

    pending_members = User.objects.filter(
        approval_status__in=[User.ApprovalStatus.PENDING, User.ApprovalStatus.NEEDS_CORRECTION]
    )
    counts = {
        'total': User.objects.count(),
        'pending': User.objects.filter(approval_status=User.ApprovalStatus.PENDING).count(),
        'needs_correction': User.objects.filter(approval_status=User.ApprovalStatus.NEEDS_CORRECTION).count(),
        'approved': User.objects.filter(approval_status=User.ApprovalStatus.APPROVED).count(),
        'resident_owners': User.objects.filter(property_relationship=User.PropertyRelationship.RESIDENT_OWNER).count(),
        'non_resident_landlords': User.objects.filter(
            property_relationship=User.PropertyRelationship.NON_RESIDENT_LANDLORD
        ).count(),
        'tenants': User.objects.filter(property_relationship=User.PropertyRelationship.TENANT).count(),
    }

    paginator = Paginator(members, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'accounts/member_directory.html',
        {
            'members': page_obj.object_list,
            'page_obj': page_obj,
            'pending_members': pending_members,
            'counts': counts,
            'status_filter': status_filter,
            'relationship_filter': relationship_filter,
            'role_filter': role_filter,
            'search': search,
            'UserModel': User,
        },
    )


@estate_admin_required
def create_member_view(request):
    form = AdminMemberCreateForm(request.POST or None, request.FILES or None, acting_user=request.user)
    if request.method == 'POST' and form.is_valid():
        member = form.save(commit=False)
        if member.approval_status == User.ApprovalStatus.APPROVED:
            member.approved_by = request.user
            member.approved_at = timezone.now()
        member.save()
        record_audit(
            request=request,
            action='member_created_by_admin',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=member.pk,
            summary=f'Admin created account for {member.full_name} ({member.residence_label})',
            details=f'Role: {member.role_summary} | Status: {member.get_approval_status_display()}',
        )
        messages.success(request, f'Account created for {member.full_name}.')
        return redirect('accounts:member_directory')

    return render(request, 'accounts/create_member.html', {'form': form})


@estate_admin_required
@require_POST
def approve_member_view(request, pk):
    member = get_object_or_404(User, pk=pk)
    member.approval_status = User.ApprovalStatus.APPROVED
    member.approved_by = request.user
    member.approved_at = timezone.now()
    member.rejection_reason = ''
    member.save()

    record_audit(
        request=request,
        action='member_approved',
        category=AuditLog.Category.MEMBERSHIP,
        target_type='User',
        target_id=member.pk,
        summary=f'Approved membership registration for {member.full_name} ({member.residence_label})',
        details=f'Relationship: {member.get_property_relationship_display()}',
    )
    notify_user(
        member,
        title='Membership approved',
        message=f'Your residence registration for {member.residence_label} has been verified by {request.user.full_name}.',
        link_url=reverse('portal:dashboard'),
    )
    if member.property_relationship == User.PropertyRelationship.TENANT and member.landlord_user_id:
        notify_user(
            member.landlord_user,
            title='Tenant approved on your property',
            message=f'{member.full_name} has been verified for {member.residence_label}.',
            link_url=reverse('accounts:profile'),
        )
    messages.success(request, f'{member.full_name} has been approved and granted full portal access.')
    return redirect('accounts:member_directory')


@estate_admin_required
@require_POST
def reject_member_view(request, pk):
    member = get_object_or_404(User.objects.select_related('assigned_room'), pk=pk)
    if member.pk == request.user.pk or member.role == User.Role.SUPER_ADMIN:
        messages.error(request, 'Cannot reject a Super Admin or your own account.')
        return redirect('accounts:member_directory')

    reason = (request.POST.get('reason') or '').strip() or 'Residence details could not be verified.'
    assigned_room = member.assigned_room
    member.approval_status = User.ApprovalStatus.REJECTED
    member.rejection_reason = reason
    member.approved_by = request.user
    member.approved_at = timezone.now()
    member.save()
    if assigned_room is not None:
        assigned_room.release_if_unoccupied()

    record_audit(
        request=request,
        action='member_rejected',
        category=AuditLog.Category.MEMBERSHIP,
        target_type='User',
        target_id=member.pk,
        summary=f'Rejected registration for {member.full_name} ({member.residence_label})',
        details=f'Reason: {reason}',
    )
    notify_user(
        member,
        title='Registration not approved',
        message=f'Your registration for {member.residence_label} was rejected: {reason}',
        link_url=reverse('accounts:pending_approval'),
    )
    messages.warning(request, f'Registration for {member.full_name} was marked as rejected.')
    return redirect('accounts:member_directory')


@estate_admin_required
@require_POST
def return_member_view(request, pk):
    member = get_object_or_404(User, pk=pk)
    if member.pk == request.user.pk or member.role == User.Role.SUPER_ADMIN:
        messages.error(request, 'Cannot return a Super Admin or your own account.')
        return redirect('accounts:member_directory')

    reason = (request.POST.get('reason') or '').strip() or 'Please review and correct your residence or landlord details.'
    member.approval_status = User.ApprovalStatus.NEEDS_CORRECTION
    member.rejection_reason = reason
    member.approved_by = request.user
    member.approved_at = timezone.now()
    member.save()

    record_audit(
        request=request,
        action='member_returned_for_correction',
        category=AuditLog.Category.MEMBERSHIP,
        target_type='User',
        target_id=member.pk,
        summary=f'Returned registration for {member.full_name} ({member.residence_label}) for correction',
        details=f'Correction note: {reason}',
    )
    notify_user(
        member,
        title='Registration requires correction',
        message=f'Please update your registration for {member.residence_label}: {reason}',
        link_url=reverse('accounts:pending_approval'),
    )
    messages.info(request, f'Registration for {member.full_name} was returned for correction.')
    return redirect('accounts:member_directory')


@estate_admin_required
def manage_member_view(request, pk):
    member = get_object_or_404(User.objects.select_related('assigned_room'), pk=pk)
    old_role = member.role_summary
    old_status = member.get_approval_status_display()
    old_res = member.residence_label
    prev_room = member.assigned_room

    form = AdminMemberUpdateForm(request.POST or None, request.FILES or None, instance=member, acting_user=request.user)
    if request.method == 'POST' and form.is_valid():
        updated = form.save(commit=False)
        if updated.approval_status == User.ApprovalStatus.APPROVED and not updated.approved_at:
            updated.approved_by = request.user
            updated.approved_at = timezone.now()
        if updated.property_relationship != User.PropertyRelationship.TENANT:
            updated.assigned_room = None
            updated.landlord_user = None
        updated.save()
        if prev_room is not None and (
            updated.assigned_room_id != prev_room.pk
            or updated.approval_status == User.ApprovalStatus.REJECTED
            or not updated.is_active
        ):
            prev_room.release_if_unoccupied()

        record_audit(
            request=request,
            action='member_record_updated',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=updated.pk,
            summary=f'Updated member record & role for {updated.full_name}',
            details=(
                f'Role: {old_role} -> {updated.role_summary}\n'
                f'Status: {old_status} -> {updated.get_approval_status_display()}\n'
                f'Residence: {old_res} -> {updated.residence_label}'
            ),
        )
        if updated.pk != request.user.pk:
            notify_user(
                updated,
                title='Account record updated',
                message=f'Your portal record was updated by {request.user.full_name} ({updated.role_summary} · {updated.get_approval_status_display()}).',
                link_url=reverse('accounts:profile'),
            )
        messages.success(request, f'Updated record for {updated.full_name}.')
        return redirect('accounts:member_directory')

    return render(
        request,
        'accounts/manage_member.html',
        {'form': form, 'member': member},
    )


@estate_admin_required
def property_registry_view(request):
    street_filter = request.GET.get('street', '').strip()
    search = request.GET.get('q', '').strip()

    users_qs = User.objects.select_related('assigned_room').all().order_by('street_name', 'house_number', 'full_name')
    streets = sorted(set(User.objects.values_list('street_name', flat=True)))
    if street_filter:
        users_qs = users_qs.filter(street_name__iexact=street_filter)
    if search:
        users_qs = users_qs.filter(
            Q(street_name__icontains=search)
            | Q(house_number__icontains=search)
            | Q(full_name__icontains=search)
            | Q(landlord_name__icontains=search)
        )

    rooms_by_landlord = {}
    for rm in PropertyRoom.objects.select_related('landlord').prefetch_related('tenants').all():
        rooms_by_landlord.setdefault(rm.landlord_id, []).append(rm)

    properties = {}
    for u in users_qs:
        key = (u.street_name.strip().title(), u.house_number.strip().upper())
        entry = properties.setdefault(
            key,
            {
                'street_name': u.street_name,
                'house_number': u.house_number,
                'owners': [],
                'non_resident_landlords': [],
                'tenants': [],
                'rooms': [],
                'total_members': 0,
            },
        )
        entry['total_members'] += 1
        if u.property_relationship == User.PropertyRelationship.RESIDENT_OWNER:
            entry['owners'].append(u)
            entry['rooms'].extend(rooms_by_landlord.get(u.pk, []))
        elif u.property_relationship == User.PropertyRelationship.NON_RESIDENT_LANDLORD:
            entry['non_resident_landlords'].append(u)
            entry['rooms'].extend(rooms_by_landlord.get(u.pk, []))
        else:
            entry['tenants'].append(u)

    landlords = User.objects.filter(
        approval_status=User.ApprovalStatus.APPROVED,
        is_active=True,
        property_relationship__in=[
            User.PropertyRelationship.RESIDENT_OWNER,
            User.PropertyRelationship.NON_RESIDENT_LANDLORD,
        ],
    ).order_by('full_name')

    return render(
        request,
        'accounts/property_registry.html',
        {
            'properties': list(properties.values()),
            'streets': streets,
            'street_filter': street_filter,
            'search': search,
            'landlords': landlords,
            'room_form': PropertyRoomForm(),
        },
    )

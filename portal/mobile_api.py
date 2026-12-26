from datetime import timedelta
import json
from pathlib import Path
import plistlib
import uuid

from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.forms import EstateLoginForm, MemberProfileUpdateForm
from accounts.models import User
from payments.models import EstateCharge, MemberPayment
from payments.services import generate_receipt_qr_data_uri
from portal.audit import record_audit
from portal.models import Announcement, AuditLog, PortalNotification, PortalSettings
from security.forms import GateAccessCodeForm
from security.models import GateAccessCode
from security.views import _generate_unique_gate_code


ESTATE_STREETS = (
    'Command Close',
    'Peace Avenue',
    'Unity Crescent',
    'Harmony Street',
    'Crescent A',
    'Gatehouse Road',
)


def _read_static_asset(relative_path: str) -> bytes:
    """Read a PWA root asset from BASE_DIR/static with STATIC_ROOT fallback."""
    candidates = [
        Path(settings.BASE_DIR) / 'static' / relative_path,
        Path(settings.STATIC_ROOT) / relative_path,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_bytes()
    return b''


@require_GET
def pwa_manifest_view(request):
    """Serve the Web App Manifest at root scope for iOS & Android PWA installability."""
    payload = _read_static_asset('manifest.webmanifest')
    return HttpResponse(payload, content_type='application/manifest+json')


@require_GET
def pwa_service_worker_view(request):
    """Serve the PWA service worker at root scope with explicit scope headers."""
    payload = _read_static_asset('sw.js')
    resp = HttpResponse(payload, content_type='application/javascript')
    resp['Service-Worker-Allowed'] = '/'
    resp['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return resp


def _format_size_label(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f'{size_bytes / (1024 * 1024):.1f} MB'
    return f'{max(1, round(size_bytes / 1024))} KB'


def get_android_apk_info(request=None) -> dict:
    """Return metadata for the bundled Android APK if compiled and available."""
    apk_path = Path(getattr(settings, 'MOBILE_APP_APK_PATH', Path(settings.BASE_DIR) / 'portal' / 'mobile_builds' / 'el-kabir-estate.apk'))
    meta_path = Path(getattr(settings, 'MOBILE_APP_META_PATH', apk_path.parent / 'apk_metadata.json'))
    available = apk_path.is_file()
    meta = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            meta = {}
    size_bytes = apk_path.stat().st_size if available else 0
    version = str(meta.get('version_name') or '1.0.0')
    return {
        'available': available,
        'version': version,
        'package_id': str(meta.get('package_id') or 'com.elkabirestate.portal'),
        'size_bytes': size_bytes,
        'size_label': _format_size_label(size_bytes) if available else '',
        'filename': f'el-kabir-estate-v{version}.apk',
        'download_url': reverse('portal:download_android_apk'),
        'default_server_url': str(meta.get('default_server_url') or ''),
        'server_origin': request.build_absolute_uri('/').rstrip('/') if request is not None else '',
    }


def get_ios_profile_info(request=None) -> dict:
    """Return metadata for the dynamic Apple iOS Web Clip configuration profile."""
    icon_path = Path(settings.BASE_DIR) / 'static' / 'icons' / 'icon-180.png'
    return {
        'available': True,
        'filename': 'el-kabir-estate-iphone.mobileconfig',
        'download_url': reverse('portal:download_ios_profile'),
        'has_icon': icon_path.is_file(),
        'target_app_url': request.build_absolute_uri(reverse('portal:mobile_app')) if request is not None else '/app/',
    }


@ensure_csrf_cookie
def mobile_app_view(request):
    """Serve the standalone cross-platform (iOS & Android PWA) mobile frontend."""
    estate_settings = PortalSettings.get_solo()
    return render(
        request,
        'portal/mobile_app.html',
        {
            'estate_settings': estate_settings,
            'web_portal_url': reverse('portal:dashboard'),
            'web_register_url': reverse('accounts:register'),
            'apk_download_url': reverse('portal:download_android_apk'),
            'ios_profile_url': reverse('portal:download_ios_profile'),
        },
    )


@require_GET
def download_android_apk_view(request):
    """Stream the signed Android APK bundle for Android app installation."""
    apk_info = get_android_apk_info(request)
    apk_path = Path(getattr(settings, 'MOBILE_APP_APK_PATH', Path(settings.BASE_DIR) / 'portal' / 'mobile_builds' / 'el-kabir-estate.apk'))
    if not apk_path.is_file():
        raise Http404('Android APK build is not currently bundled on the server.')

    actor_label = request.user.full_name if request.user.is_authenticated else 'Public visitor'
    record_audit(
        request=request,
        action='android_apk_downloaded',
        category=AuditLog.Category.MEMBERSHIP,
        target_type='AndroidAPK',
        target_id=apk_info['version'],
        summary=f'{actor_label} downloaded Android APK v{apk_info["version"]}',
        details=f'Package: {apk_info["package_id"]} ({apk_info["size_label"]})',
    )

    response = FileResponse(
        apk_path.open('rb'),
        as_attachment=True,
        filename=apk_info['filename'],
        content_type='application/vnd.android.package-archive',
    )
    response['Content-Length'] = apk_info['size_bytes']
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_GET
def download_ios_profile_view(request):
    """Generate and serve an iOS Web Clip (.mobileconfig) profile for iPhone/iPad visitors and residents."""
    estate_settings = PortalSettings.get_solo()
    app_url = request.build_absolute_uri(reverse('portal:mobile_app'))
    icon_bytes = _read_static_asset('icons/icon-180.png')

    web_clip_payload = {
        'FullScreen': True,
        'IgnoreManifestScope': False,
        'IsRemovable': True,
        'Label': 'El-Kabir Estate',
        'PayloadDescription': 'Adds El-Kabir Estate Mobile App as a full-screen Home Screen app.',
        'PayloadDisplayName': 'El-Kabir Estate Web Clip',
        'PayloadIdentifier': 'com.elkabirestate.portal.webclip',
        'PayloadOrganization': estate_settings.estate_name,
        'PayloadType': 'com.apple.webClip.managed',
        'PayloadUUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'{app_url}#webclip')).upper(),
        'PayloadVersion': 1,
        'Precomposed': True,
        'URL': app_url,
    }
    if icon_bytes:
        web_clip_payload['Icon'] = icon_bytes

    profile_payload = {
        'PayloadContent': [web_clip_payload],
        'PayloadDescription': 'Installs the El-Kabir Estate Mobile App icon on your iPhone or iPad Home Screen (full-screen mode).',
        'PayloadDisplayName': f'{estate_settings.estate_name} App',
        'PayloadIdentifier': 'com.elkabirestate.portal.ios-profile',
        'PayloadOrganization': estate_settings.estate_name,
        'PayloadRemovalDisallowed': False,
        'PayloadType': 'Configuration',
        'PayloadUUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'{app_url}#profile')).upper(),
        'PayloadVersion': 1,
    }

    plist_bytes = plistlib.dumps(profile_payload, fmt=plistlib.FMT_XML, sort_keys=True)
    actor_label = request.user.full_name if request.user.is_authenticated else 'Public visitor'
    record_audit(
        request=request,
        action='ios_profile_downloaded',
        category=AuditLog.Category.MEMBERSHIP,
        target_type='iOSWebClip',
        target_id='mobileconfig',
        summary=f'{actor_label} downloaded iPhone Home Screen profile (.mobileconfig)',
        details=f'Target URL: {app_url}',
    )

    resp = HttpResponse(plist_bytes, content_type='application/x-apple-aspen-config')
    resp['Content-Disposition'] = 'attachment; filename="el-kabir-estate-iphone.mobileconfig"'
    resp['Content-Length'] = len(plist_bytes)
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


def _parse_json_body(request) -> dict:
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode('utf-8'))
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def _serialize_user(user: User) -> dict:
    return {
        'id': user.pk,
        'full_name': user.full_name,
        'initials': (user.full_name[:1] or 'E').upper(),
        'phone_number': user.phone_number,
        'email': user.email,
        'street_name': user.street_name,
        'house_number': user.house_number,
        'residence_label': user.residence_label,
        'property_relationship': user.property_relationship,
        'relationship_label': user.get_property_relationship_display(),
        'landlord_name': user.landlord_name,
        'landlord_phone': user.landlord_phone,
        'household_size': user.household_size,
        'approval_status': user.approval_status,
        'approval_label': user.get_approval_status_display(),
        'rejection_reason': user.rejection_reason,
        'role': user.role,
        'role_summary': user.role_summary,
        'is_approved_member': user.is_approved_member,
        'is_estate_admin': user.is_estate_admin,
        'can_access_security': user.can_access_security,
        'profile_photo_url': user.profile_photo.url if user.profile_photo else '',
    }


def _serialize_notice(item: Announcement) -> dict:
    return {
        'id': item.pk,
        'title': item.title,
        'category': item.category,
        'category_label': item.get_category_display(),
        'priority': item.priority,
        'priority_label': item.get_priority_display(),
        'body': item.body,
        'is_pinned': item.is_pinned,
        'event_date': timezone.localtime(item.event_date).strftime('%d %b %Y, %I:%M %p') if item.event_date else '',
        'event_location': item.event_location,
        'attachment_url': item.attachment.url if item.attachment else '',
        'author_name': item.created_by.full_name if item.created_by else 'Estate Secretariat',
        'created_at': timezone.localtime(item.created_at).strftime('%d %b %Y, %I:%M %p'),
    }


def _serialize_gate_code(request, code_obj: GateAccessCode, include_qr: bool = True) -> dict:
    qr_payload = request.build_absolute_uri(reverse('security:gate_code_verify')) + f'?code={code_obj.code}'
    return {
        'code': code_obj.code,
        'pass_type': code_obj.pass_type,
        'pass_type_label': code_obj.get_pass_type_display(),
        'visitor_name': code_obj.visitor_name,
        'visitor_phone': code_obj.visitor_phone,
        'vehicle_plate': code_obj.vehicle_plate,
        'purpose': code_obj.purpose,
        'is_single_use': code_obj.is_single_use,
        'status': code_obj.status,
        'effective_status': code_obj.effective_status,
        'is_currently_valid': code_obj.is_currently_valid,
        'valid_from': timezone.localtime(code_obj.valid_from).strftime('%d %b, %I:%M %p'),
        'valid_until': timezone.localtime(code_obj.valid_until).strftime('%d %b %Y, %I:%M %p'),
        'residence_label': code_obj.member.residence_label,
        'host_name': code_obj.member.full_name,
        'pass_url': reverse('security:gate_pass', kwargs={'code': code_obj.code}),
        'qr_data_uri': generate_receipt_qr_data_uri(qr_payload) if include_qr else '',
    }


def _published_notices_queryset():
    now = timezone.now()
    return Announcement.objects.filter(
        is_published=True,
        is_archived=False,
    ).filter(
        Q(publish_at__isnull=True) | Q(publish_at__lte=now)
    ).select_related('created_by')


def _require_authenticated(request):
    if not request.user.is_authenticated:
        return JsonResponse(
            {'ok': False, 'code': 'unauthenticated', 'error': 'Please sign in to access your estate account.'},
            status=401,
        )
    return None


def _require_approved(request):
    unauth = _require_authenticated(request)
    if unauth is not None:
        return unauth
    if not request.user.is_approved_member:
        return JsonResponse(
            {
                'ok': False,
                'code': 'pending_approval',
                'error': 'Your registration is awaiting administrator verification.',
                'user': _serialize_user(request.user),
            },
            status=403,
        )
    return None


@require_GET
@ensure_csrf_cookie
def api_mobile_session(request):
    """Return current session state for the mobile PWA frontend."""
    estate_settings = PortalSettings.get_solo()
    if not request.user.is_authenticated:
        return JsonResponse(
            {
                'ok': True,
                'authenticated': False,
                'user': None,
                'estate_name': estate_settings.estate_name,
                'estate_location': estate_settings.estate_location,
            }
        )
    return JsonResponse(
        {
            'ok': True,
            'authenticated': True,
            'user': _serialize_user(request.user),
            'estate_name': estate_settings.estate_name,
            'estate_location': estate_settings.estate_location,
            'apk_download': get_android_apk_info(request),
            'ios_profile': get_ios_profile_info(request),
        }
    )


@require_POST
def api_mobile_login(request):
    """Authenticate a resident/officer via phone or email and establish session cookie."""
    payload = _parse_json_body(request) or request.POST
    form = EstateLoginForm(
        request=request,
        data={
            'identifier': (payload.get('identifier') or '').strip(),
            'password': payload.get('password') or '',
            'remember_me': bool(payload.get('remember_me', True)),
        },
    )
    if not form.is_valid():
        errors = form.non_field_errors() or ['Invalid phone number/email or password.']
        return JsonResponse({'ok': False, 'error': ' '.join(str(e) for e in errors)}, status=401)

    user = form.get_user()
    login(request, user)
    if form.cleaned_data.get('remember_me'):
        request.session.set_expiry(getattr(settings, 'SESSION_COOKIE_AGE', 60 * 60 * 24 * 90))
    else:
        request.session.set_expiry(0)

    return JsonResponse({
        'ok': True,
        'user': _serialize_user(user),
        'apk_download': get_android_apk_info(request),
        'ios_profile': get_ios_profile_info(request),
    })


@require_POST
def api_mobile_logout(request):
    """Clear the mobile user's session cleanly."""
    logout(request)
    return JsonResponse({'ok': True})


@require_GET
def api_mobile_dashboard(request):
    """Fetch dashboard metrics, active gate passes, and recent notices."""
    guard = _require_approved(request)
    if guard is not None:
        return guard

    user = request.user

    applicable_charges = [c for c in EstateCharge.objects.filter(is_active=True) if c.applies_to(user)]
    paid_charge_ids = set(
        MemberPayment.objects.filter(
            member=user,
            status=MemberPayment.Status.SUCCESS,
        ).values_list('charge_id', flat=True)
    )
    unpaid_charges_count = sum(1 for c in applicable_charges if c.pk not in paid_charge_ids)

    notices_qs = _published_notices_queryset()
    unread_notifications = PortalNotification.objects.filter(recipient=user, is_read=False).count()

    return JsonResponse(
        {
            'ok': True,
            'user': _serialize_user(user),
            'stats': {
                'outstanding_dues': unpaid_charges_count,
                'unread_notifications': unread_notifications,
                'published_notices': notices_qs.count(),
            },
            'latest_notices': [_serialize_notice(item) for item in notices_qs[:4]],
        }
    )


@require_http_methods(['GET', 'POST'])
def api_mobile_gate_codes(request):
    """Gate access codes are temporarily disabled."""
    return JsonResponse({'ok': False, 'error': 'Gate access codes are currently disabled.'}, status=404)


@require_POST
def api_mobile_gate_code_revoke(request, code):
    """Gate access codes are temporarily disabled."""
    return JsonResponse({'ok': False, 'error': 'Gate access codes are currently disabled.'}, status=404)


@require_GET
def api_mobile_notices(request):
    """Fetch published estate announcements, official notices, and upcoming activities."""
    guard = _require_approved(request)
    if guard is not None:
        return guard

    category = (request.GET.get('category') or '').strip()
    search = (request.GET.get('q') or '').strip()

    items = _published_notices_queryset()
    if category and category != 'all':
        items = items.filter(category=category)
    if search:
        items = items.filter(Q(title__icontains=search) | Q(body__icontains=search) | Q(event_location__icontains=search))

    return JsonResponse(
        {
            'ok': True,
            'categories': [{'value': 'all', 'label': 'All'}]
            + [{'value': val, 'label': label} for val, label in Announcement.Category.choices],
            'items': [_serialize_notice(item) for item in items[:30]],
        }
    )


@require_http_methods(['GET', 'POST'])
def api_mobile_profile(request):
    """Fetch or update resident profile, tenancy record, and profile picture."""
    guard = _require_authenticated(request)
    if guard is not None:
        return guard

    user = request.user
    if request.method == 'POST':
        if request.content_type and 'application/json' in request.content_type:
            raw_data = _parse_json_body(request)
            data = {
                'full_name': raw_data.get('full_name', user.full_name),
                'phone_number': raw_data.get('phone_number', user.phone_number),
                'email': raw_data.get('email', user.email),
                'street_name': raw_data.get('street_name', user.street_name),
                'house_number': raw_data.get('house_number', user.house_number),
                'property_relationship': raw_data.get('property_relationship', user.property_relationship),
                'landlord_name': raw_data.get('landlord_name', user.landlord_name),
                'landlord_phone': raw_data.get('landlord_phone', user.landlord_phone),
                'household_size': raw_data.get('household_size', user.household_size or ''),
            }
            files = None
        else:
            data = request.POST
            files = request.FILES or None

        form = MemberProfileUpdateForm(data, files, instance=user)
        if not form.is_valid():
            flat_errors = {field: [str(err) for err in errs] for field, errs in form.errors.items()}
            first_msg = next((errs[0] for errs in flat_errors.values() if errs), 'Could not save profile changes.')
            return JsonResponse({'ok': False, 'error': first_msg, 'errors': flat_errors}, status=400)

        updated_user = form.save()
        record_audit(
            request=request,
            action='profile_updated_mobile',
            category=AuditLog.Category.MEMBERSHIP,
            target_type='User',
            target_id=updated_user.pk,
            summary=f'{updated_user.full_name} updated residence profile from mobile app',
            details=f'Residence: {updated_user.residence_label}',
        )
        return JsonResponse({'ok': True, 'user': _serialize_user(updated_user)})

    streets = sorted(set(User.objects.values_list('street_name', flat=True)) | set(ESTATE_STREETS))
    return JsonResponse(
        {
            'ok': True,
            'user': _serialize_user(user),
            'relationships': [{'value': val, 'label': label} for val, label in User.PropertyRelationship.choices],
            'streets': streets,
        }
    )

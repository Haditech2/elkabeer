import csv
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import approved_member_required, estate_admin_required, financial_reviewer_required
from portal.audit import record_audit
from portal.models import AuditLog
from portal.notifications import notify_approved_members, notify_financial_officers, notify_user
from .forms import EstateChargeForm
from .models import EstateCharge, MemberPayment
from .services import (
    calculate_paystack_fee,
    generate_payment_reference,
    generate_receipt_number,
    generate_receipt_qr_data_uri,
    initialize_paystack_transaction,
    is_live_paystack_configured,
    verify_paystack_transaction,
)


@approved_member_required
def payment_center_view(request):
    all_active_charges = EstateCharge.objects.filter(is_active=True)
    applicable_charges = [c for c in all_active_charges if c.applies_to(request.user)]

    successful_payments = MemberPayment.objects.filter(
        member=request.user,
        status=MemberPayment.Status.SUCCESS,
    ).order_by('-paid_at', '-created_at')
    paid_receipt_map = {}
    for sp in successful_payments:
        if sp.charge_id not in paid_receipt_map:
            paid_receipt_map[sp.charge_id] = sp.reference

    charge_rows = []
    outstanding_total = 0
    for charge in applicable_charges:
        fee = calculate_paystack_fee(charge.amount)
        receipt_ref = paid_receipt_map.get(charge.pk)
        is_paid = receipt_ref is not None
        if not is_paid:
            outstanding_total += charge.amount
        charge_rows.append(
            {
                'charge': charge,
                'fee': fee,
                'total': charge.amount + fee,
                'is_paid': is_paid,
                'receipt_ref': receipt_ref,
            }
        )

    payment_history = MemberPayment.objects.filter(member=request.user).select_related('charge')
    total_paid_by_member = (
        payment_history.filter(status=MemberPayment.Status.SUCCESS).aggregate(total=Sum('base_amount'))['total'] or 0
    )

    return render(
        request,
        'payments/payment_center.html',
        {
            'charge_rows': charge_rows,
            'payment_history': payment_history,
            'outstanding_total': outstanding_total,
            'total_paid_by_member': total_paid_by_member,
            'paystack_live': is_live_paystack_configured(),
            'service_name': settings.PAYSTACK_SERVICE_NAME,
        },
    )


@approved_member_required
@require_POST
def initiate_payment_view(request, charge_id):
    charge = get_object_or_404(EstateCharge, pk=charge_id, is_active=True)
    if not charge.applies_to(request.user):
        messages.error(request, 'This estate charge does not apply to your property relationship.')
        return redirect('payments:payment_center')

    fee = calculate_paystack_fee(charge.amount)
    total = charge.amount + fee
    reference = generate_payment_reference()

    payment = MemberPayment.objects.create(
        member=request.user,
        charge=charge,
        reference=reference,
        base_amount=charge.amount,
        gateway_fee=fee,
        total_amount=total,
        payment_service=settings.PAYSTACK_SERVICE_NAME,
        status=MemberPayment.Status.PENDING,
    )

    record_audit(
        request=request,
        action='payment_initiated',
        category=AuditLog.Category.PAYMENT,
        target_type='MemberPayment',
        target_id=payment.reference,
        summary=f'Initiated payment {payment.reference} for {charge.title} (₦{total:,.2f})',
        details=f'Base: ₦{charge.amount:,.2f}, Paystack Fee: ₦{fee:,.2f}, Total: ₦{total:,.2f}',
    )

    callback_url = request.build_absolute_uri(reverse('payments:paystack_callback'))
    try:
        init_result = initialize_paystack_transaction(payment, callback_url)
    except Exception as exc:
        payment.status = MemberPayment.Status.FAILED
        payment.gateway_response = str(exc)[:250]
        payment.save(update_fields=['status', 'gateway_response'])
        messages.error(request, f'Could not connect to Paystack: {exc}')
        return redirect('payments:payment_center')

    if init_result['mode'] == 'live' and init_result.get('authorization_url'):
        return redirect(init_result['authorization_url'])

    return redirect('payments:sandbox_checkout', reference=payment.reference)


@approved_member_required
def sandbox_checkout_view(request, reference):
    payment = get_object_or_404(MemberPayment, reference=reference, member=request.user)
    if payment.status == MemberPayment.Status.SUCCESS:
        return redirect('payments:receipt', reference=payment.reference)

    if request.method == 'POST':
        outcome = request.POST.get('outcome', 'success')
        channel = request.POST.get('channel', 'card')
        channel_labels = {
            'card': ('Card (Tokenized Checkout)', 'Visa •••• 4081'),
            'bank_transfer': ('Bank Transfer', 'Paystack Virtual Account'),
            'ussd': ('USSD Banking', 'USSD *737#'),
        }
        ch_name, masked = channel_labels.get(channel, ('Online Payment', 'Tokenized'))

        if outcome == 'success':
            payment.status = MemberPayment.Status.SUCCESS
            payment.channel = ch_name
            payment.masked_instrument = masked
            payment.gateway_response = 'Approved by Paystack Sandbox Simulator'
            payment.paid_at = timezone.now()
            if not payment.receipt_number:
                payment.receipt_number = generate_receipt_number(payment.pk)
            payment.save()

            record_audit(
                request=request,
                action='payment_confirmed',
                category=AuditLog.Category.PAYMENT,
                target_type='MemberPayment',
                target_id=payment.receipt_number,
                summary=f'Confirmed payment {payment.reference} — Receipt {payment.receipt_number} (₦{payment.total_amount:,.2f})',
                details=f'Charge: {payment.charge.title} | Channel: {ch_name}',
            )
            notify_user(
                payment.member,
                title=f'Payment confirmed: {payment.receipt_number}',
                message=f'Your payment of ₦{payment.base_amount:,.2f} for {payment.charge.title} succeeded.',
                link_url=reverse('payments:receipt', args=[payment.reference]),
            )
            notify_financial_officers(
                title=f'Payment received: {payment.member.full_name}',
                message=f'₦{payment.base_amount:,.2f} for {payment.charge.title} ({payment.receipt_number}).',
                link_url=reverse('payments:reconcile_list'),
                exclude_user=payment.member,
            )
            messages.success(request, f'Payment confirmed! Receipt {payment.receipt_number} has been issued.')
            return redirect('payments:receipt', reference=payment.reference)

        payment.status = MemberPayment.Status.FAILED
        payment.channel = ch_name
        payment.gateway_response = 'Transaction cancelled or declined in sandbox'
        payment.save()
        record_audit(
            request=request,
            action='payment_failed',
            category=AuditLog.Category.PAYMENT,
            target_type='MemberPayment',
            target_id=payment.reference,
            summary=f'Payment failed/cancelled for {payment.reference} ({payment.charge.title})',
        )
        messages.warning(request, 'Payment was cancelled or declined. You may retry anytime.')
        return redirect('payments:payment_center')

    return render(
        request,
        'payments/sandbox_checkout.html',
        {'payment': payment},
    )


@approved_member_required
def paystack_callback_view(request):
    reference = request.GET.get('reference') or request.GET.get('trxref')
    if not reference:
        messages.error(request, 'Missing payment reference from Paystack callback.')
        return redirect('payments:payment_center')

    payment = get_object_or_404(MemberPayment, reference=reference, member=request.user)
    if payment.status == MemberPayment.Status.SUCCESS:
        return redirect('payments:receipt', reference=payment.reference)

    if not is_live_paystack_configured():
        return redirect('payments:sandbox_checkout', reference=payment.reference)

    result = verify_paystack_transaction(reference)
    if result['verified']:
        payment.status = MemberPayment.Status.SUCCESS
        payment.channel = result['channel']
        payment.masked_instrument = result['masked_instrument']
        payment.gateway_response = result['gateway_response']
        payment.paid_at = timezone.now()
        if not payment.receipt_number:
            payment.receipt_number = generate_receipt_number(payment.pk)
        payment.save()

        record_audit(
            request=request,
            action='payment_confirmed',
            category=AuditLog.Category.PAYMENT,
            target_type='MemberPayment',
            target_id=payment.receipt_number,
            summary=f'Verified Paystack payment {payment.reference} — Receipt {payment.receipt_number}',
            details=f'Charge: {payment.charge.title} | Amount: ₦{payment.total_amount:,.2f}',
        )
        notify_user(
            payment.member,
            title=f'Payment confirmed: {payment.receipt_number}',
            message=f'Your payment of ₦{payment.base_amount:,.2f} for {payment.charge.title} succeeded.',
            link_url=reverse('payments:receipt', args=[payment.reference]),
        )
        notify_financial_officers(
            title=f'Payment received: {payment.member.full_name}',
            message=f'₦{payment.base_amount:,.2f} for {payment.charge.title} ({payment.receipt_number}).',
            link_url=reverse('payments:reconcile_list'),
            exclude_user=payment.member,
        )
        messages.success(request, f'Payment verified! Receipt {payment.receipt_number} issued.')
        return redirect('payments:receipt', reference=payment.reference)

    payment.status = MemberPayment.Status.FAILED
    payment.gateway_response = result['gateway_response']
    payment.save()
    messages.error(request, f'Payment verification failed: {result["gateway_response"]}')
    return redirect('payments:payment_center')


@approved_member_required
def receipt_view(request, reference):
    payment = get_object_or_404(MemberPayment.objects.select_related('member', 'charge', 'reconciled_by'), reference=reference)
    if payment.member_id != request.user.pk and not request.user.can_review_finances:
        messages.error(request, 'You do not have permission to view this receipt.')
        return redirect('payments:payment_center')

    if payment.status != MemberPayment.Status.SUCCESS:
        messages.warning(request, 'Receipts are only issued for confirmed successful payments.')
        return redirect('payments:payment_center')

    qr_payload = request.build_absolute_uri(reverse('payments:verify_receipt')) + f'?code={payment.receipt_number}'
    qr_data_uri = generate_receipt_qr_data_uri(qr_payload)

    return render(
        request,
        'payments/receipt.html',
        {'payment': payment, 'qr_data_uri': qr_data_uri},
    )


@approved_member_required
@require_POST
def cancel_pending_payment_view(request, reference):
    payment = get_object_or_404(MemberPayment, reference=reference, member=request.user)
    if payment.status == MemberPayment.Status.PENDING:
        payment.status = MemberPayment.Status.FAILED
        payment.gateway_response = 'Cancelled by member before completion'
        payment.save(update_fields=['status', 'gateway_response'])
        record_audit(
            request=request,
            action='payment_cancelled',
            category=AuditLog.Category.PAYMENT,
            target_type='MemberPayment',
            target_id=payment.reference,
            summary=f'Cancelled pending payment {payment.reference} ({payment.charge.title})',
        )
        messages.info(request, f'Pending payment {payment.reference} was cancelled.')
    return redirect('payments:payment_center')


@approved_member_required
def verify_receipt_view(request):
    code = (request.GET.get('code') or '').strip().upper()
    found_payment = None
    searched = bool(code)
    if code:
        qs = MemberPayment.objects.select_related('member', 'charge', 'reconciled_by').filter(
            Q(receipt_number__iexact=code) | Q(reference__iexact=code),
            status=MemberPayment.Status.SUCCESS,
        )
        if not request.user.can_review_finances:
            qs = qs.filter(member=request.user)
        found_payment = qs.first()
    return render(
        request,
        'payments/verify_receipt.html',
        {'query_code': code, 'searched': searched, 'found_payment': found_payment},
    )


@financial_reviewer_required
def reconcile_list_view(request):
    status_filter = request.GET.get('status', '')
    reconciled_filter = request.GET.get('reconciled', '')
    charge_filter = request.GET.get('charge', '')
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    search = request.GET.get('q', '').strip()

    payments = MemberPayment.objects.select_related('member', 'charge', 'reconciled_by').all()
    if status_filter:
        payments = payments.filter(status=status_filter)
    if reconciled_filter == 'yes':
        payments = payments.filter(is_reconciled=True)
    elif reconciled_filter == 'no':
        payments = payments.filter(is_reconciled=False, status=MemberPayment.Status.SUCCESS)
    if charge_filter:
        payments = payments.filter(charge_id=charge_filter)
    if date_from:
        payments = payments.filter(created_at__date__gte=date_from)
    if date_to:
        payments = payments.filter(created_at__date__lte=date_to)
    if search:
        payments = payments.filter(
            Q(reference__icontains=search)
            | Q(receipt_number__icontains=search)
            | Q(member__full_name__icontains=search)
            | Q(member__street_name__icontains=search)
            | Q(member__house_number__icontains=search)
        )

    successful_qs = MemberPayment.objects.filter(status=MemberPayment.Status.SUCCESS)
    totals = {
        'total_collected': successful_qs.aggregate(total=Sum('base_amount'))['total'] or 0,
        'total_fees': successful_qs.aggregate(total=Sum('gateway_fee'))['total'] or 0,
        'successful_count': successful_qs.count(),
        'pending_count': MemberPayment.objects.filter(status=MemberPayment.Status.PENDING).count(),
        'failed_count': MemberPayment.objects.filter(status=MemberPayment.Status.FAILED).count(),
        'reconciled_count': successful_qs.filter(is_reconciled=True).count(),
        'unreconciled_count': successful_qs.filter(is_reconciled=False).count(),
    }

    cat_map = dict(EstateCharge.Category.choices)
    raw_cats = (
        successful_qs.values('charge__category')
        .annotate(total=Sum('base_amount'), tx_count=Count('id'))
        .order_by('-total')
    )
    category_breakdown = [
        {'category': cat_map.get(r['charge__category'], r['charge__category']), 'total': r['total'] or 0, 'count': r['tx_count']}
        for r in raw_cats
    ]

    paginator = Paginator(payments, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    charges = EstateCharge.objects.all()
    charge_form = EstateChargeForm()

    return render(
        request,
        'payments/reconcile.html',
        {
            'payments': page_obj.object_list,
            'page_obj': page_obj,
            'totals': totals,
            'category_breakdown': category_breakdown,
            'charges': charges,
            'charge_form': charge_form,
            'status_filter': status_filter,
            'reconciled_filter': reconciled_filter,
            'charge_filter': charge_filter,
            'date_from': date_from,
            'date_to': date_to,
            'search': search,
        },
    )


@financial_reviewer_required
@require_POST
def reconcile_payment_view(request, reference):
    payment = get_object_or_404(MemberPayment, reference=reference)
    if payment.status != MemberPayment.Status.SUCCESS:
        messages.error(request, 'Only confirmed successful payments can be reconciled.')
        return redirect('payments:reconcile_list')

    note = (request.POST.get('note') or '').strip()
    payment.is_reconciled = not payment.is_reconciled
    if payment.is_reconciled:
        payment.reconciled_by = request.user
        payment.reconciled_at = timezone.now()
        payment.reconciliation_note = note or 'Verified against estate ledger.'
        action_word = 'Reconciled'
    else:
        payment.reconciled_by = None
        payment.reconciled_at = None
        payment.reconciliation_note = note or 'Marked unreconciled for re-check.'
        action_word = 'Unreconciled'
    payment.save()

    record_audit(
        request=request,
        action='payment_reconciled',
        category=AuditLog.Category.PAYMENT,
        target_type='MemberPayment',
        target_id=payment.receipt_number or payment.reference,
        summary=f'{action_word} payment {payment.reference} ({payment.member.full_name} — ₦{payment.base_amount:,.2f})',
        details=payment.reconciliation_note,
    )
    if payment.is_reconciled:
        notify_user(
            payment.member,
            title=f'Payment reconciled: {payment.receipt_number or payment.reference}',
            message=f'Your payment of ₦{payment.base_amount:,.2f} for {payment.charge.title} has been reconciled by {request.user.full_name}.',
            link_url=reverse('payments:receipt', args=[payment.reference]),
        )
    messages.success(request, f'Payment {payment.reference} marked as {action_word.lower()}.')
    return redirect('payments:reconcile_list')


@estate_admin_required
@require_POST
def create_charge_view(request):
    form = EstateChargeForm(request.POST)
    if form.is_valid():
        charge = form.save(commit=False)
        charge.created_by = request.user
        charge.save()
        record_audit(
            request=request,
            action='charge_created',
            category=AuditLog.Category.PAYMENT,
            target_type='EstateCharge',
            target_id=charge.pk,
            summary=f'Created estate charge "{charge.title}" (₦{charge.amount:,.2f})',
            details=f'Target: {charge.get_target_relationship_display()}',
        )
        if charge.is_active:
            due_note = f' · Due {charge.due_date:%d %b %Y}' if charge.due_date else ''
            notify_approved_members(
                title=f'New estate charge: {charge.title}',
                message=f'Amount: ₦{charge.amount:,.2f}{due_note}. Pay securely from Payments & Receipts.',
                link_url=reverse('payments:payment_center'),
                predicate=charge.applies_to,
            )
        messages.success(request, f'Estate charge "{charge.title}" has been published.')
    else:
        messages.error(request, 'Please check the estate charge form fields and try again.')
    return redirect('payments:reconcile_list')


@estate_admin_required
@require_POST
def toggle_charge_view(request, charge_id):
    charge = get_object_or_404(EstateCharge, pk=charge_id)
    charge.is_active = not charge.is_active
    charge.save(update_fields=['is_active'])
    state = 'activated' if charge.is_active else 'closed'
    record_audit(
        request=request,
        action='charge_toggled',
        category=AuditLog.Category.PAYMENT,
        target_type='EstateCharge',
        target_id=charge.pk,
        summary=f'{state.title()} estate charge "{charge.title}"',
    )
    messages.info(request, f'Estate charge "{charge.title}" is now {state}.')
    return redirect('payments:reconcile_list')


@estate_admin_required
def edit_charge_view(request, charge_id):
    charge = get_object_or_404(EstateCharge, pk=charge_id)
    form = EstateChargeForm(request.POST or None, instance=charge)
    if request.method == 'POST' and form.is_valid():
        updated = form.save()
        record_audit(
            request=request,
            action='charge_updated',
            category=AuditLog.Category.PAYMENT,
            target_type='EstateCharge',
            target_id=updated.pk,
            summary=f'Updated estate charge "{updated.title}" (₦{updated.amount:,.2f})',
        )
        messages.success(request, f'Estate charge "{updated.title}" updated.')
        return redirect('payments:reconcile_list')
    return render(request, 'payments/edit_charge.html', {'form': form, 'charge': charge})


@financial_reviewer_required
def export_ledger_csv_view(request):
    payments = MemberPayment.objects.select_related('member', 'charge', 'reconciled_by').all()
    status_filter = request.GET.get('status', '')
    reconciled_filter = request.GET.get('reconciled', '')
    charge_filter = request.GET.get('charge', '')
    if status_filter:
        payments = payments.filter(status=status_filter)
    if reconciled_filter == 'yes':
        payments = payments.filter(is_reconciled=True)
    elif reconciled_filter == 'no':
        payments = payments.filter(is_reconciled=False, status=MemberPayment.Status.SUCCESS)
    if charge_filter:
        payments = payments.filter(charge_id=charge_filter)

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="El-Kabir-Payments-Ledger-{timezone.now():%Y%m%d}.csv"'
    writer = csv.writer(response)
    writer.writerow([
        'Reference', 'Receipt Number', 'Member', 'Phone', 'Residence',
        'Charge', 'Base Amount', 'Gateway Fee', 'Total Paid', 'Channel',
        'Status', 'Reconciled', 'Reconciled By', 'Date',
    ])
    for p in payments:
        writer.writerow([
            p.reference,
            p.receipt_number or '',
            p.member.full_name,
            p.member.phone_number,
            p.member.residence_label,
            p.charge.title,
            f'{p.base_amount:.2f}',
            f'{p.gateway_fee:.2f}',
            f'{p.total_amount:.2f}',
            p.channel,
            p.get_status_display(),
            'Yes' if p.is_reconciled else 'No',
            p.reconciled_by.full_name if p.reconciled_by else '',
            (p.paid_at or p.created_at).strftime('%Y-%m-%d %H:%M'),
        ])
    return response

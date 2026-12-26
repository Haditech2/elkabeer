import secrets
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import base64

import qrcode
import requests
from django.conf import settings
from django.utils import timezone


def calculate_paystack_fee(base_amount: Decimal) -> Decimal:
    """
    Calculate Paystack Nigeria local transaction fee:
    1.5% + NGN 100 flat fee (NGN 100 waived for transactions below NGN 2,500),
    capped at NGN 2,000 maximum per transaction.
    """
    amount = Decimal(base_amount)
    if amount <= Decimal('0.00'):
        return Decimal('0.00')
    fee = amount * settings.PAYSTACK_FEE_PERCENT
    if amount >= settings.PAYSTACK_FEE_WAIVE_THRESHOLD:
        fee += settings.PAYSTACK_FEE_FLAT
    if fee > settings.PAYSTACK_FEE_CAP:
        fee = settings.PAYSTACK_FEE_CAP
    return fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def is_live_paystack_configured() -> bool:
    return bool(settings.PAYSTACK_SECRET_KEY and settings.PAYSTACK_PUBLIC_KEY)


def generate_payment_reference() -> str:
    stamp = timezone.now().strftime('%Y%m%d%H%M')
    token = secrets.token_hex(4).upper()
    return f'ELK-PAY-{stamp}-{token}'


def generate_receipt_number(payment_id: int) -> str:
    year = timezone.now().strftime('%Y')
    return f'ELK-RCPT-{year}-{payment_id:05d}'


def initialize_paystack_transaction(payment, callback_url: str) -> dict:
    """
    Initialize a transaction with Paystack when live/test keys exist,
    or return a simulated checkout payload when running in local sandbox mode.
    """
    if not is_live_paystack_configured():
        return {
            'mode': 'sandbox',
            'authorization_url': None,
            'reference': payment.reference,
        }

    amount_kobo = int((payment.total_amount * 100).quantize(Decimal('1')))
    headers = {
        'Authorization': f'Bearer {settings.PAYSTACK_SECRET_KEY}',
        'Content-Type': 'application/json',
    }
    payload = {
        'email': payment.member.paystack_email,
        'amount': amount_kobo,
        'reference': payment.reference,
        'callback_url': callback_url,
        'metadata': {
            'member_id': payment.member.pk,
            'member_name': payment.member.full_name,
            'residence': payment.member.residence_label,
            'charge_id': payment.charge.pk,
            'charge_title': payment.charge.title,
        },
    }
    resp = requests.post(settings.PAYSTACK_INITIALIZE_URL, json=payload, headers=headers, timeout=15)
    data = resp.json()
    if resp.status_code == 200 and data.get('status'):
        return {
            'mode': 'live',
            'authorization_url': data['data']['authorization_url'],
            'reference': data['data']['reference'],
        }
    raise RuntimeError(data.get('message', 'Unable to initialize Paystack transaction.'))


def verify_paystack_transaction(reference: str) -> dict:
    """Verify a transaction with Paystack API."""
    headers = {'Authorization': f'Bearer {settings.PAYSTACK_SECRET_KEY}'}
    resp = requests.get(f'{settings.PAYSTACK_VERIFY_URL}{reference}', headers=headers, timeout=15)
    data = resp.json()
    if resp.status_code == 200 and data.get('status'):
        tx = data['data']
        auth = tx.get('authorization') or {}
        last4 = auth.get('last4')
        brand = (auth.get('brand') or '').title()
        masked = f'{brand} •••• {last4}'.strip() if last4 else ''
        return {
            'verified': tx.get('status') == 'success',
            'channel': tx.get('channel', 'online'),
            'masked_instrument': masked,
            'gateway_response': tx.get('gateway_response', 'Approved'),
            'amount_paid': Decimal(tx.get('amount', 0)) / Decimal('100'),
        }
    return {
        'verified': False,
        'channel': '',
        'masked_instrument': '',
        'gateway_response': data.get('message', 'Verification failed'),
        'amount_paid': Decimal('0.00'),
    }


def generate_receipt_qr_data_uri(text: str) -> str:
    """Generate a base64 PNG QR code for receipt verification."""
    qr = qrcode.QRCode(box_size=5, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color='#12402C', back_color='#FFFFFF')
    buf = BytesIO()
    img.save(buf, format='PNG')
    encoded = base64.b64encode(buf.getvalue()).decode('ascii')
    return f'data:image/png;base64,{encoded}'

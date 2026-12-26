# -*- coding: utf-8 -*-

import hashlib
import hmac
import ipaddress
import re
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urlencode

from . import const


VN_TZ = timezone(timedelta(hours=7))


def remove_vietnamese_accents(text):
    """Return safe ASCII order info string as recommended by VNPAY v2.1.0."""
    if not text:
        return 'Thanh toan don hang'
    normalized = str(text).replace('đ', 'd').replace('Đ', 'D')
    nfd = unicodedata.normalize('NFD', normalized)
    ascii_text = ''.join(ch for ch in nfd if unicodedata.category(ch) != 'Mn')
    cleaned = re.sub(r'[^A-Za-z0-9 \-_.#]', ' ', ascii_text)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return (cleaned or 'Thanh toan don hang')[:255]


def generate_txn_ref(prefix='TH', now_utc=None):
    """Generate a unique, alphanumeric vnp_TxnRef (<= 100 chars)."""
    clean_prefix = re.sub(r'[^A-Za-z0-9]', '', prefix or 'TH').upper()[:12] or 'TH'
    dt = now_utc or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    vn_now = dt.astimezone(VN_TZ)
    suffix = secrets.token_hex(4).upper()
    return f"{clean_prefix}{vn_now.strftime('%Y%m%d%H%M%S')}{suffix}"


def format_vnpay_date(dt_utc):
    """Format a UTC datetime into VNPAY Asia/Ho_Chi_Minh YYYYMMDDHHmmss."""
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    return dt_utc.astimezone(VN_TZ).strftime('%Y%m%d%H%M%S')


def normalize_ip(ip_addr):
    """Extract a valid IPv4 address for vnp_IpAddr, defaulting to 127.0.0.1."""
    if not ip_addr:
        return '127.0.0.1'
    candidate = str(ip_addr).split(',')[0].strip()
    try:
        parsed = ipaddress.ip_address(candidate)
        if isinstance(parsed, ipaddress.IPv4Address):
            return str(parsed)
        if parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
    except ValueError:
        pass
    return '127.0.0.1'


def build_sign_data(params):
    """Build VNPAY v2.1.0 canonical hash data string sorted by key."""
    items = []
    for key in sorted(params.keys()):
        if not str(key).startswith('vnp_') or key in ('vnp_SecureHash', 'vnp_SecureHashType'):
            continue
        val = params[key]
        if val is None or val == '':
            continue
        items.append(f"{quote_plus(str(key))}={quote_plus(str(val))}")
    return '&'.join(items)


def compute_signature(params, hash_secret):
    """Compute lowercase HMAC-SHA512 hex digest for VNPAY v2.1.0."""
    if not hash_secret:
        raise ValueError("Missing vnp_HashSecret for VNPAY signature.")
    sign_data = build_sign_data(params)
    return hmac.new(
        str(hash_secret).encode('utf-8'),
        sign_data.encode('utf-8'),
        hashlib.sha512,
    ).hexdigest()


def verify_signature(params, hash_secret):
    """Verify incoming VNPAY v2.1.0 vnp_SecureHash using constant-time comparison."""
    if not hash_secret or not params:
        return False
    received_hash = str(params.get('vnp_SecureHash') or '').strip().lower()
    if not received_hash:
        return False
    expected_hash = compute_signature(params, hash_secret).lower()
    return hmac.compare_digest(expected_hash, received_hash)


def build_payment_url(base_url, params, hash_secret):
    """Build the full signed VNPAY payment URL."""
    clean_params = {
        k: str(v)
        for k, v in sorted(params.items())
        if k not in ('vnp_SecureHash', 'vnp_SecureHashType') and v is not None and v != ''
    }
    secure_hash = compute_signature(clean_params, hash_secret)
    query_string = urlencode(clean_params, quote_via=quote_plus)
    separator = '&' if '?' in base_url else '?'
    return f"{base_url}{separator}{query_string}&vnp_SecureHash={secure_hash}"


def validate_vnpay_amount(expected_amount_vnd, vnp_amount_raw):
    """Verify vnp_Amount equals expected VND amount * 100."""
    try:
        received_amount = int(str(vnp_amount_raw))
    except (TypeError, ValueError):
        return False
    expected_vnp_amount = int(round(float(expected_amount_vnd) * 100))
    return received_amount > 0 and received_amount == expected_vnp_amount


def get_response_message(response_code):
    """Return a Vietnamese message describing a VNPAY response code."""
    code = str(response_code or '99').zfill(2)
    return const.VNPAY_RESPONSE_CODES.get(code, f"Giao dịch không thành công (mã {code})")


def build_signed_demo_callback(txn_ref, amount_vnd, tmn_code, hash_secret, success=True, now_utc=None):
    """Build an HMAC-SHA512 signed callback payload for Test/Demo simulation only."""
    dt = now_utc or datetime.now(timezone.utc)
    params = {
        'vnp_TmnCode': tmn_code,
        'vnp_Amount': str(int(round(float(amount_vnd) * 100))),
        'vnp_BankCode': 'VNPAYQR',
        'vnp_BankTranNo': f"DEMO{dt.strftime('%H%M%S')}",
        'vnp_CardType': 'QRCODE',
        'vnp_OrderInfo': f"Demo thanh toan {txn_ref}",
        'vnp_PayDate': format_vnpay_date(dt),
        'vnp_ResponseCode': '00' if success else '24',
        'vnp_TransactionNo': f"99{secrets.randbelow(90000000) + 10000000}",
        'vnp_TransactionStatus': '00' if success else '02',
        'vnp_TxnRef': txn_ref,
    }
    params['vnp_SecureHash'] = compute_signature(params, hash_secret)
    return params

# -*- coding: utf-8 -*-

import hashlib
import hmac
import importlib.util
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _load_addon_modules():
    """Load const.py and utils.py directly so tests run both inside and outside Odoo."""
    addon_dir = Path(__file__).resolve().parent.parent
    pkg_name = 'vnpay_standalone_pkg'
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(addon_dir)]
        sys.modules[pkg_name] = pkg

    const_spec = importlib.util.spec_from_file_location(f'{pkg_name}.const', addon_dir / 'const.py')
    const_mod = importlib.util.module_from_spec(const_spec)
    sys.modules[f'{pkg_name}.const'] = const_mod
    const_spec.loader.exec_module(const_mod)

    utils_spec = importlib.util.spec_from_file_location(f'{pkg_name}.utils', addon_dir / 'utils.py')
    utils_mod = importlib.util.module_from_spec(utils_spec)
    sys.modules[f'{pkg_name}.utils'] = utils_mod
    utils_spec.loader.exec_module(utils_mod)
    return const_mod, utils_mod


const, utils = _load_addon_modules()


class TestVnpayUtils(unittest.TestCase):
    def test_remove_vietnamese_accents(self):
        self.assertEqual(
            utils.remove_vietnamese_accents('Thanh toán hóa đơn INV/2026/00004 - Đậu phộng!'),
            'Thanh toan hoa don INV 2026 00004 - Dau phong',
        )
        self.assertEqual(utils.remove_vietnamese_accents(''), 'Thanh toan don hang')
        self.assertLessEqual(len(utils.remove_vietnamese_accents('a' * 500)), 255)

    def test_generate_txn_ref_format_and_uniqueness(self):
        dt = datetime(2026, 12, 23, 18, 5, 10, tzinfo=timezone.utc)
        r1 = utils.generate_txn_ref('pos', now_utc=dt)
        r2 = utils.generate_txn_ref('pos', now_utc=dt)
        self.assertTrue(r1.startswith('POS20261224010510'))
        self.assertNotEqual(r1, r2)
        self.assertTrue(r1.isalnum())
        self.assertLessEqual(len(r1), 100)

    def test_normalize_ip(self):
        self.assertEqual(utils.normalize_ip('103.69.97.215, 10.0.0.1'), '103.69.97.215')
        self.assertEqual(utils.normalize_ip('::ffff:192.168.1.5'), '192.168.1.5')
        self.assertEqual(utils.normalize_ip('::1'), '127.0.0.1')
        self.assertEqual(utils.normalize_ip('invalid'), '127.0.0.1')
        self.assertEqual(utils.normalize_ip(None), '127.0.0.1')

    def test_hmac_sha512_sign_and_verify(self):
        secret = 'TESTSECRETKEY1234567890'
        params = {
            'vnp_Version': '2.1.0',
            'vnp_Command': 'pay',
            'vnp_TmnCode': 'CGXZLS0Z',
            'vnp_Amount': '47196000',
            'vnp_CurrCode': 'VND',
            'vnp_TxnRef': 'TH20261224010510ABCDEF01',
            'vnp_OrderInfo': 'Thanh toan INV 2026 00004',
            'vnp_OrderType': 'other',
            'vnp_Locale': 'vn',
            'vnp_ReturnUrl': 'http://103.69.97.215/payment/vnpay/return',
            'vnp_IpAddr': '103.69.97.215',
            'vnp_CreateDate': '20261224010510',
            'vnp_ExpireDate': '20261224012010',
            'vnp_BankCode': 'VNPAYQR',
        }
        pay_url = utils.build_payment_url(const.VNPAY_SANDBOX_URL, params, secret)
        parsed = urlparse(pay_url)
        self.assertEqual(parsed.netloc, 'sandbox.vnpayment.vn')
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self.assertIn('vnp_SecureHash', qs)
        self.assertEqual(len(qs['vnp_SecureHash']), 128)
        self.assertTrue(utils.verify_signature(qs, secret))
        self.assertTrue(utils.verify_signature({**qs, 'vnp_SecureHash': qs['vnp_SecureHash'].upper()}, secret))

        # Verify non-vnp_ query params (e.g. proxy/analytics params) do not break signature
        self.assertTrue(utils.verify_signature({**qs, 'utm_source': 'proxy'}, secret))

        # Tampered amount must fail verification
        tampered = dict(qs)
        tampered['vnp_Amount'] = '100'
        self.assertFalse(utils.verify_signature(tampered, secret))
        self.assertFalse(utils.verify_signature(qs, 'WRONG_SECRET'))

        # Verify canonical quote_plus encoding for spaces matches raw HMAC-SHA512
        sign_data = utils.build_sign_data(params)
        self.assertIn('Thanh+toan+INV+2026+00004', sign_data)
        expected = hmac.new(secret.encode('utf-8'), sign_data.encode('utf-8'), hashlib.sha512).hexdigest()
        self.assertEqual(qs['vnp_SecureHash'], expected)

    def test_validate_vnpay_amount(self):
        self.assertTrue(utils.validate_vnpay_amount(471960, '47196000'))
        self.assertTrue(utils.validate_vnpay_amount(10000.0, 1000000))
        self.assertFalse(utils.validate_vnpay_amount(471960, '47195900'))
        self.assertFalse(utils.validate_vnpay_amount(0, '0'))
        self.assertFalse(utils.validate_vnpay_amount(10000, 'not-a-number'))

    def test_build_signed_demo_callback(self):
        secret = 'DEMO_SECRET_VALUE'
        payload_ok = utils.build_signed_demo_callback('POS20261224', 55000, 'DEMO_THUHOAI', secret, success=True)
        self.assertEqual(payload_ok['vnp_ResponseCode'], '00')
        self.assertEqual(payload_ok['vnp_Amount'], '5500000')
        self.assertTrue(utils.verify_signature(payload_ok, secret))

        payload_cancel = utils.build_signed_demo_callback('POS20261224', 55000, 'DEMO_THUHOAI', secret, success=False)
        self.assertEqual(payload_cancel['vnp_ResponseCode'], '24')
        self.assertTrue(utils.verify_signature(payload_cancel, secret))

    def test_response_messages(self):
        self.assertIn('thành công', utils.get_response_message('00'))
        self.assertIn('hủy', utils.get_response_message('24'))
        self.assertIn('88', utils.get_response_message('88'))


if __name__ == '__main__':
    unittest.main()

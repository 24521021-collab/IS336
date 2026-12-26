# -*- coding: utf-8 -*-

import secrets
from datetime import datetime, timedelta, timezone

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.thuhoai_payment_vnpay import const, utils


class PaymentProvider(models.Model):
    _inherit = 'payment.provider'

    code = fields.Selection(
        selection_add=[('vnpay', 'VNPAY (QR)')],
        ondelete={'vnpay': 'set default'},
    )
    vnpay_tmn_code = fields.Char(
        string='Mã Terminal (vnp_TmnCode)',
        groups='base.group_system',
        help='Mã định danh website/cửa hàng do VNPAY cấp.',
    )
    vnpay_hash_secret = fields.Char(
        string='Chuỗi bí mật (vnp_HashSecret)',
        groups='base.group_system',
        help='Khóa bí mật dùng để ký và xác thực HMAC-SHA512. Tuyệt đối không chia sẻ công khai.',
    )
    vnpay_sandbox_url = fields.Char(
        string='URL Cổng Sandbox',
        default=const.VNPAY_SANDBOX_URL,
        groups='base.group_system',
    )
    vnpay_production_url = fields.Char(
        string='URL Cổng Production',
        default=const.VNPAY_PRODUCTION_URL,
        groups='base.group_system',
    )
    vnpay_bank_code = fields.Selection(
        selection=const.BANK_CODE_SELECTION,
        string='Kênh thanh toán mặc định',
        default='VNPAYQR',
        help='Chọn VNPAYQR để ưu tiên quét mã QR, hoặc để trống để khách tự chọn trên cổng VNPAY.',
    )
    vnpay_locale = fields.Selection(
        selection=const.LOCALE_SELECTION,
        string='Ngôn ngữ cổng VNPAY',
        default='vn',
    )
    vnpay_order_type = fields.Char(
        string='Loại hàng hóa (vnp_OrderType)',
        default='other',
    )
    vnpay_expire_minutes = fields.Integer(
        string='Thời gian hết hạn QR (phút)',
        default=15,
    )
    vnpay_show_qr_page = fields.Boolean(
        string='Hiển thị trang quét mã QR trước khi chuyển hướng',
        default=True,
        help='Khi bật, khách hàng sẽ thấy trang mã QR kèm đồng hồ đếm ngược và nút mở cổng VNPAY.',
    )
    vnpay_demo_mode = fields.Boolean(
        string='Chế độ mô phỏng Demo (chỉ Test Mode)',
        default=False,
        help='Cho phép trình diễn quét QR và giả lập IPN/Return ngay trong Test Mode khi chưa có tài khoản VNPAY thật. Không thể bật ở chế độ Production (Enabled).',
    )
    vnpay_demo_secret = fields.Char(
        string='Khóa ký Demo tạm',
        groups='base.group_system',
        copy=False,
        readonly=True,
    )
    vnpay_return_url = fields.Char(
        string='Return URL',
        compute='_compute_vnpay_urls',
    )
    vnpay_ipn_url = fields.Char(
        string='IPN URL (khai báo trên VNPAY Merchant)',
        compute='_compute_vnpay_urls',
    )

    @api.depends('code')
    def _compute_vnpay_urls(self):
        for provider in self:
            if provider.code == 'vnpay':
                base_url = provider.get_base_url().rstrip('/')
                provider.vnpay_return_url = f'{base_url}/payment/vnpay/return'
                provider.vnpay_ipn_url = f'{base_url}/payment/vnpay/ipn'
            else:
                provider.vnpay_return_url = False
                provider.vnpay_ipn_url = False

    def _compute_feature_support_fields(self):
        super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == 'vnpay').update({
            'support_express_checkout': False,
            'support_manual_capture': None,
            'support_refund': 'none',
            'support_tokenization': False,
        })

    @api.constrains(
        'code',
        'state',
        'vnpay_demo_mode',
        'vnpay_tmn_code',
        'vnpay_hash_secret',
        'vnpay_expire_minutes',
    )
    def _check_vnpay_configuration(self):
        for provider in self.filtered(lambda p: p.code == 'vnpay'):
            if provider.vnpay_expire_minutes < 5 or provider.vnpay_expire_minutes > 120:
                raise ValidationError(
                    _('Thời gian hết hạn QR VNPAY phải nằm trong khoảng từ 5 đến 120 phút.')
                )
            if provider.state == 'enabled':
                if provider.vnpay_demo_mode:
                    raise ValidationError(
                        _('Không thể bật "Chế độ mô phỏng Demo" khi VNPAY đang ở chế độ Enabled (Production).')
                    )
                if not provider.vnpay_tmn_code or not provider.vnpay_hash_secret:
                    raise ValidationError(
                        _('Vui lòng nhập đầy đủ vnp_TmnCode và vnp_HashSecret trước khi bật VNPAY Production.')
                    )
            elif provider.state == 'test' and not provider.vnpay_demo_mode:
                if not provider.vnpay_tmn_code or not provider.vnpay_hash_secret:
                    raise ValidationError(
                        _('Vui lòng nhập vnp_TmnCode & vnp_HashSecret của VNPAY Sandbox, hoặc bật "Chế độ mô phỏng Demo" để trình diễn.')
                    )

    def _get_supported_currencies(self):
        supported_currencies = super()._get_supported_currencies()
        if self.code == 'vnpay':
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name in const.SUPPORTED_CURRENCIES
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        default_codes = super()._get_default_payment_method_codes()
        if self.code != 'vnpay':
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _should_build_inline_form(self, is_validation=False):
        if self.code == 'vnpay':
            return False
        return super()._should_build_inline_form(is_validation=is_validation)

    def _vnpay_get_payment_url(self):
        self.ensure_one()
        if self.state == 'enabled':
            return (self.vnpay_production_url or const.VNPAY_PRODUCTION_URL).strip()
        return (self.vnpay_sandbox_url or const.VNPAY_SANDBOX_URL).strip()

    def _vnpay_get_signing_credentials(self):
        """Return (tmn_code, hash_secret, is_demo) safely with sudo."""
        self.ensure_one()
        sudo_self = self.sudo()
        if sudo_self.state == 'enabled':
            if not sudo_self.vnpay_tmn_code or not sudo_self.vnpay_hash_secret:
                raise ValidationError(_('Thiếu cấu hình vnp_TmnCode hoặc vnp_HashSecret cho VNPAY.'))
            return sudo_self.vnpay_tmn_code.strip(), sudo_self.vnpay_hash_secret.strip(), False

        if sudo_self.state == 'test' and sudo_self.vnpay_demo_mode:
            if sudo_self.vnpay_tmn_code and sudo_self.vnpay_hash_secret:
                return sudo_self.vnpay_tmn_code.strip(), sudo_self.vnpay_hash_secret.strip(), False
            if not sudo_self.vnpay_demo_secret:
                sudo_self.write({'vnpay_demo_secret': secrets.token_hex(24)})
            return 'DEMO_THUHOAI', sudo_self.vnpay_demo_secret, True

        if not sudo_self.vnpay_tmn_code or not sudo_self.vnpay_hash_secret:
            raise ValidationError(
                _('Chưa cấu hình vnp_TmnCode và vnp_HashSecret cho nhà cung cấp VNPAY.')
            )
        return sudo_self.vnpay_tmn_code.strip(), sudo_self.vnpay_hash_secret.strip(), False

    def _vnpay_build_checkout_url(
        self,
        txn_ref,
        amount,
        order_info,
        ip_addr=None,
        return_url=None,
        bank_code=None,
    ):
        """Build signed VNPAY v2.1.0 checkout URL and return (url, expire_utc_naive, is_demo)."""
        self.ensure_one()
        tmn_code, hash_secret, is_demo = self._vnpay_get_signing_credentials()
        now_utc = datetime.now(timezone.utc)
        expire_minutes = max(5, min(int(self.vnpay_expire_minutes or 15), 120))
        expire_utc = now_utc + timedelta(minutes=expire_minutes)

        base_url = self.get_base_url().rstrip('/')
        final_return_url = return_url or f'{base_url}/payment/vnpay/return'
        selected_bank_code = bank_code if bank_code is not None else (self.vnpay_bank_code or '')

        params = {
            'vnp_Version': const.VNPAY_API_VERSION,
            'vnp_Command': 'pay',
            'vnp_TmnCode': tmn_code,
            'vnp_Amount': str(int(round(float(amount) * 100))),
            'vnp_CurrCode': 'VND',
            'vnp_TxnRef': txn_ref,
            'vnp_OrderInfo': utils.remove_vietnamese_accents(order_info),
            'vnp_OrderType': (self.vnpay_order_type or 'other').strip(),
            'vnp_Locale': self.vnpay_locale or 'vn',
            'vnp_ReturnUrl': final_return_url,
            'vnp_IpAddr': utils.normalize_ip(ip_addr),
            'vnp_CreateDate': utils.format_vnpay_date(now_utc),
            'vnp_ExpireDate': utils.format_vnpay_date(expire_utc),
        }
        if selected_bank_code:
            params['vnp_BankCode'] = selected_bank_code

        pay_url = utils.build_payment_url(self._vnpay_get_payment_url(), params, hash_secret)
        return pay_url, expire_utc.replace(tzinfo=None), is_demo

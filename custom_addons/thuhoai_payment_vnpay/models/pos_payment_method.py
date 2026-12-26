# -*- coding: utf-8 -*-

import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.thuhoai_payment_vnpay import utils


_logger = logging.getLogger(__name__)


class PosPaymentMethod(models.Model):
    _inherit = 'pos.payment.method'

    def _get_payment_terminal_selection(self):
        return super()._get_payment_terminal_selection() + [('vnpay_qr', 'VNPAY QR')]

    vnpay_provider_id = fields.Many2one(
        comodel_name='payment.provider',
        string='Cấu hình VNPAY',
        domain="[('code', '=', 'vnpay')]",
        help='Để trống sẽ tự dùng nhà cung cấp VNPAY (QR) đang hoạt động của công ty hiện tại.',
    )

    @api.model
    def _load_pos_data_fields(self, config_id):
        params = super()._load_pos_data_fields(config_id)
        params += ['vnpay_provider_id']
        return params

    def _check_pos_user_access(self):
        if not self.env.user.has_group('point_of_sale.group_pos_user'):
            raise AccessError(_('Bạn không có quyền sử dụng tính năng thanh toán VNPAY QR trên POS.'))

    def _get_vnpay_provider(self):
        self.ensure_one()
        provider = self.vnpay_provider_id.sudo()
        if not provider:
            provider = self.env['payment.provider'].sudo().search([
                ('code', '=', 'vnpay'),
                ('company_id', '=', self.company_id.id or self.env.company.id),
                ('state', 'in', ('test', 'enabled')),
            ], limit=1)
        if not provider:
            raise UserError(_(
                'Chưa bật nhà cung cấp "VNPAY (QR)". Hãy vào Hóa đơn/Trang web -> Cấu hình -> '
                'Nhà cung cấp dịch vụ thanh toán để bật chế độ Test hoặc Enabled.'
            ))
        if provider.state == 'disabled':
            raise UserError(_('Nhà cung cấp VNPAY (QR) đang ở trạng thái Đã vô hiệu.'))
        return provider

    def vnpay_create_payment(self, data):
        """Create a pending POS VNPAY QR transaction and return signed checkout details."""
        self.ensure_one()
        self._check_pos_user_access()

        try:
            amount = float(data.get('amount') or 0)
        except (TypeError, ValueError):
            amount = 0.0
        if amount <= 0:
            return {'error': _('Số tiền thanh toán VNPAY QR phải lớn hơn 0.')}

        currency = self.journal_id.currency_id or self.company_id.currency_id or self.env.company.currency_id
        if currency.name != 'VND':
            return {'error': _('VNPAY QR chỉ hỗ trợ tiền tệ VND (hiện tại: %s).', currency.name)}

        try:
            provider = self._get_vnpay_provider()
            txn_ref = utils.generate_txn_ref('POS')
            order_name = (data.get('order_name') or data.get('order_uid') or 'POS').strip()
            ip_addr = '127.0.0.1'
            if request and request.httprequest:
                ip_addr = (
                    request.httprequest.headers.get('X-Forwarded-For')
                    or request.httprequest.remote_addr
                )
            pay_url, expire_utc_naive, is_demo = provider._vnpay_build_checkout_url(
                txn_ref=txn_ref,
                amount=amount,
                order_info=f'POS Thu Hoai {order_name}',
                ip_addr=ip_addr,
            )
        except (UserError, ValidationError) as err:
            return {'error': str(err)}

        pos_config_id = data.get('pos_config_id') or False
        pos_session_id = data.get('pos_session_id') or False
        tx = self.env['vnpay.pos.transaction'].sudo().create({
            'name': txn_ref,
            'provider_id': provider.id,
            'company_id': self.company_id.id or self.env.company.id,
            'pos_config_id': pos_config_id,
            'pos_session_id': pos_session_id,
            'payment_method_id': self.id,
            'order_uid': data.get('order_uid') or '',
            'order_name': order_name,
            'amount': round(amount),
            'currency_id': currency.id,
            'state': 'pending',
            'pay_url': pay_url,
            'expire_date': expire_utc_naive,
            'is_demo': is_demo,
            'message': _('Đang chờ khách hàng quét mã VNPAY QR...'),
        })
        now = fields.Datetime.now()
        expire_seconds = max(0, int((tx.expire_date - now).total_seconds())) if tx.expire_date else 900
        return {
            'txn_ref': tx.name,
            'amount': tx.amount,
            'pay_url': tx.pay_url,
            'qr_image_url': f'/pos/vnpay/qr_image/{tx.name}',
            'expire_seconds': expire_seconds,
            'is_demo': tx.is_demo,
            'provider_state': provider.state,
        }

    def vnpay_check_status(self, txn_ref):
        """Poll current status of a POS VNPAY QR transaction."""
        self.ensure_one()
        self._check_pos_user_access()
        tx = self.env['vnpay.pos.transaction'].sudo().search([
            ('name', '=', txn_ref),
            ('company_id', '=', self.company_id.id or self.env.company.id),
        ], limit=1)
        if not tx:
            return {'state': 'failed', 'message': _('Không tìm thấy giao dịch VNPAY.')}
        return tx._vnpay_status_dict()

    def vnpay_cancel_payment(self, txn_ref):
        """Cancel a still-pending POS VNPAY QR transaction."""
        self.ensure_one()
        self._check_pos_user_access()
        tx = self.env['vnpay.pos.transaction'].sudo().search([
            ('name', '=', txn_ref),
            ('company_id', '=', self.company_id.id or self.env.company.id),
        ], limit=1)
        if tx and tx.state == 'pending':
            tx.write({
                'state': 'cancelled',
                'message': _('Thu ngân đã hủy giao dịch VNPAY QR.'),
            })
        return {'ok': True, 'state': tx.state if tx else 'cancelled'}

    def vnpay_simulate_payment(self, txn_ref, success=True):
        """Test/Demo-only signed callback simulator for POS VNPAY QR."""
        self.ensure_one()
        self._check_pos_user_access()
        tx = self.env['vnpay.pos.transaction'].sudo().search([
            ('name', '=', txn_ref),
            ('company_id', '=', self.company_id.id or self.env.company.id),
        ], limit=1)
        if not tx:
            return {'error': _('Không tìm thấy giao dịch VNPAY.')}

        provider = tx.provider_id.sudo()
        if provider.state != 'test' or not provider.vnpay_demo_mode or not tx.is_demo:
            raise AccessError(_('Chỉ cho phép giả lập thanh toán ở chế độ Test + Demo Mode.'))

        tmn_code, hash_secret, _is_demo = provider._vnpay_get_signing_credentials()
        payload = utils.build_signed_demo_callback(
            txn_ref=tx.name,
            amount_vnd=tx.amount,
            tmn_code=tmn_code,
            hash_secret=hash_secret,
            success=bool(success),
        )
        if not utils.verify_signature(payload, hash_secret):
            raise ValidationError(_('Chữ ký mô phỏng không hợp lệ.'))

        tx._process_vnpay_callback(payload)
        return tx._vnpay_status_dict()

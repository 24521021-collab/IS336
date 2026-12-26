# -*- coding: utf-8 -*-

import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.thuhoai_payment_vnpay import utils


_logger = logging.getLogger(__name__)


class VnpayPosTransaction(models.Model):
    _name = 'vnpay.pos.transaction'
    _description = 'Giao dịch VNPAY QR tại quầy POS'
    _order = 'create_date desc, id desc'

    name = fields.Char(
        string='Mã giao dịch (vnp_TxnRef)',
        required=True,
        readonly=True,
        index=True,
        copy=False,
    )
    provider_id = fields.Many2one(
        comodel_name='payment.provider',
        string='Cấu hình VNPAY',
        required=True,
        readonly=True,
        domain="[('code', '=', 'vnpay')]",
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Công ty',
        required=True,
        readonly=True,
        default=lambda self: self.env.company,
    )
    pos_config_id = fields.Many2one(
        comodel_name='pos.config',
        string='Cửa hàng POS',
        readonly=True,
    )
    pos_session_id = fields.Many2one(
        comodel_name='pos.session',
        string='Phiên POS',
        readonly=True,
    )
    payment_method_id = fields.Many2one(
        comodel_name='pos.payment.method',
        string='Phương thức thanh toán POS',
        readonly=True,
    )
    order_uid = fields.Char(
        string='UID đơn POS',
        readonly=True,
        index=True,
    )
    order_name = fields.Char(
        string='Mã đơn POS',
        readonly=True,
    )
    amount = fields.Float(
        string='Số tiền (VND)',
        digits=(16, 0),
        required=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Tiền tệ',
        required=True,
        readonly=True,
    )
    state = fields.Selection(
        selection=[
            ('pending', 'Đang chờ quét QR'),
            ('paid', 'Đã thanh toán'),
            ('failed', 'Thất bại'),
            ('cancelled', 'Đã hủy'),
            ('expired', 'Hết hạn'),
        ],
        string='Trạng thái',
        default='pending',
        required=True,
        readonly=True,
    )
    pay_url = fields.Char(string='URL thanh toán VNPAY', readonly=True, copy=False)
    expire_date = fields.Datetime(string='Hạn thanh toán QR', readonly=True)
    is_demo = fields.Boolean(string='Giao dịch Demo/Sandbox', readonly=True)
    vnp_transaction_no = fields.Char(string='Mã GD VNPAY', readonly=True)
    vnp_bank_code = fields.Char(string='Ngân hàng / Ví', readonly=True)
    vnp_response_code = fields.Char(string='Mã phản hồi', readonly=True)
    vnp_pay_date = fields.Char(string='Thời điểm thanh toán', readonly=True)
    message = fields.Char(string='Thông báo', readonly=True)

    _sql_constraints = [
        ('name_uniq', 'unique(name)', 'Mã giao dịch VNPAY POS phải là duy nhất!'),
    ]

    def _mark_expired_if_needed(self):
        now = fields.Datetime.now()
        for tx in self:
            if tx.state == 'pending' and tx.expire_date and tx.expire_date <= now:
                tx.write({
                    'state': 'expired',
                    'message': _('Mã QR đã hết hạn thanh toán.'),
                })

    def _process_vnpay_callback(self, notification_data):
        """Process a signature-verified VNPAY callback payload idempotently."""
        self.ensure_one()
        vnp_amount = notification_data.get('vnp_Amount')
        if not utils.validate_vnpay_amount(self.amount, vnp_amount):
            _logger.warning(
                'VNPAY POS amount mismatch for %s: expected=%s, received=%s',
                self.name,
                self.amount,
                vnp_amount,
            )
            raise ValidationError(_('Số tiền VNPAY không khớp với giao dịch POS.'))

        if self.state == 'paid':
            return '02', 'Order already confirmed'

        response_code = str(notification_data.get('vnp_ResponseCode') or '99').zfill(2)
        tx_status = str(notification_data.get('vnp_TransactionStatus') or response_code).zfill(2)
        message = utils.get_response_message(response_code)

        vals = {
            'vnp_transaction_no': notification_data.get('vnp_TransactionNo') or '',
            'vnp_bank_code': notification_data.get('vnp_BankCode') or '',
            'vnp_response_code': response_code,
            'vnp_pay_date': notification_data.get('vnp_PayDate') or '',
            'message': message,
        }
        if response_code == '00' and tx_status == '00':
            vals['state'] = 'paid'
        elif response_code == '24':
            vals['state'] = 'cancelled'
        else:
            vals['state'] = 'failed'

        self.sudo().write(vals)
        return '00', 'Confirm Success'

    def _vnpay_status_dict(self):
        self.ensure_one()
        self._mark_expired_if_needed()
        return {
            'txn_ref': self.name,
            'state': self.state,
            'message': self.message or '',
            'vnp_transaction_no': self.vnp_transaction_no or '',
            'vnp_bank_code': self.vnp_bank_code or '',
            'vnp_response_code': self.vnp_response_code or '',
            'is_demo': self.is_demo,
        }

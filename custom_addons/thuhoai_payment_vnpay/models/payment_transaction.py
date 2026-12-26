# -*- coding: utf-8 -*-

import logging

from odoo import _, fields, models
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils
from odoo.addons.thuhoai_payment_vnpay import utils


_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    vnpay_txn_ref = fields.Char(
        string='Mã GD gửi VNPAY (vnp_TxnRef)',
        readonly=True,
        copy=False,
        index=True,
    )
    vnpay_transaction_no = fields.Char(
        string='Mã GD VNPAY (vnp_TransactionNo)',
        readonly=True,
        copy=False,
    )
    vnpay_bank_code = fields.Char(
        string='Ngân hàng / Ví',
        readonly=True,
        copy=False,
    )
    vnpay_response_code = fields.Char(
        string='Mã phản hồi VNPAY',
        readonly=True,
        copy=False,
    )
    vnpay_pay_date = fields.Char(
        string='Thời điểm thanh toán VNPAY',
        readonly=True,
        copy=False,
    )
    vnpay_pay_url = fields.Char(
        string='URL thanh toán VNPAY',
        readonly=True,
        copy=False,
    )
    vnpay_expire_date = fields.Datetime(
        string='Hạn thanh toán QR',
        readonly=True,
        copy=False,
    )
    vnpay_is_demo = fields.Boolean(
        string='Giao dịch mô phỏng Demo',
        readonly=True,
        copy=False,
    )

    def _vnpay_get_client_ip(self):
        if request and request.httprequest:
            return (
                request.httprequest.headers.get('X-Forwarded-For')
                or request.httprequest.remote_addr
            )
        return '127.0.0.1'

    def _vnpay_ensure_checkout_data(self, force_new=False):
        """Ensure a valid signed VNPAY payment URL and txn_ref exist for this tx."""
        self.ensure_one()
        now = fields.Datetime.now()
        expired = bool(self.vnpay_expire_date and self.vnpay_expire_date <= now)
        if not force_new and self.vnpay_txn_ref and self.vnpay_pay_url and not expired:
            return self.vnpay_pay_url

        txn_ref = utils.generate_txn_ref('TH')
        order_info = f'Thanh toan {self.reference}'
        pay_url, expire_dt, is_demo = self.provider_id._vnpay_build_checkout_url(
            txn_ref=txn_ref,
            amount=self.amount,
            order_info=order_info,
            ip_addr=self._vnpay_get_client_ip(),
        )
        self.sudo().write({
            'vnpay_txn_ref': txn_ref,
            'vnpay_pay_url': pay_url,
            'vnpay_expire_date': expire_dt,
            'vnpay_is_demo': is_demo,
            'provider_reference': txn_ref,
        })
        return pay_url

    def _get_specific_rendering_values(self, processing_values):
        res = super()._get_specific_rendering_values(processing_values)
        if self.provider_code != 'vnpay':
            return res

        self._vnpay_ensure_checkout_data()
        access_token = payment_utils.generate_access_token(
            self.reference, self.amount, self.currency_id.id
        )
        return {
            'api_url': '/payment/vnpay/checkout',
            'reference': self.reference,
            'access_token': access_token,
        }

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != 'vnpay' or len(tx) == 1:
            return tx

        txn_ref = notification_data.get('vnp_TxnRef')
        if not txn_ref:
            raise ValidationError(_('VNPAY: Thiếu tham số vnp_TxnRef trong dữ liệu phản hồi.'))

        tx = self.search([
            ('vnpay_txn_ref', '=', txn_ref),
            ('provider_code', '=', 'vnpay'),
        ], limit=1)
        if not tx:
            raise ValidationError(_('VNPAY: Không tìm thấy giao dịch với mã %s.', txn_ref))
        return tx

    def _process_notification_data(self, notification_data):
        super()._process_notification_data(notification_data)
        if self.provider_code != 'vnpay':
            return

        vnp_amount = notification_data.get('vnp_Amount')
        if not utils.validate_vnpay_amount(self.amount, vnp_amount):
            _logger.warning(
                'VNPAY amount mismatch for tx %s: expected=%s, received=%s',
                self.reference,
                self.amount,
                vnp_amount,
            )
            raise ValidationError(_('VNPAY: Số tiền thanh toán không khớp với giao dịch.'))

        if self.state == 'done':
            _logger.info('VNPAY: Ignoring duplicate callback for already-done tx %s', self.reference)
            return

        response_code = str(notification_data.get('vnp_ResponseCode') or '99').zfill(2)
        tx_status = str(notification_data.get('vnp_TransactionStatus') or response_code).zfill(2)
        transaction_no = notification_data.get('vnp_TransactionNo') or ''
        bank_code = notification_data.get('vnp_BankCode') or ''
        pay_date = notification_data.get('vnp_PayDate') or ''

        self.write({
            'vnpay_transaction_no': transaction_no,
            'vnpay_bank_code': bank_code,
            'vnpay_response_code': response_code,
            'vnpay_pay_date': pay_date,
            'provider_reference': transaction_no or self.vnpay_txn_ref,
        })

        message = utils.get_response_message(response_code)
        if response_code == '00' and tx_status == '00':
            self._set_done()
        elif response_code == '24':
            self._set_canceled(state_message=_('VNPAY: %s', message))
        else:
            self._set_error(_('VNPAY: %s (mã %s)', message, response_code))

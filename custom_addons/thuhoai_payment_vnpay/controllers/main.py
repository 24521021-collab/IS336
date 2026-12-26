# -*- coding: utf-8 -*-

import logging
from urllib.parse import quote

from werkzeug.exceptions import Forbidden, NotFound

from odoo import _, fields, http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils
from odoo.addons.payment.controllers.post_processing import PaymentPostProcessing
from odoo.addons.thuhoai_payment_vnpay import utils


_logger = logging.getLogger(__name__)


class VnpayController(http.Controller):
    _checkout_url = '/payment/vnpay/checkout'
    _qr_image_url = '/payment/vnpay/qr_image'
    _status_url = '/payment/vnpay/status'
    _demo_pay_url = '/payment/vnpay/demo_pay'
    _return_url = '/payment/vnpay/return'
    _ipn_url = '/payment/vnpay/ipn'
    _pos_qr_image_url = '/pos/vnpay/qr_image/<string:txn_ref>'

    def _get_verified_tx(self, reference, access_token):
        if not reference or not access_token:
            return None
        tx_sudo = request.env['payment.transaction'].sudo().search([
            ('reference', '=', reference),
            ('provider_code', '=', 'vnpay'),
        ], limit=1)
        if not tx_sudo:
            return None
        if not payment_utils.check_access_token(
            access_token, tx_sudo.reference, tx_sudo.amount, tx_sudo.currency_id.id
        ):
            return None
        return tx_sudo

    def _render_qr_png(self, value):
        png_bytes = request.env['ir.actions.report'].sudo().barcode(
            'QR',
            value,
            width=320,
            height=320,
            barLevel='M',
            quiet=True,
        )
        return request.make_response(
            png_bytes,
            headers=[
                ('Content-Type', 'image/png'),
                ('Cache-Control', 'no-store, max-age=0'),
            ],
        )

    def _find_vnpay_record(self, txn_ref):
        """Locate either a website/portal payment.transaction or a POS vnpay.pos.transaction."""
        if not txn_ref:
            return None, None
        tx_sudo = request.env['payment.transaction'].sudo().search([
            ('vnpay_txn_ref', '=', txn_ref),
            ('provider_code', '=', 'vnpay'),
        ], limit=1)
        if tx_sudo:
            return 'payment', tx_sudo
        pos_tx_sudo = request.env['vnpay.pos.transaction'].sudo().search([
            ('name', '=', txn_ref),
        ], limit=1)
        if pos_tx_sudo:
            return 'pos', pos_tx_sudo
        return None, None

    def _verify_vnpay_payload(self, provider_sudo, data):
        tmn_code, hash_secret, _is_demo = provider_sudo._vnpay_get_signing_credentials()
        if data.get('vnp_TmnCode') and data.get('vnp_TmnCode') != tmn_code:
            _logger.warning(
                'VNPAY TmnCode mismatch: expected=%s received=%s',
                tmn_code,
                data.get('vnp_TmnCode'),
            )
            return False
        return utils.verify_signature(data, hash_secret)

    @http.route(_checkout_url, type='http', auth='public', methods=['GET'])
    def vnpay_checkout(self, reference=None, access_token=None, **kwargs):
        tx_sudo = self._get_verified_tx(reference, access_token)
        if not tx_sudo:
            return request.redirect('/payment/status')

        if tx_sudo.state in ('done', 'cancel', 'error'):
            PaymentPostProcessing.monitor_transaction(tx_sudo)
            return request.redirect('/payment/status')

        pay_url = tx_sudo._vnpay_ensure_checkout_data()
        provider_sudo = tx_sudo.provider_id.sudo()

        if not provider_sudo.vnpay_show_qr_page:
            return request.redirect(pay_url, code=302, local=False)

        now = fields.Datetime.now()
        expire_seconds = (
            max(0, int((tx_sudo.vnpay_expire_date - now).total_seconds()))
            if tx_sudo.vnpay_expire_date
            else 900
        )
        can_demo_simulate = (
            provider_sudo.state == 'test'
            and provider_sudo.vnpay_demo_mode
            and tx_sudo.vnpay_is_demo
        )
        PaymentPostProcessing.monitor_transaction(tx_sudo)
        return request.render('thuhoai_payment_vnpay.vnpay_qr_checkout', {
            'tx': tx_sudo,
            'access_token': access_token,
            'pay_url': pay_url,
            'qr_image_url': f'{self._qr_image_url}?reference={quote(str(reference), safe="")}&access_token={quote(str(access_token), safe="")}',
            'expire_seconds': expire_seconds,
            'is_test': provider_sudo.state == 'test',
            'can_demo_simulate': can_demo_simulate,
            'amount_formatted': f"{int(round(tx_sudo.amount)):,}".replace(',', '.') + ' ₫',
        })

    @http.route(_qr_image_url, type='http', auth='public', methods=['GET'])
    def vnpay_qr_image(self, reference=None, access_token=None, **kwargs):
        tx_sudo = self._get_verified_tx(reference, access_token)
        if not tx_sudo or not tx_sudo.vnpay_pay_url:
            raise NotFound()
        return self._render_qr_png(tx_sudo.vnpay_pay_url)

    @http.route(_pos_qr_image_url, type='http', auth='user', methods=['GET'])
    def vnpay_pos_qr_image(self, txn_ref, **kwargs):
        if not request.env.user.has_group('point_of_sale.group_pos_user'):
            raise Forbidden()
        tx_sudo = request.env['vnpay.pos.transaction'].sudo().search([
            ('name', '=', txn_ref),
            ('company_id', 'in', request.env.companies.ids),
        ], limit=1)
        if not tx_sudo or not tx_sudo.pay_url:
            raise NotFound()
        return self._render_qr_png(tx_sudo.pay_url)

    @http.route(_status_url, type='json', auth='public', methods=['POST'])
    def vnpay_tx_status(self, reference=None, access_token=None):
        tx_sudo = self._get_verified_tx(reference, access_token)
        if not tx_sudo:
            return {'state': 'error', 'is_final': True}
        return {
            'state': tx_sudo.state,
            'is_final': tx_sudo.state in ('done', 'cancel', 'error'),
        }

    @http.route(_demo_pay_url, type='http', auth='public', methods=['POST'], csrf=True)
    def vnpay_demo_pay(self, reference=None, access_token=None, action='pay', **kwargs):
        tx_sudo = self._get_verified_tx(reference, access_token)
        if not tx_sudo:
            raise Forbidden()

        provider_sudo = tx_sudo.provider_id.sudo()
        if (
            provider_sudo.state != 'test'
            or not provider_sudo.vnpay_demo_mode
            or not tx_sudo.vnpay_is_demo
        ):
            raise Forbidden(_('Chức năng giả lập chỉ khả dụng ở chế độ Test + Demo Mode.'))

        tmn_code, hash_secret, _is_demo = provider_sudo._vnpay_get_signing_credentials()
        payload = utils.build_signed_demo_callback(
            txn_ref=tx_sudo.vnpay_txn_ref,
            amount_vnd=tx_sudo.amount,
            tmn_code=tmn_code,
            hash_secret=hash_secret,
            success=(action == 'pay'),
        )
        if not utils.verify_signature(payload, hash_secret):
            raise ValidationError(_('Chữ ký mô phỏng không hợp lệ.'))

        tx_sudo._process_notification_data(payload)
        PaymentPostProcessing.monitor_transaction(tx_sudo)
        return request.redirect('/payment/status')

    @http.route(_return_url, type='http', auth='public', methods=['GET'])
    def vnpay_return(self, **data):
        _logger.info('VNPAY return received for txn_ref=%s code=%s', data.get('vnp_TxnRef'), data.get('vnp_ResponseCode'))
        txn_ref = data.get('vnp_TxnRef')
        kind, record = self._find_vnpay_record(txn_ref)

        if not record:
            return request.render('thuhoai_payment_vnpay.vnpay_pos_return_page', {
                'success': False,
                'title': 'Không tìm thấy giao dịch',
                'message': f'Không tìm thấy giao dịch với mã {txn_ref or "(trống)"}.',
                'txn_ref': txn_ref or '',
            })

        try:
            if not self._verify_vnpay_payload(record.provider_id.sudo(), data):
                _logger.warning('VNPAY return invalid signature for %s', txn_ref)
                return request.render('thuhoai_payment_vnpay.vnpay_pos_return_page', {
                    'success': False,
                    'title': 'Chữ ký không hợp lệ',
                    'message': 'Dữ liệu phản hồi từ VNPAY không vượt qua kiểm tra chữ ký HMAC-SHA512.',
                    'txn_ref': txn_ref,
                })

            if kind == 'pos':
                record._process_vnpay_callback(data)
                is_success = record.state == 'paid'
                return request.render('thuhoai_payment_vnpay.vnpay_pos_return_page', {
                    'success': is_success,
                    'title': 'Thanh toán VNPAY QR thành công' if is_success else 'Giao dịch chưa hoàn tất',
                    'message': (
                        'Màn hình POS tại quầy sẽ tự động xác nhận đơn hàng. Bạn có thể đóng trang này.'
                        if is_success
                        else (record.message or 'Giao dịch không thành công.')
                    ),
                    'txn_ref': record.name,
                    'amount_formatted': f"{int(round(record.amount)):,}".replace(',', '.') + ' ₫',
                })

            record._handle_notification_data('vnpay', data)
            PaymentPostProcessing.monitor_transaction(record)
            return request.redirect('/payment/status')
        except ValidationError as err:
            _logger.exception('VNPAY return processing failed for %s', txn_ref)
            return request.render('thuhoai_payment_vnpay.vnpay_pos_return_page', {
                'success': False,
                'title': 'Lỗi xử lý thanh toán',
                'message': str(err),
                'txn_ref': txn_ref,
            })

    @http.route(_ipn_url, type='http', auth='public', methods=['GET'], csrf=False)
    def vnpay_ipn(self, **data):
        """VNPAY Server-to-Server IPN endpoint returning strict RspCode JSON contract."""
        txn_ref = data.get('vnp_TxnRef')
        _logger.info('VNPAY IPN received for txn_ref=%s code=%s', txn_ref, data.get('vnp_ResponseCode'))
        try:
            kind, record = self._find_vnpay_record(txn_ref)
            if not record:
                return request.make_json_response({'RspCode': '01', 'Message': 'Order not found'})

            if not self._verify_vnpay_payload(record.provider_id.sudo(), data):
                return request.make_json_response({'RspCode': '97', 'Message': 'Invalid Checksum'})

            if not utils.validate_vnpay_amount(record.amount, data.get('vnp_Amount')):
                return request.make_json_response({'RspCode': '04', 'Message': 'Invalid amount'})

            if kind == 'pos':
                rsp_code, rsp_msg = record._process_vnpay_callback(data)
                return request.make_json_response({'RspCode': rsp_code, 'Message': rsp_msg})

            if record.state == 'done':
                return request.make_json_response({'RspCode': '02', 'Message': 'Order already confirmed'})

            record._process_notification_data(data)
            return request.make_json_response({'RspCode': '00', 'Message': 'Confirm Success'})
        except Exception:
            _logger.exception('Unexpected error in VNPAY IPN for txn_ref=%s', txn_ref)
            return request.make_json_response({'RspCode': '99', 'Message': 'Unknown error'})

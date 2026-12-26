# -*- coding: utf-8 -*-

import base64
import logging

from odoo import Command
from odoo.tools.misc import file_open

from . import controllers
from . import models

from odoo.addons.payment import reset_payment_provider, setup_provider


_logger = logging.getLogger(__name__)


def _load_vnpay_pos_icon():
    try:
        with file_open('thuhoai_payment_vnpay/static/src/img/vnpay_qr.png', 'rb') as fp:
            return base64.b64encode(fp.read())
    except Exception:
        return False


def _setup_vnpay_pos_payment_methods(env):
    """Idempotently create a VNPAY QR POS payment method and link it to closed POS configs."""
    PosPaymentMethod = env['pos.payment.method'].sudo()
    AccountJournal = env['account.journal'].sudo()
    PosConfig = env['pos.config'].sudo()
    icon_b64 = _load_vnpay_pos_icon()

    for company in env['res.company'].sudo().search([]):
        existing_pm = PosPaymentMethod.search([
            ('company_id', '=', company.id),
            ('use_payment_terminal', '=', 'vnpay_qr'),
        ], limit=1)

        if not existing_pm:
            bank_journal = AccountJournal.search([
                ('company_id', '=', company.id),
                ('type', '=', 'bank'),
            ], order='sequence asc, id asc', limit=1)
            if not bank_journal:
                _logger.info(
                    'Skipping auto POS VNPAY QR setup for company %s: no bank journal found.',
                    company.name,
                )
                continue

            existing_bank_pm = PosPaymentMethod.search([
                ('company_id', '=', company.id),
                ('journal_id', '=', bank_journal.id),
                ('outstanding_account_id', '!=', False),
            ], limit=1)
            outstanding_account = existing_bank_pm.outstanding_account_id
            if not outstanding_account:
                chart_template = env['account.chart.template'].with_context(
                    allowed_company_ids=company.root_id.ids
                )
                outstanding_account = (
                    chart_template.ref('account_journal_payment_debit_account_id', raise_if_not_found=False)
                    or company.transfer_account_id
                )

            vals = {
                'name': 'VNPAY QR',
                'company_id': company.id,
                'journal_id': bank_journal.id,
                'payment_method_type': 'terminal',
                'use_payment_terminal': 'vnpay_qr',
            }
            if outstanding_account:
                vals['outstanding_account_id'] = outstanding_account.id
            if icon_b64:
                vals['image'] = icon_b64

            existing_pm = PosPaymentMethod.create(vals)
            _logger.info(
                'Auto-created POS payment method "VNPAY QR" (id=%s) for company %s.',
                existing_pm.id,
                company.name,
            )

        pos_configs = PosConfig.search([('company_id', '=', company.id)])
        for config in pos_configs:
            if existing_pm in config.payment_method_ids:
                continue
            if config.has_active_session:
                _logger.info(
                    'POS "%s" has an open session; please close the session and add "VNPAY QR" in POS Settings.',
                    config.name,
                )
                continue
            try:
                config.write({'payment_method_ids': [Command.link(existing_pm.id)]})
                _logger.info('Linked POS payment method "VNPAY QR" to POS "%s".', config.name)
            except Exception as err:
                _logger.warning(
                    'Could not auto-link "VNPAY QR" to POS "%s": %s',
                    config.name,
                    err,
                )


def post_init_hook(env):
    setup_provider(env, 'vnpay')
    try:
        _setup_vnpay_pos_payment_methods(env)
    except Exception as err:
        _logger.warning('Auto POS VNPAY QR setup skipped due to error: %s', err)


def uninstall_hook(env):
    reset_payment_provider(env, 'vnpay')

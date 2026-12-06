# -*- coding: utf-8 -*-
from odoo import fields, models


class ThuHoaiAiMessage(models.Model):
    _name = 'thuhoai.ai.message'
    _description = 'Lịch sử hội thoại Trợ lý AI Thu Hoài'
    _order = 'id asc'

    user_id = fields.Many2one(
        'res.users',
        string='Người dùng',
        required=True,
        default=lambda self: self.env.user,
        index=True,
        ondelete='cascade',
    )
    role = fields.Selection(
        [('user', 'Người dùng'), ('assistant', 'Trợ lý AI')],
        string='Vai trò',
        required=True,
        default='user',
    )
    content = fields.Text(string='Nội dung', required=True)
    tools_used = fields.Char(string='Công cụ đã tra cứu')

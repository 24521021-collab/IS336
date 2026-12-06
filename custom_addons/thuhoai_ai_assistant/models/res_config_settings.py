# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    thuhoai_groq_api_key = fields.Char(
        string='Groq API Key',
        config_parameter='thuhoai_ai_assistant.groq_api_key',
        help='API Key từ console.groq.com dùng cho bong bóng Trợ lý AI Thu Hoài.',
    )
    thuhoai_groq_model = fields.Char(
        string='Groq Model chính',
        default='qwen/qwen3.8-27b',
        config_parameter='thuhoai_ai_assistant.groq_model',
        help='Tên model Groq ưu tiên gọi đầu tiên (khuyên dùng: qwen/qwen3.8-27b hoặc openai/gpt-oss-120b).',
    )
    thuhoai_groq_fallback_models = fields.Char(
        string='Model dự phòng (khi hết lượt)',
        default='openai/gpt-oss-120b, openai/gpt-oss-20b, llama-3.3-70b-versatile, llama-3.1-8b-instant',
        config_parameter='thuhoai_ai_assistant.groq_fallback_models',
        help='Danh sách model Groq dự phòng (cách nhau bằng dấu phẩy). Khi model chính hết lượt (HTTP 429) hoặc không khả dụng, hệ thống tự chuyển lần lượt sang các model này bằng cùng API Key.',
    )
    thuhoai_groq_timeout = fields.Integer(
        string='Timeout gọi API (giây)',
        default=20,
        config_parameter='thuhoai_ai_assistant.groq_timeout',
        help='Giới hạn thời gian chờ phản hồi Groq để không làm chậm hệ thống.',
    )

# -*- coding: utf-8 -*-
{
    'name': 'Trợ lý AI Thu Hoài (Groq)',
    'version': '18.0.1.0.0',
    'category': 'Productivity',
    'summary': 'Bong bóng chat AI dùng Groq (Llama 3.3) trả lời trực tiếp tồn kho, giá bán, báo giá NCC, doanh thu POS và hàng cận date.',
    'depends': ['base', 'base_setup', 'web', 'stock', 'purchase', 'point_of_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/security_rules.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'thuhoai_ai_assistant/static/src/css/ai_chat_bubble.css',
            'thuhoai_ai_assistant/static/src/js/ai_chat_bubble.js',
            'thuhoai_ai_assistant/static/src/xml/ai_chat_bubble.xml',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
    'license': 'LGPL-3',
}

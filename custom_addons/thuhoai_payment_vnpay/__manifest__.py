# -*- coding: utf-8 -*-
{
    'name': 'Thu Hoài - Thanh toán VNPAY QR',
    'version': '18.0.1.0.0',
    'category': 'Accounting/Payment Providers',
    'sequence': 10,
    'summary': 'Tích hợp cổng thanh toán VNPAY QR (API v2.1.0) cho Hóa đơn Portal, Website eCommerce và POS.',
    'description': """
Tích hợp Thanh toán VNPAY QR cho Chuỗi Tạp Hóa Thu Hoài (Odoo 18.0)
==================================================================
- Chuẩn VNPAY API v2.1.0 với chữ ký HMAC-SHA512 server-side.
- Hỗ trợ thanh toán QR trên:
  * Hóa đơn khách hàng / Portal (nút Trả ngay)
  * Website eCommerce (/shop) & đơn bán hàng online
  * Màn hình bán hàng tại quầy (POS cửa hàng 1 & POS cửa hàng 2)
- Trang quét mã QR tự sinh trong Odoo (không phụ thuộc CDN ngoài), có đồng hồ đếm ngược và tự động cập nhật trạng thái khi nhận IPN/Return.
- Hỗ trợ đầy đủ Return URL & IPN URL chuẩn mã RspCode VNPAY (00/01/02/04/97/99).
- Có chế độ Mô phỏng Demo riêng trong Test Mode (tuyệt đối bị khóa ở chế độ Enabled) để trình diễn đồ án trước khi có thông tin Merchant VNPAY thật.
    """,
    'author': 'Nhóm IS336 - Tạp Hóa Thu Hoài',
    'license': 'LGPL-3',
    'depends': [
        'payment',
        'account_payment',
        'point_of_sale',
    ],
    'data': [
        'security/ir.model.access.csv',
        'views/payment_provider_views.xml',
        'views/payment_transaction_views.xml',
        'views/payment_vnpay_templates.xml',
        'views/pos_payment_method_views.xml',
        'views/vnpay_pos_transaction_views.xml',
        'data/payment_method_data.xml',
        'data/payment_provider_data.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'thuhoai_payment_vnpay/static/src/css/vnpay_qr.css',
            'thuhoai_payment_vnpay/static/src/js/vnpay_checkout.js',
        ],
        'point_of_sale._assets_pos': [
            'thuhoai_payment_vnpay/static/src/css/vnpay_qr.css',
            'thuhoai_payment_vnpay/static/src/app/vnpay_qr_dialog.xml',
            'thuhoai_payment_vnpay/static/src/app/vnpay_qr_dialog.js',
            'thuhoai_payment_vnpay/static/src/app/payment_vnpay.js',
            'thuhoai_payment_vnpay/static/src/overrides/models.js',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}

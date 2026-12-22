# -*- coding: utf-8 -*-
{
    'name': 'Thu Hoài - Dashboard Chuỗi Bán Lẻ',
    'version': '18.0.1.0.0',
    'category': 'Sales/Point of Sale',
    'summary': 'Dashboard quản trị chuỗi tạp hóa đa chi nhánh theo thời gian thực (Doanh thu POS & Tồn kho)',
    'description': """
Dashboard Chuỗi Bán Lẻ Tạp Hóa Thu Hoài (Odoo 18.0)
===================================================
- Tự động nhận diện các chi nhánh bán lẻ đang hoạt động từ cấu hình POS & Kho hàng (loại trừ kho không gắn POS như Kho Tổng).
- Bộ lọc linh hoạt theo Chi nhánh và Thời gian (Hôm nay, 7 ngày qua, 30 ngày qua) chuẩn múi giờ người dùng (Asia/Ho_Chi_Minh).
- Hệ thống thẻ KPI trực quan: Tổng doanh thu POS, Tổng số đơn hàng, Giá trị trung bình/đơn (AOV) & Tổng giá trị tồn kho nội bộ.
- 4 biểu đồ trực quan sử dụng Chart.js tích hợp sẵn của Odoo 18 và bảng chi tiết Top sản phẩm bán chạy.
    """,
    'author': 'Nhóm IS336 - Tạp Hóa Thu Hoài',
    'license': 'LGPL-3',
    'sequence': 1,
    'depends': [
        'point_of_sale',
        'stock',
        'product',
    ],
    'data': [
        'views/chain_dashboard_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'thuhoai_chain_dashboard/static/src/dashboard/dashboard.scss',
            'thuhoai_chain_dashboard/static/src/dashboard/dashboard.xml',
            'thuhoai_chain_dashboard/static/src/dashboard/dashboard.js',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}

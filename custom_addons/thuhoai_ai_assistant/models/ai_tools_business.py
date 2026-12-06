# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models


class ThuHoaiAiToolsBusiness(models.AbstractModel):
    """
    FILE 5/5 — NHÓM CÔNG CỤ TRA CỨU KINH DOANH: NCC, DOANH THU POS & GỢI Ý NHẬP HÀNG (CHỈ ĐỌC).

    Vai trò của file này:
      - `get_vendor_quotes_and_purchases` (CHỈ QUẢN LÝ): xem giá nhà cung cấp rẻ nhất & đơn PO gần đây.
      - `get_pos_sales_summary` (CHỈ QUẢN LÝ): thống kê doanh thu bán lẻ theo POS CH1/CH2 & top bán chạy.
      - `get_product_recommendations`: đọc danh sách sản phẩm mới từ module `is336_product_recommendations`.
    """
    _inherit = 'thuhoai.ai.assistant'

    @api.model
    def _tool_get_vendor_quotes(self, args, is_manager):
        """
        Tool 4 (CHỈ QUẢN LÝ): Tra cứu bảng giá NCC (`product.supplierinfo`, xếp giá tăng dần để tìm NCC rẻ nhất)
        và các đơn mua hàng (`purchase.order`) gần đây. Nhân viên gọi sẽ bị chặn ngay.
        """
        if not is_manager:
            return {'access_denied': True, 'message': 'Chỉ quản lý mới được xem báo giá nhà cung cấp và đơn mua hàng.'}

        keyword = (args.get('keyword') or '').strip()
        vendor_name = (args.get('vendor_name') or '').strip()
        include_pos = args.get('include_recent_pos', True)
        limit = self._clamp_limit(args.get('limit'), default=10, maximum=25)

        si_domain = []
        if keyword:
            si_domain += ['|', ('product_tmpl_id.name', 'ilike', keyword), ('product_tmpl_id.default_code', 'ilike', keyword)]
        if vendor_name:
            si_domain.append(('partner_id.name', 'ilike', vendor_name))

        sup_infos = self.env['product.supplierinfo'].search(si_domain, order='price asc', limit=limit)
        quotes = [
            {
                'product': si.product_tmpl_id.name,
                'vendor': si.partner_id.name,
                'price_vnd': round(si.price, 0),
                'min_qty': si.min_qty,
                'lead_time_days': si.delay,
            }
            for si in sup_infos
        ]

        result = {'supplier_quotes': quotes}
        if include_pos:
            po_domain = [('state', 'in', ('draft', 'sent', 'purchase', 'done'))]
            if vendor_name:
                po_domain.append(('partner_id.name', 'ilike', vendor_name))
            if keyword:
                po_domain.append(('order_line.product_id.name', 'ilike', keyword))
            pos = self.env['purchase.order'].search(po_domain, order='date_order desc, id desc', limit=min(limit, 8))
            result['recent_purchase_orders'] = [
                {
                    'po_name': po.name,
                    'vendor': po.partner_id.name,
                    'state': po.state,
                    'date_order': str(po.date_order)[:10] if po.date_order else '',
                    'amount_total_vnd': round(po.amount_total, 0),
                }
                for po in pos
            ]
        return result

    @api.model
    def _tool_get_pos_sales(self, args, is_manager):
        """
        Tool 5 (CHỈ QUẢN LÝ): Thống kê doanh thu bán lẻ POS (`pos.order`) trong N ngày gần nhất
        tách theo quầy (`POS cửa hàng 1`, `POS cửa hàng 2`) và liệt kê Top món bán chạy.
        """
        if not is_manager:
            return {'access_denied': True, 'message': 'Chỉ quản lý mới được xem số liệu doanh thu POS.'}

        try:
            days = max(1, min(int(args.get('days') or 7), 90))
        except (TypeError, ValueError):
            days = 7
        wh_code = (args.get('warehouse_code') or '').strip().upper()
        top_limit = self._clamp_limit(args.get('top_products_limit'), default=5, maximum=15)

        today = fields.Date.context_today(self)
        start_date = today - timedelta(days=days - 1)
        domain = [
            ('state', 'in', ('paid', 'done', 'invoiced')),
            ('date_order', '>=', f'{start_date} 00:00:00'),
        ]
        if wh_code:
            domain.append(('config_id.picking_type_id.warehouse_id.code', '=', wh_code))

        orders = self.env['pos.order'].search(domain)
        by_pos = {}
        product_totals = {}
        for order in orders:
            pos_name = order.config_id.name or 'POS khác'
            if pos_name not in by_pos:
                by_pos[pos_name] = {'pos_config': pos_name, 'order_count': 0, 'revenue_vnd': 0.0}
            by_pos[pos_name]['order_count'] += 1
            by_pos[pos_name]['revenue_vnd'] += order.amount_total
            for line in order.lines:
                pname = line.product_id.display_name
                if pname not in product_totals:
                    product_totals[pname] = {'product': pname, 'qty_sold': 0.0, 'revenue_vnd': 0.0}
                product_totals[pname]['qty_sold'] += line.qty
                product_totals[pname]['revenue_vnd'] += line.price_subtotal_incl

        for row in by_pos.values():
            row['revenue_vnd'] = round(row['revenue_vnd'], 0)
        top_products = sorted(product_totals.values(), key=lambda x: x['qty_sold'], reverse=True)[:top_limit]
        for row in top_products:
            row['qty_sold'] = round(row['qty_sold'], 2)
            row['revenue_vnd'] = round(row['revenue_vnd'], 0)

        return {
            'period_days': days,
            'from_date': str(start_date),
            'to_date': str(today),
            'total_orders': len(orders),
            'total_revenue_vnd': round(sum(o.amount_total for o in orders), 0),
            'by_pos': list(by_pos.values()),
            'top_products': top_products,
        }

    @api.model
    def _tool_get_recommendations(self, args):
        """
        Tool 6 (Tự bật nếu có module `is336_product_recommendations`):
        Đọc danh sách sản phẩm mới đang được đề xuất nhập hàng (Chủ lực / Hot nhập thử / Mở rộng).
        """
        if 'fmcg.product.recommendation' not in self.env:
            return {'available': False, 'message': 'Module gợi ý sản phẩm chưa được cài.'}

        bucket = (args.get('bucket') or '').strip()
        keyword = (args.get('keyword') or '').strip()
        limit = self._clamp_limit(args.get('limit'), default=10, maximum=20)

        domain = [('bucket', '!=', 'REJECTED')]
        if bucket:
            domain.append(('bucket', '=', bucket))
        if keyword:
            domain.append(('name', 'ilike', keyword))

        recs = self.env['fmcg.product.recommendation'].search(
            domain, order='bucket_order asc, rank_in_bucket asc, market_score desc, id asc', limit=limit
        )
        return {
            'count': len(recs),
            'recommendations': [
                {
                    'name': r.name,
                    'bucket': r.bucket,
                    'category': r.category_group or '',
                    'storage': r.storage_requirement or '',
                    'price_vnd': round(r.price_vnd or 0, 0),
                    'suggested_qty': r.suggested_qty,
                    'market_score': round(r.market_score or 0, 1),
                    'summary': r.reason_summary or '',
                }
                for r in recs
            ],
        }

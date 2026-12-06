# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ThuHoaiAiToolsInventory(models.AbstractModel):
    """
    FILE 4/5 — NHÓM CÔNG CỤ TRA CỨU SẢN PHẨM, TỒN KHO & HẠN SỬ DỤNG (CHỈ ĐỌC).

    Vai trò của file này:
      - `search_products`: tìm/lọc/xếp hạng sản phẩm (ẩn giá vốn & biên lãi nếu là Nhân viên).
      - `get_stock_status`: xem tồn thực tế ở `WH`, `CH1`, `CH2` hoặc lọc hàng dưới mức tối thiểu.
      - `get_inventory_summary`: tổng hợp số lượng tồn theo 3 kho (+ giá trị tồn cho Quản lý).
      - `get_expiring_products`: xem lô hàng sắp hết hạn (sẵn sàng nối tiếp với `thuhoai_expiry_alert`).
    """
    _inherit = 'thuhoai.ai.assistant'

    @api.model
    def _tool_search_products(self, args, is_manager):
        """
        Tool 1: Tìm kiếm & xếp hạng sản phẩm (`product.template`).
        Hỗ trợ lọc theo từ khóa/danh mục và sắp xếp đắt nhất, rẻ nhất, tồn nhiều nhất...
        Nhân viên chỉ thấy giá bán & tồn kho; Quản lý thấy thêm giá vốn & % biên lợi nhuận.
        """
        keyword = (args.get('keyword') or '').strip()
        category = (args.get('category') or '').strip()
        sort_by = args.get('sort_by') or 'list_price_desc'
        limit = self._clamp_limit(args.get('limit'), default=8, maximum=15)

        order_map = {
            'list_price_desc': 'list_price desc, id desc',
            'list_price_asc': 'list_price asc, id asc',
            'standard_price_desc': 'standard_price desc, id desc' if is_manager else 'list_price desc, id desc',
            'standard_price_asc': 'standard_price asc, id asc' if is_manager else 'list_price asc, id asc',
            'name_asc': 'name asc',
        }

        domain = [('active', '=', True), ('is_storable', '=', True)]
        if keyword:
            domain += ['|', ('name', 'ilike', keyword), ('default_code', 'ilike', keyword)]
        if category:
            domain.append(('categ_id.name', 'ilike', category))

        Product = self.env['product.template']
        if sort_by in ('qty_desc', 'qty_asc'):
            products = Product.search(domain, limit=200)
            products = products.sorted(key=lambda p: p.qty_available, reverse=(sort_by == 'qty_desc'))[:limit]
        else:
            products = Product.search(domain, order=order_map.get(sort_by, 'list_price desc'), limit=limit)

        rows = []
        for p in products:
            item = {
                'name': p.name,
                'sku': p.default_code or '',
                'category': p.categ_id.name or '',
                'uom': p.uom_id.name or '',
                'list_price_vnd': round(p.list_price, 0),
                'total_qty_available': round(p.qty_available, 2),
            }
            if is_manager:
                cost = round(p.standard_price, 0)
                item['cost_price_vnd'] = cost
                if p.list_price > 0:
                    item['margin_pct'] = round(((p.list_price - cost) / p.list_price) * 100, 1)
            rows.append(item)
        return {'count': len(rows), 'products': rows}

    @api.model
    def _tool_get_stock_status(self, args):
        """
        Tool 2: Kiểm tra tồn kho chi tiết theo từng kho (`WH`, `CH1`, `CH2`) trên `stock.quant`.
        Nếu `low_stock_only=True` sẽ đối chiếu định mức tối thiểu (`stock.warehouse.orderpoint`) để báo hàng sắp hết.
        """
        keyword = (args.get('keyword') or '').strip()
        wh_code = (args.get('warehouse_code') or '').strip().upper()
        low_stock_only = bool(args.get('low_stock_only'))
        sort_by = args.get('sort_by') or 'qty_asc'
        limit = self._clamp_limit(args.get('limit'), default=10, maximum=20)

        warehouses = self.env['stock.warehouse'].search([])
        wh_by_loc = {w.lot_stock_id.id: w for w in warehouses if w.lot_stock_id}

        if low_stock_only:
            op_domain = [('active', '=', True)]
            if wh_code:
                op_domain.append(('warehouse_id.code', '=', wh_code))
            if keyword:
                op_domain += ['|', ('product_id.name', 'ilike', keyword), ('product_id.default_code', 'ilike', keyword)]
            ops = self.env['stock.warehouse.orderpoint'].search(op_domain)
            low_rows = []
            for op in ops:
                if op.qty_on_hand <= op.product_min_qty:
                    low_rows.append({
                        'warehouse': f'{op.warehouse_id.name} ({op.warehouse_id.code})',
                        'product': op.product_id.display_name,
                        'qty_on_hand': round(op.qty_on_hand, 2),
                        'min_qty': round(op.product_min_qty, 2),
                        'max_qty': round(op.product_max_qty, 2),
                        'uom': op.product_uom.name or '',
                    })
            low_rows.sort(key=lambda r: r['qty_on_hand'] - r['min_qty'])
            return {'mode': 'low_stock_orderpoints', 'count': len(low_rows[:limit]), 'items': low_rows[:limit]}

        q_domain = [('location_id.usage', '=', 'internal'), ('quantity', '>', 0)]
        if wh_code:
            wh_match = warehouses.filtered(lambda w: w.code.upper() == wh_code)
            if wh_match:
                q_domain.append(('location_id', 'child_of', wh_match.mapped('view_location_id').ids))
            else:
                return {'count': 0, 'items': [], 'note': f'Không tìm thấy kho mã {wh_code}'}
        if keyword:
            q_domain += ['|', ('product_id.name', 'ilike', keyword), ('product_id.default_code', 'ilike', keyword)]

        quants = self.env['stock.quant'].search(q_domain, limit=400)
        grouped = {}
        for q in quants:
            wh = q.location_id.warehouse_id or wh_by_loc.get(q.location_id.id)
            wh_label = f'{wh.name} ({wh.code})' if wh else q.location_id.complete_name
            key = (q.product_id.id, wh_label)
            if key not in grouped:
                grouped[key] = {
                    'warehouse': wh_label,
                    'product': q.product_id.display_name,
                    'uom': q.product_uom_id.name or '',
                    'quantity': 0.0,
                    'reserved_quantity': 0.0,
                }
            grouped[key]['quantity'] += q.quantity
            grouped[key]['reserved_quantity'] += q.reserved_quantity

        items = []
        for row in grouped.values():
            compact = {
                'wh': row['warehouse'],
                'product': row['product'],
                'qty': round(row['quantity'], 2),
                'uom': row['uom'],
            }
            if row['reserved_quantity'] > 0:
                compact['reserved'] = round(row['reserved_quantity'], 2)
            items.append(compact)
        items.sort(key=lambda r: r['qty'], reverse=(sort_by == 'qty_desc'))
        return {'mode': 'on_hand', 'count': len(items[:limit]), 'items': items[:limit]}

    @api.model
    def _tool_get_inventory_summary(self, is_manager):
        """
        Tool 3: Tổng hợp nhanh tổng số sản phẩm & tổng số đơn vị tồn ở từng kho (`WH`, `CH1`, `CH2`).
        Quản lý được xem thêm tổng giá trị tồn kho từ `stock.valuation.layer` (hoặc giá vốn ước tính nếu SVL trống).
        """
        storable_count = self.env['product.template'].search_count([('active', '=', True), ('is_storable', '=', True)])
        warehouses = self.env['stock.warehouse'].search([])
        wh_summary = []
        for wh in warehouses:
            quants = self.env['stock.quant'].search([
                ('location_id', 'child_of', wh.view_location_id.id),
                ('location_id.usage', '=', 'internal'),
                ('quantity', '>', 0),
            ])
            wh_summary.append({
                'warehouse': f'{wh.name} ({wh.code})',
                'distinct_products': len(quants.mapped('product_id')),
                'total_units': round(sum(quants.mapped('quantity')), 2),
            })

        res = {
            'total_storable_products': storable_count,
            'warehouses': wh_summary,
        }
        if is_manager:
            svl_groups = self.env['stock.valuation.layer'].read_group([], ['value:sum'], [])
            total_val = (svl_groups[0].get('value', 0.0) if svl_groups else 0.0) or 0.0
            res['total_inventory_value_vnd'] = round(total_val, 0)
            if total_val == 0:
                prods = self.env['product.template'].search([('active', '=', True), ('is_storable', '=', True)])
                est_val = sum(p.standard_price * p.qty_available for p in prods)
                res['estimated_cost_value_vnd'] = round(est_val, 0)
        return res

    @api.model
    def _tool_get_expiring_products(self, args):
        """
        Tool 7 (Tự bật khi hệ thống có `expiration_date`, và đọc sâu hơn khi cài `thuhoai_expiry_alert`):
        Lọc các lô hàng đang còn tồn trong kho có ngày hết hạn, sắp xếp lô sắp hết hạn nhất lên trước.
        """
        Quant = self.env['stock.quant']
        if 'expiration_date' not in Quant._fields:
            return {'available': False, 'message': 'Hệ thống chưa bật hạn sử dụng (product_expiry).'}

        wh_code = (args.get('warehouse_code') or '').strip().upper()
        alert_level = (args.get('alert_level') or '').strip().lower()
        limit = self._clamp_limit(args.get('limit'), default=10, maximum=20)

        domain = [
            ('location_id.usage', '=', 'internal'),
            ('quantity', '>', 0),
            ('expiration_date', '!=', False),
        ]
        if wh_code:
            whs = self.env['stock.warehouse'].search([('code', '=', wh_code)])
            if whs:
                domain.append(('location_id', 'child_of', whs.mapped('view_location_id').ids))
        if alert_level and 'expiry_alert_level' in Quant._fields:
            domain.append(('expiry_alert_level', '=', alert_level))

        quants = Quant.search(domain, order='expiration_date asc', limit=limit)
        now = fields.Datetime.now()
        rows = []
        for q in quants:
            days_left = q.days_to_expire if 'days_to_expire' in Quant._fields else (q.expiration_date.date() - now.date()).days
            level = q.expiry_alert_level if 'expiry_alert_level' in Quant._fields else (
                'expired' if days_left <= 0 else 'critical' if days_left <= 7 else 'warning' if days_left <= 30 else 'safe'
            )
            wh = q.location_id.warehouse_id
            rows.append({
                'warehouse': f'{wh.name} ({wh.code})' if wh else q.location_id.complete_name,
                'product': q.product_id.display_name,
                'lot': q.lot_id.name if q.lot_id else '',
                'quantity': round(q.quantity, 2),
                'expiration_date': str(q.expiration_date)[:10],
                'days_to_expire': days_left,
                'alert_level': level,
            })
        return {'count': len(rows), 'lots': rows}

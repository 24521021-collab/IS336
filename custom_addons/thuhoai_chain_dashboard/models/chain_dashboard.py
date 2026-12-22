# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import datetime, time, timedelta
import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

# Các danh mục gốc/vỏ bọc mặc định của Odoo cần bỏ qua nếu có danh mục con thực tế bên dưới
GENERIC_WRAPPER_CATEGORIES = {
    'all',
    'saleable',
    'pos',
    'food',
    'deliveries',
    'expenses',
    'services',
    'thực phẩm & tiêu dùng',
}

VALID_POS_STATES = ('paid', 'done', 'invoiced')


class ThuHoaiChainDashboard(models.AbstractModel):
    _name = 'thuhoai.chain.dashboard'
    _description = 'Dashboard Quản trị Chuỗi Tạp Hóa Thu Hoài'

    # -------------------------------------------------------------------------
    # Helpers: Quyền truy cập, Múi giờ, Chi nhánh & Nhóm hàng
    # -------------------------------------------------------------------------

    @api.model
    def _check_internal_access(self):
        if not self.env.user.has_group('base.group_user'):
            raise AccessError(_('Chỉ nhân sự nội bộ mới có quyền truy cập Dashboard Chuỗi.'))

    @api.model
    def _get_user_timezone(self):
        tz_name = self.env.context.get('tz') or self.env.user.tz or 'Asia/Ho_Chi_Minh'
        try:
            return pytz.timezone(tz_name), tz_name
        except pytz.UnknownTimeZoneError:
            return pytz.timezone('Asia/Ho_Chi_Minh'), 'Asia/Ho_Chi_Minh'

    @api.model
    def _compute_date_bounds(self, period):
        """Tính khoảng ngày theo múi giờ local (mặc định Asia/Ho_Chi_Minh) và quy đổi sang UTC."""
        user_tz, tz_name = self._get_user_timezone()
        now_utc = fields.Datetime.now()
        now_local = pytz.utc.localize(now_utc).astimezone(user_tz)
        today_local = now_local.date()

        if period == 'today':
            days_count = 1
        elif period == '7d':
            days_count = 7
        else:
            period = '30d'
            days_count = 30

        start_date_local = today_local - timedelta(days=days_count - 1)
        end_date_local = today_local

        local_start_dt = user_tz.localize(datetime.combine(start_date_local, time.min))
        local_end_exclusive_dt = user_tz.localize(
            datetime.combine(end_date_local + timedelta(days=1), time.min)
        )

        utc_start_dt = local_start_dt.astimezone(pytz.utc).replace(tzinfo=None)
        utc_end_exclusive_dt = local_end_exclusive_dt.astimezone(pytz.utc).replace(tzinfo=None)

        date_list = [
            start_date_local + timedelta(days=offset)
            for offset in range(days_count)
        ]

        return {
            'period': period,
            'tz_name': tz_name,
            'user_tz': user_tz,
            'start_date_local': start_date_local,
            'end_date_local': end_date_local,
            'utc_start_str': fields.Datetime.to_string(utc_start_dt),
            'utc_end_exclusive_str': fields.Datetime.to_string(utc_end_exclusive_dt),
            'date_list': date_list,
        }

    @api.model
    def _discover_retail_branches(self, company_ids):
        """
        Tự động phát hiện các chi nhánh bán lẻ từ pos.config đang hoạt động
        thông qua picking_type_id.warehouse_id.
        Nhờ vậy Kho Tổng (KHT) không gắn POS sẽ tự động được tách riêng khỏi doanh thu bán lẻ.
        """
        PosConfig = self.env['pos.config']
        active_configs = PosConfig.sudo().browse()
        if PosConfig.has_access('read'):
            try:
                # Nếu DB có cấu hình ir.rule phân quyền chi nhánh trên pos.config cho Cửa hàng trưởng,
                # tôn trọng danh sách điểm bán được phép xem rồi chuyển sang sudo() để đọc kho/giá vốn an toàn.
                active_configs = PosConfig.search([
                    ('active', '=', True),
                    ('company_id', 'in', company_ids),
                ], order='id asc').sudo()
            except AccessError:
                active_configs = PosConfig.sudo().browse()

        if not active_configs:
            active_configs = PosConfig.sudo().search([
                ('active', '=', True),
                ('company_id', 'in', company_ids),
            ], order='id asc')

        branch_map = {}
        warehouse_ids = set()

        for config in active_configs:
            warehouse = config.picking_type_id.warehouse_id
            if warehouse:
                key = f"wh_{warehouse.id}"
                warehouse_ids.add(warehouse.id)
                if key not in branch_map:
                    code = (warehouse.code or '').strip()
                    name = (warehouse.name or '').strip()
                    short_label = code or name
                    display_name = (
                        f"{code} - {name}"
                        if code and code.lower() not in name.lower()
                        else name
                    )
                    root_loc = warehouse.view_location_id or warehouse.lot_stock_id
                    branch_map[key] = {
                        'key': key,
                        'warehouse_id': warehouse.id,
                        'name': name,
                        'code': short_label,
                        'display_name': display_name,
                        'pos_config_ids': [],
                        'root_location_id': root_loc.id if root_loc else False,
                    }
                branch_map[key]['pos_config_ids'].append(config.id)
            else:
                # Fallback an toàn nếu có điểm bán POS chưa gán kho trên picking_type
                key = f"pos_{config.id}"
                branch_map[key] = {
                    'key': key,
                    'warehouse_id': False,
                    'name': config.name,
                    'code': config.name,
                    'display_name': config.name,
                    'pos_config_ids': [config.id],
                    'root_location_id': False,
                }

        # Bổ sung cả các pos.config đã lưu trữ (archived) nếu thuộc cùng kho bán lẻ đang hoạt động
        # để không bị sót lịch sử đơn hàng cũ của chi nhánh đó
        if warehouse_ids:
            all_wh_configs = PosConfig.sudo().with_context(active_test=False).search([
                ('company_id', 'in', company_ids),
                ('picking_type_id.warehouse_id', 'in', list(warehouse_ids)),
            ])
            for cfg in all_wh_configs:
                wh_key = f"wh_{cfg.picking_type_id.warehouse_id.id}"
                if wh_key in branch_map and cfg.id not in branch_map[wh_key]['pos_config_ids']:
                    branch_map[wh_key]['pos_config_ids'].append(cfg.id)

        branches = sorted(
            branch_map.values(),
            key=lambda b: (b['code'] or '', b['warehouse_id'] or 0),
        )
        return branches

    @api.model
    def _resolve_high_level_category_name(self, category, cache):
        """
        Truy ngược lên nhóm hàng cấp cao có ý nghĩa nghiệp vụ (ví dụ: Đồ uống, Ăn vặt,
        Đồ ăn nhanh, Hàng thiết yếu, Đồ dùng cá nhân/học tập), bỏ qua nhóm bao ngoài
        mặc định của Odoo như 'All' hoặc 'Thực phẩm & Tiêu dùng' nếu có nhóm con bên dưới.
        """
        if not category:
            return _('Chưa phân nhóm')
        if category.id in cache:
            return cache[category.id]

        chain = []
        current = category
        visited = set()
        while current and current.id not in visited:
            visited.add(current.id)
            chain.append(current)
            current = current.parent_id
        chain.reverse()  # Từ gốc xuống lá

        chosen = chain[0]
        for node in chain:
            norm_name = (node.name or '').strip().lower()
            if norm_name not in GENERIC_WRAPPER_CATEGORIES:
                chosen = node
                break

        result = chosen.name or _('Chưa phân nhóm')
        cache[category.id] = result
        return result

    @api.model
    def _compute_inventory_value(self, target_branches, company_ids):
        """
        Tính tổng giá trị tồn kho nội bộ: sum(quantity * standard_price)
        cho các stock.quant có location_id.usage = 'internal', quantity > 0
        thuộc cây vị trí kho của các chi nhánh đang chọn.
        """
        root_location_ids = [
            b['root_location_id'] for b in target_branches if b.get('root_location_id')
        ]
        if not root_location_ids:
            return 0.0

        quants = self.env['stock.quant'].sudo().search([
            ('company_id', 'in', company_ids),
            ('location_id', 'child_of', root_location_ids),
            ('location_id.usage', '=', 'internal'),
            ('quantity', '>', 0),
        ])
        if not quants:
            return 0.0

        # Cache standard_price theo (product_id, company_id) để tối ưu tốc độ truy vấn
        cost_cache = {}
        total_value = 0.0
        default_company = self.env.company

        for quant in quants:
            comp = quant.company_id or default_company
            cache_key = (quant.product_id.id, comp.id)
            if cache_key not in cost_cache:
                cost_cache[cache_key] = (
                    quant.product_id.sudo().with_company(comp).standard_price or 0.0
                )
            total_value += quant.quantity * cost_cache[cache_key]

        return round(total_value, 0)

    # -------------------------------------------------------------------------
    # API chính trả dữ liệu cho Client Action OWL
    # -------------------------------------------------------------------------

    @api.model
    def get_dashboard_data(self, branch_key='all', period='30d'):
        self._check_internal_access()

        company_ids = self.env.companies.ids or [self.env.company.id]
        bounds = self._compute_date_bounds(period)
        branches = self._discover_retail_branches(company_ids)

        # Xác định các chi nhánh mục tiêu theo bộ lọc
        selected_branch_key = branch_key or 'all'
        if selected_branch_key != 'all':
            # Hỗ trợ truyền vào key ('wh_1') hoặc warehouse_id ('1' / 1)
            target_branches = [
                b for b in branches
                if b['key'] == str(selected_branch_key)
                or (b['warehouse_id'] and str(b['warehouse_id']) == str(selected_branch_key))
            ]
            if not target_branches:
                selected_branch_key = 'all'
                target_branches = branches
            else:
                selected_branch_key = target_branches[0]['key']
        else:
            target_branches = branches

        # Ánh xạ pos_config_id -> branch_key
        config_to_branch = {}
        target_pos_config_ids = []
        for branch in target_branches:
            for cfg_id in branch['pos_config_ids']:
                config_to_branch[cfg_id] = branch['key']
                target_pos_config_ids.append(cfg_id)

        # Khởi tạo khung dữ liệu ngày cho Biểu đồ 1 & tổng theo chi nhánh cho Biểu đồ 2
        date_keys = [d.strftime('%Y-%m-%d') for d in bounds['date_list']]
        date_labels = [d.strftime('%d/%m') for d in bounds['date_list']]
        daily_by_branch = {
            b['key']: {dk: 0.0 for dk in date_keys}
            for b in target_branches
        }
        revenue_by_branch = {b['key']: 0.0 for b in target_branches}
        orders_by_branch = {b['key']: 0 for b in target_branches}

        total_revenue = 0.0
        total_orders = 0
        pos_order_domain = [
            ('company_id', 'in', company_ids),
            ('config_id', 'in', target_pos_config_ids or [0]),
            ('state', 'in', VALID_POS_STATES),
            ('date_order', '>=', bounds['utc_start_str']),
            ('date_order', '<', bounds['utc_end_exclusive_str']),
        ]

        orders = self.env['pos.order'].sudo().browse()
        if target_pos_config_ids:
            orders = self.env['pos.order'].sudo().search(pos_order_domain)

        user_tz = bounds['user_tz']
        for order in orders:
            b_key = config_to_branch.get(order.config_id.id)
            if not b_key:
                continue
            amt = order.amount_total or 0.0
            total_revenue += amt
            total_orders += 1
            revenue_by_branch[b_key] += amt
            orders_by_branch[b_key] += 1

            if order.date_order:
                local_dt = pytz.utc.localize(order.date_order).astimezone(user_tz)
                d_key = local_dt.strftime('%Y-%m-%d')
                if d_key in daily_by_branch[b_key]:
                    daily_by_branch[b_key][d_key] += amt

        aov = round(total_revenue / total_orders, 0) if total_orders > 0 else 0.0
        inventory_value = self._compute_inventory_value(target_branches, company_ids)

        # Tổng hợp chi tiết sản phẩm & nhóm hàng từ pos.order.line
        product_stats = {}
        category_revenue_map = defaultdict(float)
        category_cache = {}

        if orders:
            order_lines = self.env['pos.order.line'].sudo().search([
                ('order_id', 'in', orders.ids),
            ])
            for line in order_lines:
                product = line.product_id
                if not product:
                    continue
                qty = line.qty or 0.0
                line_rev = line.price_subtotal_incl or 0.0
                cat_name = self._resolve_high_level_category_name(
                    product.categ_id, category_cache
                )

                category_revenue_map[cat_name] += line_rev

                pid = product.id
                if pid not in product_stats:
                    sku = (product.default_code or '').strip()
                    p_name = product.name or product.display_name or _('Sản phẩm')
                    product_stats[pid] = {
                        'product_id': pid,
                        'sku': sku,
                        'product_name': f"[{sku}] {p_name}" if sku else p_name,
                        'short_name': p_name,
                        'category_name': cat_name,
                        'uom_name': product.uom_id.name or '',
                        'qty_sold': 0.0,
                        'revenue': 0.0,
                    }
                product_stats[pid]['qty_sold'] += qty
                product_stats[pid]['revenue'] += line_rev

        # Làm tròn & lọc sản phẩm có phát sinh bán dương
        cleaned_products = []
        for item in product_stats.values():
            if item['qty_sold'] > 0 or item['revenue'] > 0:
                item['qty_sold'] = round(item['qty_sold'], 2)
                item['revenue'] = round(item['revenue'], 0)
                cleaned_products.append(item)

        top_by_revenue = sorted(
            cleaned_products,
            key=lambda x: (x['revenue'], x['qty_sold']),
            reverse=True,
        )[:10]

        top_by_qty = sorted(
            cleaned_products,
            key=lambda x: (x['qty_sold'], x['revenue']),
            reverse=True,
        )[:10]

        table_products = sorted(
            cleaned_products,
            key=lambda x: (x['revenue'], x['qty_sold']),
            reverse=True,
        )[:20]

        # Chuẩn hóa dữ liệu Biểu đồ 4 (Tỷ trọng doanh thu theo nhóm hàng)
        sorted_categories = sorted(
            [
                {'category_name': k, 'revenue': round(v, 0)}
                for k, v in category_revenue_map.items()
                if v > 0
            ],
            key=lambda x: x['revenue'],
            reverse=True,
        )
        cat_total = sum(c['revenue'] for c in sorted_categories)
        for cat in sorted_categories:
            cat['share_pct'] = round((cat['revenue'] / cat_total * 100.0), 1) if cat_total > 0 else 0.0

        # Chuẩn hóa dữ liệu Biểu đồ 1 (Line chart) & Biểu đồ 2 (Bar chart)
        line_datasets = [
            {
                'branch_key': b['key'],
                'code': b['code'],
                'label': b['display_name'],
                'data': [round(daily_by_branch[b['key']][dk], 0) for dk in date_keys],
            }
            for b in target_branches
        ]

        branch_comparison = [
            {
                'branch_key': b['key'],
                'code': b['code'],
                'label': b['display_name'],
                'revenue': round(revenue_by_branch[b['key']], 0),
                'order_count': orders_by_branch[b['key']],
            }
            for b in target_branches
        ]

        currency = self.env.company.sudo().currency_id
        can_open_pos_orders = bool(self.env['pos.order'].has_access('read'))

        return {
            'meta': {
                'selected_branch': selected_branch_key,
                'period': bounds['period'],
                'timezone': bounds['tz_name'],
                'date_from_label': bounds['start_date_local'].strftime('%d/%m/%Y'),
                'date_to_label': bounds['end_date_local'].strftime('%d/%m/%Y'),
                'currency_symbol': currency.symbol or '₫',
                'pos_order_domain': pos_order_domain,
                'can_open_pos_orders': can_open_pos_orders,
            },
            'branches': [
                {
                    'key': b['key'],
                    'warehouse_id': b['warehouse_id'],
                    'name': b['name'],
                    'code': b['code'],
                    'display_name': b['display_name'],
                    'pos_config_ids': b['pos_config_ids'],
                }
                for b in branches
            ],
            'kpis': {
                'total_revenue': round(total_revenue, 0),
                'total_orders': total_orders,
                'aov': aov,
                'inventory_value': inventory_value,
            },
            'charts': {
                'daily_trend': {
                    'labels': date_labels,
                    'full_dates': [d.strftime('%d/%m/%Y') for d in bounds['date_list']],
                    'datasets': line_datasets,
                },
                'branch_comparison': branch_comparison,
                'top_products': {
                    'by_revenue': top_by_revenue,
                    'by_qty': top_by_qty,
                },
                'category_share': sorted_categories,
            },
            'product_table': table_products,
        }

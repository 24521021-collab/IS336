# -*- coding: utf-8 -*-
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class ThuHoaiAiToolRegistry(models.AbstractModel):
    """
    FILE 3/5 — KHAI BÁO CÔNG CỤ (TOOL SCHEMA) & BỘ ĐIỀU PHỐI THỰC THI.

    Vai trò của file này:
      - Mô tả danh sách các công cụ dưới dạng JSON Schema để Groq biết chọn hàm nào cho từng câu hỏi.
      - Tự động bật/tắt tool theo quyền (`is_manager`) và theo module đang cài (`is336_product_recommendations`, `product_expiry`).
      - Điều phối lời gọi từ Groq sang đúng hàm Python trong `ai_tools_inventory.py` hoặc `ai_tools_business.py`.
    """
    _inherit = 'thuhoai.ai.assistant'

    @api.model
    def _get_tool_definitions(self, is_manager):
        """
        Mô tả các hàm tra cứu dưới dạng JSON Schema để Groq hiểu khi nào cần gọi hàm nào.
        - Nhân viên thấy 5 tool cơ bản (tồn kho, giá bán, gợi ý, HSD).
        - Quản lý thấy thêm 2 tool nhạy cảm (báo giá NCC & doanh thu POS).
        """
        tools = [
            {
                'type': 'function',
                'function': {
                    'name': 'search_products',
                    'description': 'Tìm, lọc hoặc xếp hạng sản phẩm (đắt/rẻ/tồn nhiều nhất).',
                    'parameters': {
                        'type': 'object',
                        'properties': {
                            'keyword': {'type': 'string', 'description': 'Tên hoặc SKU.'},
                            'category': {'type': 'string', 'description': 'Danh mục (Đồ uống, Sữa, Ăn vặt...).'},
                            'sort_by': {
                                'type': 'string',
                                'enum': ['list_price_desc', 'list_price_asc', 'standard_price_desc', 'standard_price_asc', 'qty_desc', 'qty_asc', 'name_asc'],
                            },
                            'limit': {'type': 'integer', 'description': 'Mặc định 8, tối đa 15.'},
                        },
                    },
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'get_stock_status',
                    'description': 'Xem tồn chi tiết sản phẩm ở WH/CH1/CH2 hoặc lọc hàng dưới mức tối thiểu. Hỏi tổng quan cả kho thì dùng get_inventory_summary.',
                    'parameters': {
                        'type': 'object',
                        'properties': {
                            'keyword': {'type': 'string', 'description': 'Tên sản phẩm.'},
                            'warehouse_code': {'type': 'string', 'description': 'WH, CH1 hoặc CH2.'},
                            'low_stock_only': {'type': 'boolean', 'description': 'True nếu lọc hàng sắp hết.'},
                            'sort_by': {'type': 'string', 'enum': ['qty_asc', 'qty_desc']},
                            'limit': {'type': 'integer', 'description': 'Mặc định 10.'},
                        },
                    },
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'get_inventory_summary',
                    'description': 'Tổng hợp số sản phẩm, tổng tồn từng kho (WH, CH1, CH2) và tổng giá trị kho.',
                    'parameters': {'type': 'object', 'properties': {}},
                },
            },
        ]

        if is_manager:
            tools.extend([
                {
                    'type': 'function',
                    'function': {
                        'name': 'get_vendor_quotes_and_purchases',
                        'description': 'Tra cứu báo giá nhà cung cấp (tìm NCC giá tốt nhất) và các đơn mua hàng gần đây.',
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'keyword': {'type': 'string', 'description': 'Tên sản phẩm cần xem báo giá NCC.'},
                                'vendor_name': {'type': 'string', 'description': 'Tên nhà cung cấp (nếu lọc theo NCC).'},
                                'include_recent_pos': {'type': 'boolean', 'description': 'Kèm đơn mua hàng (PO) gần đây.'},
                                'limit': {'type': 'integer', 'description': 'Số kết quả tối đa (mặc định 10).'},
                            },
                        },
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'get_pos_sales_summary',
                        'description': 'Thống kê doanh thu bán lẻ POS theo chi nhánh (POS cửa hàng 1, POS cửa hàng 2) và Top món bán chạy.',
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'days': {'type': 'integer', 'description': 'Số ngày gần nhất (1 = hôm nay, 7 = tuần này, 30 = tháng này).'},
                                'warehouse_code': {'type': 'string', 'description': 'Lọc chi nhánh CH1 hoặc CH2 (để trống = cả 2).'},
                                'top_products_limit': {'type': 'integer', 'description': 'Số món bán chạy nhất cần liệt kê (mặc định 5).'},
                            },
                        },
                    },
                },
            ])

        if 'fmcg.product.recommendation' in self.env:
            tools.append({
                'type': 'function',
                'function': {
                    'name': 'get_product_recommendations',
                    'description': 'Tra cứu danh sách sản phẩm mới đang được đề xuất nhập hàng trong module Gợi ý sản phẩm.',
                    'parameters': {
                        'type': 'object',
                        'properties': {
                            'bucket': {'type': 'string', 'enum': ['CORE_PRIORITY', 'TREND_TEST', 'EXPANSION_REVIEW', '']},
                            'keyword': {'type': 'string', 'description': 'Từ khóa tên sản phẩm gợi ý.'},
                            'limit': {'type': 'integer', 'description': 'Số kết quả tối đa (mặc định 10).'},
                        },
                    },
                },
            })

        if 'expiration_date' in self.env['stock.quant']._fields:
            tools.append({
                'type': 'function',
                'function': {
                    'name': 'get_expiring_products',
                    'description': 'Tra cứu các lô hàng đang tồn kho có hạn sử dụng, sắp hết hạn hoặc đã hết hạn ở WH, CH1, CH2.',
                    'parameters': {
                        'type': 'object',
                        'properties': {
                            'warehouse_code': {'type': 'string', 'description': 'Mã kho WH, CH1 hoặc CH2.'},
                            'alert_level': {'type': 'string', 'description': 'expired, critical, warning hoặc safe.'},
                            'limit': {'type': 'integer', 'description': 'Số lô tối đa (mặc định 15).'},
                        },
                    },
                },
            })

        return tools

    @api.model
    def _execute_tool(self, fn_name, args, is_manager):
        """Ánh xạ tên hàm Groq yêu cầu sang hàm Python tương ứng và bắt lỗi an toàn."""
        handlers = {
            'search_products': lambda: self._tool_search_products(args, is_manager),
            'get_stock_status': lambda: self._tool_get_stock_status(args),
            'get_inventory_summary': lambda: self._tool_get_inventory_summary(is_manager),
            'get_vendor_quotes_and_purchases': lambda: self._tool_get_vendor_quotes(args, is_manager),
            'get_pos_sales_summary': lambda: self._tool_get_pos_sales(args, is_manager),
            'get_product_recommendations': lambda: self._tool_get_recommendations(args),
            'get_expiring_products': lambda: self._tool_get_expiring_products(args),
        }
        handler = handlers.get(fn_name)
        if not handler:
            return {'error': f'Không hỗ trợ công cụ {fn_name}'}
        try:
            return handler()
        except Exception as exc:
            _logger.exception('Tool %s failed', fn_name)
            return {'error': f'Lỗi khi tra cứu {fn_name}: {exc}'}

    @api.model
    def _clamp_limit(self, val, default=10, maximum=25):
        """Giới hạn số dòng trả về (tránh AI xin quá nhiều dòng làm nặng phản hồi)."""
        try:
            n = int(val or default)
        except (TypeError, ValueError):
            n = default
        return max(1, min(n, maximum))

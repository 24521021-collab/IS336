# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

from odoo.tests.common import TransactionCase, tagged


class _FakeResponse:
    def __init__(self, status_code, payload=None, text=''):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


@tagged('post_install', '-at_install', 'thuhoai_ai_assistant')
class TestThuHoaiAiAssistant(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ai = cls.env['thuhoai.ai.assistant']
        cls.staff_user = cls.env['res.users'].create({
            'name': 'NV Test AI',
            'login': 'nv_test_ai_is336',
            'email': 'nv_test_ai@example.com',
            'groups_id': [(6, 0, [cls.env.ref('base.group_user').id])],
        })

    def test_01_search_products_ranking_and_role_masking(self):
        """Kiểm tra xếp hạng sản phẩm đắt/rẻ và ẩn giá vốn với Nhân viên."""
        mgr_res = self.ai._execute_tool('search_products', {'sort_by': 'list_price_desc', 'limit': 5}, True)
        self.assertGreater(mgr_res['count'], 0)
        first_mgr = mgr_res['products'][0]
        self.assertIn('cost_price_vnd', first_mgr)

        staff_res = self.ai._execute_tool('search_products', {'sort_by': 'list_price_desc', 'limit': 5}, False)
        self.assertGreater(staff_res['count'], 0)
        first_staff = staff_res['products'][0]
        self.assertNotIn('cost_price_vnd', first_staff)
        self.assertNotIn('margin_pct', first_staff)

        cheap_res = self.ai._execute_tool('search_products', {'sort_by': 'list_price_asc', 'limit': 3}, True)
        self.assertLessEqual(cheap_res['products'][0]['list_price_vnd'], first_mgr['list_price_vnd'])

    def test_02_stock_status_and_inventory_summary(self):
        """Kiểm tra tra cứu tồn kho theo WH/CH1/CH2 và tổng hợp tồn kho theo quyền."""
        wh_res = self.ai._execute_tool('get_stock_status', {'warehouse_code': 'WH', 'limit': 5}, True)
        self.assertIn('items', wh_res)

        missing_wh = self.ai._execute_tool('get_stock_status', {'warehouse_code': 'KHONG_TON_TAI'}, True)
        self.assertEqual(missing_wh['count'], 0)

        mgr_sum = self.ai._execute_tool('get_inventory_summary', {}, True)
        self.assertIn('total_inventory_value_vnd', mgr_sum)
        self.assertGreater(mgr_sum['total_storable_products'], 0)

        staff_sum = self.ai._execute_tool('get_inventory_summary', {}, False)
        self.assertNotIn('total_inventory_value_vnd', staff_sum)
        self.assertNotIn('estimated_cost_value_vnd', staff_sum)

    def test_03_vendor_quotes_and_pos_sales_rbac(self):
        """Kiểm tra phân quyền chặt: Nhân viên bị chặn xem báo giá NCC và doanh thu POS."""
        mgr_tool_names = [t['function']['name'] for t in self.ai._get_tool_definitions(True)]
        staff_tool_names = [t['function']['name'] for t in self.ai._get_tool_definitions(False)]
        self.assertIn('get_vendor_quotes_and_purchases', mgr_tool_names)
        self.assertIn('get_pos_sales_summary', mgr_tool_names)
        self.assertNotIn('get_vendor_quotes_and_purchases', staff_tool_names)
        self.assertNotIn('get_pos_sales_summary', staff_tool_names)

        denied_vendor = self.ai._execute_tool('get_vendor_quotes_and_purchases', {'limit': 3}, False)
        self.assertTrue(denied_vendor.get('access_denied'))

        denied_pos = self.ai._execute_tool('get_pos_sales_summary', {'days': 7}, False)
        self.assertTrue(denied_pos.get('access_denied'))

        ok_vendor = self.ai._execute_tool('get_vendor_quotes_and_purchases', {'limit': 3}, True)
        self.assertIn('supplier_quotes', ok_vendor)

        ok_pos = self.ai._execute_tool('get_pos_sales_summary', {'days': 30}, True)
        self.assertIn('total_revenue_vnd', ok_pos)

    def test_04_anti_hallucination_and_history_isolation(self):
        """Kiểm tra chặn câu trả lời bịa giá tiền và cô lập lịch sử chat giữa các user."""
        self.assertTrue(self.ai._looks_like_unverified_store_claim('Nước dừa tươi 330ml giá 15.000 đ'))
        self.assertTrue(self.ai._should_force_tool_retry('Có sản phẩm nào rẻ hơn nước dừa không?', 'Có 2 món'))
        self.assertFalse(self.ai._should_force_tool_retry('Shop có bao nhiêu nhân viên?', 'Xin lỗi, tôi không thể trả lời vì ngoài phạm vi.'))

        self.env['thuhoai.ai.message'].create({'user_id': self.env.user.id, 'role': 'user', 'content': 'Tin của Admin'})
        staff_ai = self.env['thuhoai.ai.assistant'].with_user(self.staff_user)
        staff_state = staff_ai.get_chat_state()
        self.assertFalse(staff_state['is_manager'])
        self.assertEqual(staff_state['messages'], [])

    def test_05_groq_fallback_and_forced_tool_loop(self):
        """Kiểm tra tự động chuyển model khi HTTP 429 và ép gọi tool khi AI quên tra cứu."""
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param('thuhoai_ai_assistant.groq_api_key', 'gsk_test_dummy_key')
        icp.set_param('thuhoai_ai_assistant.groq_model', 'qwen/qwen3.8-27b')
        icp.set_param('thuhoai_ai_assistant.groq_fallback_models', 'openai/gpt-oss-120b')

        seen_models = []
        call_seq = {'step': 0}

        def fake_post(url, headers=None, json=None, timeout=None):
            seen_models.append(json['model'])
            call_seq['step'] += 1
            # Lượt 1: model chính bị 429 -> phải chuyển sang openai/gpt-oss-120b;
            # đồng thời model dự phòng cố tình trả lời bịa giá mà không gọi tool -> phải bị ép retry!
            if call_seq['step'] == 1:
                return _FakeResponse(429, text='rate_limit_exceeded')
            if call_seq['step'] == 2:
                return _FakeResponse(200, {'choices': [{'message': {'content': 'Có Nước dừa giá 15.000 đ'}}]})
            # Lượt 3 (sau khi bị ép tool_choice='required'): gọi search_products thật
            if call_seq['step'] == 3:
                return _FakeResponse(200, {
                    'choices': [{
                        'message': {
                            'content': '',
                            'tool_calls': [{
                                'id': 'tc_1',
                                'type': 'function',
                                'function': {
                                    'name': 'search_products',
                                    'arguments': '{"keyword": "nước dừa", "limit": 5}',
                                },
                            }],
                        }
                    }]
                })
            # Lượt 4: tổng hợp từ dữ liệu thật (0 sản phẩm)
            return _FakeResponse(200, {'choices': [{'message': {'content': 'Không tìm thấy sản phẩm nước dừa trong hệ thống.'}}]})

        with patch('odoo.addons.thuhoai_ai_assistant.models.ai_groq_client.requests.post', side_effect=fake_post):
            res = self.ai.ask('Có sản phẩm nước dừa nào không?')

        self.assertEqual(res['model_used'], 'openai/gpt-oss-120b')
        self.assertIn('search_products', res['tools_used'])
        self.assertIn('Không tìm thấy', res['answer'])
        self.assertEqual(seen_models[0], 'qwen/qwen3.8-27b')
        self.assertEqual(seen_models[1], 'openai/gpt-oss-120b')

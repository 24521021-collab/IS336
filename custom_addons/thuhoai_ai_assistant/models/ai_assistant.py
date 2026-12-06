# -*- coding: utf-8 -*-
import json
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

DEFAULT_GROQ_MODEL = 'qwen/qwen3.8-27b'
DEFAULT_FALLBACK_MODELS = 'openai/gpt-oss-120b, openai/gpt-oss-20b'
DEFAULT_TIMEOUT_SEC = 20
MAX_TOOL_ROUNDS = 4
HISTORY_LIMIT = 4
HISTORY_CHAR_LIMIT = 320


class ThuHoaiAiAssistant(models.AbstractModel):
    """
    FILE 1/5 — ĐẦU NÃO ĐIỀU PHỐI TRUNG TÂM (`thuhoai.ai.assistant`).

    Vai trò của file này:
      - Kiểm tra quyền người dùng (Quản lý vs Nhân viên) và đọc cấu hình Groq.
      - Cung cấp các hàm RPC cho giao diện bong bóng chat Owl (`get_chat_state`, `clear_history`, `ask`).
      - Điều phối vòng lặp hỏi-đáp với Groq (gửi câu hỏi -> gọi tool đọc CSDL -> lưu lịch sử -> trả kết quả).

    Các phần chuyên biệt khác được tách riêng thành 4 file `_inherit = 'thuhoai.ai.assistant'`:
      - `ai_groq_client.py`   : Gọi API Groq, tự chuyển model dự phòng, chống bịa số liệu.
      - `ai_tool_registry.py` : Khai báo danh sách Tool Schema & bộ điều phối `_execute_tool`.
      - `ai_tools_inventory.py`: Tra cứu sản phẩm, tồn kho 3 kho & hạn sử dụng.
      - `ai_tools_business.py` : Tra cứu báo giá NCC, doanh thu POS & gợi ý nhập hàng.
    """
    _name = 'thuhoai.ai.assistant'
    _description = 'Trợ lý AI Thu Hoài (Groq Tool Calling)'

    # ------------------------------------------------------------------
    # 1. KIỂM TRA QUYỀN & ĐỌC CẤU HÌNH HỆ THỐNG
    # ------------------------------------------------------------------
    @api.model
    def _is_manager(self):
        """Kiểm tra người đang chat có phải Quản lý/Admin (`base.group_system`) hay không."""
        return self.env.user.has_group('base.group_system')

    @api.model
    def _get_config(self):
        """
        Đọc Groq API Key, Model chính, danh sách Model dự phòng và Timeout từ Thiết lập Odoo.
        Ghép thành chuỗi ưu tiên: [Model chính, Dự phòng 1, Dự phòng 2, ...] và loại bỏ tên trùng.
        """
        icp = self.env['ir.config_parameter'].sudo()
        api_key = (icp.get_param('thuhoai_ai_assistant.groq_api_key') or '').strip()
        primary_model = (icp.get_param('thuhoai_ai_assistant.groq_model') or DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
        fallback_raw = icp.get_param('thuhoai_ai_assistant.groq_fallback_models')
        if fallback_raw is False or fallback_raw is None:
            fallback_raw = DEFAULT_FALLBACK_MODELS
        model_chain = []
        for item in [primary_model] + [m.strip() for m in str(fallback_raw).split(',')]:
            if item and item not in model_chain:
                model_chain.append(item)
        try:
            timeout_sec = int(icp.get_param('thuhoai_ai_assistant.groq_timeout') or DEFAULT_TIMEOUT_SEC)
        except (TypeError, ValueError):
            timeout_sec = DEFAULT_TIMEOUT_SEC
        timeout_sec = max(5, min(timeout_sec, 60))
        return api_key, primary_model, model_chain, timeout_sec

    @api.model
    def _quick_prompts(self, is_manager):
        """Tạo các nút câu hỏi gợi ý hiển thị sẵn trên bong bóng chat (Quản lý có thêm câu hỏi doanh thu/vốn)."""
        prompts = [
            'Sản phẩm nào giá bán đắt nhất?',
            'Kiểm tra tồn kho ở CH1 và CH2',
            'Món nào sắp hết hàng cần nhập thêm?',
        ]
        if is_manager:
            prompts.extend([
                'Tổng giá trị tồn kho hiện tại là bao nhiêu?',
                'Doanh thu POS 7 ngày gần nhất của CH1 và CH2?',
                'Có món nào mới gợi ý nên nhập không?',
            ])
        if 'expiration_date' in self.env['stock.quant']._fields:
            prompts.append('Có lô hàng nào sắp hết hạn không?')
        return prompts

    # ------------------------------------------------------------------
    # 2. CÁC HÀM GIAO TIẾP VỚI GIAO DIỆN BONG BÓNG CHAT (OWL RPC)
    # ------------------------------------------------------------------
    @api.model
    def get_chat_state(self):
        """Được giao diện Owl gọi khi mở bong bóng chat: trả về tên user, quyền, model, gợi ý và 30 tin cũ."""
        is_manager = self._is_manager()
        api_key, model_name, model_chain, _timeout = self._get_config()
        messages = self._serialize_user_messages(limit=30)
        return {
            'user_name': self.env.user.name,
            'is_manager': is_manager,
            'has_api_key': bool(api_key),
            'model_name': model_name,
            'fallback_models': model_chain[1:],
            'quick_prompts': self._quick_prompts(is_manager),
            'messages': messages,
        }

    @api.model
    def clear_history(self):
        """Xóa toàn bộ lịch sử chat của chính người dùng đang đăng nhập (không ảnh hưởng người khác)."""
        msgs = self.env['thuhoai.ai.message'].search([('user_id', '=', self.env.user.id)])
        msgs.unlink()
        return {'ok': True}

    @api.model
    def _serialize_user_messages(self, limit=30):
        """Lấy N tin nhắn gần nhất của người dùng hiện tại theo thứ tự cũ -> mới để hiển thị & làm ngữ cảnh."""
        records = self.env['thuhoai.ai.message'].search(
            [('user_id', '=', self.env.user.id)],
            order='id desc',
            limit=limit,
        )
        return [
            {
                'id': rec.id,
                'role': rec.role,
                'content': rec.content,
                'tools_used': rec.tools_used or '',
            }
            for rec in reversed(records)
        ]

    @api.model
    def ask(self, question):
        """
        Hàm chính nhận câu hỏi từ người dùng, điều phối vòng lặp Tool Calling với Groq,
        chống bịa số liệu, lưu lịch sử và trả kết quả tiếng Việt về giao diện.
        """
        question = (question or '').strip()
        if not question:
            return {'answer': 'Bạn hãy nhập câu hỏi cần tra cứu về cửa hàng nhé.', 'tools_used': []}

        api_key, primary_model, model_chain, timeout_sec = self._get_config()
        if not api_key:
            return {
                'answer': (
                    'Chưa cấu hình **Groq API Key**. '
                    'Vui lòng vào **Thiết lập → Cài đặt chung → Trợ lý AI Thu Hoài (Groq)** '
                    'để nhập API Key từ `console.groq.com` rồi lưu lại.'
                ),
                'tools_used': [],
                'missing_key': True,
            }

        is_manager = self._is_manager()
        history = self._serialize_user_messages(limit=HISTORY_LIMIT)
        messages = [{'role': 'system', 'content': self._build_system_prompt(is_manager)}]
        for item in history:
            content = item['content'] or ''
            if len(content) > HISTORY_CHAR_LIMIT:
                content = content[:HISTORY_CHAR_LIMIT] + '...'
            messages.append({'role': item['role'], 'content': content})
        messages.append({'role': 'user', 'content': question})

        tools = self._get_tool_definitions(is_manager)
        tools_used = []
        answer_text = ''
        active_chain = list(model_chain)
        used_model = primary_model
        forced_tool_retry = False
        next_tool_choice = 'auto'

        for _round in range(MAX_TOOL_ROUNDS + 1):
            payload = {
                'messages': messages,
                'tools': tools,
                'tool_choice': next_tool_choice,
                'temperature': 0.1,
                'max_tokens': 1024,
            }
            next_tool_choice = 'auto'
            data, used_model, err_msg = self._call_groq(api_key, payload, timeout_sec, active_chain)
            if used_model in active_chain:
                active_chain = active_chain[active_chain.index(used_model):]
            if err_msg:
                answer_text = err_msg
                break

            choices = data.get('choices') or []
            if not choices:
                answer_text = 'Groq không trả về nội dung phản hồi. Bạn vui lòng thử lại sau.'
                break

            assistant_msg = choices[0].get('message') or {}
            tool_calls = assistant_msg.get('tool_calls') or []

            if not tool_calls:
                candidate = (assistant_msg.get('content') or '').strip()
                if (
                    not tools_used
                    and not forced_tool_retry
                    and self._should_force_tool_retry(question, candidate)
                ):
                    forced_tool_retry = True
                    next_tool_choice = 'required'
                    messages.append({'role': 'assistant', 'content': candidate})
                    messages.append({
                        'role': 'user',
                        'content': (
                            'Bạn chưa gọi công cụ tra cứu CSDL. '
                            'Hãy gọi ngay công cụ phù hợp (như search_products hoặc get_stock_status) '
                            'để kiểm tra dữ liệu thật trong hệ thống rồi mới trả lời.'
                        ),
                    })
                    continue
                answer_text = candidate
                break

            messages.append({
                'role': 'assistant',
                'content': assistant_msg.get('content') or '',
                'tool_calls': tool_calls,
            })

            for tc in tool_calls:
                fn_info = tc.get('function') or {}
                fn_name = fn_info.get('name', '')
                raw_args = fn_info.get('arguments') or '{}'
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except json.JSONDecodeError:
                    args = {}

                result = self._execute_tool(fn_name, args, is_manager)
                if fn_name and fn_name not in tools_used:
                    tools_used.append(fn_name)
                messages.append({
                    'role': 'tool',
                    'tool_call_id': tc.get('id', fn_name),
                    'name': fn_name,
                    'content': json.dumps(result, ensure_ascii=False, default=str),
                })

        if not answer_text:
            answer_text = 'Đã tra cứu dữ liệu nhưng chưa tổng hợp được câu trả lời. Bạn thử hỏi ngắn gọn hơn nhé.'
        elif not tools_used and self._looks_like_unverified_store_claim(answer_text):
            answer_text = (
                'Tôi chưa tra cứu được dữ liệu xác thực từ CSDL cho câu hỏi này nên không thể đưa ra tên sản phẩm hoặc giá cụ thể. '
                'Bạn vui lòng hỏi lại rõ hơn (ví dụ tên sản phẩm hoặc mã kho) để tôi kiểm tra trực tiếp trong hệ thống.'
            )

        tools_tag_parts = list(tools_used)
        if used_model and used_model != primary_model:
            tools_tag_parts.append(f'model: {used_model}')

        msg_model = self.env['thuhoai.ai.message']
        msg_model.create({'role': 'user', 'content': question})
        msg_model.create({
            'role': 'assistant',
            'content': answer_text,
            'tools_used': ', '.join(tools_tag_parts),
        })

        return {
            'answer': answer_text,
            'tools_used': tools_used,
            'model_used': used_model,
            'messages': self._serialize_user_messages(limit=30),
        }

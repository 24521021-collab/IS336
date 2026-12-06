# -*- coding: utf-8 -*-
import logging
import re

import requests

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

GROQ_API_URL = 'https://api.groq.com/openai/v1/chat/completions'
DEFAULT_GROQ_MODEL = 'qwen/qwen3.8-27b'


class ThuHoaiAiGroqClient(models.AbstractModel):
    """
    FILE 2/5 — KẾT NỐI GROQ API, TỰ CHUYỂN MODEL DỰ PHÒNG & CHỐNG BỊA SỐ LIỆU.

    Vai trò của file này:
      - Gửi câu hỏi lên Groq API và tự động nhảy sang model dự phòng khi gặp 429/404/5xx/timeout.
      - Xây dựng "luật chơi" hệ thống (`_build_system_prompt`).
      - Chặn AI trả lời bừa giá cả hoặc tên sản phẩm khi chưa gọi công cụ tra cứu CSDL.
    """
    _inherit = 'thuhoai.ai.assistant'

    @api.model
    def _should_fallback_model(self, resp):
        """Quyết định có chuyển sang model dự phòng hay không khi gặp lỗi HTTP (429 hết lượt, 413 quá tải token, 404, 5xx...)."""
        if resp.status_code in (429, 413, 404, 500, 502, 503):
            return True
        if resp.status_code == 400:
            body_lower = (resp.text or '').lower()
            if any(tok in body_lower for tok in ('rate_limit', 'decommissioned', 'tool_use_failed', 'model_not_found', 'context_length')):
                return True
        return False

    @api.model
    def _call_groq(self, api_key, payload, timeout_sec, model_chain=None):
        """
        Gửi request lên Groq lần lượt theo danh sách `model_chain`.
        - HTTP 200: trả dữ liệu JSON + tên model đã chạy thành công.
        - HTTP 401: sai API Key -> dừng ngay, báo người dùng kiểm tra Thiết lập.
        - HTTP 429 / 404 / 5xx / Timeout: tự động chuyển sang model kế tiếp trong danh sách.
        """
        headers = {
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
        }
        candidates = model_chain or [DEFAULT_GROQ_MODEL]
        tried_errors = []

        for candidate_model in candidates:
            req_payload = dict(payload, model=candidate_model)
            try:
                resp = requests.post(GROQ_API_URL, headers=headers, json=req_payload, timeout=timeout_sec)
            except requests.Timeout:
                _logger.warning('Groq timeout (%ss) on model %s, trying fallback...', timeout_sec, candidate_model)
                tried_errors.append(f'{candidate_model} (timeout {timeout_sec}s)')
                continue
            except requests.RequestException as exc:
                _logger.warning('Groq request error on %s: %s', candidate_model, exc)
                return None, candidate_model, 'Không thể kết nối máy chủ Groq lúc này. Kiểm tra lại kết nối mạng.'

            if resp.status_code == 413 and len(req_payload.get('messages') or []) > 3:
                # Nếu vượt giới hạn token/request (HTTP 413), thử cắt bớt lịch sử cũ và gọi lại chính model này
                msgs = req_payload['messages']
                req_payload = dict(req_payload, messages=[msgs[0]] + msgs[-2:])
                try:
                    resp = requests.post(GROQ_API_URL, headers=headers, json=req_payload, timeout=timeout_sec)
                except requests.RequestException:
                    pass

            if resp.status_code == 200:
                try:
                    return resp.json(), candidate_model, None
                except ValueError:
                    return None, candidate_model, 'Phản hồi từ Groq không đúng định dạng JSON.'

            if resp.status_code == 401:
                return None, candidate_model, 'Groq API Key không hợp lệ (HTTP 401). Vui lòng kiểm tra lại trong Thiết lập.'

            if self._should_fallback_model(resp):
                _logger.warning(
                    'Groq model %s returned HTTP %s, switching to next fallback model...',
                    candidate_model, resp.status_code,
                )
                tried_errors.append(f'{candidate_model} (HTTP {resp.status_code})')
                continue

            _logger.warning('Groq API error %s on %s: %s', resp.status_code, candidate_model, resp.text[:250])
            return None, candidate_model, f'Lỗi từ Groq API ({resp.status_code}) trên model {candidate_model}.'

        return (
            None,
            candidates[-1],
            'Không gọi được các model Groq đã cấu hình: ' + ', '.join(tried_errors) + '. Kiểm tra quyền model trong console.groq.com hoặc chờ ít phút nếu gặp lỗi 429.',
        )

    @api.model
    def _should_force_tool_retry(self, question, candidate_text):
        """
        Kiểm tra xem AI có lỡ trả lời câu hỏi cửa hàng mà quên gọi hàm tra cứu CSDL không.
        Nếu AI đã từ chối lịch sự (ngoài phạm vi) -> giữ nguyên; ngược lại -> ép gọi lại tool.
        """
        lower_cand = (candidate_text or '').lower()
        if any(tok in lower_cand for tok in ('không thể trả lời', 'chỉ cung cấp dữ liệu', 'ngoài phạm vi', 'không thuộc quyền')):
            return False
        if self._looks_like_unverified_store_claim(candidate_text):
            return True
        lower_q = (question or '').lower()
        store_kws = (
            'sản phẩm', 'món', 'hàng', 'tồn kho', 'tồn', 'giá', 'đắt', 'rẻ',
            'ncc', 'nhà cung cấp', 'doanh thu', 'bán', 'lô', 'hạn', 'cận date',
            'gợi ý', 'kho', 'ch1', 'ch2', 'wh', 'pos', 'nhập',
        )
        return any(kw in lower_q for kw in store_kws)

    @api.model
    def _looks_like_unverified_store_claim(self, text):
        """Phát hiện câu trả lời có dấu hiệu tự nêu giá tiền (đ/VNĐ) hoặc khẳng định có hàng dù chưa gọi tool."""
        lower = (text or '').lower()
        if any(tok in lower for tok in ('trong hệ thống hiện có', 'trong kho hiện có', 'biên lợi nhuận')):
            return True
        if re.search(r'\d[\d\.,]*\s*(đ|vnđ|vnd)\b', lower):
            return True
        return False

    @api.model
    def _build_system_prompt(self, is_manager):
        """Tạo 'luật chơi' hệ thống gửi kèm cho Groq: cấm bịa số liệu, phân biệt rõ quyền Quản lý vs Nhân viên."""
        role_desc = 'Quản lý / Chủ tiệm (được xem toàn bộ tồn kho, giá vốn, báo giá NCC, doanh thu POS)' if is_manager else 'Nhân viên bán hàng (chỉ xem được tồn kho, giá bán lẻ, gợi ý trưng bày; KHÔNG xem giá vốn, báo giá NCC hay doanh thu tổng)'
        today_str = fields.Date.context_today(self).isoformat()
        return (
            f'Bạn là Trợ lý AI vận hành của hệ thống tạp hóa Thu Hoài trên Odoo 18. Hôm nay là {today_str}.\n'
            f'Vai trò người đang hỏi: {role_desc}.\n'
            'Quy tắc bắt buộc:\n'
            '1. TUYỆT ĐỐI KHÔNG tự nêu tên bất kỳ sản phẩm, số lượng, giá bán hay con số nào của cửa hàng nếu bạn CHƯA gọi công cụ tra cứu trong lượt hỏi hiện tại.\n'
            '2. Khi câu hỏi liên quan đến sản phẩm, giá cả, tồn kho, NCC, doanh thu, gợi ý hay hạn dùng, BẮT BUỘC gọi công cụ tra cứu trước khi trả lời.\n'
            '3. Nếu công cụ trả về rỗng (count=0), nói rõ "Không tìm thấy sản phẩm/dữ liệu phù hợp trong hệ thống", tuyệt đối không tự bịa ví dụ hay tên sản phẩm.\n'
            '4. Nếu câu hỏi nằm ngoài dữ liệu hệ thống (như số lượng nhân viên, giải trí...), từ chối lịch sự.\n'
            '5. Nếu nhân viên thường hỏi về giá vốn, giá nhập NCC, biên lợi nhuận hoặc doanh thu cửa hàng, từ chối lịch sự vì không thuộc quyền truy cập.\n'
            '6. Trả lời bằng tiếng Việt ngắn gọn, định dạng tiền tệ VND rõ ràng (ví dụ 89.000 đ).'
        )

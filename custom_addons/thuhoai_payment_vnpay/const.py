# -*- coding: utf-8 -*-

VNPAY_API_VERSION = '2.1.0'
VNPAY_SANDBOX_URL = 'https://sandbox.vnpayment.vn/paymentv2/vpcpay.html'
VNPAY_PRODUCTION_URL = 'https://pay.vnpayment.vn/vpcpay.html'

SUPPORTED_CURRENCIES = ('VND',)
DEFAULT_PAYMENT_METHOD_CODES = {'vnpay_qr'}

BANK_CODE_SELECTION = [
    ('', 'Khách tự chọn trên cổng VNPAY (QR / ATM / Quốc tế)'),
    ('VNPAYQR', 'VNPAY-QR (Quét mã QR trực tiếp)'),
    ('VNBANK', 'Thẻ ATM / Tài khoản ngân hàng nội địa'),
    ('INTCARD', 'Thẻ thanh toán quốc tế (Visa / Master / JCB)'),
]

LOCALE_SELECTION = [
    ('vn', 'Tiếng Việt'),
    ('en', 'English'),
]

VNPAY_RESPONSE_CODES = {
    '00': 'Giao dịch thành công',
    '07': 'Trừ tiền thành công nhưng giao dịch bị nghi ngờ',
    '09': 'Thẻ/Tài khoản chưa đăng ký dịch vụ InternetBanking',
    '10': 'Xác thực thông tin thẻ/tài khoản không đúng quá 3 lần',
    '11': 'Đã hết hạn chờ thanh toán',
    '12': 'Thẻ/Tài khoản bị khóa',
    '13': 'Nhập sai mật khẩu xác thực giao dịch (OTP)',
    '24': 'Khách hàng đã hủy giao dịch',
    '51': 'Tài khoản không đủ số dư để thực hiện giao dịch',
    '65': 'Tài khoản đã vượt quá hạn mức giao dịch trong ngày',
    '75': 'Ngân hàng thanh toán đang bảo trì',
    '79': 'Nhập sai mật khẩu thanh toán quá số lần quy định',
    '99': 'Lỗi không xác định từ cổng VNPAY',
}

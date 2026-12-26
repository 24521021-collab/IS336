# Module `thuhoai_payment_vnpay` — Thanh toán VNPAY QR cho Odoo 18.0

Tích hợp cổng thanh toán **VNPAY QR (API v2.1.0, HMAC-SHA512)** cho **Chuỗi Tạp Hóa Thu Hoài** trên cả 3 luồng:
- **Hóa đơn khách hàng / Portal** (`/my/invoices/<id>` -> nút **Trả ngay**)
- **Website eCommerce** (`/shop`) & đơn bán hàng online
- **Điểm bán hàng tại quầy POS** (`POS cửa hàng 1` & `POS cửa hàng 2`)

## 1. Cài đặt lên server / Docker
1. Đưa thư mục `custom_addons/thuhoai_payment_vnpay` lên VPS (hoặc merge nhánh `feat/quoc-vnpay-qr` vào `main` và `git pull` trên VPS).
2. Khởi động lại Odoo:
   ```bash
   docker compose restart web
   ```
3. Đăng nhập Odoo bằng `admin` -> vào **Ứng dụng** -> bấm **Cập nhật danh sách ứng dụng** (chế độ nhà phát triển).
4. Tìm `Thu Hoài - Thanh toán VNPAY QR` (hoặc `thuhoai_payment_vnpay`) -> bấm **Cài đặt**.
   - Khi cài đặt, hệ thống sẽ **tự động tạo phương thức thanh toán POS `VNPAY QR`** (liên kết sổ `Ngân hàng` + terminal `VNPAY QR`) và tự gắn vào các cửa hàng POS đang không mở phiên.

## 2. Cấu hình VNPAY (QR) cho Website & Hóa đơn Portal
1. Vào **Hóa đơn** (hoặc **Trang web**) -> **Cấu hình** -> **Nhà cung cấp dịch vụ thanh toán** -> chọn **VNPAY (QR)**.
2. Chọn một trong hai chế độ:
   - **Test Mode + Chế độ mô phỏng Demo** *(dùng khi trình diễn đồ án chưa có tài khoản VNPAY)*:
     - Chọn trạng thái **Test Mode**.
     - Tick **Chế độ mô phỏng Demo (chỉ Test Mode)**.
     - Lưu lại (nút giả lập được ký HMAC-SHA512 bằng khóa tạm và tự động khóa hoàn toàn nếu chuyển sang `Enabled`).
   - **VNPAY Sandbox / Production thật**:
     - Nhập **Mã Terminal (`vnp_TmnCode`)** và **Chuỗi bí mật (`vnp_HashSecret`)**.
     - Chọn kênh mặc định: `VNPAYQR` (quét QR trực tiếp) hoặc để trống để khách tự chọn trên cổng VNPAY.
     - Chọn **Test Mode** (Sandbox) hoặc **Enabled** (Production) -> Lưu.
     - Sao chép **IPN URL** (`http://<domain-hoac-ip>/payment/vnpay/ipn`) khai báo trên trang Merchant VNPAY.
3. Mở hóa đơn khách hàng trong Portal -> bấm **Trả ngay** -> chọn **VNPAY QR**.

## 3. Kiểm tra / Cấu hình VNPAY QR cho POS (`POS cửa hàng 1` & `POS cửa hàng 2`)
1. Sau khi cài module, kiểm tra **POS** -> **Cấu hình** -> **Phương thức thanh toán** sẽ có sẵn `VNPAY QR` (nếu chưa có, bấm **Mới** với cấu hình sau):
   - Tên phương thức: `VNPAY QR`
   - Sổ nhật ký: chọn sổ **Ngân hàng**
   - Tích hợp (`Integration`): chọn **Thiết bị thanh toán** (`Terminal`)
   - Thiết bị thanh toán (`Integrate with`): chọn **VNPAY QR**
   - Để trống **Cấu hình VNPAY** (hệ thống tự dùng provider `VNPAY (QR)` đang bật của công ty).
2. Vào **POS** -> **Cấu hình** -> **Cài đặt** -> kiểm tra phương thức `VNPAY QR` đã được thêm cho cả `POS cửa hàng 1` và `POS cửa hàng 2` -> Lưu. *(Lưu ý: nếu cửa hàng POS nào đang mở phiên bán hàng, cần đóng phiên trước khi thêm phương thức thanh toán).*
3. Mở phiên POS mới: khi chọn phương thức **VNPAY QR**, màn hình sẽ bật hộp thoại QR động, tự động kiểm tra trạng thái IPN mỗi 2.5 giây và tự xác nhận dòng thanh toán ngay khi thành công.
4. Theo dõi lịch sử giao dịch POS tại **POS** -> **Đơn hàng** -> **Giao dịch VNPAY QR**.

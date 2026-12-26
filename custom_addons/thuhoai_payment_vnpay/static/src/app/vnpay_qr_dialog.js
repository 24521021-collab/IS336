/** @odoo-module **/

import { Component, onMounted, onWillUnmount, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

export class VnpayQrDialog extends Component {
    static template = "thuhoai_payment_vnpay.VnpayQrDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        orm: Object,
        paymentMethodId: Number,
        txnRef: String,
        orderName: String,
        amount: Number,
        payUrl: String,
        qrImageUrl: String,
        expireSeconds: Number,
        isDemo: Boolean,
        formatCurrency: Function,
        onResult: Function,
    };

    setup() {
        this.state = useState({
            status: "pending",
            message: "Đang chờ khách quét mã VNPAY QR...",
            remaining: this.props.expireSeconds || 900,
            busy: false,
        });
        this.settled = false;
        this.pollTimer = null;
        this.countdownTimer = null;

        onMounted(() => {
            this.countdownTimer = window.setInterval(() => {
                if (this.state.status !== "pending") {
                    return;
                }
                this.state.remaining = Math.max(0, this.state.remaining - 1);
                if (this.state.remaining <= 0) {
                    this._finish({
                        success: false,
                        state: "expired",
                        message: "Mã QR đã hết hạn thanh toán.",
                    });
                }
            }, 1000);

            this.pollTimer = window.setInterval(() => {
                this._pollStatus();
            }, 2500);
        });

        onWillUnmount(() => {
            this._clearTimers();
            if (!this.settled) {
                this.settled = true;
                this.props.orm.silent
                    .call("pos.payment.method", "vnpay_cancel_payment", [
                        [this.props.paymentMethodId],
                        this.props.txnRef,
                    ])
                    .catch(() => {});
                this.props.onResult({
                    success: false,
                    state: "cancelled",
                    message: "Thu ngân đã đóng hộp thoại QR.",
                });
            }
        });
    }

    get formattedAmount() {
        if (this.props.formatCurrency) {
            return this.props.formatCurrency(this.props.amount);
        }
        return `${Math.round(this.props.amount).toLocaleString("vi-VN")} ₫`;
    }

    get formattedCountdown() {
        const safe = Math.max(0, Math.floor(this.state.remaining));
        const mins = String(Math.floor(safe / 60)).padStart(2, "0");
        const secs = String(safe % 60).padStart(2, "0");
        return `${mins}:${secs}`;
    }

    _clearTimers() {
        if (this.pollTimer) {
            window.clearInterval(this.pollTimer);
            this.pollTimer = null;
        }
        if (this.countdownTimer) {
            window.clearInterval(this.countdownTimer);
            this.countdownTimer = null;
        }
    }

    _finish(result) {
        if (this.settled) {
            return;
        }
        this.settled = true;
        this._clearTimers();
        this.state.status = result.state;
        this.state.message = result.message || "";
        this.props.onResult(result);
        this.props.close();
    }

    async _pollStatus() {
        if (this.settled || this.state.status !== "pending") {
            return;
        }
        try {
            const res = await this.props.orm.silent.call(
                "pos.payment.method",
                "vnpay_check_status",
                [[this.props.paymentMethodId], this.props.txnRef]
            );
            if (!res) {
                return;
            }
            if (res.state === "paid") {
                this._finish({
                    success: true,
                    state: "paid",
                    message: res.message || "Thanh toán thành công",
                    vnp_transaction_no: res.vnp_transaction_no,
                    vnp_bank_code: res.vnp_bank_code,
                    vnp_response_code: res.vnp_response_code,
                });
            } else if (["failed", "cancelled", "expired"].includes(res.state)) {
                this._finish({
                    success: false,
                    state: res.state,
                    message: res.message || "Giao dịch chưa hoàn tất.",
                });
            }
        } catch (_err) {
            // Transient error: keep waiting until next tick or expiry.
        }
    }

    async onSimulate(success) {
        if (this.state.busy || this.settled) {
            return;
        }
        this.state.busy = true;
        try {
            const res = await this.props.orm.silent.call(
                "pos.payment.method",
                "vnpay_simulate_payment",
                [[this.props.paymentMethodId], this.props.txnRef, success]
            );
            if (res && res.state === "paid") {
                this._finish({
                    success: true,
                    state: "paid",
                    message: res.message || "Giả lập thanh toán thành công (Demo)",
                    vnp_transaction_no: res.vnp_transaction_no,
                    vnp_bank_code: res.vnp_bank_code,
                    vnp_response_code: res.vnp_response_code,
                });
            } else {
                this._finish({
                    success: false,
                    state: (res && res.state) || "failed",
                    message: (res && res.message) || "Giả lập thanh toán thất bại.",
                });
            }
        } catch (err) {
            this.state.busy = false;
            this.state.message = (err && err.message) || "Không thể giả lập giao dịch.";
        }
    }

    async onCancel() {
        if (this.state.busy || this.settled) {
            return;
        }
        this.state.busy = true;
        try {
            await this.props.orm.silent.call(
                "pos.payment.method",
                "vnpay_cancel_payment",
                [[this.props.paymentMethodId], this.props.txnRef]
            );
        } catch (_err) {
            // Close dialog even if cancel RPC fails.
        }
        this._finish({
            success: false,
            state: "cancelled",
            message: "Thu ngân đã hủy giao dịch VNPAY QR.",
        });
    }
}

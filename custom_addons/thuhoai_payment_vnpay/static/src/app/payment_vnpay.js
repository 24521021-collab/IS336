/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { PaymentInterface } from "@point_of_sale/app/payment/payment_interface";
import { VnpayQrDialog } from "@thuhoai_payment_vnpay/app/vnpay_qr_dialog";

export class PaymentVnpay extends PaymentInterface {
    setup() {
        super.setup(...arguments);
        this.activeTxnRef = null;
        this.closeActiveDialog = null;
    }

    _getPosSessionId() {
        if (this.pos.session && this.pos.session.id) {
            return this.pos.session.id;
        }
        const sessionModel = this.pos.data && this.pos.data.models && this.pos.data.models["pos.session"];
        const firstSession = sessionModel && sessionModel.getFirst ? sessionModel.getFirst() : null;
        return (firstSession && firstSession.id) || false;
    }

    _showError(message, title) {
        this.env.services.dialog.add(AlertDialog, {
            title: title || _t("Lỗi VNPAY QR"),
            body: message,
        });
    }

    async send_payment_request(uuid) {
        await super.send_payment_request(uuid);
        const order = this.pos.get_order();
        const line =
            (order && order.get_paymentline_by_uuid && order.get_paymentline_by_uuid(uuid)) ||
            (order && order.get_selected_paymentline && order.get_selected_paymentline());
        if (!line) {
            return false;
        }
        if (line.amount <= 0) {
            this._showError(_t("Số tiền thanh toán VNPAY QR phải lớn hơn 0."));
            line.set_payment_status("retry");
            return false;
        }

        line.set_payment_status("waitingCard");
        let createRes;
        try {
            createRes = await this.env.services.orm.silent.call(
                "pos.payment.method",
                "vnpay_create_payment",
                [
                    [this.payment_method_id.id],
                    {
                        amount: line.amount,
                        order_uid: order.uuid || "",
                        order_name: order.name || "",
                        pos_config_id: this.pos.config ? this.pos.config.id : false,
                        pos_session_id: this._getPosSessionId(),
                    },
                ]
            );
        } catch (err) {
            this._showError(
                (err && err.data && err.data.message) ||
                    (err && err.message) ||
                    _t("Không thể kết nối máy chủ Odoo để tạo mã VNPAY QR.")
            );
            line.set_payment_status("retry");
            return false;
        }

        if (!createRes || createRes.error) {
            this._showError((createRes && createRes.error) || _t("Không thể tạo mã VNPAY QR."));
            line.set_payment_status("retry");
            return false;
        }

        this.activeTxnRef = createRes.txn_ref;

        return new Promise((resolve) => {
            let resolved = false;
            const settle = (result) => {
                if (resolved) {
                    return;
                }
                resolved = true;
                this.activeTxnRef = null;
                this.closeActiveDialog = null;

                if (result && result.success) {
                    line.transaction_id = result.vnp_transaction_no || createRes.txn_ref;
                    line.card_type = result.vnp_bank_code || "VNPAYQR";
                    line.set_receipt_info(
                        `VNPAY QR · Mã GD: ${createRes.txn_ref}` +
                            (result.vnp_transaction_no ? ` · VNP: ${result.vnp_transaction_no}` : "")
                    );
                    line.set_payment_status("done");
                    resolve(true);
                } else {
                    if (result && result.state !== "cancelled" && result.message) {
                        this._showError(result.message);
                    }
                    line.set_payment_status("retry");
                    resolve(false);
                }
            };

            this.closeActiveDialog = this.env.services.dialog.add(VnpayQrDialog, {
                orm: this.env.services.orm,
                paymentMethodId: this.payment_method_id.id,
                txnRef: createRes.txn_ref,
                orderName: order.name || order.uuid || "POS",
                amount: createRes.amount,
                payUrl: createRes.pay_url,
                qrImageUrl: createRes.qr_image_url,
                expireSeconds: createRes.expire_seconds,
                isDemo: Boolean(createRes.is_demo),
                formatCurrency: (val) =>
                    this.env.utils && this.env.utils.formatCurrency
                        ? this.env.utils.formatCurrency(val)
                        : `${Math.round(val).toLocaleString("vi-VN")} ₫`,
                onResult: settle,
            });
        });
    }

    async send_payment_cancel(order, uuid) {
        await super.send_payment_cancel(order, uuid);
        const txnRef = this.activeTxnRef;
        if (this.closeActiveDialog) {
            this.closeActiveDialog();
            this.closeActiveDialog = null;
        }
        if (txnRef) {
            try {
                await this.env.services.orm.silent.call(
                    "pos.payment.method",
                    "vnpay_cancel_payment",
                    [[this.payment_method_id.id], txnRef]
                );
            } catch (_err) {
                // Ignore cancel failure during UI teardown.
            }
            this.activeTxnRef = null;
        }
        const line = order && order.get_paymentline_by_uuid && order.get_paymentline_by_uuid(uuid);
        if (line) {
            line.set_payment_status("retry");
        }
        return true;
    }

    close() {
        if (this.closeActiveDialog) {
            this.closeActiveDialog();
            this.closeActiveDialog = null;
        }
    }
}

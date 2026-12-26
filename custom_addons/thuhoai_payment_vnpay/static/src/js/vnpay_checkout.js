/** @odoo-module **/

import { rpc } from "@web/core/network/rpc";

function formatCountdown(seconds) {
    const safe = Math.max(0, Math.floor(seconds));
    const mins = String(Math.floor(safe / 60)).padStart(2, "0");
    const secs = String(safe % 60).padStart(2, "0");
    return `${mins}:${secs}`;
}

function initVnpayCheckoutPage() {
    const configEl = document.getElementById("vnpay_checkout_config");
    if (!configEl) {
        return;
    }

    const reference = configEl.dataset.reference;
    const accessToken = configEl.dataset.accessToken;
    let remaining = parseInt(configEl.dataset.expireSeconds || "900", 10);

    const countdownEl = document.getElementById("vnpay_countdown");
    const statusTextEl = document.getElementById("vnpay_status_text");

    if (countdownEl) {
        countdownEl.textContent = formatCountdown(remaining);
    }

    const countdownTimer = window.setInterval(() => {
        remaining -= 1;
        if (countdownEl) {
            countdownEl.textContent = formatCountdown(remaining);
        }
        if (remaining <= 0) {
            window.clearInterval(countdownTimer);
            window.clearInterval(pollTimer);
            if (statusTextEl) {
                statusTextEl.textContent = "Mã QR đã hết hạn. Vui lòng tải lại trang để tạo mã mới.";
            }
        }
    }, 1000);

    const pollTimer = window.setInterval(async () => {
        try {
            const res = await rpc("/payment/vnpay/status", {
                reference,
                access_token: accessToken,
            });
            if (res && res.is_final) {
                window.clearInterval(countdownTimer);
                window.clearInterval(pollTimer);
                window.location.href = "/payment/status";
            }
        } catch (_err) {
            // Keep polling quietly on transient network hiccups.
        }
    }, 3000);

    window.addEventListener("beforeunload", () => {
        window.clearInterval(countdownTimer);
        window.clearInterval(pollTimer);
    });
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initVnpayCheckoutPage);
} else {
    initVnpayCheckoutPage();
}

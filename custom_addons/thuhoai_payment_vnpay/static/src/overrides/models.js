/** @odoo-module **/

import { register_payment_method } from "@point_of_sale/app/store/pos_store";
import { PaymentVnpay } from "@thuhoai_payment_vnpay/app/payment_vnpay";

register_payment_method("vnpay_qr", PaymentVnpay);

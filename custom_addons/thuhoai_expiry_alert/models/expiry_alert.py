from datetime import timedelta
from markupsafe import Markup, escape
from odoo import api, fields, models
from odoo.exceptions import UserError


class ThuHoaiExpiryAlert(models.Model):
    _name = "thuhoai.expiry.alert"
    _description = "Cảnh báo hàng cận date"
    _inherit = ["mail.thread"]
    _order = "days_left asc, expiration_date asc, id asc"

    quant_id = fields.Many2one("stock.quant", string="Tồn kho", required=True, ondelete="cascade")
    product_id = fields.Many2one(related="quant_id.product_id", store=True, readonly=True)
    lot_id = fields.Many2one(related="quant_id.lot_id", store=True, readonly=True)
    location_id = fields.Many2one(related="quant_id.location_id", store=True, readonly=True)
    warehouse_id = fields.Many2one("stock.warehouse", string="Kho", compute="_compute_warehouse", store=True)
    warehouse_code = fields.Selection(
        [("KHT", "Kho Tổng"), ("CH1", "Cửa hàng 1"), ("CH2", "Cửa hàng 2"), ("OTHER", "Khác")],
        string="Chi nhánh",
        compute="_compute_warehouse",
        store=True,
    )
    quantity = fields.Float(related="quant_id.quantity", string="Số lượng tồn", readonly=True)
    expiration_date = fields.Datetime(
        related="lot_id.expiration_date",
        string="Ngày hết hạn",
        store=True,
        readonly=True,
    )
    days_left = fields.Integer(string="Số ngày còn lại", compute="_compute_alert_level", store=True)
    alert_level = fields.Selection(
        [
            ("expired", "Đã hết hạn (≤ 0 ngày)"),
            ("critical", "Nguy cấp (1-7 ngày)"),
            ("warning", "Cảnh báo (8-30 ngày)"),
            ("safe", "An toàn (> 30 ngày)"),
        ],
        string="Mức cảnh báo",
        compute="_compute_alert_level",
        store=True,
    )
    is_kht = fields.Boolean(compute="_compute_flags")
    is_branch_promo_eligible = fields.Boolean(compute="_compute_flags")
    is_expired_scrap_eligible = fields.Boolean(compute="_compute_flags")

    @api.depends("location_id")
    def _compute_warehouse(self):
        warehouses = self.env["stock.warehouse"].search([])
        for rec in self:
            wh = False
            loc = rec.location_id
            while loc:
                wh = warehouses.filtered(lambda w: w.lot_stock_id.id == loc.id or w.view_location_id.id == loc.id)[:1]
                if wh:
                    break
                loc = loc.location_id
            rec.warehouse_id = wh
            code = (wh.code or "").upper() if wh else ""
            if code == "WH" or "KHT" in code or "TỔNG" in (wh.name or "").upper():
                rec.warehouse_code = "KHT"
            elif "CH1" in code or "1" in code:
                rec.warehouse_code = "CH1"
            elif "CH2" in code or "2" in code:
                rec.warehouse_code = "CH2"
            else:
                rec.warehouse_code = "OTHER"

    @api.depends("expiration_date")
    def _compute_alert_level(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.expiration_date:
                rec.days_left = 9999
                rec.alert_level = "safe"
                continue
            exp_date = fields.Date.context_today(rec, rec.expiration_date)
            days = (exp_date - today).days
            rec.days_left = days
            if days <= 0:
                rec.alert_level = "expired"
            elif days <= 7:
                rec.alert_level = "critical"
            elif days <= 30:
                rec.alert_level = "warning"
            else:
                rec.alert_level = "safe"

    @api.depends("warehouse_code", "alert_level", "quantity")
    def _compute_flags(self):
        for rec in self:
            rec.is_kht = rec.warehouse_code == "KHT" and rec.alert_level != "expired" and rec.quantity > 0
            rec.is_branch_promo_eligible = (
                rec.warehouse_code in ("CH1", "CH2")
                and rec.alert_level in ("critical", "warning")
                and rec.quantity > 0
            )
            rec.is_expired_scrap_eligible = rec.alert_level == "expired" and rec.quantity > 0

    @api.model
    def action_refresh_expiry_alerts(self):
        alert_model = self.sudo()
        quants = self.env["stock.quant"].sudo().search([
            ("quantity", ">", 0),
            ("lot_id", "!=", False),
            ("lot_id.expiration_date", "!=", False),
            ("location_id.usage", "=", "internal"),
        ])
        existing = {r.quant_id.id: r for r in alert_model.search([])}
        seen_ids = set()

        for q in quants:
            seen_ids.add(q.id)
            if q.id in existing:
                existing[q.id]._compute_warehouse()
                existing[q.id]._compute_alert_level()
            else:
                alert_model.create({"quant_id": q.id})

        stale = [r for q_id, r in existing.items() if q_id not in seen_ids]
        if stale:
            alert_model.browse([r.id for r in stale]).unlink()

        alert_model._notify_warehouse_managers()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Cảnh báo cận date",
                "message": "Đã cập nhật hạn dùng và gửi nhắc việc cho các kho có lô cảnh báo.",
                "sticky": False,
            },
        }

    def _notify_warehouse_managers(self):
        manager_map = {
            "KHT": ["nguyenvana@example.com", "levanc@example.com"],
            "CH1": ["ngothif@example.com"],
            "CH2": ["tranvank@example.com"],
        }
        alerts = self.sudo().search([("alert_level", "in", ("expired", "critical", "warning")), ("quantity", ">", 0)])
        for code, emails in manager_map.items():
            wh_alerts = alerts.filtered(lambda a: a.warehouse_code == code)
            if not wh_alerts:
                continue
            users = self.env["res.users"].sudo().search([("login", "in", emails)])
            partners = users.mapped("partner_id")
            if not partners:
                continue
            lines = [
                Markup("- %s (Lô %s): còn %s ngày, SL %s")
                % (escape(a.product_id.display_name), escape(a.lot_id.name), a.days_left, a.quantity)
                for a in wh_alerts[:20]
            ]
            body = Markup("<p><b>Cảnh báo cận date kho %s</b> (%s lô):</p>%s") % (
                escape(code),
                len(wh_alerts),
                Markup("<br/>").join(lines),
            )
            self.env["mail.thread"].sudo().message_notify(
                partner_ids=partners.ids,
                subject=f"[Cảnh báo cận date] Kho {code}",
                body=body,
            )

    def action_open_transfer_wizard(self):
        self.ensure_one()
        if self.warehouse_code != "KHT":
            raise UserError("Chỉ hàng tại Kho Tổng (KHT) mới được điều chuyển về chi nhánh.")
        return {
            "name": "Điều chuyển về cửa hàng xả hàng",
            "type": "ir.actions.act_window",
            "res_model": "thuhoai.expiry.transfer.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_alert_id": self.id,
                "default_source_location_id": self.location_id.id,
                "default_product_id": self.product_id.id,
                "default_lot_id": self.lot_id.id,
                "default_max_qty": self.quantity,
                "default_quantity": min(self.quantity, 1.0),
            },
        }

    def action_create_pos_clearance_promo(self):
        self.ensure_one()
        if self.warehouse_code not in ("CH1", "CH2"):
            raise UserError("Chỉ áp dụng tạo khuyến mãi POS cho CH1 hoặc CH2.")
        discount = 50.0 if self.alert_level == "critical" else 30.0
        pricelist_name = f"Xả hàng {self.warehouse_code} -{int(discount)}% ({self.lot_id.name})"
        pricelist = self.env["product.pricelist"].create({
            "name": pricelist_name,
            "item_ids": [(0, 0, {
                "applied_on": "0_product_variant",
                "product_id": self.product_id.id,
                "compute_price": "formula",
                "price_discount": discount,
                "date_end": fields.Datetime.now() + timedelta(days=max(self.days_left, 1)),
            })],
        })
        pos_configs = self.env["pos.config"].search([])
        target_pos = pos_configs.filtered(
            lambda p: self.warehouse_id and p.picking_type_id.warehouse_id == self.warehouse_id
        )
        if target_pos:
            target_pos.write({"use_pricelist": True, "available_pricelist_ids": [(4, pricelist.id)]})
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Đã tạo khuyến mãi POS",
                "message": f"Tạo bảng giá giảm {int(discount)}% cho {self.product_id.display_name} tại {self.warehouse_code}.",
                "sticky": False,
            },
        }

    def action_scrap_expired_lot(self):
        self.ensure_one()
        if self.alert_level != "expired":
            raise UserError("Chỉ xuất hủy lô đã hết hạn (≤ 0 ngày).")
        scrap = self.env["stock.scrap"].create({
            "product_id": self.product_id.id,
            "lot_id": self.lot_id.id,
            "location_id": self.location_id.id,
            "scrap_qty": self.quantity,
        })
        scrap.action_validate()
        self.action_refresh_expiry_alerts()
        return True
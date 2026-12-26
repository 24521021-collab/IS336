from odoo import fields, models
from odoo.exceptions import UserError


class ThuHoaiExpiryTransferWizard(models.TransientModel):
    _name = "thuhoai.expiry.transfer.wizard"
    _description = "Wizard điều chuyển hàng cận date từ KHT"

    alert_id = fields.Many2one("thuhoai.expiry.alert", required=True)
    source_location_id = fields.Many2one("stock.location", required=True, readonly=True)
    product_id = fields.Many2one("product.product", required=True, readonly=True)
    lot_id = fields.Many2one("stock.lot", required=True, readonly=True)
    target_branch = fields.Selection(
        [("CH1", "Cửa hàng 1 (CH1)"), ("CH2", "Cửa hàng 2 (CH2)")],
        string="Chuyển về chi nhánh",
        required=True,
        default="CH1",
    )
    max_qty = fields.Float(readonly=True)
    quantity = fields.Float(string="Số lượng chuyển", required=True)

    def action_confirm_transfer(self):
        self.ensure_one()
        if self.quantity <= 0 or self.quantity > self.max_qty:
            raise UserError("Số lượng chuyển phải lớn hơn 0 và không vượt quá tồn kho hiện tại.")

        warehouses = self.env["stock.warehouse"].search([])
        dest_wh = warehouses.filtered(lambda w: self.target_branch in (w.code or "").upper())[:1]
        if not dest_wh:
            raise UserError(f"Không tìm thấy kho đích {self.target_branch}.")

        picking_type = self.alert_id.warehouse_id.int_type_id or self.env["stock.picking.type"].search([
            ("code", "=", "internal"),
            ("warehouse_id", "=", self.alert_id.warehouse_id.id),
        ], limit=1)
        if not picking_type:
            raise UserError("Không tìm thấy loại phiếu chuyển kho nội bộ cho Kho Tổng.")

        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": self.source_location_id.id,
            "location_dest_id": dest_wh.lot_stock_id.id,
            "origin": f"XẢ HÀNG {self.lot_id.name}",
            "move_ids": [(0, 0, {
                "name": self.product_id.display_name,
                "product_id": self.product_id.id,
                "product_uom": self.product_id.uom_id.id,
                "product_uom_qty": self.quantity,
                "location_id": self.source_location_id.id,
                "location_dest_id": dest_wh.lot_stock_id.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        if picking.move_line_ids:
            primary_line = picking.move_line_ids[0]
            if len(picking.move_line_ids) > 1:
                picking.move_line_ids[1:].unlink()
            primary_line.write({"lot_id": self.lot_id.id, "quantity": self.quantity})
        elif picking.move_ids:
            move = picking.move_ids[0]
            self.env["stock.move.line"].create({
                "picking_id": picking.id,
                "move_id": move.id,
                "product_id": self.product_id.id,
                "product_uom_id": self.product_id.uom_id.id,
                "location_id": self.source_location_id.id,
                "location_dest_id": dest_wh.lot_stock_id.id,
                "lot_id": self.lot_id.id,
                "quantity": self.quantity,
            })

        return {
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "res_id": picking.id,
            "view_mode": "form",
        }
# Part of cafe_qc. License LGPL-3.
from odoo.tests.common import tagged

from .common import QCTestCommon


@tagged('post_install', '-at_install')
class TestQCPurchase(QCTestCommon):
    def setUp(self):
        super().setUp()
        self.env['qc.point'].create({
            'name': 'QC Test Purchase', 'operation_type': 'purchase', 'frequency': 'mandatory',
            'product_ids': [(6, 0, [self.product.id])], 'spec_id': self.spec.id,
            'sampling_plan_id': self.plan.id, 'team_id': self.team.id,
        })
        self.vendor = self.env['res.partner'].create({'name': 'QC Test Vendor'})

    def _set_picking_done(self, picking, lot, qty):
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = qty
            if move.has_tracking in ('lot', 'serial'):
                move.move_line_ids.write({'lot_id': lot.id})
        picking.button_validate()

    def test_three_step_receipt_triggers_inspection_at_qc(self):
        lot = self._make_lot(self.product, 'PO-LOT-1')
        po = self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_qty': 100.0,
                                   'price_unit': 1.0, 'name': self.product.name})],
        })
        po.button_confirm()
        incoming = po.picking_ids.filtered(lambda p: p.picking_type_id.code == 'incoming')
        self.assertTrue(incoming)
        self._set_picking_done(incoming, lot, 100.0)

        # The push rule from Input to Quality Control produces an internal transfer
        qc_picking = self.env['stock.picking'].search([
            ('location_dest_id', '=', self.qc_loc.id),
            ('company_id', '=', self.company.id),
            ('state', 'not in', ('done', 'cancel')),
        ], limit=1)
        self.assertTrue(qc_picking, 'Receipt should reach Quality Control')
        self._set_picking_done(qc_picking, lot, 100.0)

        in_qc = self.env['stock.quant']._get_available_quantity(self.product, self.qc_loc, lot_id=lot)
        self.assertEqual(in_qc, 100.0)

        inspection = self._get_inspection(self.product, lot)
        self.assertTrue(inspection, 'Receipt into QC must generate an inspection')
        self.assertEqual(inspection.source_type, 'purchase')
        self.assertEqual(inspection.partner_id, self.vendor)
        self.assertEqual(inspection.inspection_qty, 100.0)

        # No automatic release to Stock was created
        in_stock = self.env['stock.quant']._get_available_quantity(self.product, self.stock_loc, lot_id=lot)
        self.assertEqual(in_stock, 0.0)

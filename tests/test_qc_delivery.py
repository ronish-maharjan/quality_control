# Part of cafe_qc. License LGPL-3.
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import QCTestCommon


@tagged('post_install', '-at_install')
class TestQCDelivery(QCTestCommon):
    def setUp(self):
        super().setUp()
        self.env['qc.point'].create({
            'name': 'QC Test Delivery', 'operation_type': 'delivery', 'frequency': 'mandatory',
            'product_ids': [(6, 0, [self.product.id])], 'spec_id': self.spec.id,
            'sampling_plan_id': self.plan.id, 'team_id': self.team.id,
        })
        self.customer = self.env['res.partner'].create({'name': 'QC Test Customer'})

    def _seed_approved_stock(self, qty):
        lot = self._make_lot(self.product, 'SO-LOT-1')
        self._finish_into_qc(self.product, lot, qty)
        inspection = self._get_inspection(self.product, lot)
        inspection.action_generate_samples()
        self._enter_results(inspection)
        inspection.action_submit()
        inspection.with_user(self.manager).action_approve()
        return lot

    def test_delivery_blocked_until_approved(self):
        lot = self._seed_approved_stock(200.0)
        so = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 200.0,
                                   'price_unit': 5.0, 'name': self.product.name})],
        })
        so.action_confirm()
        pickings = so.picking_ids
        self.assertTrue(pickings)
        pick = pickings.filtered(lambda p: p.picking_type_id.code == 'internal')
        self.assertTrue(pick, 'Two-step delivery should create an internal pick transfer')

        pick.action_assign()
        for move in pick.move_ids:
            move.quantity = 200.0
            if move.has_tracking in ('lot', 'serial'):
                move.move_line_ids.write({'lot_id': lot.id})
        pick.button_validate()

        in_output = self.env['stock.quant'].search([
            ('product_id', '=', self.product.id), ('location_id', '=', self.output_loc.id),
            ('lot_id', '=', lot.id),
        ]).quantity
        self.assertEqual(in_output, 200.0)

        outgoing_inspection = self.env['qc.inspection'].search([
            ('product_id', '=', self.product.id), ('source_type', '=', 'delivery'),
        ], limit=1)
        self.assertTrue(outgoing_inspection, 'Goods staged in Output must generate an inspection')

        ship = self.env['stock.picking'].search([
            ('picking_type_id', '=', self.warehouse.out_type_id.id),
            ('state', 'not in', ('done', 'cancel')),
        ], limit=1)
        self.assertTrue(ship, 'Pick completion should create the outgoing shipment')
        ship.action_assign()
        for move in ship.move_ids:
            move.quantity = 200.0
            move.move_line_ids.write({'lot_id': lot.id})
        # Shipment must be blocked while the outgoing inspection is not approved
        with self.assertRaises(UserError):
            ship.button_validate()

        # Approve the outgoing inspection then ship successfully
        outgoing_inspection.action_start()
        outgoing_inspection.action_generate_samples()
        self._enter_results(outgoing_inspection)
        outgoing_inspection.action_submit()
        outgoing_inspection.with_user(self.manager).action_approve()

        ship.button_validate()
        self.assertEqual(ship.state, 'done')

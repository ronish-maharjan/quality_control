# Part of cafe_qc. License LGPL-3.
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import QCTestCommon


@tagged('post_install', '-at_install')
class TestQCInventory(QCTestCommon):
    def _approved_inspection(self, lot_name, minor_defect=True):
        lot = self._make_lot(self.product, lot_name)
        self._finish_into_qc(self.product, lot, 480.0)
        inspection = self._get_inspection(self.product, lot)
        inspection.action_generate_samples()
        self._enter_results(inspection, one_failed_index=1 if minor_defect else None,
                            failed_option=self.opt_weak)
        inspection.action_submit()
        inspection.with_user(self.manager).action_approve()
        return inspection, lot

    def test_release_moves_goods_to_stock(self):
        inspection, lot = self._approved_inspection('INV-LOT-1')
        in_qc = self.env['stock.quant']._get_available_quantity(self.product, self.qc_loc, lot_id=lot)
        in_stock = self.env['stock.quant']._get_available_quantity(self.product, self.stock_loc, lot_id=lot)
        self.assertEqual(in_qc, 0.0)
        self.assertEqual(in_stock, 480.0)

    def test_reject_moves_goods_to_quarantine(self):
        lot = self._make_lot(self.product, 'INV-LOT-2')
        self._finish_into_qc(self.product, lot, 250.0)
        inspection = self._get_inspection(self.product, lot)
        inspection.action_generate_samples()
        self._enter_results(inspection, one_failed_index=1, failed_option=self.opt_bad)
        inspection.action_submit()
        inspection.with_user(self.manager).action_reject()
        self.assertEqual(inspection.state, 'rejected')
        in_q = self.env['stock.quant']._get_available_quantity(self.product, self.quarantine_loc, lot_id=lot)
        self.assertEqual(in_q, 250.0)
        self.assertTrue(inspection.alert_ids)

    def test_manual_move_out_of_qc_is_blocked(self):
        lot = self._make_lot(self.product, 'INV-LOT-3')
        self._finish_into_qc(self.product, lot, 100.0)
        move = self.env['stock.move'].create({
            'reference': 'illegal release',
            'product_id': self.product.id, 'product_uom_qty': 100.0, 'uom_id': self.product.uom_id.id,
            'location_id': self.qc_loc.id, 'location_dest_id': self.stock_loc.id,
            'warehouse_id': self.warehouse.id, 'company_id': self.company.id,
            'picking_type_id': self.warehouse.int_type_id.id,
        })
        move.quantity = 100.0
        move.move_line_ids.write({'lot_id': lot.id})
        move.picked = True
        with self.assertRaises(UserError):
            move._action_done()

    def test_manual_move_out_of_quarantine_is_blocked(self):
        lot = self._make_lot(self.product, 'INV-LOT-4')
        # Put stock physically in quarantine via an authorised rejected inspection
        self._finish_into_qc(self.product, lot, 60.0)
        inspection = self._get_inspection(self.product, lot)
        inspection.action_generate_samples()
        self._enter_results(inspection, one_failed_index=1, failed_option=self.opt_bad)
        inspection.action_submit()
        inspection.with_user(self.manager).action_reject()
        move = self.env['stock.move'].create({
            'reference': 'illegal quarantine release',
            'product_id': self.product.id, 'product_uom_qty': 60.0, 'uom_id': self.product.uom_id.id,
            'location_id': self.quarantine_loc.id, 'location_dest_id': self.stock_loc.id,
            'warehouse_id': self.warehouse.id, 'company_id': self.company.id,
            'picking_type_id': self.warehouse.int_type_id.id,
        })
        move.quantity = 60.0
        move.move_line_ids.write({'lot_id': lot.id})
        move.picked = True
        with self.assertRaises(UserError):
            move._action_done()

    def test_idempotent_inspection_creation(self):
        lot = self._make_lot(self.product, 'INV-LOT-5')
        self._finish_into_qc(self.product, lot, 10.0)
        first = self._get_inspection(self.product, lot)
        point = self.env['qc.point'].find_for_operation(self.product, 'manufacturing')
        again = self.env['qc.inspection']._create_from_event(point, first.source_key, {
            'company_id': self.company.id, 'warehouse_id': self.warehouse.id,
            'source_type': 'manufacturing', 'product_id': self.product.id, 'lot_id': lot.id,
            'uom_id': self.product.uom_id.id, 'inspection_qty': 10.0,
        })
        self.assertEqual(again, first)
        count = self.env['qc.inspection'].search_count([
            ('product_id', '=', self.product.id), ('lot_id', '=', lot.id),
        ])
        self.assertEqual(count, 1)

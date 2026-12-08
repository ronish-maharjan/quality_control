# Part of cafe_qc. License LGPL-3.
from odoo.tests.common import tagged

from .common import QCTestCommon


@tagged('post_install', '-at_install')
class TestQCManufacturing(QCTestCommon):
    def test_finished_goods_are_routed_to_qc_hold(self):
        component = self._make_product('QC Test Flour', tracking=False)
        self.env['stock.quant'].sudo()._update_available_quantity(component, self.stock_loc, 1000.0)
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': self.product.product_tmpl_id.id,
            'product_qty': 1.0,
            'bom_line_ids': [(0, 0, {'product_id': component.id, 'product_qty': 1.0})],
        })
        lot = self._make_lot(self.product, 'MO-LOT-1')
        mo = self.env['mrp.production'].create({
            'product_id': self.product.id, 'product_qty': 480.0, 'bom_id': bom.id,
        })
        mo.action_confirm()
        self.assertEqual(mo.move_finished_ids.location_dest_id, self.qc_loc,
                         'Finished goods must be routed to QC Hold before Stock')
        mo.qty_producing = 480.0
        mo.lot_producing_ids = [(6, 0, [lot.id])]
        mo.button_mark_done()
        self.assertEqual(mo.state, 'done')

        inspection = self._get_inspection(self.product, lot)
        self.assertTrue(inspection, 'Manufacturing output must generate an inspection')
        self.assertEqual(inspection.source_type, 'manufacturing')
        self.assertEqual(inspection.production_id, mo)
        self.assertEqual(inspection.inspection_qty, 480.0)

        # Goods are in QC Hold, not Stock
        in_qc = self.env['stock.quant']._get_available_quantity(self.product, self.qc_loc, lot_id=lot)
        in_stock = self.env['stock.quant']._get_available_quantity(self.product, self.stock_loc, lot_id=lot)
        self.assertEqual(in_qc, 480.0)
        self.assertEqual(in_stock, 0.0)

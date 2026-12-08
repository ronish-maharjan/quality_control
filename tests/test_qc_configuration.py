# Part of cafe_qc. License LGPL-3.
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import QCTestCommon


@tagged('post_install', '-at_install')
class TestQCConfiguration(QCTestCommon):
    def test_qcp_exact_product_match(self):
        point = self.env['qc.point'].find_for_operation(self.product, 'manufacturing')
        self.assertEqual(point, self.point)

    def test_qcp_category_fallback(self):
        self.point.product_ids = [(5, 0, 0)]
        self.point.product_category_ids = [(6, 0, [self.categ.id])]
        point = self.env['qc.point'].find_for_operation(self.product, 'manufacturing')
        self.assertEqual(point, self.point)

    def test_qcp_conflict_raises(self):
        self.env['qc.point'].create({
            'name': 'Duplicate Manufacturing', 'operation_type': 'manufacturing',
            'product_ids': [(6, 0, [self.product.id])], 'spec_id': self.spec.id,
            'sampling_plan_id': self.plan.id,
        })
        with self.assertRaises(UserError):
            self.env['qc.point'].find_for_operation(self.product, 'manufacturing')

    def test_approved_spec_is_frozen(self):
        with self.assertRaises(UserError):
            self.spec.write({'name': 'Changed'})
        with self.assertRaises(UserError):
            self.spec.line_ids[0].write({'max_value': 999.0})

    def test_new_version_does_not_change_history(self):
        inspection = self._begin_inspection()
        self.assertEqual(inspection.specification_version, '1.0')
        new_spec = self.spec.action_new_version()
        new_spec = self.env['qc.spec'].browse(new_spec['res_id'])
        self.assertEqual(new_spec.version, '1.0.next')
        self.assertEqual(len(new_spec.line_ids), len(self.spec.line_ids))
        # Historical inspection still points at the original frozen spec
        self.assertEqual(inspection.spec_id, self.spec)

    def test_sampling_plan_calculations(self):
        plan = self.env['qc.sampling.plan'].create({
            'name': 'Pct plan', 'size_method': 'percentage', 'percentage': 10.0, 'minimum_sample_qty': 1,
        })
        self.assertEqual(plan.compute_sample_qty(480), 48)
        fixed = self.env['qc.sampling.plan'].create({
            'name': 'Capped fixed', 'size_method': 'fixed', 'fixed_sample_qty': 50, 'maximum_sample_qty': 8,
        })
        self.assertEqual(fixed.compute_sample_qty(480), 8)

    def _begin_inspection(self):
        lot = self._make_lot(self.product, 'CFG-LOT-1')
        self._finish_into_qc(self.product, lot, 480.0)
        return self._get_inspection(self.product, lot)

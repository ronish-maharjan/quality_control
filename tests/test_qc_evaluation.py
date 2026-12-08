# Part of cafe_qc. License LGPL-3.
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import QCTestCommon


@tagged('post_install', '-at_install')
class TestQCEvaluation(QCTestCommon):
    def _new_inspection(self, lot_name):
        lot = self._make_lot(self.product, lot_name)
        self._finish_into_qc(self.product, lot, 480.0)
        inspection = self._get_inspection(self.product, lot)
        self.assertTrue(inspection, 'Inspection should be created when goods enter QC Hold')
        return inspection

    def test_samples_generated_once(self):
        inspection = self._new_inspection('EVAL-LOT-1')
        self.assertEqual(inspection.planned_sample_qty, 8)
        inspection.action_start()
        inspection.action_generate_samples()
        self.assertEqual(len(inspection.sample_ids), 8)
        self.assertEqual(len(inspection.sample_ids[0].result_ids), 3)
        with self.assertRaises(UserError):
            inspection.action_generate_samples()

    def test_measurement_evaluation_pass_fail(self):
        inspection = self._new_inspection('EVAL-LOT-2')
        inspection.action_generate_samples()
        sample = inspection.sample_ids[0]
        weight = sample.result_ids.filtered(lambda r: r.test_id == self.test_weight)
        weight.numeric_value = 50.0
        self.assertEqual(weight.result, 'pass')
        weight.numeric_value = 40.0
        self.assertEqual(weight.result, 'fail')
        self.assertEqual(weight.failure_severity, 'major')

    def test_selection_severity_mapping(self):
        inspection = self._new_inspection('EVAL-LOT-3')
        inspection.action_generate_samples()
        sample = inspection.sample_ids[0]
        smell = sample.result_ids.filtered(lambda r: r.test_id == self.test_smell)
        smell.selected_option_id = self.opt_good
        self.assertEqual(smell.result, 'pass')
        smell.selected_option_id = self.opt_weak
        self.assertEqual(smell.result, 'fail')
        self.assertEqual(smell.failure_severity, 'minor')
        smell.selected_option_id = self.opt_bad
        self.assertEqual(smell.failure_severity, 'major')

    def test_one_minor_defect_is_accepted(self):
        inspection = self._new_inspection('EVAL-LOT-4')
        inspection.action_generate_samples()
        self._enter_results(inspection, one_failed_index=3, failed_option=self.opt_weak)
        self.assertEqual(inspection.evaluation_result, 'pass')
        inspection.action_submit()
        inspection.with_user(self.manager).action_approve()
        self.assertEqual(inspection.state, 'approved')

    def test_major_defect_blocks_approval(self):
        inspection = self._new_inspection('EVAL-LOT-5')
        inspection.action_generate_samples()
        self._enter_results(inspection, one_failed_index=2, failed_option=self.opt_bad)
        self.assertEqual(inspection.evaluation_result, 'fail')
        inspection.action_submit()
        with self.assertRaises(UserError):
            inspection.with_user(self.manager).action_approve()
        self.assertEqual(inspection.state, 'submitted')

    def test_submission_requires_all_results(self):
        inspection = self._new_inspection('EVAL-LOT-6')
        inspection.action_generate_samples()
        with self.assertRaises(UserError):
            inspection.action_submit()

    def test_manager_only_can_approve(self):
        inspection = self._new_inspection('EVAL-LOT-7')
        inspection.action_generate_samples()
        self._enter_results(inspection)
        inspection.action_submit()
        # Non-manager user
        user = self.env['res.users'].create({
            'name': 'QC Inspector', 'login': 'qc_inspector_eval',
            'group_ids': [(6, 0, [self.env.ref('cafe_qc.group_qc_inspector').id])],
        })
        with self.assertRaises(UserError):
            inspection.with_user(user).action_approve()

    def test_historical_results_are_protected(self):
        inspection = self._new_inspection('EVAL-LOT-8')
        inspection.action_generate_samples()
        self._enter_results(inspection)
        inspection.action_submit()
        inspection.with_user(self.manager).action_approve()
        result = inspection.sample_ids[0].result_ids[0]
        with self.assertRaises(UserError):
            result.numeric_value = 999.0

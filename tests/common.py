# Part of cafe_qc. License LGPL-3.
"""Shared test scaffolding: builds a minimal, self-contained QC configuration."""

from odoo.tests.common import TransactionCase


class QCTestCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.warehouse = cls.env.ref('stock.warehouse0')
        cls.warehouse.action_configure_qc()
        cls.qc_loc = cls.warehouse.wh_qc_stock_loc_id
        cls.quarantine_loc = cls.warehouse.qc_quarantine_loc_id
        cls.stock_loc = cls.warehouse.lot_stock_id
        cls.output_loc = cls.warehouse.wh_output_stock_loc_id
        cls.input_loc = cls.warehouse.wh_input_stock_loc_id

        # Manager user to authorise dispositions
        cls.manager = cls.env.ref('base.user_admin')
        cls.manager.write({'group_ids': [(4, cls.env.ref('cafe_qc.group_qc_manager').id)]})

        cls.categ = cls.env['product.category'].create({'name': 'QC Test Category'})
        cls.product = cls._make_product('QC Test Bread')

        # Tests
        cls.test_weight = cls.env['qc.test'].create({
            'name': 'Weight', 'code': 'T-WGT', 'result_type': 'measurement',
            'uom_id': cls.env.ref('uom.product_uom_gram').id, 'decimal_places': 2,
        })
        cls.test_smell = cls.env['qc.test'].create({
            'name': 'Smell', 'code': 'T-SML', 'result_type': 'selection',
        })
        cls.opt_good = cls.env['qc.test.option'].create({'test_id': cls.test_smell.id, 'name': 'Good', 'sequence': 1})
        cls.opt_weak = cls.env['qc.test.option'].create({'test_id': cls.test_smell.id, 'name': 'Weak', 'sequence': 2})
        cls.opt_bad = cls.env['qc.test.option'].create({'test_id': cls.test_smell.id, 'name': 'Bad', 'sequence': 3})
        cls.test_pkg = cls.env['qc.test'].create({
            'name': 'Packaging', 'code': 'T-PKG', 'result_type': 'pass_fail',
        })

        # Specification
        cls.spec = cls.env['qc.spec'].create({
            'name': 'QC Test Bread Spec', 'version': '1.0', 'product_tmpl_id': cls.product.product_tmpl_id.id,
        })
        line_weight = cls.env['qc.spec.line'].create({
            'spec_id': cls.spec.id, 'test_id': cls.test_weight.id, 'min_value': 45.0, 'max_value': 55.0,
            'failure_severity': 'major',
        })
        line_smell = cls.env['qc.spec.line'].create({
            'spec_id': cls.spec.id, 'test_id': cls.test_smell.id, 'failure_severity': 'major',
        })
        cls.env['qc.spec.option.map'].create({'spec_line_id': line_smell.id, 'option_id': cls.opt_good.id, 'accepted': True})
        cls.env['qc.spec.option.map'].create({'spec_line_id': line_smell.id, 'option_id': cls.opt_weak.id, 'accepted': False, 'failure_severity': 'minor'})
        cls.env['qc.spec.option.map'].create({'spec_line_id': line_smell.id, 'option_id': cls.opt_bad.id, 'accepted': False, 'failure_severity': 'major'})
        cls.env['qc.spec.line'].create({
            'spec_id': cls.spec.id, 'test_id': cls.test_pkg.id, 'failure_severity': 'critical',
        })
        cls.spec.action_approve()

        # Sampling plan: 8 samples, 0 critical / 0 major / 1 minor allowed
        cls.plan = cls.env['qc.sampling.plan'].create({
            'name': 'QC Test Plan', 'size_method': 'fixed', 'fixed_sample_qty': 8, 'minimum_sample_qty': 1,
        })
        for severity, allowed in (('critical', 0), ('major', 0), ('minor', 1)):
            cls.env['qc.sampling.acceptance.rule'].create({
                'plan_id': cls.plan.id, 'severity': severity, 'max_failed_sample_units': allowed,
            })

        cls.team = cls.env['qc.team'].create({'name': 'QC Test Team', 'manager_id': cls.manager.id})
        cls.point = cls.env['qc.point'].create({
            'name': 'QC Test Manufacturing', 'operation_type': 'manufacturing', 'frequency': 'mandatory',
            'product_ids': [(6, 0, [cls.product.id])], 'spec_id': cls.spec.id,
            'sampling_plan_id': cls.plan.id, 'team_id': cls.team.id,
        })

    @classmethod
    def _make_product(cls, name, tracking='lot'):
        return cls.env['product.product'].create({
            'name': name, 'type': 'consu', 'is_storable': True, 'tracking': tracking,
            'categ_id': cls.categ.id, 'uom_id': cls.env.ref('uom.product_uom_unit').id,
        })

    @classmethod
    def _make_lot(cls, product, name):
        return cls.env['stock.lot'].create({'name': name, 'product_id': product.id, 'company_id': cls.company.id})

    def _finish_into_qc(self, product, lot, qty):
        """Simulate a finished-goods move arriving in QC Hold (as MRP would)."""
        move = self.env['stock.move'].create({
            'reference': 'test finish',
            'product_id': product.id,
            'product_uom_qty': qty,
            'uom_id': product.uom_id.id,
            'location_id': product.property_stock_production.id,
            'location_dest_id': self.qc_loc.id,
            'warehouse_id': self.warehouse.id,
            'company_id': self.company.id,
            'picking_type_id': self.warehouse.int_type_id.id,
        })
        move.quantity = qty
        move.move_line_ids.write({'lot_id': lot.id})
        move.picked = True
        move._action_done()
        return move

    def _get_inspection(self, product, lot):
        return self.env['qc.inspection'].search([
            ('product_id', '=', product.id), ('lot_id', '=', lot.id),
        ], limit=1, order='id desc')

    def _enter_results(self, inspection, one_failed_index=None, failed_option=None, failed_weight=40.0):
        """Fill all sample results (all pass unless one_failed_index targets a sample)."""
        for idx, sample in enumerate(inspection.sample_ids, start=1):
            by_code = {r.test_id.code: r for r in sample.result_ids}
            weight = 50.0
            smell_option = self.opt_good
            if one_failed_index and idx == one_failed_index:
                if failed_option is not None:
                    smell_option = failed_option
                else:
                    weight = failed_weight
            by_code['T-WGT'].numeric_value = weight
            by_code['T-SML'].selected_option_id = smell_option.id
            by_code['T-PKG'].boolean_value = 'pass'
            sample.action_mark_done()
        return inspection

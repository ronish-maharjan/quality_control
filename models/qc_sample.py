# Part of cafe_qc. License LGPL-3.
"""Physical samples and their individual test results."""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare
from odoo.tools.translate import _

SEVERITY_ORDER = {'minor': 1, 'major': 2, 'critical': 3}
FINAL_STATES = ('approved', 'rejected', 'cancelled', 'on_hold')


class QCSampleResult(models.Model):
    _name = 'qc.sample.result'
    _description = 'Result of one test on one physical sample'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    sample_id = fields.Many2one('qc.sample', required=True, ondelete='cascade')
    inspection_id = fields.Many2one('qc.inspection', related='sample_id.inspection_id', store=True, readonly=True)
    specification_line_id = fields.Many2one('qc.spec.line', string='Frozen Specification Line', required=True,
                                            ondelete='restrict')
    test_id = fields.Many2one('qc.test', related='specification_line_id.test_id', store=True, readonly=True)
    result_type = fields.Selection(related='test_id.result_type', store=True, readonly=True)
    uom_id = fields.Many2one('uom.uom', related='specification_line_id.uom_id', store=True, readonly=True)
    is_required = fields.Boolean(related='specification_line_id.required', store=True, readonly=True)
    lab_required = fields.Boolean(related='specification_line_id.lab_required', store=True, readonly=True)

    min_value = fields.Float(related='specification_line_id.min_value', store=True, readonly=True, digits=(16, 6))
    max_value = fields.Float(related='specification_line_id.max_value', store=True, readonly=True, digits=(16, 6))
    decimal_places = fields.Integer(related='test_id.decimal_places', store=True, readonly=True)

    numeric_value = fields.Float(string='Measured Value', digits=(16, 6))
    is_filled = fields.Boolean(string='Value Entered', default=False, copy=False,
                               help='Set automatically when the inspector records a value.')
    boolean_value = fields.Selection([('pass', 'Pass'), ('fail', 'Fail')], string='Pass / Fail Value')
    selected_option_id = fields.Many2one('qc.test.option', string='Selected Option',
                                         domain="[('test_id','=',test_id)]")
    text_value = fields.Char(string='Text / Observation')
    result = fields.Selection([('pass', 'Pass'), ('fail', 'Fail')], compute='_compute_result', store=True)
    failure_severity = fields.Selection([('minor', 'Minor'), ('major', 'Major'), ('critical', 'Critical')],
                                        compute='_compute_result', store=True)
    tested_by = fields.Many2one('res.users', readonly=True)
    tested_at = fields.Datetime(readonly=True)
    attachment_ids = fields.Many2many('ir.attachment', 'qc_result_attachment_rel', 'result_id', 'attachment_id',
                                      string='Evidence / Lab Report')

    @api.depends('result_type', 'numeric_value', 'is_filled', 'boolean_value', 'selected_option_id',
                 'min_value', 'max_value', 'decimal_places',
                 'specification_line_id.option_map_ids.accepted',
                 'specification_line_id.option_map_ids.failure_severity',
                 'specification_line_id.failure_severity')
    def _compute_result(self):
        for rec in self:
            result, severity = False, False
            if rec.result_type == 'measurement' and rec.is_filled:
                precision = max(0, min(6, rec.decimal_places or 2))
                low = float_compare(rec.numeric_value, rec.min_value, precision_digits=precision)
                high = float_compare(rec.numeric_value, rec.max_value, precision_digits=precision)
                if low >= 0 and high <= 0:
                    result = 'pass'
                else:
                    result, severity = 'fail', rec.specification_line_id.failure_severity or 'major'
            elif rec.result_type == 'pass_fail' and rec.boolean_value:
                if rec.boolean_value == 'pass':
                    result = 'pass'
                else:
                    result, severity = 'fail', rec.specification_line_id.failure_severity or 'major'
            elif rec.result_type == 'selection' and rec.selected_option_id:
                mapping = rec.specification_line_id.option_map_ids.filtered(
                    lambda m: m.option_id == rec.selected_option_id)
                if mapping:
                    if mapping.accepted:
                        result = 'pass'
                    else:
                        result = 'fail'
                        severity = mapping.failure_severity or rec.specification_line_id.failure_severity or 'minor'
            rec.result = result
            rec.failure_severity = severity

    def write(self, vals):
        if any(rec.inspection_id.state in FINAL_STATES for rec in self) and not self.env.context.get('qc_system'):
            raise UserError(_('Historical test results of a finalised inspection cannot be modified.'))
        if any(k in vals for k in ('numeric_value', 'boolean_value', 'selected_option_id', 'text_value')):
            vals['is_filled'] = True
            vals['tested_by'] = self.env.user.id
            vals['tested_at'] = fields.Datetime.now()
        return super().write(vals)


class QCSample(models.Model):
    _name = 'qc.sample'
    _description = 'Physical QC Sample Unit'
    _order = 'inspection_id desc, retest_no, id'
    _inherit = ['mail.thread']

    name = fields.Char(required=True, copy=False,
                       default=lambda self: self.env['ir.sequence'].next_by_code('qc.sample'))
    inspection_id = fields.Many2one('qc.inspection', required=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', related='inspection_id.company_id', store=True, readonly=True)
    product_id = fields.Many2one('product.product', related='inspection_id.product_id', store=True, readonly=True)
    lot_id = fields.Many2one('stock.lot', related='inspection_id.lot_id', store=True, readonly=True)
    selected_unit_reference = fields.Char(string='Selected Unit / Container Reference')
    collected_by = fields.Many2one('res.users', readonly=True)
    collected_at = fields.Datetime(readonly=True)
    assigned_to = fields.Many2one('res.users', string='Assigned Technician', check_company=True)
    state = fields.Selection([('draft', 'Draft'), ('done', 'Tested')], default='draft', tracking=True)
    overall_result = fields.Selection([('pass', 'Pass'), ('fail', 'Fail'), ('inconclusive', 'Inconclusive')],
                                      compute='_compute_overall', store=True)
    overall_severity = fields.Selection([('minor', 'Minor'), ('major', 'Major'), ('critical', 'Critical')],
                                        compute='_compute_overall', store=True)
    result_ids = fields.One2many('qc.sample.result', 'sample_id', string='Test Results')
    result_count = fields.Integer(compute='_compute_overall', store=True)
    attachment_ids = fields.Many2many('ir.attachment', 'qc_sample_attachment_rel', 'sample_id', 'attachment_id',
                                      string='Lab Reports / Evidence')
    parent_sample_id = fields.Many2one('qc.sample', string='Original Sample (retest)', ondelete='restrict')
    retest_no = fields.Integer(default=0)
    is_lab_sample = fields.Boolean(compute='_compute_is_lab_sample', store=True)
    notes = fields.Text()

    @api.depends('result_ids.lab_required')
    def _compute_is_lab_sample(self):
        for rec in self:
            rec.is_lab_sample = any(r.lab_required for r in rec.result_ids)

    @api.depends('result_ids.result', 'result_ids.failure_severity', 'result_ids.is_required')
    def _compute_overall(self):
        for rec in self:
            results = rec.result_ids
            rec.result_count = len(results)
            required = results.filtered(lambda r: r.is_required)
            if not required or any(r.result not in ('pass', 'fail') for r in required):
                rec.overall_result = 'inconclusive'
                rec.overall_severity = False
                continue
            failed = required.filtered(lambda r: r.result == 'fail')
            if not failed:
                rec.overall_result = 'pass'
                rec.overall_severity = False
            else:
                rec.overall_result = 'fail'
                rec.overall_severity = max(
                    [r.failure_severity for r in failed if r.failure_severity],
                    key=lambda s: SEVERITY_ORDER.get(s, 0), default='minor')

    # ---------------------------------------------------------------- generation
    @api.model
    def _generate_for_inspection(self, inspection, qty):
        """Create N samples, each with all required tests from the frozen spec line set."""
        lines = inspection.spec_id.line_ids.filtered(lambda l: l.required).sorted('sequence')
        if not lines:
            raise UserError(_('The frozen specification has no required tests.'))
        Result = self.env['qc.sample.result'].with_context(qc_system=True)
        for index in range(qty):
            sample = self.with_context(qc_system=True).create({
                'inspection_id': inspection.id,
                'assigned_to': inspection.assigned_user_id.id,
            })
            result_vals = [{
                'sample_id': sample.id,
                'specification_line_id': line.id,
                'sequence': seq * 10,
            } for seq, line in enumerate(lines, start=1)]
            Result.create(result_vals)
            if any(line.lab_required for line in lines):
                lab_group = self.env.ref('cafe_qc.group_qc_lab_tech')
                tech = self.env['res.users'].search([('group_ids', 'in', lab_group.id)], limit=1)
                if tech:
                    sample.assigned_to = tech.id
        return True

    # ---------------------------------------------------------------- workflow
    def action_mark_done(self):
        for sample in self:
            if sample.inspection_id.state in FINAL_STATES:
                raise UserError(_('This inspection is finalised; results cannot be changed.'))
            required = sample.result_ids.filtered(lambda r: r.is_required)
            missing = required.filtered(lambda r: r.result not in ('pass', 'fail'))
            if missing:
                raise UserError(_('Sample %s is missing required result(s): %s.',
                                  sample.name, ', '.join(missing.mapped('test_id.name'))))
            if sample.overall_result == 'inconclusive':
                raise UserError(_('Sample %s evaluation is inconclusive.', sample.name))
            sample.write({
                'state': 'done',
                'collected_by': self.env.user.id,
                'collected_at': fields.Datetime.now(),
            })
            sample.message_post(body=_('Sample completed: %s (%s).', sample.overall_result,
                                       sample.overall_severity or '-'),
                                subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_retest(self):
        self.ensure_one()
        if self.inspection_id.state not in ('sampling', 'testing', 'on_hold'):
            raise UserError(_('A retest can only be created before final disposition.'))
        new_sample = self.copy({
            'name': self.env['ir.sequence'].next_by_code('qc.sample'),
            'parent_sample_id': self.id,
            'retest_no': self.retest_no + 1,
            'state': 'draft',
            'collected_by': False,
            'collected_at': False,
            'result_ids': [(5, 0, 0)] + [(0, 0, {
                'specification_line_id': r.specification_line_id.id,
                'sequence': r.sequence,
            }) for r in self.result_ids],
        })
        self.message_post(body=_('Retest sample %s created; original results preserved.', new_sample.name),
                          subtype_xmlid='cafe_qc.mt_qc_inspection')
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'qc.sample',
            'view_mode': 'form',
            'res_id': new_sample.id,
            'target': 'current',
        }

    def write(self, vals):
        if any(rec.inspection_id.state in FINAL_STATES for rec in self) and not self.env.context.get('qc_system'):
            raise UserError(_('Samples of a finalised inspection cannot be modified.'))
        return super().write(vals)

    def action_view_inspection(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'qc.inspection',
            'view_mode': 'form',
            'res_id': self.inspection_id.id,
            'target': 'current',
        }

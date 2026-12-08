# Part of cafe_qc. License LGPL-3.
"""Configuration models: tests, specifications, sampling plans, teams and control points.

All acceptance criteria live here as data. No threshold is hardcoded in Python.
"""

import random

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_round
from odoo.tools.translate import _

SEVERITIES = [('minor', 'Minor'), ('major', 'Major'), ('critical', 'Critical')]
RESULT_TYPES = [
    ('measurement', 'Measurement (numeric)'),
    ('pass_fail', 'Pass / Fail'),
    ('selection', 'Selection'),
]
OPERATIONS = [
    ('purchase', 'Purchase Receipt'),
    ('manufacturing', 'Manufacturing Output'),
    ('delivery', 'Outgoing Delivery'),
]
FREQUENCIES = [
    ('mandatory', 'Mandatory (every event)'),
    ('random', 'Random percentage'),
    ('periodic', 'Periodic (every N events)'),
    ('on_demand', 'On demand (manual only)'),
]


class QCTeam(models.Model):
    _name = 'qc.team'
    _description = 'Quality Control Team'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    manager_id = fields.Many2one('res.users', string='Team Manager', check_company=True)
    member_ids = fields.Many2many('res.users', 'qc_team_user_rel', 'team_id', 'user_id', string='Members')
    note = fields.Text()

    _qc_team_name_uniq = models.Constraint('unique(name, company_id)', 'Team name must be unique per company.')


class QCTestOption(models.Model):
    _name = 'qc.test.option'
    _description = 'Selectable option of a Quality Test'
    _order = 'sequence, id'

    test_id = fields.Many2one('qc.test', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, translate=True)


class QCTest(models.Model):
    _name = 'qc.test'
    _description = 'Quality Test'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(help='Short technical code, e.g. WGT')
    result_type = fields.Selection(RESULT_TYPES, default='measurement', required=True)
    uom_id = fields.Many2one('uom.uom', string='Unit of Measure')
    decimal_places = fields.Integer(default=2)
    is_lab_test = fields.Boolean(string='Laboratory Test', default=False)
    active = fields.Boolean(default=True)
    description = fields.Html()
    option_ids = fields.One2many('qc.test.option', 'test_id', string='Selection Options')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company,
                                 help='Leave empty to share this test across companies.')

    _qc_test_code_uniq = models.Constraint('unique(code, company_id)', 'Test code must be unique per company.')

    @api.constrains('result_type', 'uom_id', 'decimal_places', 'option_ids')
    def _check_test_definition(self):
        for test in self:
            if test.result_type == 'measurement' and not test.uom_id:
                raise UserError(_('A measurement test must define a unit of measure: %s.', test.name))
            if test.result_type == 'selection' and test.option_ids and len(test.option_ids) < 2:
                raise UserError(_('A selection test needs at least two options: %s.', test.name))
            if test.decimal_places < 0 or test.decimal_places > 6:
                raise UserError(_('Decimal places must be between 0 and 6.'))


class QCSpecOptionMap(models.Model):
    _name = 'qc.spec.option.map'
    _description = 'Acceptance mapping for a selection option'
    _order = 'sequence, id'

    spec_line_id = fields.Many2one('qc.spec.line', required=True, ondelete='cascade')
    option_id = fields.Many2one('qc.test.option', required=True, domain="[('test_id','=',test_id)]")
    test_id = fields.Many2one('qc.test', related='spec_line_id.test_id', store=True, readonly=True)
    sequence = fields.Integer(default=10)
    accepted = fields.Boolean(default=True, string='Accepted option')
    failure_severity = fields.Selection(SEVERITIES, default='minor',
                                        string='Failure severity (when not accepted)')


class QCSpecLine(models.Model):
    _name = 'qc.spec.line'
    _description = 'Quality Specification Line'
    _order = 'sequence, id'

    spec_id = fields.Many2one('qc.spec', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    test_id = fields.Many2one('qc.test', required=True, ondelete='restrict')
    result_type = fields.Selection(related='test_id.result_type', store=True, readonly=True)
    uom_id = fields.Many2one('uom.uom', related='test_id.uom_id', store=True, readonly=True)
    required = fields.Boolean(default=True)
    min_value = fields.Float(digits=(16, 6), string='Minimum accepted value (inclusive)')
    max_value = fields.Float(digits=(16, 6), string='Maximum accepted value (inclusive)')
    failure_severity = fields.Selection(SEVERITIES, default='major',
                                        string='Failure severity for out-of-range / Fail')
    lab_required = fields.Boolean(default=False, string='Laboratory result required')
    option_map_ids = fields.One2many('qc.spec.option.map', 'spec_line_id', string='Selection option mapping')
    note = fields.Char()

    @api.constrains('test_id', 'min_value', 'max_value', 'option_map_ids')
    def _check_line(self):
        for line in self:
            if line.result_type == 'measurement':
                if line.min_value > line.max_value:
                    raise UserError(_('Minimum value cannot exceed maximum value.'))
            if line.result_type == 'selection' and line.spec_id.state == 'approved':
                line._check_required_mapping()

    def _check_required_mapping(self):
        """A selection line used for evaluation must map every option of its test."""
        self.ensure_one()
        if self.result_type == 'selection':
            mapped = self.option_map_ids.mapped('option_id')
            expected = self.test_id.option_ids
            if len(mapped) != len(expected) or set(mapped.ids) != set(expected.ids):
                raise UserError(_('Every option of test %s must be mapped in specification %s.',
                                  self.test_id.name, self.spec_id.name))

    def write(self, vals):
        # An approved specification is frozen. Create a new version to change criteria.
        if any(rec.spec_id.state == 'approved' for rec in self) \
                and not (self.env.context.get('qc_spec_system') or self.env.context.get('install_mode')):
            if any(f in vals for f in ('test_id', 'min_value', 'max_value', 'failure_severity',
                                       'option_map_ids', 'required', 'lab_required', 'spec_id')):
                raise UserError(_('This specification is approved and frozen. Create a new version to change criteria.'))
        return super().write(vals)


class QCSpec(models.Model):
    _name = 'qc.spec'
    _description = 'Quality Specification'
    _order = 'product_tmpl_id, version desc, id desc'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(required=True, tracking=True)
    version = fields.Char(required=True, default='1.0', tracking=True)
    product_tmpl_id = fields.Many2one('product.template', string='Product', required=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    state = fields.Selection([('draft', 'Draft'), ('approved', 'Approved'), ('obsolete', 'Obsolete')],
                             default='draft', required=True, tracking=True)
    approved_by = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    effective_date = fields.Date(default=fields.Date.today)
    line_ids = fields.One2many('qc.spec.line', 'spec_id', string='Tests & Acceptance Criteria')
    active = fields.Boolean(default=True)
    note = fields.Html(string='Notes / Source of standard')
    line_count = fields.Integer(compute='_compute_line_count')

    _qc_spec_version_uniq = models.Constraint(
        'unique(name, version, company_id)',
        'A specification name/version must be unique per company.')

    def _compute_line_count(self):
        counts = {}
        for line in self.env['qc.spec.line']._read_group([('spec_id', 'in', self.ids)], ['spec_id'], ['spec_id']):
            counts[line['spec_id'].id] = line['spec_id_count']
        for rec in self:
            rec.line_count = counts.get(rec.id, 0)

    def write(self, vals):
        if any(rec.state != 'draft' for rec in self) and not self._qc_bypass_freeze():
            allowed = {'state', 'active', 'message_follower_ids', 'message_ids', 'activity_ids'}
            if set(vals) - allowed:
                raise UserError(_('Approved or obsolete specifications are frozen. Create a new version instead.'))
        return super().write(vals)

    def unlink(self):
        if not self._qc_bypass_freeze():
            if self.env['qc.inspection'].search_count([('spec_id', 'in', self.ids)]):
                raise UserError(_('Specifications referenced by inspections cannot be deleted.'))
        return super().unlink()

    def _qc_bypass_freeze(self):
        ctx = self.env.context
        return bool(ctx.get('qc_spec_system') or ctx.get('install_mode'))

    def action_approve(self):
        for spec in self:
            if not spec.line_ids:
                raise UserError(_('Add at least one test to specification %s.', spec.display_name))
            for line in spec.line_ids:
                line._check_required_mapping()
                if line.result_type == 'measurement':
                    line._check_line()
            spec.write({
                'state': 'approved',
                'approved_by': self.env.user.id,
                'approved_at': fields.Datetime.now(),
            })
            spec.message_post(body=_('Specification approved by %s.', self.env.user.name),
                              subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_obsolete(self):
        self.with_context(qc_spec_system=True).write({'state': 'obsolete', 'active': False})
        return True

    def action_new_version(self):
        self.ensure_one()
        copy = self.with_context(qc_spec_system=True).copy({
            'version': self.version + '.next',
            'state': 'draft',
            'approved_by': False,
            'approved_at': False,
            'name': self.name,
        })
        for line in self.line_ids:
            line_vals = {
                'spec_id': copy.id,
                'test_id': line.test_id.id,
                'sequence': line.sequence,
                'required': line.required,
                'min_value': line.min_value,
                'max_value': line.max_value,
                'failure_severity': line.failure_severity,
                'lab_required': line.lab_required,
                'note': line.note,
            }
            new_line = self.env['qc.spec.line'].with_context(qc_spec_system=True).create(line_vals)
            for mapping in line.option_map_ids:
                self.env['qc.spec.option.map'].create({
                    'spec_line_id': new_line.id,
                    'option_id': mapping.option_id.id,
                    'sequence': mapping.sequence,
                    'accepted': mapping.accepted,
                    'failure_severity': mapping.failure_severity,
                })
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'qc.spec',
            'view_mode': 'form',
            'res_id': copy.id,
            'target': 'current',
        }

    def name_get(self):
        return [(rec.id, f'{rec.name} v{rec.version}') for rec in self]


class QCSamplingAcceptanceRule(models.Model):
    _name = 'qc.sampling.acceptance.rule'
    _description = 'Maximum failed sample units per severity'
    _order = 'severity, id'

    plan_id = fields.Many2one('qc.sampling.plan', required=True, ondelete='cascade')
    severity = fields.Selection(SEVERITIES, required=True, default='minor')
    max_failed_sample_units = fields.Integer(default=0, string='Allowed failed sample units')

    _qc_acceptance_severity_uniq = models.Constraint(
        'unique(plan_id, severity)', 'Only one acceptance rule per severity is allowed.')


class QCSamplingPlan(models.Model):
    _name = 'qc.sampling.plan'
    _description = 'Quality Sampling Plan'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company,
                                 help='Leave empty to share across companies.')
    size_method = fields.Selection([
        ('fixed', 'Fixed quantity'),
        ('percentage', 'Percentage of batch'),
        ('all', 'Complete batch inspection'),
    ], default='fixed', required=True)
    fixed_sample_qty = fields.Integer(default=1, string='Fixed sample quantity')
    percentage = fields.Float(default=10.0, digits=(16, 2), help='Percentage of the inspected batch quantity')
    minimum_sample_qty = fields.Integer(default=1)
    maximum_sample_qty = fields.Integer(default=0, help='0 means no upper limit')
    selection_method = fields.Selection([
        ('random', 'Random selection'),
        ('manual', 'Manual selection'),
    ], default='random', required=True)
    acceptance_rule_ids = fields.One2many('qc.sampling.acceptance.rule', 'plan_id', string='Acceptance Rules')
    note = fields.Text()

    @api.constrains('fixed_sample_qty', 'percentage', 'minimum_sample_qty', 'maximum_sample_qty')
    def _check_values(self):
        for plan in self:
            if plan.size_method == 'fixed' and plan.fixed_sample_qty < 1:
                raise UserError(_('Fixed sample quantity must be at least 1.'))
            if plan.size_method == 'percentage' and not (0 < plan.percentage <= 100):
                raise UserError(_('Percentage must be between 0 and 100.'))
            if plan.minimum_sample_qty < 0:
                raise UserError(_('Minimum sample quantity cannot be negative.'))
            if plan.maximum_sample_qty and plan.maximum_sample_qty < plan.minimum_sample_qty:
                raise UserError(_('Maximum sample quantity must be >= minimum.'))

    def compute_sample_qty(self, batch_qty):
        """Return the number of physical sample units for an inspected batch quantity."""
        self.ensure_one()
        if self.size_method == 'fixed':
            qty = float(self.fixed_sample_qty)
        elif self.size_method == 'percentage':
            qty = float_round(float(batch_qty) * self.percentage / 100.0, precision_digits=0,
                              rounding_method='HALF-UP')
        else:
            qty = float(batch_qty)
        qty = max(qty, float(self.minimum_sample_qty), 1.0)
        if self.maximum_sample_qty:
            qty = min(qty, float(self.maximum_sample_qty))
        return int(qty)

    def allowed_failures(self, severity):
        rule = self.acceptance_rule_ids.filtered(lambda r: r.severity == severity)
        return rule.max_failed_sample_units if rule else 0


class QCPoint(models.Model):
    _name = 'qc.point'
    _description = 'Quality Control Point'
    _order = 'priority desc, name'
    _inherit = ['mail.thread']

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    product_ids = fields.Many2many('product.product', 'qc_point_product_rel', 'point_id', 'product_id',
                                   string='Specific Products')
    product_category_ids = fields.Many2many('product.category', 'qc_point_categ_rel', 'point_id', 'categ_id',
                                            string='Product Categories')
    operation_type = fields.Selection(OPERATIONS, required=True)
    frequency = fields.Selection(FREQUENCIES, default='mandatory', required=True)
    random_percentage = fields.Float(default=100.0, digits=(16, 2))
    periodic_interval = fields.Integer(default=5, help='Trigger every N events (counter, not a time schedule)')
    trigger_count = fields.Integer(default=0, readonly=True)
    last_trigger_date = fields.Datetime(readonly=True)
    spec_id = fields.Many2one('qc.spec', string='Approved Specification', required=True,
                              domain="[('state','=','approved')]")
    sampling_plan_id = fields.Many2one('qc.sampling.plan', string='Sampling Plan', required=True)
    team_id = fields.Many2one('qc.team', string='Responsible Team')
    require_approval = fields.Boolean(default=True)
    priority = fields.Integer(default=10)
    note = fields.Text()

    @api.constrains('frequency', 'random_percentage', 'periodic_interval')
    def _check_frequency(self):
        for point in self:
            if point.frequency == 'random' and not (0 < point.random_percentage <= 100):
                raise UserError(_('Random percentage must be between 0 and 100.'))
            if point.frequency == 'periodic' and point.periodic_interval < 1:
                raise UserError(_('Periodic interval must be at least 1 event.'))

    @api.model
    def find_for_operation(self, product, operation_type, company=None):
        """Resolve the single applicable QCP. Exact product -> category -> global.

        Raises a clear configuration error when two equally specific QCPs conflict.
        """
        company = company or self.env.company
        domain = [
            ('active', '=', True),
            ('operation_type', '=', operation_type),
            ('spec_id.state', '=', 'approved'),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ]
        all_points = self.search(domain)
        exact = all_points.filtered(lambda p: product.id in p.product_ids.ids)
        if exact:
            candidates = exact
        else:
            categ = product.categ_id
            categ_ids = []
            while categ:
                categ_ids.append(categ.id)
                categ = categ.parent_id
            by_categ = all_points.filtered(
                lambda p: not p.product_ids and any(cid in p.product_category_ids.ids for cid in categ_ids))
            if by_categ:
                candidates = by_categ
            else:
                candidates = all_points.filtered(lambda p: not p.product_ids and not p.product_category_ids)
        if not candidates:
            return self.browse()
        if len(candidates) > 1:
            raise UserError(_(
                'Conflicting Quality Control Points for %(product)s / %(operation)s: %(points)s. '
                'Deactivate or differentiate them (product, category or priority).',
                product=product.display_name, operation=operation_type,
                points=', '.join(candidates.mapped('name'))))
        return candidates

    def _frequency_applies(self, source_key):
        """Persist random decisions and count periodic events; never re-roll on retry."""
        self.ensure_one()
        if self.frequency == 'mandatory':
            return True
        if self.frequency == 'on_demand':
            return False
        if self.frequency == 'random':
            Decision = self.env['qc.frequency.decision'].sudo()
            decision = Decision.search([('source_key', '=', source_key), ('qc_point_id', '=', self.id)], limit=1)
            if decision:
                return decision.required
            required = random.random() * 100.0 < self.random_percentage
            Decision.create({
                'source_key': source_key,
                'qc_point_id': self.id,
                'required': required,
            })
            return required
        # periodic: count events on this QCP, trigger every N-th event
        self.with_context(qc_system=True).write({
            'trigger_count': self.trigger_count + 1,
            'last_trigger_date': fields.Datetime.now(),
        })
        return self.trigger_count % max(1, self.periodic_interval) == 0


class QCFrequencyDecision(models.Model):
    _name = 'qc.frequency.decision'
    _description = 'Persisted random inspection decision (idempotent)'
    _order = 'id desc'

    source_key = fields.Char(required=True, index=True)
    qc_point_id = fields.Many2one('qc.point', required=True, ondelete='cascade')
    required = fields.Boolean()

    _qc_freq_decision_uniq = models.Constraint(
        'unique(source_key, qc_point_id)',
        'A frequency decision already exists for this event and QCP.')

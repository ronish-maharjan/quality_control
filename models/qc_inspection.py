# Part of cafe_qc. License LGPL-3.
"""Operational inspection: state machine, frozen configuration and batch evaluation."""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _

SEVERITY_ORDER = {'minor': 1, 'major': 2, 'critical': 3}


class QCInspection(models.Model):
    _name = 'qc.inspection'
    _description = 'Quality Inspection'
    _order = 'id desc'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True

    STATES = [
        ('draft', 'Draft'),
        ('sampling', 'Sampling'),
        ('testing', 'Testing'),
        ('submitted', 'Submitted'),
        ('on_hold', 'On Hold'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
    ]
    RESULTS = [('pass', 'Pass'), ('fail', 'Fail'), ('inconclusive', 'Inconclusive')]

    name = fields.Char(required=True, copy=False, default=lambda self: self.env['ir.sequence'].next_by_code('qc.inspection'))
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    warehouse_id = fields.Many2one('stock.warehouse', string='Warehouse', check_company=True)

    source_type = fields.Selection([
        ('purchase', 'Purchase Receipt'),
        ('manufacturing', 'Manufacturing Output'),
        ('delivery', 'Outgoing Delivery'),
        ('manual', 'Manual'),
    ], required=True, default='manual')
    source_key = fields.Char(required=True, index=True, help='Stable idempotency key of the source event.')
    picking_id = fields.Many2one('stock.picking', string='Source Transfer', check_company=True)
    production_id = fields.Many2one('mrp.production', string='Manufacturing Order', check_company=True)
    reference_ids = fields.Many2many('stock.reference', 'qc_inspection_reference_rel', 'inspection_id',
                                     'reference_id', string='Stock References')
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', check_company=True)
    partner_id = fields.Many2one('res.partner', string='Supplier / Customer')
    origin = fields.Char(string='Source Document')

    product_id = fields.Many2one('product.product', required=True, check_company=True)
    product_tmpl_id = fields.Many2one('product.template', related='product_id.product_tmpl_id', store=True)
    lot_id = fields.Many2one('stock.lot', string='Lot / Batch', check_company=True)
    uom_id = fields.Many2one('uom.uom', required=True)
    inspection_qty = fields.Float(string='Inspected Batch Quantity', digits='Product Unit')

    qc_point_id = fields.Many2one('qc.point', string='Quality Control Point', ondelete='restrict')
    spec_id = fields.Many2one('qc.spec', string='Specification (frozen)', required=True, ondelete='restrict')
    specification_version = fields.Char(readonly=True)
    sampling_plan_id = fields.Many2one('qc.sampling.plan', string='Sampling Plan (frozen)', required=True,
                                       ondelete='restrict')
    planned_sample_qty = fields.Integer(string='Planned Sample Quantity')
    team_id = fields.Many2one('qc.team', string='Responsible Team', check_company=True)
    assigned_user_id = fields.Many2one('res.users', string='Inspector', check_company=True)
    require_approval = fields.Boolean(default=True)

    state = fields.Selection(STATES, default='draft', required=True, tracking=True)
    evaluation_result = fields.Selection(RESULTS, compute='_compute_evaluation', store=True)
    evaluation_detail = fields.Text(string='Automatic Batch Evaluation', compute='_compute_evaluation', store=True)
    has_lab_work = fields.Boolean(compute='_compute_has_lab_work', store=True)
    sample_ids = fields.One2many('qc.sample', 'inspection_id', string='Samples')
    sample_count = fields.Integer(compute='_compute_sample_stats', store=True)
    sample_done_count = fields.Integer(compute='_compute_sample_stats', store=True)
    result_count = fields.Integer(compute='_compute_sample_stats', store=True)
    failed_result_count = fields.Integer(compute='_compute_sample_stats', store=True)
    disposition_ids = fields.One2many('qc.disposition', 'inspection_id', string='Stock Dispositions')
    alert_ids = fields.One2many('qc.alert', 'inspection_id', string='Quality Alerts')
    attachment_ids = fields.Many2many('ir.attachment', 'qc_inspection_attachment_rel', 'inspection_id',
                                      'attachment_id', string='Reports / Attachments')

    submitted_by = fields.Many2one('res.users', readonly=True)
    submitted_at = fields.Datetime(readonly=True)
    approved_by = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    rejection_reason = fields.Text()
    notes = fields.Text()

    _qc_inspection_source_uniq = models.Constraint(
        'unique(source_key)', 'An inspection already exists for this source event.')

    @api.depends('spec_id.line_ids.lab_required')
    def _compute_has_lab_work(self):
        for rec in self:
            rec.has_lab_work = any(line.lab_required for line in rec.spec_id.line_ids)

    @api.depends('sample_ids', 'sample_ids.result_ids', 'sample_ids.result_ids.result',
                 'sampling_plan_id.acceptance_rule_ids.max_failed_sample_units')
    def _compute_sample_stats(self):
        for rec in self:
            results = rec.sample_ids.result_ids
            rec.sample_count = len(rec.sample_ids)
            rec.sample_done_count = len(rec.sample_ids.filtered(lambda s: s.state == 'done'))
            rec.result_count = len(results)
            rec.failed_result_count = len(results.filtered(lambda r: r.result == 'fail'))

    @api.depends('sample_ids.overall_result', 'sample_ids.overall_severity',
                 'sample_ids.result_ids.result',
                 'sampling_plan_id.acceptance_rule_ids.max_failed_sample_units')
    def _compute_evaluation(self):
        for rec in self:
            samples = rec.sample_ids
            if not samples or any(s.overall_result == 'inconclusive' for s in samples):
                rec.evaluation_result = 'inconclusive'
                rec.evaluation_detail = _('No samples generated or required results are missing.')
                continue
            failed = samples.filtered(lambda s: s.overall_result == 'fail')
            lines = []
            is_fail = False
            for severity, label in [('critical', 'Critical'), ('major', 'Major'), ('minor', 'Minor')]:
                count = len(failed.filtered(lambda s: s.overall_severity == severity))
                allowed = rec.sampling_plan_id.allowed_failures(severity)
                ok = count <= allowed
                lines.append(f'{label}: {count} failed sample unit(s), allowed {allowed} -> '
                             + ('OK' if ok else 'EXCEEDED'))
                if not ok:
                    is_fail = True
            rec.evaluation_result = 'fail' if is_fail else 'pass'
            rec.evaluation_detail = '\n'.join(lines)

    # ---------------------------------------------------------------- creation
    @api.model
    def _create_from_event(self, qcp, source_key, values):
        """Idempotent inspection creation. Returns the existing record on retry."""
        existing = self.sudo().search([('source_key', '=', source_key)], limit=1)
        if existing:
            return existing
        if not qcp or not qcp._frequency_applies(source_key):
            return self.browse()
        vals = dict(values)
        vals.update({
            'source_key': source_key,
            'qc_point_id': qcp.id,
            'spec_id': qcp.spec_id.id,
            'specification_version': qcp.spec_id.version,
            'sampling_plan_id': qcp.sampling_plan_id.id,
            'team_id': qcp.team_id.id,
            'require_approval': qcp.require_approval,
            'planned_sample_qty': qcp.sampling_plan_id.compute_sample_qty(vals.get('inspection_qty', 0.0)),
            'state': 'draft',
        })
        if not vals.get('assigned_user_id'):
            vals['assigned_user_id'] = (qcp.team_id.manager_id or
                                        (qcp.team_id.member_ids[:1] or self.env.user)).id
        inspection = self.create(vals)
        inspection.message_post(
            body=_('Inspection automatically created from %s using QCP %s (spec v%s).',
                   inspection.origin or source_key, qcp.name, qcp.spec_id.version),
            subtype_xmlid='cafe_qc.mt_qc_inspection')
        if qcp.team_id.manager_id:
            inspection.activity_schedule('mail.mail_activity_data_todo',
                                         user_id=qcp.team_id.manager_id.id,
                                         summary=_('QC inspection awaiting sampling: %s') % inspection.name)
        return inspection

    # ---------------------------------------------------------------- workflow
    def action_start(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only draft inspections can be started.'))
            rec.state = 'sampling'
            rec.message_post(body=_('Sampling started.'), subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_generate_samples(self):
        self.ensure_one()
        if self.state not in ('draft', 'sampling', 'testing'):
            raise UserError(_('Samples cannot be generated in state %s.', self.state))
        if self.sample_ids:
            raise UserError(_('Samples have already been generated for this inspection.'))
        qty = self.sampling_plan_id.compute_sample_qty(self.inspection_qty)
        if qty < 1:
            raise UserError(_('Sampling plan resolves to zero samples. Check its configuration.'))
        self.env['qc.sample']._generate_for_inspection(self, qty)
        if self.state != 'testing':
            self.state = 'testing'
        self.message_post(body=_('Generated %s physical samples and their required test entries.', qty),
                          subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_submit(self):
        for rec in self:
            if rec.state not in ('sampling', 'testing', 'on_hold'):
                raise UserError(_('Inspection %s cannot be submitted from state %s.', rec.name, rec.state))
            if not rec.sample_ids:
                raise UserError(_('Generate samples before submitting inspection %s.', rec.name))
            incomplete = rec.sample_ids.filtered(lambda s: s.state != 'done')
            if incomplete:
                raise UserError(_('All samples require complete results before submission (%s pending).',
                                  len(incomplete)))
            rec._check_evaluation_ready()
            rec.write({
                'state': 'submitted',
                'submitted_by': self.env.user.id,
                'submitted_at': fields.Datetime.now(),
            })
            rec.message_post(body=_('Submitted for manager review. Evaluation: %s.', rec.evaluation_result),
                             subtype_xmlid='cafe_qc.mt_qc_inspection')
            manager_group = self.env.ref('cafe_qc.group_qc_manager')
            managers = self.env['res.users'].search([('group_ids', 'in', manager_group.id)])
            for user in managers:
                rec.activity_schedule('mail.mail_activity_data_todo', user_id=user.id,
                                      summary=_('QC review required: %s') % rec.name)
        return True

    def _check_evaluation_ready(self):
        self.ensure_one()
        if self.evaluation_result == 'inconclusive':
            raise UserError(_('The batch evaluation is inconclusive. Verify all mandatory results.'))

    def _check_manager(self):
        if not self.env.user.has_group('cafe_qc.group_qc_manager'):
            raise UserError(_('Only a QC Manager can make the final inventory disposition.'))

    def action_approve(self):
        for rec in self:
            rec._check_manager()
            if rec.state != 'submitted':
                raise UserError(_('Only submitted inspections can be approved.'))
            rec._check_evaluation_ready()
            if rec.evaluation_result != 'pass':
                raise UserError(_('Approval blocked: acceptance criteria failed. Put the batch on hold or reject it.'))
            if rec.require_approval and rec.submitted_by == self.env.user and not rec.env.user.has_group('base.group_system'):
                # self-review is allowed for managers, but log it explicitly
                rec.message_post(body=_('Approved by the submitting manager (self-review).'))
            rec.write({
                'state': 'approved',
                'approved_by': self.env.user.id,
                'approved_at': fields.Datetime.now(),
            })
            # Release goods through a real Odoo stock move (authorized by this record).
            if rec.source_type in ('purchase', 'manufacturing'):
                rec._create_disposition('release', rec.inspection_qty, execute=True)
            rec.message_post(body=_('Batch approved. Stock released where applicable.'),
                             subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_hold(self):
        for rec in self:
            rec._check_manager()
            if rec.state not in ('submitted', 'approved'):
                raise UserError(_('Only submitted inspections can be put on hold.'))
            rec.state = 'on_hold'
            rec.message_post(body=_('Batch placed on hold.'), subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_reject(self):
        for rec in self:
            rec._check_manager()
            if rec.state not in ('submitted', 'on_hold', 'testing', 'sampling'):
                raise UserError(_('This inspection cannot be rejected in its current state.'))
            rec.write({'state': 'rejected', 'rejection_reason': rec.rejection_reason or _('Failed acceptance criteria')})
            if rec.source_type in ('purchase', 'manufacturing', 'delivery'):
                rec._create_disposition('quarantine', rec.inspection_qty, execute=True)
            rec._create_alert()
            rec.message_post(body=_('Batch rejected and restricted.'), subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_cancel(self):
        for rec in self:
            if rec.state in ('approved', 'rejected'):
                raise UserError(_('Approved or rejected inspections cannot be cancelled.'))
            rec.state = 'cancelled'
        return True

    # ---------------------------------------------------------------- helpers
    def _hold_location(self):
        self.ensure_one()
        warehouse = self.warehouse_id
        if self.source_type == 'delivery':
            return warehouse.wh_output_stock_loc_id
        return warehouse.wh_qc_stock_loc_id

    def _create_disposition(self, kind, qty, execute=False):
        self.ensure_one()
        warehouse = self.warehouse_id
        source = self._hold_location()
        if kind == 'release':
            dest = warehouse.lot_stock_id
        else:
            warehouse._ensure_qc_locations()
            dest = warehouse.qc_quarantine_loc_id
        if not source or not dest:
            raise UserError(_('Warehouse %s is not configured with QC / quarantine locations.', warehouse.name))
        disposition = self.env['qc.disposition'].create({
            'inspection_id': self.id,
            'product_id': self.product_id.id,
            'lot_id': self.lot_id.id,
            'qty': min(qty, self.inspection_qty),
            'uom_id': self.uom_id.id,
            'source_location_id': source.id,
            'dest_location_id': dest.id,
            'kind': kind,
        })
        if execute:
            disposition.action_execute()
        return disposition

    def _create_alert(self):
        self.ensure_one()
        self.env['qc.alert'].create({
            'inspection_id': self.id,
            'product_id': self.product_id.id,
            'lot_id': self.lot_id.id,
            'source_type': self.source_type,
            'severity': self._worst_severity() or 'major',
            'reason': self.rejection_reason or self.evaluation_detail,
            'responsible_id': self.assigned_user_id.id,
            'company_id': self.company_id.id,
        })

    def _worst_severity(self):
        self.ensure_one()
        severities = [s.overall_severity for s in self.sample_ids if s.overall_severity]
        return max(severities, key=lambda s: SEVERITY_ORDER.get(s, 0)) if severities else False

    # ---------------------------------------------------------------- actions
    def action_view_samples(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Samples of %s') % self.name,
            'res_model': 'qc.sample',
            'view_mode': 'list,form',
            'domain': [('inspection_id', '=', self.id)],
            'context': {'default_inspection_id': self.id},
        }

    def action_view_results(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Laboratory / Test Results of %s') % self.name,
            'res_model': 'qc.sample.result',
            'view_mode': 'list,form',
            'domain': [('sample_id.inspection_id', '=', self.id)],
        }

    def action_view_stock_moves(self):
        self.ensure_one()
        move_ids = self.disposition_ids.mapped('move_id').ids
        if not move_ids and self.picking_id:
            move_ids = self.picking_id.move_ids.ids
        return {
            'type': 'ir.actions.act_window',
            'name': _('Stock movements of %s') % self.name,
            'res_model': 'stock.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', move_ids)] if move_ids else [('id', '=', -1)],
        }

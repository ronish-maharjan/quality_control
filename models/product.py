# Part of cafe_qc. License LGPL-3.
"""Product form integration: Quality tab and smart buttons (no duplicated history)."""

from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    qc_point_ids = fields.Many2many('qc.point', 'product_qc_point_rel', 'product_tmpl_id', 'point_id',
                                    string='Applicable Quality Control Points', compute='_compute_qc_data')
    approved_spec_id = fields.Many2one('qc.spec', string='Current Approved Specification',
                                       compute='_compute_qc_data')
    qc_inspection_ids = fields.Many2many('qc.inspection', 'product_qc_inspection_rel', 'product_tmpl_id',
                                         'inspection_id', string='Inspection History', compute='_compute_qc_counts')
    qc_inspection_count = fields.Integer(compute='_compute_qc_counts')
    latest_inspection_id = fields.Many2one('qc.inspection', string='Latest Inspection',
                                           compute='_compute_qc_counts')
    qc_sample_ids = fields.Many2many('qc.sample', 'product_qc_sample_rel', 'product_tmpl_id', 'sample_id',
                                     string='QC Samples', compute='_compute_qc_counts')
    qc_lab_result_ids = fields.Many2many('qc.sample.result', 'product_qc_lab_result_rel', 'product_tmpl_id',
                                         'result_id', string='Laboratory / Test Results',
                                         compute='_compute_qc_counts')
    qc_alert_ids = fields.Many2many('qc.alert', 'product_qc_alert_rel', 'product_tmpl_id', 'alert_id',
                                    string='Quality Alerts', compute='_compute_qc_counts')
    qc_sample_count = fields.Integer(compute='_compute_qc_counts')
    qc_lab_result_count = fields.Integer(compute='_compute_qc_counts')
    qc_alert_count = fields.Integer(compute='_compute_qc_counts')
    qc_tracking_ready = fields.Boolean(string='Lot Tracking Configured',
                                        compute='_compute_qc_tracking_ready')

    @api.depends('product_variant_ids', 'categ_id')
    def _compute_qc_data(self):
        for tmpl in self:
            variants = tmpl.product_variant_ids
            categs = self.env['product.category']
            categ = tmpl.categ_id
            while categ:
                categs |= categ
                categ = categ.parent_id
            points = self.env['qc.point'].search([
                ('active', '=', True),
                '|', ('product_ids', 'in', variants.ids), ('product_category_ids', 'in', categs.ids),
            ])
            tmpl.qc_point_ids = points
            specs = self.env['qc.spec'].search([
                ('product_tmpl_id', '=', tmpl.id), ('state', '=', 'approved'),
            ], order='effective_date desc, id desc', limit=1)
            tmpl.approved_spec_id = specs

    @api.depends('product_variant_ids')
    def _compute_qc_counts(self):
        inspections = self.env['qc.inspection'].search([('product_tmpl_id', 'in', self.ids)])
        by_tmpl = {}
        for insp in inspections:
            by_tmpl.setdefault(insp.product_tmpl_id.id, self.env['qc.inspection'])
            by_tmpl[insp.product_tmpl_id.id] |= insp
        samples_by_tmpl = {}
        results_by_tmpl = {}
        alerts_by_tmpl = {}
        for alert in self.env['qc.alert'].search([('product_id.product_tmpl_id', 'in', self.ids)]):
            alerts_by_tmpl.setdefault(alert.product_id.product_tmpl_id.id, self.env['qc.alert'])
            alerts_by_tmpl[alert.product_id.product_tmpl_id.id] |= alert
        for tmpl in self:
            recs = by_tmpl.get(tmpl.id, self.env['qc.inspection'])
            tmpl.qc_inspection_ids = recs
            tmpl.qc_inspection_count = len(recs)
            tmpl.latest_inspection_id = recs[:1]
            samples = recs.mapped('sample_ids')
            results = samples.mapped('result_ids')
            lab = results.filtered(lambda r: r.lab_required)
            tmpl.qc_sample_ids = samples
            tmpl.qc_lab_result_ids = lab
            tmpl.qc_sample_count = len(samples)
            tmpl.qc_lab_result_count = len(lab)
            alerts = alerts_by_tmpl.get(tmpl.id, self.env['qc.alert'])
            tmpl.qc_alert_ids = alerts
            tmpl.qc_alert_count = len(alerts)

    @api.depends('tracking', 'is_storable')
    def _compute_qc_tracking_ready(self):
        for tmpl in self:
            tmpl.qc_tracking_ready = tmpl.tracking in ('lot', 'serial')

    def action_view_qc_inspections(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Quality Inspections',
            'res_model': 'qc.inspection',
            'view_mode': 'list,form',
            'domain': [('product_tmpl_id', '=', self.id)],
            'context': {'default_product_id': self.product_variant_id.id},
        }

    def action_view_qc_samples(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'QC Samples',
            'res_model': 'qc.sample',
            'view_mode': 'list,form',
            'domain': [('inspection_id.product_tmpl_id', '=', self.id)],
        }

    def action_view_qc_lab_results(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Laboratory Results',
            'res_model': 'qc.sample.result',
            'view_mode': 'list,form',
            'domain': [('lab_required', '=', True), ('inspection_id.product_tmpl_id', '=', self.id)],
        }

    def action_view_qc_alerts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Quality Alerts',
            'res_model': 'qc.alert',
            'view_mode': 'list,form',
            'domain': [('product_id.product_tmpl_id', '=', self.id)],
        }

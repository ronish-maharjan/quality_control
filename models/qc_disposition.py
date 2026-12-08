# Part of cafe_qc. License LGPL-3.
"""Stock dispositions are the ONLY authorised way to move QC-held / quarantined goods.

Every generated stock.move carries a persisted link to the inspection that authorised it.
Server-side protection never relies on a context flag.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _


class QCDisposition(models.Model):
    _name = 'qc.disposition'
    _description = 'QC Stock Disposition'
    _order = 'id desc'

    name = fields.Char(required=True, default='/')
    inspection_id = fields.Many2one('qc.inspection', required=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', related='inspection_id.company_id', store=True, readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', related='inspection_id.warehouse_id', store=True, readonly=True)
    kind = fields.Selection([('release', 'Release to Stock'), ('quarantine', 'Move to Quarantine')],
                            required=True, default='release')
    product_id = fields.Many2one('product.product', required=True)
    lot_id = fields.Many2one('stock.lot', string='Lot / Batch')
    qty = fields.Float(string='Quantity', digits='Product Unit', required=True)
    uom_id = fields.Many2one('uom.uom', required=True)
    source_location_id = fields.Many2one('stock.location', required=True)
    dest_location_id = fields.Many2one('stock.location', required=True)
    move_id = fields.Many2one('stock.move', string='Stock Move', readonly=True, ondelete='set null')
    state = fields.Selection([('draft', 'Draft'), ('done', 'Done'), ('cancel', 'Cancelled')],
                             default='draft', required=True)
    user_id = fields.Many2one('res.users', readonly=True)
    date = fields.Datetime(readonly=True)
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('qc.inspection') or '/'
        return super().create(vals_list)

    def action_execute(self):
        for disposition in self:
            if disposition.state != 'draft':
                raise UserError(_('Disposition %s has already been processed.', disposition.name))
            inspection = disposition.inspection_id
            allowed_state = 'approved' if disposition.kind == 'release' else 'rejected'
            if inspection.state != allowed_state:
                raise UserError(_('Disposition requires inspection state "%s" (currently "%s").',
                                  allowed_state, inspection.state))
            if disposition.kind == 'release' and inspection.evaluation_result != 'pass':
                raise UserError(_('Release blocked: the batch did not pass acceptance criteria.'))
            if disposition.qty <= 0:
                raise UserError(_('Disposition quantity must be positive.'))

            move_vals = {
                'reference': f'QC {disposition.kind} {inspection.name}',
                'product_id': disposition.product_id.id,
                'product_uom_qty': disposition.qty,
                'uom_id': disposition.uom_id.id,
                'location_id': disposition.source_location_id.id,
                'location_dest_id': disposition.dest_location_id.id,
                'warehouse_id': disposition.warehouse_id.id,
                'picking_type_id': disposition.warehouse_id.int_type_id.id,
                'company_id': disposition.company_id.id,
                'procure_method': 'make_to_stock',
                'qc_disposition_id': disposition.id,
                'origin': inspection.name,
                'priority': '1',
            }
            move = self.env['stock.move'].create(move_vals)
            move.route_ids = [(5, 0, 0)]
            move.quantity = disposition.qty
            if disposition.lot_id:
                move.move_line_ids.write({'lot_id': disposition.lot_id.id})
            move.picked = True
            move._action_done()
            if move.state != 'done':
                raise UserError(_('Stock move %s could not be completed.', move.name))
            disposition.write({
                'move_id': move.id,
                'state': 'done',
                'user_id': self.env.user.id,
                'date': fields.Datetime.now(),
            })
            inspection.message_post(
                body=_('%s of %s %s -> %s via %s.',
                       disposition.kind.title(), disposition.qty, disposition.uom_id.name,
                       disposition.dest_location_id.display_name, move.display_name),
                subtype_xmlid='cafe_qc.mt_qc_inspection')
        return True

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(_('A completed disposition cannot be cancelled.'))
            rec.state = 'cancel'
        return True

    def action_view_move(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'stock.move',
            'view_mode': 'form',
            'res_id': self.move_id.id,
            'target': 'current',
        }


class QCAlert(models.Model):
    _name = 'qc.alert'
    _description = 'Product Quality Alert'
    _order = 'id desc'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(required=True, default=lambda self: self.env['ir.sequence'].next_by_code('qc.alert'))
    inspection_id = fields.Many2one('qc.inspection', string='Inspection', ondelete='set null')
    product_id = fields.Many2one('product.product', required=True)
    lot_id = fields.Many2one('stock.lot', string='Lot / Batch')
    source_type = fields.Selection(related='inspection_id.source_type', store=True, readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    severity = fields.Selection([('minor', 'Minor'), ('major', 'Major'), ('critical', 'Critical')],
                                default='major', required=True)
    reason = fields.Text(string='Failure Reason')
    responsible_id = fields.Many2one('res.users', string='Responsible Person')
    state = fields.Selection([('new', 'New'), ('in_progress', 'In Progress'), ('closed', 'Closed')],
                             default='new', required=True, tracking=True)
    notes = fields.Html()

    def action_in_progress(self):
        self.state = 'in_progress'
        return True

    def action_close(self):
        self.state = 'closed'
        return True

    def action_view_inspection(self):
        self.ensure_one()
        if not self.inspection_id:
            return {'type': 'ir.actions.act_window_close'}
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'qc.inspection',
            'view_mode': 'form',
            'res_id': self.inspection_id.id,
            'target': 'current',
        }

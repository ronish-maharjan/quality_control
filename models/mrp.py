# Part of cafe_qc. License LGPL-3.
"""Manufacturing integration: route controlled finished goods into QC Hold."""

from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    qc_inspection_ids = fields.One2many('qc.inspection', 'production_id', string='QC Inspections')

    def action_confirm(self):
        res = super().action_confirm()
        for production in self:
            point = self.env['qc.point'].find_for_operation(production.product_id, 'manufacturing',
                                                            production.company_id)
            if not point:
                continue
            if production.product_id.tracking not in ('lot', 'serial'):
                raise UserError(_(
                    'QC-controlled finished product %(product)s must use lot/serial tracking.',
                    product=production.product_id.display_name))
            warehouse = production.location_dest_id.warehouse_id or self.env['stock.warehouse'].search(
                [('company_id', '=', production.company_id.id)], limit=1)
            if not warehouse:
                raise UserError(_('No warehouse found for manufacturing order %s.', production.name))
            warehouse._ensure_qc_locations()
            hold = warehouse.wh_qc_stock_loc_id
            # The native 3-step push rule would create a pre-release draft move;
            # our stock.move._push_apply override suppresses it for these moves.
            production.move_finished_ids.filtered(
                lambda m: m.product_id == production.product_id and m.state not in ('done', 'cancel')
            ).write({
                'location_dest_id': hold.id,
                'warehouse_id': warehouse.id,
                'route_ids': [(5, 0, 0)],
            })
            production.message_post(
                body=_('QC: finished goods routed to %(loc)s for inspection (%(qcp)s).',
                       loc=hold.display_name, qcp=point.name))
        return res

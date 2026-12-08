# Part of cafe_qc. License LGPL-3.
"""Stock integration.

All quantity changes stay inside Odoo's stock engine. QC decisions only create
authorised stock moves; no quant is ever written directly.
"""

from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    qc_quarantine_loc_id = fields.Many2one(
        'stock.location', string='QC Quarantine Location',
        domain="[('usage', '=', 'internal'), ('company_id', '=', company_id)]",
        check_company=True,
        help='Rejected / restricted inventory. Created as a sibling of Stock under the warehouse view.')
    qc_locations_ready = fields.Boolean(compute='_compute_qc_locations_ready')

    def _compute_qc_locations_ready(self):
        for wh in self:
            wh.qc_locations_ready = bool(wh.wh_qc_stock_loc_id and wh.qc_quarantine_loc_id)

    def _ensure_qc_locations(self):
        """Reuse Odoo's native QC location; create only the missing quarantine location."""
        for wh in self:
            changes = {}
            if not wh.wh_qc_stock_loc_id:
                changes['wh_qc_stock_loc_id'] = self.env['stock.location'].create({
                    'name': _('Quality Control'),
                    'usage': 'internal',
                    'active': True,
                    'location_id': wh.view_location_id.id,
                    'company_id': wh.company_id.id,
                }).id
            if not wh.qc_quarantine_loc_id:
                changes['qc_quarantine_loc_id'] = self.env['stock.location'].create({
                    'name': _('Quarantine'),
                    'usage': 'internal',
                    'active': True,
                    'location_id': wh.view_location_id.id,   # sibling of Stock, not inside it
                    'company_id': wh.company_id.id,
                    'qc_is_quarantine': True,
                }).id
            if changes:
                wh.with_context(qc_system=True).write(changes)
        return True

    def action_configure_qc(self):
        """One-click setup of the required 3-step receipt / 2-step delivery routes."""
        for wh in self:
            wh._ensure_qc_locations()
            route_vals = {}
            if wh.reception_steps != 'three_steps':
                route_vals['reception_steps'] = 'three_steps'
            if wh.delivery_steps != 'pick_ship':
                route_vals['delivery_steps'] = 'pick_ship'
            if route_vals:
                wh.write(route_vals)
            wh.wh_qc_stock_loc_id.active = True
            if wh.wh_input_stock_loc_id:
                wh.wh_input_stock_loc_id.active = True
            if wh.wh_output_stock_loc_id:
                wh.wh_output_stock_loc_id.active = True
            wh.qc_quarantine_loc_id.active = True
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('QC warehouse configured'),
                'message': _('Receipts: Input → Quality Control → Stock. Deliveries: Stock → Output → Customer.'),
                'type': 'success',
                'sticky': False,
            },
        }

    @api.model_create_multi
    def create(self, vals_list):
        warehouses = super().create(vals_list)
        warehouses._ensure_qc_locations()
        return warehouses


class StockLocation(models.Model):
    _inherit = 'stock.location'

    qc_is_quarantine = fields.Boolean(string='QC Quarantine Location', default=False)
    qc_is_hold = fields.Boolean(string='QC Hold Location', default=False)


class StockMove(models.Model):
    _inherit = 'stock.move'

    qc_disposition_id = fields.Many2one('qc.disposition', string='QC Authorisation', ondelete='set null',
                                       help='Persisted proof that an approved inspection authorised this movement.')

    # ------------------------------------------------------------ helpers
    def _qc_warehouse(self):
        self.ensure_one()
        return (self.warehouse_id or self.picking_id.picking_type_id.warehouse_id
                or self.location_dest_id.warehouse_id or self.location_id.warehouse_id)

    def _qc_operation(self):
        """Classify a completed move into a QC source operation."""
        self.ensure_one()
        wh = self._qc_warehouse()
        if not wh:
            return False
        if (not self.raw_material_production_id
                and (self.production_id or self.location_id.usage == 'production')
                and self.location_dest_id == wh.wh_qc_stock_loc_id):
            return 'manufacturing'
        if self.location_dest_id == wh.wh_qc_stock_loc_id and (
                self.purchase_line_id or self.move_orig_ids.purchase_line_id
                or self.location_id == wh.wh_input_stock_loc_id):
            return 'purchase'
        if wh.pick_type_id and self.picking_type_id == wh.pick_type_id \
                and self.location_dest_id == wh.wh_output_stock_loc_id:
            return 'delivery'
        return False

    def _qc_controlled(self, operation):
        self.ensure_one()
        Point = self.env['qc.point']
        return bool(Point.find_for_operation(self.product_id, operation, self.company_id))

    def _qc_hold_or_quarantine_locations(self):
        wh = self._qc_warehouse()
        if not wh:
            return self.env['stock.location']
        return (wh.wh_qc_stock_loc_id | wh.qc_quarantine_loc_id).exists()

    # ------------------------------------------------------------ protection
    @api.constrains('state', 'location_id', 'qc_disposition_id')
    def _qc_check_restricted_source(self):
        """No stock may leave QC Hold or Quarantine without an approved disposition."""
        for move in self:
            if move.state != 'done':
                continue
            if move.location_id not in move._qc_hold_or_quarantine_locations():
                continue
            if move.qc_disposition_id:
                inspection = move.qc_disposition_id.inspection_id
                required = 'approved' if move.qc_disposition_id.kind == 'release' else 'rejected'
                if inspection.state != required:
                    raise UserError(_('Move %s is not authorised: inspection %s is %s (expected %s).',
                                      move.display_name, inspection.name, inspection.state, required))
                continue
            raise UserError(_(
                'Stock movement blocked: %(loc)s is a QC-restricted location. '
                'Goods may only be released by a QC Manager through an approved inspection (product: %(product)s).',
                loc=move.location_id.display_name, product=move.product_id.display_name))

    def _qc_check_delivery_release(self, moves=None):
        """Outgoing delivery validation requires an approved QC inspection when a QCP applies."""
        Inspection = self.env['qc.inspection']
        for move in (moves or self).filtered(lambda m: m.picking_code == 'outgoing'
                                            and m.state not in ('done', 'cancel')
                                            and not m.qc_disposition_id):
            if not move._qc_controlled('delivery'):
                continue
            picking = move.picking_id
            domain = [
                ('company_id', '=', move.company_id.id),
                ('source_type', '=', 'delivery'),
                ('product_id', '=', move.product_id.id),
                ('state', '=', 'approved'),
                ('evaluation_result', '=', 'pass'),
            ]
            lots = move.move_line_ids.mapped('lot_id')
            if lots:
                domain.append(('lot_id', 'in', lots.ids))
            else:
                domain.append(('lot_id', '=', False))
            if picking and picking.reference_ids:
                domain.append(('reference_ids', 'in', picking.reference_ids.ids))
            elif picking and picking.origin:
                domain.append(('origin', '=', picking.origin))
            approved = Inspection.search(domain, limit=1)
            if not approved:
                pending = Inspection.search([
                    ('company_id', '=', move.company_id.id),
                    ('source_type', '=', 'delivery'),
                    ('product_id', '=', move.product_id.id),
                    ('state', 'in', ('draft', 'sampling', 'testing', 'submitted', 'on_hold', 'rejected')),
                ], limit=1, order='id desc')
                detail = (_(' Inspection %s is %s.') % (pending.name, pending.state)) if pending else ''
                raise UserError(_(
                    'Delivery blocked: product %(product)s requires an approved outgoing QC inspection.'
                    '%(detail)s', product=move.product_id.display_name, detail=detail))

    # ------------------------------------------------------------ hooks
    def _push_apply(self):
        """Do not let Odoo's native QC→Stock push rule pre-release controlled goods."""
        skipped = self.filtered(
            lambda m: m.location_dest_id == m._qc_warehouse().wh_qc_stock_loc_id
            and not m.qc_disposition_id
            and (m._qc_operation() or m._qc_controlled('purchase')))
        remaining = self - skipped
        if not remaining:
            return self.env['stock.move']
        return super(StockMove, remaining)._push_apply()

    def _action_done(self, cancel_backorder=False):
        self._qc_check_delivery_release()
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        done_moves = moves.filtered(lambda m: m.state == 'done' and not m.qc_disposition_id)
        self._qc_create_inspections(done_moves)
        return moves

    def _qc_create_inspections(self, moves):
        """Consolidate done moves per (event, product, lot) and create one inspection each."""
        groups = defaultdict(lambda: self.env['stock.move'])
        for move in moves:
            operation = move._qc_operation()
            if not operation or not move._qc_controlled(operation):
                continue
            warehouse = move._qc_warehouse()
            if not warehouse:
                continue
            if operation == 'purchase' and move.location_dest_id != warehouse.wh_qc_stock_loc_id:
                continue
            if operation == 'manufacturing' and move.location_dest_id != warehouse.wh_qc_stock_loc_id:
                continue
            if operation == 'delivery' and move.location_dest_id != warehouse.wh_output_stock_loc_id:
                continue
            lots = move.move_line_ids.mapped('lot_id')
            lot = lots[:1] if len(lots) == 1 else (lots[0] if lots else self.env['stock.lot'])
            if len(lots) > 1:
                # serial numbers: one inspection per lot is not meaningful; use the first and log
                move.picking_id.message_post(
                    body=_('QC: multiple lots on move %(move)s; inspection uses %(lot)s.',
                           move=move.display_name, lot=lot.display_name))
            event_ref = move.picking_id.id if move.picking_id else move.production_id.id
            key = (operation, event_ref, move.product_id.id, lot.id)
            groups[key] |= move
        for (operation, event_ref, product_id, lot_id), move_group in groups.items():
            move = move_group[0]
            warehouse = move._qc_warehouse()
            point = self.env['qc.point'].find_for_operation(move.product_id, operation, move.company_id)
            if not point:
                continue
            if move.product_id.tracking in ('lot', 'serial') and not lot_id:
                raise UserError(_(
                    'QC-controlled product %(product)s must use lot/serial tracking before inspection.',
                    product=move.product_id.display_name))
            qty = sum(m.uom_id._compute_quantity(m.quantity, m.product_id.uom_id, round=False)
                      for m in move_group)
            source_key = f'{operation}:{move.company_id.id}:{event_ref}:{product_id}:{lot_id or 0}'
            receipt_picking = move.move_orig_ids.picking_id.filtered(
                lambda p: p.picking_type_id.code == 'incoming')[:1] or move.picking_id
            vals = {
                'company_id': move.company_id.id,
                'warehouse_id': warehouse.id,
                'source_type': operation,
                'source_key': source_key,
                'picking_id': receipt_picking.id,
                'production_id': move.production_id.id,
                'reference_ids': [(6, 0, move.reference_ids.ids)],
                'product_id': product_id,
                'lot_id': lot_id,
                'uom_id': move.product_id.uom_id.id,
                'inspection_qty': qty,
                'origin': receipt_picking.display_name if receipt_picking else (
                    move.production_id.name if move.production_id else move.display_name),
            }
            purchase_line = move.purchase_line_id or move.move_orig_ids.purchase_line_id[:1]
            if purchase_line:
                vals['partner_id'] = purchase_line.order_id.partner_id.id
                vals['sale_order_id'] = False
            elif move.sale_line_id:
                vals['partner_id'] = move.sale_line_id.order_id.partner_id.id
                vals['sale_order_id'] = move.sale_line_id.order_id.id
            self.env['qc.inspection'].sudo()._create_from_event(point, source_key, vals)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    qc_inspection_ids = fields.One2many('qc.inspection', 'picking_id', string='QC Inspections')

    def button_validate(self):
        moves = self.mapped('move_ids')
        moves._qc_check_delivery_release()
        return super().button_validate()

    def action_view_qc_inspections(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('QC Inspections'),
            'res_model': 'qc.inspection',
            'view_mode': 'list,form',
            'domain': [('picking_id', '=', self.id)],
        }

# Part of cafe_qc. License LGPL-3.
"""Installation hooks: make sure every existing warehouse has a quarantine location."""

from odoo import SUPERUSER_ID


def post_init_hook(env):
    warehouses = env['stock.warehouse'].with_context(active_test=False).search([])
    for warehouse in warehouses:
        warehouse.sudo()._ensure_qc_locations()


def uninstall_hook(env):
    """Keep locations (they may hold stock) but drop the QC link from warehouses."""
    warehouses = env['stock.warehouse'].with_context(active_test=False).search([])
    warehouses.sudo().write({'qc_quarantine_loc_id': False})

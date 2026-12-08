{
    'name': 'Cafe Quality Control',
    'version': '20.0.1.0.0',
    'category': 'Inventory/Quality',
    'summary': 'Centralized quality inspection, sampling and stock-release control for café operations',
    'description': """
Centralized Quality Control MVP for Odoo 20 Community.

Configurable tests, specifications, sampling plans and quality control points.
Generates inspections from purchase receipts, manufacturing output and delivery
staging; evaluates samples and controls stock release through Odoo's own stock
engine. No Enterprise dependencies.
    """,
    'author': 'Café QC Hackathon Team',
    'license': 'LGPL-3',
    'website': 'https://github.com/',
    'depends': [
        'stock',
        'purchase_stock',
        'mrp',
        'sale_stock',
        'mail',
    ],
    'data': [
        'security/qc_security.xml',
        'security/ir.access.csv',
        'data/qc_sequences.xml',
        'data/qc_data.xml',
        'views/qc_configuration_views.xml',
        'views/qc_inspection_views.xml',
        'views/qc_sample_views.xml',
        'views/qc_alert_views.xml',
        'views/qc_dashboard_views.xml',
        'views/stock_views.xml',
        'views/product_views.xml',
        'views/qc_menus.xml',
    ],
    'demo': [
        'demo/qc_demo.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
    'auto_install': False,
}

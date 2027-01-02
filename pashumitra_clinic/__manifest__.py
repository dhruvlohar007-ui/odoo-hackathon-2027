{
    'name': 'PashuMitra Pet Care',
    'version': '20.0.1.0.0',
    'summary': 'Unified Pet Clinic, Grooming Studio & Boarding Management System',
    'category': 'Services/Clinic',
    'author': 'Team PashuMitra',
    'depends': ['base', 'mail', 'website'],
    'data': [
        # Pankaj (uncomment after Pankaj pushes):
        # 'security/groups.xml',
        # 'security/ir.access.csv',
        # 'data/sequence_data.xml',
        # 'data/demo_data.xml',
        # Automated Crons (Dhruv):
        'data/cron_data.xml',
        # Dali:
        'views/core_views.xml',
        'views/medical_boarding_views.xml',
        'views/pharmacy_billing_views.xml',
        'views/menus.xml',
        # Priyal:
        'views/portal_templates.xml',
        'reports/clinic_reports.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'pashumitra_clinic/static/src/css/portal.css',
        ],
    },
    'application': True,
    'installable': True,
    'license': 'LGPL-3',
}
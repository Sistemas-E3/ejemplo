{
    'name': 'Asistencias en campo',
    'version': '19.0.1.38.0',
    'category': 'Human Resources/Attendances',
    'summary': 'Marcaje con reconocimiento facial y GPS desde el teléfono, ligado al proyecto y a sus horas',
    'description': """
Asistencias en campo
====================

* Kiosco personal por supervisor (y marcaje personal por trabajador) sin usuario de Odoo:
  enlace con token, teléfono aprobado por Operaciones y PIN.
* Reconocimiento facial en el navegador (face-api) con comparación en el servidor
  contra la cuadrilla del supervisor.
* Proyectos activos del día elegidos por el supervisor entre las que Operaciones le asignó.
* Geocerca por proyecto: fuera del radio el marcaje queda en revisión.
* Checador ZKTeco (ADMS): los marcajes llegan solos a Odoo.
* Cada asistencia cerrada genera su línea de horas en el proyecto.
""",
    'author': 'E3',
    'license': 'LGPL-3',
    'depends': ['hr_attendance', 'hr_timesheet', 'project', 'mail', 'base_import'],
    'data': [
        'security/field_security.xml',
        'security/ir.model.access.csv',
        'views/field_templates.xml',
        'views/hr_field_device_views.xml',
        'views/hr_employee_views.xml',
        'views/project_project_views.xml',
        'views/hr_attendance_views.xml',
        'views/hr_field_roster_views.xml',
        'views/hr_field_manual_views.xml',
        'views/hr_field_timesheet_list_views.xml',
        'views/hr_field_clock_views.xml',
        'views/hr_field_offline_views.xml',
        'views/hr_attendance_photo_views.xml',
        'views/res_config_settings_views.xml',
        'views/field_menus.xml',
        'views/attendance_report_views.xml',
        'views/field_qr_report.xml',
        'data/field_cron.xml',
        'data/import_mapping.xml',
    ],
    'pre_init_hook': '_pre_init_adopt_old_module',
    'post_init_hook': '_post_init_fix_times',
    'assets': {
        'web.assets_backend': [
            'remote_attendance/static/src/report/attendance_report.js',
            'remote_attendance/static/src/report/attendance_report.xml',
            'remote_attendance/static/src/report/attendance_report.scss',
        ],
    },
    'installable': True,
    'application': False,
}

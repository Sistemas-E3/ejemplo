{
    "name": "Vacaciones e incapacidades (LFT)",
    "summary": "Días de vacaciones por antigüedad según la Ley Federal del Trabajo, incapacidades IMSS y permisos",
    "description": """
Vacaciones e incapacidades (Ley Federal del Trabajo)
====================================================

* Fecha de ingreso en la ficha del empleado.
* En cada aniversario se asignan solos los días de vacaciones que marca el artículo 76 de la LFT
  (reforma 2023) y vencen al año.
* Ajuste manual de días ya tomados antes de usar el sistema.
* Tipos de ausencia: Vacaciones, Incapacidad (folio IMSS y documento) y Permisos con y sin goce.
* El reporte de asistencia del módulo "Asistencias en campo" muestra solas las ausencias aprobadas.
""",
    "version": "19.0.1.0.0",
    "category": "Human Resources/Time Off",
    "author": "Constructora Etres",
    "license": "LGPL-3",
    "depends": ["hr_holidays"],
    "data": [
        "data/leave_types.xml",
        "data/cron.xml",
        "views/hr_employee_views.xml",
        "views/hr_leave_views.xml",
        "views/hr_leave_allocation_views.xml",
        "views/hr_leave_type_views.xml",
    ],
    "installable": True,
    "application": False,
}

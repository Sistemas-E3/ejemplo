from odoo import _, fields, models
from odoo.addons.base.models.res_partner import _tz_get

from .hr_employee import UTC_ZONES


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    field_tz = fields.Selection(
        _tz_get, string="Zona horaria de las asistencias", config_parameter='remote_attendance.tz',
        help="Se usa para los empleados que quedaron en UTC (sin zona horaria): sin ella, sus entradas y "
             "salidas se ven con la hora UTC (6 horas adelante en México).")
    field_without_projects = fields.Boolean(
        "Registrar asistencia sin proyectos", config_parameter='remote_attendance.without_projects',
        help="El teléfono solo registra la asistencia (quién, a qué hora, foto, GPS y dispositivo), "
             "sin pedir proyecto ni generar horas en proyectos.")
    field_day_start = fields.Float("Hora de entrada", config_parameter='remote_attendance.day_start', default=7.0)
    field_day_end = fields.Float("Hora de salida", config_parameter='remote_attendance.day_end', default=17.0)
    field_late_minutes = fields.Integer(
        "Tolerancia de entrada (min)", config_parameter='remote_attendance.late_minutes', default=10,
        help="Entrar después de la hora de entrada más estos minutos es retardo. "
             "También es la tolerancia para regresar de comer.")
    field_early_minutes = fields.Integer(
        "Tolerancia de salida (min)", config_parameter='remote_attendance.early_minutes', default=10,
        help="Salir antes de la hora de salida menos estos minutos manda el día a revisión.")
    field_overtime_after = fields.Float(
        "Preguntar tiempo extra después de", config_parameter='remote_attendance.overtime_after', default=1.0,
        help="Salir esta cantidad de tiempo después de la hora de salida pregunta si es tiempo extra.")
    field_lunch_from = fields.Float("Salida a comer desde", config_parameter='remote_attendance.lunch_from', default=12.0)
    field_lunch_to = fields.Float("Salida a comer hasta", config_parameter='remote_attendance.lunch_to', default=15.0)
    field_lunch_hours = fields.Float(
        "Tiempo de comida", config_parameter='remote_attendance.lunch_hours', default=1.0,
        help="Se descuenta si no marcaron la comida. Regresar después de este tiempo más la tolerancia "
             "de entrada manda el regreso a revisión.")

    def action_field_apply_tz(self):
        """Give the zone to every employee and working schedule left in UTC, and fix the day of their
        attendances."""
        self.ensure_one()
        tz = self.field_tz or self.env['hr.employee']._field_default_tz()
        self.env['ir.config_parameter'].sudo().set_param('remote_attendance.tz', tz)
        employees = self.env['hr.employee'].sudo().with_context(active_test=False).search(
            ['|', ('tz', '=', False), ('tz', 'in', UTC_ZONES)])
        calendars = self.env['resource.calendar'].sudo().with_context(active_test=False).search(
            ['|', ('tz', '=', False), ('tz', 'in', UTC_ZONES)])
        employees.write({'tz': tz})
        calendars.write({'tz': tz})
        Attendance = self.env['hr.attendance'].sudo()
        if employees:
            attendances = Attendance.search([('employee_id', 'in', employees.ids)])
            self.env.add_to_compute(Attendance._fields['field_date'], attendances)
            attendances.flush_recordset(['field_date'])
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'success', 'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            'message': _("Zona %(tz)s puesta a %(employees)s empleados y %(calendars)s horarios que estaban en UTC.",
                         tz=tz, employees=len(employees), calendars=len(calendars))}}

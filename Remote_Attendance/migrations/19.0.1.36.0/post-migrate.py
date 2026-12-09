from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # Days of employees left in UTC now use their schedule's or company's zone.
    Attendance = env['hr.attendance']
    employees = env['hr.employee'].with_context(active_test=False).search(
        [('tz', 'in', ('UTC', 'Etc/UTC', 'GMT', 'Etc/GMT'))])
    if employees:
        env.add_to_compute(Attendance._fields['field_date'], Attendance.search([('employee_id', 'in', employees.ids)]))
        Attendance.flush_model(['field_date'])
    # Punches received with the time clock's own time ahead.
    env['hr.field.clock'].search([])._clock_fix_future_punches()

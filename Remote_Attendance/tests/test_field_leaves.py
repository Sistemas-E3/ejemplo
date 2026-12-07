from datetime import datetime

from freezegun import freeze_time

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
@freeze_time('2026-10-01 18:00:00')
class TestFieldLeaves(TransactionCase):
    """Ausencias aprobadas en Ausencias (hr_holidays) aparecen solas en el reporte de asistencia."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'hr.leave' not in cls.env:
            cls.skipTest(cls, "La app Ausencias no está instalada")
        cls.Report = cls.env['hr.field.attendance.report']
        cls.env['hr.employee'].search([]).write({'active': False})
        cls.tz = 'America/Mexico_City'
        cls.ana = cls.env['hr.employee'].create({'name': 'Ana Vacaciones', 'tz': cls.tz})
        cls.env.cr.execute("UPDATE hr_employee SET create_date = '2026-01-01' WHERE id = %s", [cls.ana.id])
        cls.ana.invalidate_recordset(['create_date'])
        cls.type_named = cls.env['hr.leave.type'].create({
            'name': 'Incapacidad prueba', 'requires_allocation': False, 'leave_validation_type': 'no_validation'})
        cls.type_permit = cls.env['hr.leave.type'].create({
            'name': 'Permiso prueba', 'requires_allocation': False, 'leave_validation_type': 'no_validation',
            'request_unit': 'hour'})

    def _leave(self, leave_type, day_from, day_to):
        return self.env['hr.leave'].with_context(leave_skip_state_check=True).create({
            'employee_id': self.ana.id, 'holiday_status_id': leave_type.id,
            'request_date_from': day_from, 'request_date_to': day_to,
        })

    def _codes(self):
        data = self.Report.get_report({'date_from': '2026-09-28', 'date_to': '2026-09-30'})
        return [c['code'] for c in next(r for r in data['rows'] if r['id'] == self.ana.id)['cells']]

    def test_approved_leave_replaces_absence(self):
        leave = self._leave(self.type_named, '2026-09-28', '2026-09-29')
        if leave.state != 'validate':
            leave.sudo().action_approve()
        self.assertEqual(self._codes(), ['I', 'I', 'F'])

    def test_not_approved_leave_is_still_absence(self):
        self.type_named.leave_validation_type = 'hr'
        self._leave(self.type_named, '2026-09-28', '2026-09-28')
        self.assertEqual(self._codes(), ['F', 'F', 'F'])

    def test_permission_to_arrive_late_is_not_late(self):
        leave = self._leave(self.type_permit, '2026-09-28', '2026-09-28')
        if leave.state != 'validate':
            leave.sudo().action_approve()
        # 09:30 Mexico City: after the 7:00 start plus tolerance.
        self.env['hr.attendance'].create({'employee_id': self.ana.id, 'check_in': datetime(2026, 9, 28, 15, 30),
                                          'check_out': datetime(2026, 9, 28, 23)})
        self.assertEqual(self._codes()[0], 'A')

    def test_type_letter_wins_over_name(self):
        if 'attendance_code' not in self.type_named._fields:
            self.skipTest("Vacaciones e incapacidades (LFT) no instalado")
        self.type_named.attendance_code = 'V'
        leave = self._leave(self.type_named, '2026-09-30', '2026-09-30')
        if leave.state != 'validate':
            leave.sudo().action_approve()
        self.assertEqual(self._codes()[2], 'V')

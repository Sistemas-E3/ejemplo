from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.etres_vacaciones.models.lft import lft_vacation_days


@tagged('post_install', '-at_install')
class TestLft(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vacation_type = cls.env.ref('etres_vacaciones.leave_type_vacaciones')
        cls.employee = cls.env['hr.employee'].create({'name': 'Carmen Antigua', 'lft_hire_date': date(2019, 3, 15)})
        cls.new_hire = cls.env['hr.employee'].create({'name': 'Recién Llegado', 'lft_hire_date': date(2026, 6, 1)})

    def _allocations(self, employee):
        return self.env['hr.leave.allocation'].search([('employee_id', '=', employee.id),
                                                       ('lft_period_start', '!=', False)], order='date_from')

    def test_law_table(self):
        expected = {0: 0, 1: 12, 2: 14, 3: 16, 4: 18, 5: 20, 6: 22, 10: 22, 11: 24, 15: 24, 16: 26,
                    20: 26, 21: 28, 25: 28, 26: 30, 30: 30, 31: 32, 35: 32}
        self.assertEqual({years: lft_vacation_days(years) for years in expected}, expected)

    @freeze_time('2026-12-07')
    def test_cron_creates_current_period_once(self):
        self.env['hr.employee']._cron_lft_allocations()
        self.env['hr.employee']._cron_lft_allocations()
        allocation = self._allocations(self.employee)
        self.assertEqual(len(allocation), 1, "One allocation per anniversary, even if the cron runs twice")
        # 7 years on 15/03/2026: 22 days, valid until the day before the next anniversary.
        self.assertEqual((allocation.number_of_days, allocation.lft_years), (22, 7))
        self.assertEqual((allocation.date_from, allocation.date_to), (date(2026, 3, 15), date(2027, 3, 14)))
        self.assertEqual(allocation.state, 'validate')
        self.assertEqual(allocation.holiday_status_id, self.vacation_type)
        self.assertFalse(self._allocations(self.new_hire), "No vacation before the first year")
        self.employee.invalidate_recordset()
        self.assertEqual((self.employee.lft_law_days, self.employee.lft_days_remaining), (22, 22))

    def test_next_anniversary_gives_new_days_and_old_expire(self):
        with freeze_time('2026-12-07'):
            self.env['hr.employee']._cron_lft_allocations()
        with freeze_time('2027-03-15'):
            self.env['hr.employee']._cron_lft_allocations()
            allocations = self._allocations(self.employee)
            self.assertEqual(allocations.mapped('number_of_days'), [22, 22])
            self.assertEqual(allocations[1].date_from, date(2027, 3, 15))
            self.employee.invalidate_recordset()
            self.assertEqual(self.employee.lft_allocation_id, allocations[1], "Only the new period counts")

    @freeze_time('2026-12-07')
    def test_days_taken_before_are_subtracted(self):
        self.env['hr.employee']._cron_lft_allocations()
        allocation = self._allocations(self.employee)
        officer = new_test_user(self.env, 'rh_vac', groups='hr_holidays.group_hr_holidays_manager')
        allocation.with_user(officer).write({'lft_taken_before': 5})
        self.assertEqual(allocation.number_of_days, 17)
        self.employee.invalidate_recordset()
        self.assertEqual(self.employee.lft_days_remaining, 17)

    @freeze_time('2026-12-07')
    def test_button_reports_missing_hire_date(self):
        nobody = self.env['hr.employee'].create({'name': 'Sin Fecha'})
        officer = new_test_user(self.env, 'rh_vac2', groups='hr_holidays.group_hr_holidays_user,hr.group_hr_user')
        action = (self.employee | nobody).with_user(officer).action_lft_compute_vacations()
        self.assertIn('Sin Fecha', action['params']['message'])
        self.assertEqual(len(self._allocations(self.employee)), 1)

    @freeze_time('2026-12-07')
    def test_leap_day_hire(self):
        leap = self.env['hr.employee'].create({'name': 'Bisiesto', 'lft_hire_date': date(2024, 2, 29)})
        leap._lft_create_period_allocation()
        allocation = self._allocations(leap)
        self.assertEqual((allocation.date_from, allocation.number_of_days), (date(2026, 2, 28), 14))

    @freeze_time('2026-12-07')
    def test_officer_adjusts_and_limits(self):
        self.env['hr.employee']._cron_lft_allocations()
        allocation = self._allocations(self.employee)
        officer = new_test_user(self.env, 'rh_oficial', groups='hr_holidays.group_hr_holidays_user,hr.group_hr_user')
        allocation.with_user(officer).write({'lft_taken_before': 2})
        self.assertEqual(allocation.number_of_days, 20)
        with self.assertRaises(ValidationError):
            allocation.with_user(officer).write({'lft_taken_before': 30})
        with self.assertRaises(ValidationError):
            allocation.with_user(officer).write({'lft_taken_before': -1})

    def test_imss_data_is_hr_only(self):
        leave = self.env['hr.leave'].create({
            'employee_id': self.employee.id, 'holiday_status_id': self.env.ref('etres_vacaciones.leave_type_incapacidad').id,
            'request_date_from': date(2026, 12, 8), 'request_date_to': date(2026, 12, 8), 'lft_imss_folio': 'X1'})
        basic = new_test_user(self.env, 'empleado_basico', groups='base.group_user')
        with self.assertRaises(AccessError):
            leave.with_user(basic).read(['lft_imss_folio'])

    def test_button_needs_time_off_officer(self):
        basic = new_test_user(self.env, 'empleado_basico2', groups='base.group_user,hr.group_hr_user')
        with self.assertRaises(Exception):
            self.employee.with_user(basic).action_lft_compute_vacations()

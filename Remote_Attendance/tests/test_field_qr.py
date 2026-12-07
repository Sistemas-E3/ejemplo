from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

TZ = 'Europe/Brussels'


@tagged('post_install', '-at_install')
@freeze_time('2026-09-28 06:00:00')
class TestFieldQr(TransactionCase):
    """Checar con QR en la tablet de oficina: solo quien lo tiene habilitado."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = cls.env['hr.field.service'].sudo()
        cls.dulce = cls.env['hr.employee'].create({'name': 'Dulce QR', 'tz': TZ, 'field_qr_enabled': True})
        cls.other = cls.env['hr.employee'].create({'name': 'Otro Sin QR', 'tz': TZ})
        cls.office = cls.env['hr.employee'].create({'name': 'Tablet', 'field_role': 'office', 'tz': TZ, 'pin': '9999'})
        cls.supervisor = cls.env['hr.employee'].create({'name': 'Supervisor', 'field_role': 'supervisor', 'tz': TZ,
                                                        'pin': '1234'})
        cls.devices = {}
        for owner in (cls.office, cls.supervisor):
            owner.action_field_regenerate_token()
            device, _key = cls.env['hr.field.device']._field_register(owner, 'Tel', 'test')
            device.action_approve()
            cls.devices[owner] = device

    def _office(self, text):
        return self.service._punch(self.office, self.devices[self.office], badge=text)

    def test_enabled_person_checks_in_with_qr(self):
        payload = self.dulce._field_qr_payload()
        self.assertTrue(payload)
        self.assertTrue(self.dulce.field_qr_image, "Printable QR is shown on the employee")
        result = self._office(payload)
        self.assertEqual((result.get('employee'), result.get('action')), (self.dulce.name, 'check_in'))
        attendance = self.env['hr.attendance'].search([('employee_id', '=', self.dulce.id)])
        self.assertEqual(len(attendance), 1)

    def test_not_enabled_is_refused(self):
        self.other.field_qr_enabled = True
        payload = self.other._field_qr_payload()
        self.other.field_qr_enabled = False
        result = self._office(payload)
        self.assertIn('no tiene habilitado', result.get('error', ''))
        self.assertFalse(self.env['hr.attendance'].search([('employee_id', '=', self.other.id)]))

    def test_unknown_or_regenerated_qr_is_refused(self):
        old = self.dulce._field_qr_payload()
        self.dulce.action_field_regenerate_qr()
        self.assertNotEqual(old, self.dulce._field_qr_payload())
        self.assertIn('QR no válido', self._office(old).get('error', ''))
        self.assertIn('QR no válido', self._office('https://x.com/gafete/AAAAAAAAAAAAAAAAAAAAAA').get('error', ''))

    def test_supervisor_phone_does_not_accept_qr(self):
        result = self.service._punch(self.supervisor, self.devices[self.supervisor],
                                     badge=self.dulce._field_qr_payload())
        self.assertIn('error', result)

    def test_badge_module_qr_is_the_attendance_qr(self):
        if not self.dulce._field_uses_badge_qr():
            self.skipTest("QR para vigencia de gafetes no instalado")
        self.assertEqual(self.dulce._field_qr_payload(), self.dulce.badge_verify_url)

    def test_print_needs_qr_enabled(self):
        with self.assertRaises(UserError):
            self.other.action_field_print_qr()
        self.env.company.external_report_layout_id = self.env.ref('web.external_layout_standard')
        action = self.dulce.action_field_print_qr()
        self.assertEqual(action['report_name'], 'Remote_Attendance.report_field_qr')
        pdf, _kind = self.env['ir.actions.report']._render_qweb_html(
            'Remote_Attendance.report_field_qr', self.dulce.ids)
        self.assertIn(b'Dulce QR', pdf)

    def test_only_attendance_admin_manages_qr(self):
        hr_user = new_test_user(self.env, 'rh_sin_asistencias', groups='hr.group_hr_user')
        old = self.dulce._field_qr_payload()
        with self.assertRaises(AccessError):
            self.dulce.with_user(hr_user).action_field_regenerate_qr()
        with self.assertRaises(AccessError):
            self.dulce.with_user(hr_user).action_field_print_qr()
        self.assertEqual(self.dulce._field_qr_payload(), old)

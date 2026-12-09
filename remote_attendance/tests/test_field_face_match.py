from freezegun import freeze_time

from odoo.tests import HttpCase, TransactionCase, tagged


def vector(x, y=0.0):
    return [x, y] + [0.0] * 126


@tagged('post_install', '-at_install')
@freeze_time('2026-09-28 10:00:00')
class TestFieldFaceMatch(TransactionCase):
    """The kiosk must not mark somebody else: lookalikes and far matches are not guessed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = cls.env['hr.field.service'].sudo()
        cls.ana = cls.env['hr.employee'].create({'name': 'Ana'})
        cls.bea = cls.env['hr.employee'].create({'name': 'Bea'})
        cls.carla = cls.env['hr.employee'].create({'name': 'Carla'})
        cls.env['hr.field.face'].create([
            {'employee_id': cls.ana.id, 'descriptor': str(vector(0.0))},
            {'employee_id': cls.ana.id, 'descriptor': str(vector(0.05))},
            {'employee_id': cls.bea.id, 'descriptor': str(vector(0.0, 0.5))},
            {'employee_id': cls.carla.id, 'descriptor': str(vector(3.0))},
        ])
        cls.people = cls.ana | cls.bea | cls.carla

    def test_clear_match(self):
        employee, distance, reasons = self.service._match_face(vector(0.02), self.people)
        self.assertEqual(employee, self.ana)
        self.assertAlmostEqual(distance, 0.02, places=3)
        self.assertFalse(reasons)

    def test_too_far_is_nobody(self):
        employee, _distance, reasons = self.service._match_face(vector(1.5), self.people)
        self.assertFalse(employee)
        self.assertFalse(reasons)

    def test_lookalikes_are_not_guessed(self):
        # Halfway between Ana and Bea: Ana is closer by less than the margin.
        employee, _distance, reasons = self.service._match_face(vector(0.0, 0.23), self.people)
        self.assertFalse(employee, "Two people almost equally close: nobody is chosen")
        self.assertIn('otra persona', reasons[0])

    def test_several_photos_of_one_person_do_not_count_as_lookalikes(self):
        # Ana has two photos close to each other; the second closest *person* is Bea, far away.
        employee, _distance, _reasons = self.service._match_face(vector(0.03), self.people)
        self.assertEqual(employee, self.ana)

    def test_far_match_goes_to_review(self):
        employee, _distance, reasons = self.service._match_face(vector(3.43), self.people)
        self.assertEqual(employee, self.carla)
        self.assertIn('Reconocimiento dudoso', reasons[0])

    def test_settings_from_parameters(self):
        self.env['ir.config_parameter'].sudo().set_param('remote_attendance.face_margin', '0')
        employee, _distance, _reasons = self.service._match_face(vector(0.0, 0.23), self.people)
        self.assertEqual(employee, self.ana)
        self.env['ir.config_parameter'].sudo().set_param('remote_attendance.face_threshold', 'abc')
        self.assertEqual(self.service._face_threshold(), 0.45)

    def test_similar_faces(self):
        face = self.bea.field_face_ids
        self.assertIn('Ana', face.similar_text)
        self.assertFalse(self.carla.field_face_ids.similar_text)
        action = self.env['hr.employee'].action_field_similar_faces()
        self.assertIn('Ana y Bea', action['params']['message'])
        self.assertNotIn('Carla', action['params']['message'])


@tagged('post_install', '-at_install')
class TestFieldFaceEnroll(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ana = cls.env['hr.employee'].create({'name': 'Ana', 'field_face_consent_date': '2026-01-01'})
        cls.bea = cls.env['hr.employee'].create({'name': 'Bea', 'field_face_consent_date': '2026-01-01'})
        cls.env['hr.field.face'].create({'employee_id': cls.ana.id, 'descriptor': str(vector(0.0))})

    def _save(self, employee, descriptors):
        self.authenticate('admin', 'admin')
        return self.make_jsonrpc_request(f'/campo/enrolar/{employee.id}/guardar', {'descriptors': descriptors})

    def test_photo_like_somebody_else_is_refused(self):
        result = self._save(self.bea, [vector(0.1, 0.2)])
        self.assertIn('Ana', result['error'])
        self.assertFalse(self.bea.field_face_ids)

    def test_photos_of_two_people_are_refused(self):
        result = self._save(self.bea, [vector(5.0), vector(6.0)])
        self.assertIn('misma persona', result['error'])

    def test_photos_unlike_the_saved_ones_are_refused(self):
        result = self._save(self.ana, [vector(-1.0)])
        self.assertIn('misma persona', result['error'])

    def test_good_photos_are_saved(self):
        result = self._save(self.bea, [vector(5.0), vector(5.1)])
        self.assertEqual(result['count'], 2)

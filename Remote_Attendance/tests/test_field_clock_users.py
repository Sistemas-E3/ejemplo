from odoo.tests import HttpCase, TransactionCase, tagged

TZ = 'America/Mexico_City'


@tagged('post_install', '-at_install')
class TestFieldClockUsers(TransactionCase):
    """Users already registered on the clock (with their face) are read and matched with Odoo employees."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clock = cls.env['hr.field.clock']._clock_seen('CQZ7231560099')
        cls.clock.action_approve()
        Employee = cls.env['hr.employee']
        cls.supervisor = Employee.create({'name': 'Juan Supervisor', 'field_role': 'supervisor', 'tz': TZ})
        cls.by_number = Employee.create({'name': 'Pedro Trabajador', 'field_role': 'worker', 'tz': TZ,
                                         'barcode': '1042', 'field_supervisor_id': cls.supervisor.id})
        cls.by_name = Employee.create({'name': 'José Luis Pérez López', 'field_role': 'worker', 'tz': TZ,
                                       'barcode': '2001', 'field_supervisor_id': cls.supervisor.id})
        cls.by_cut_name = Employee.create({'name': 'María Guadalupe Hernández Martínez', 'tz': TZ})
        cls.office = Employee.create({'name': 'Ana Oficina', 'tz': TZ, 'barcode': '3003'})

    def _user(self, pin):
        return self.clock.user_ids.filtered(lambda u: u.pin == pin)

    def test_read_users_sends_query(self):
        self.clock.action_read_users()
        self.assertEqual(self.clock.command_ids.mapped('command'), ['DATA QUERY USERINFO'])
        self.assertTrue(self.clock.users_requested_on)

    def test_users_are_matched_by_number_name_and_card(self):
        body = "\n".join([
            "USER PIN=1042\tName=PEDRO T\tPri=0\tPasswd=\tCard=\tGrp=1\tTZ=0000000100000000",
            "USER PIN=7\tName=PEREZ LOPEZ JOSE LUIS\tPri=0\tPasswd=\tCard=[0000000000]\tGrp=1",
            "USER PIN=8\tName=Maria Guadalupe Hernande\tPri=0\tPasswd=\tCard=\tGrp=1",
            "USER PIN=9\tName=Alguien\tPri=0\tPasswd=\tCard=[0000003003]\tGrp=1",
            "USER PIN=10\tName=Nadie Conocido\tPri=0\tPasswd=\tCard=\tGrp=1",
            "FACE PIN=7\tFID=0\tSIZE=1000\tVALID=1\tTMP=AAAA",
            "FP PIN=10\tFID=6\tSize=500\tValid=1\tTMP=BBBB",
            "OPLOG 4\t0\t2026-09-28 07:00:00\t0\t0\t0\t0",
        ])
        self.assertEqual(self.clock._clock_store_users(body), 5)
        self.assertEqual(self.clock.user_count, 5)
        self.assertEqual((self._user('1042').employee_id, self._user('1042').match), (self.by_number, 'number'))
        self.assertEqual((self._user('7').employee_id, self._user('7').match), (self.by_name, 'name'))
        self.assertEqual(self._user('8').employee_id, self.by_cut_name)
        self.assertEqual((self._user('9').employee_id, self._user('9').match), (self.office, 'card'))
        self.assertFalse(self._user('10').employee_id)
        self.assertEqual(self.clock.unmatched_user_count, 1)
        self.assertTrue(self._user('7').has_face)
        self.assertTrue(self._user('10').has_finger)
        self.assertFalse(self._user('7').card)

    def test_push3_users(self):
        body = "user uid=1\tcardno=\tpin=7\tpassword=\tgroup=1\tname=Jose Luis Perez Lopez\tprivilege=0\n" \
               "biodata pin=7\tno=0\tindex=0\tvalid=1\tduress=0\ttype=9\tmajorver=5\tminorver=8\tformat=0\ttmp=CCC\n"
        self.clock._clock_store_users(body)
        self.assertEqual(self._user('7').employee_id, self.by_name)
        self.assertTrue(self._user('7').has_face)

    def test_spaces_instead_of_tabs(self):
        self.clock._clock_store_users("USER PIN=7 Name=Jose Luis Perez Lopez Pri=0 Passwd= Card= Grp=1")
        self.assertEqual(self._user('7').name, 'Jose Luis Perez Lopez')
        self.assertEqual(self._user('7').employee_id, self.by_name)

    def test_ambiguous_name_is_not_matched(self):
        self.env['hr.employee'].create({'name': 'Jose Luis Perez Lopez', 'tz': TZ})
        self.clock._clock_store_users("USER PIN=7\tName=Jose Luis Perez Lopez\tPri=0")
        self.assertFalse(self._user('7').employee_id)

    def test_punches_go_to_the_matched_employee(self):
        # The punch arrives before anybody matched user 55: it waits with an error and the number shows up.
        self.clock._clock_receive("55\t2026-09-28 07:00:00\t0\t15\n")
        log = self.clock.log_ids
        self.assertEqual(log.state, 'error')
        user = self._user('55')
        self.assertTrue(user)
        self.assertEqual(user.error_count, 1)
        # Operations chooses the employee: the punch is assigned at once, and so are the next ones.
        user.employee_id = self.by_name
        self.assertEqual(user.match, 'manual')
        self.assertEqual(log.state, 'entry')
        self.assertEqual(log.employee_id, self.by_name)
        self.clock._clock_receive("55\t2026-09-28 17:00:00\t1\t15\n")
        attendance = self.env['hr.attendance'].search([('employee_id', '=', self.by_name.id)])
        self.assertEqual(len(attendance), 1)
        self.assertTrue(attendance.check_out)

    def test_manual_match_wins_over_number(self):
        # On this clock, user 1042 is somebody else than the employee with badge 1042 in Odoo.
        self.clock._clock_store_users("USER PIN=1042\tName=Otra Persona\tPri=0")
        self._user('1042').employee_id = self.office
        self.clock.action_match_users()
        self.assertEqual(self._user('1042').employee_id, self.office)
        self.clock._clock_receive("1042\t2026-09-28 07:00:00\t0\t15\n")
        self.assertEqual(self.clock.log_ids.employee_id, self.office)

    def test_read_again_keeps_manual_and_updates_name(self):
        self.clock._clock_store_users("USER PIN=10\tName=Nadie\tPri=0")
        self._user('10').employee_id = self.office
        self.clock._clock_store_users("USER PIN=10\tName=Nadie Cambiado\tPri=0")
        self.assertEqual(len(self._user('10')), 1)
        self.assertEqual(self._user('10').name, 'Nadie Cambiado')
        self.assertEqual(self._user('10').employee_id, self.office)

    def test_send_employees_skips_matched_and_taken_numbers(self):
        # Pérez is already on the clock as user 7 and number 2001 belongs to somebody else there.
        self.clock._clock_store_users("USER PIN=7\tName=Jose Luis Perez Lopez\tPri=0\nUSER PIN=1042\tName=Otro\tPri=0")
        self._user('1042').employee_id = self.office
        self.clock.action_send_employees()
        sent = self.clock.command_ids.mapped('command')
        self.assertFalse([c for c in sent if 'Pérez' in c or 'Perez' in c])
        self.assertFalse([c for c in sent if 'PIN=1042' in c])
        self.assertFalse([c for c in sent if 'Ana Oficina' in c])

    def test_remove_archived_uses_clock_number(self):
        self.clock._clock_store_users("USER PIN=7\tName=Jose Luis Perez Lopez\tPri=0")
        self.by_name.action_archive()
        self.clock.action_remove_archived()
        sent = self.clock.command_ids.mapped('command')
        self.assertIn("DATA DELETE USERINFO PIN=7", sent)
        self.assertIn("DATA DELETE USERINFO PIN=2001", sent)

    def test_old_query_refused_asks_push3(self):
        self.clock.action_read_users()
        command = self.clock.command_ids
        self.clock._clock_next_commands()
        self.clock._clock_command_results(f"ID={command.id}&Return=-1002&CMD=DATA")
        self.assertEqual(command.state, 'error')
        self.assertIn("DATA QUERY tablename=user,fielddesc=*,filter=*", self.clock.command_ids.mapped('command'))
        new = self.clock.command_ids - command
        self.clock._clock_next_commands()
        self.clock._clock_command_results(f"ID={new.id}&Return=12&CMD=DATA")
        self.assertEqual(new.state, 'done')


@tagged('post_install', '-at_install')
class TestFieldClockUsersHttp(HttpCase):

    def test_clock_posts_users(self):
        clock = self.env['hr.field.clock']._clock_seen('CQZ7231560098')
        clock.action_approve()
        self.env['hr.employee'].create({'name': 'Jose Luis Perez Lopez', 'tz': TZ})
        response = self.url_open('/iclock/cdata?SN=CQZ7231560098&table=OPERLOG&Stamp=1',
                                 data="USER PIN=7\tName=Jose Luis Perez Lopez\tPri=0\tPasswd=\tCard=\tGrp=1\n".encode())
        self.assertEqual(response.text, "OK")
        response = self.url_open('/iclock/querydata?SN=CQZ7231560098&type=tabledata&tablename=user&count=1',
                                 data="user uid=2\tpin=8\tname=Nadie\tprivilege=0\n".encode())
        self.assertEqual(response.text, "user=1")
        self.assertEqual(sorted(clock.user_ids.mapped('pin')), ['7', '8'])
        self.assertTrue(clock.user_ids.filtered(lambda u: u.pin == '7').employee_id)


@tagged('post_install', '-at_install')
class TestFieldClockIp(TransactionCase):

    def test_allowed_ips(self):
        Clock = self.env['hr.field.clock']
        clock = Clock._clock_seen('CQZ7231560097', '10.0.0.5')
        clock.write({'state': 'approved', 'allowed_ips': '201.1.1.1, 201.1.1.2'})
        self.assertFalse(Clock._clock_seen('CQZ7231560097', '10.0.0.5'))
        self.assertEqual(Clock._clock_seen('CQZ7231560097', '201.1.1.2'), clock)
        self.assertEqual(clock.last_ip, '201.1.1.2')

from datetime import datetime, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.addons.base.models.res_partner import _tz_get

from .hr_field_clock_user import USER_QUERY, USER_QUERY_V3, parse_clock_line
from .hr_field_service import REPEAT_MINUTES

MAX_PENDING_CLOCKS = 5
# A punch can arrive a few minutes late, never hours ahead: beyond this, the clock's own time is wrong.
CLOCK_DRIFT_TOLERANCE = timedelta(minutes=10)


def _clock_drift_minutes(delta):
    """Hours (in half hours) that a clock is ahead, from a punch that came ``delta`` ahead of now."""
    return int(round(delta.total_seconds() / 1800.0)) * 30


class HrFieldClock(models.Model):
    """A ZKTeco time clock that sends its punches to Odoo by itself (ADMS / PUSH protocol)."""
    _name = 'hr.field.clock'
    _description = "Checador (asistencias en campo)"
    _inherit = ['mail.thread']
    _order = 'state desc, name'

    name = fields.Char("Checador", required=True, default="Checador", tracking=True)
    serial = fields.Char("Número de serie", required=True, copy=False, index=True, tracking=True,
                         help="El S/N que aparece en el checador (Menú › Información del sistema).")
    state = fields.Selection([
        ('pending', "Pendiente de aprobar"),
        ('approved', "Aprobado"),
        ('revoked', "Revocado"),
    ], default='pending', required=True, tracking=True)
    tz = fields.Selection(_tz_get, string="Zona horaria", required=True, default='America/Mexico_City',
                          help="La hora que muestra el checador se interpreta en esta zona.")
    time_offset = fields.Integer(
        "Reloj adelantado (minutos)", readonly=True, copy=False, tracking=True,
        help="Minutos que el reloj del checador va adelantado respecto a la hora real de su zona horaria. "
             "Odoo lo detecta solo cuando llega un marcaje con hora del futuro y se los resta a sus marcajes; "
             "vuelve a 0 cuando el checador manda un marcaje con la hora correcta.")
    time_offset_text = fields.Char(compute='_compute_time_offset_text')
    department_ids = fields.Many2many(
        'hr.department', 'hr_field_clock_department_rel', 'clock_id', 'department_id',
        string="Departamentos que checan aquí", tracking=True,
        help="Vacío = todos. Con departamentos, solo su personal (y el de sus subdepartamentos) se manda a "
             "este checador y sus marcajes cuentan; los demás quedan como ignorados.")
    last_seen = fields.Datetime("Última conexión", readonly=True)
    last_ip = fields.Char("Última IP", readonly=True)
    allowed_ips = fields.Char(
        "IP permitidas", tracking=True,
        help="Opcional. Separadas por coma. Con IP, Odoo solo acepta a este checador desde esas direcciones "
             "(útil cuando el checador sale a internet con IP fija). Vacío = desde cualquier dirección.")
    att_stamp = fields.Char(readonly=True, copy=False)
    log_ids = fields.One2many('hr.field.clock.log', 'clock_id', string="Registros")
    command_ids = fields.One2many('hr.field.clock.command', 'clock_id', string="Órdenes")
    pending_command_count = fields.Integer("Órdenes por enviar", compute='_compute_log_count')
    log_count = fields.Integer("Número de registros", compute='_compute_log_count')
    error_count = fields.Integer("Con error", compute='_compute_log_count')
    user_ids = fields.One2many('hr.field.clock.user', 'clock_id', string="Usuarios del checador")
    user_count = fields.Integer("Usuarios", compute='_compute_user_count')
    unmatched_user_count = fields.Integer("Sin empleado", compute='_compute_user_count')
    users_requested_on = fields.Datetime("Usuarios pedidos el", readonly=True, copy=False)
    users_read_on = fields.Datetime("Usuarios leídos el", readonly=True, copy=False)

    _sql_constraints = [('serial_unique', 'unique(serial)', "Ya hay un checador con ese número de serie.")]

    def _compute_log_count(self):
        Log = self.env['hr.field.clock.log']
        for clock in self:
            clock.log_count = Log.search_count([('clock_id', '=', clock.id)])
            clock.error_count = Log.search_count([('clock_id', '=', clock.id), ('state', '=', 'error')])
            clock.pending_command_count = len(clock.command_ids.filtered(lambda c: c.state in ('pending', 'sent')))

    @api.depends('time_offset')
    def _compute_time_offset_text(self):
        for clock in self:
            minutes = abs(clock.time_offset)
            clock.time_offset_text = f"{minutes // 60}:{minutes % 60:02d} h" if minutes else False

    @api.depends('user_ids.employee_id')
    def _compute_user_count(self):
        for clock in self:
            clock.user_count = len(clock.user_ids)
            clock.unmatched_user_count = len(clock.user_ids.filtered(lambda u: not u.employee_id))

    def action_approve(self):
        self.write({'state': 'approved'})

    def action_revoke(self):
        self.write({'state': 'revoked'})

    def action_view_logs(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('Remote_Attendance.hr_field_clock_log_action')
        action['domain'] = [('clock_id', '=', self.id)]
        return action

    def action_view_users(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('Remote_Attendance.hr_field_clock_user_action')
        action['domain'] = [('clock_id', '=', self.id)]
        action['context'] = {'default_clock_id': self.id}
        return action

    def action_read_users(self):
        """Ask the clock for the people registered on it (number, name, card). Nothing on the clock changes:
        it answers on its next connection and each one is matched with an Odoo employee."""
        for clock in self:
            clock._clock_queue([USER_QUERY])
            clock.users_requested_on = fields.Datetime.now()
        return self._clock_notify(_("El checador mandará su lista de usuarios en su siguiente conexión (menos de un "
                                    "minuto si está prendido). Después revisa la pestaña Usuarios del checador."))

    def action_match_users(self):
        """Match again every clock user that was not matched by hand."""
        self.mapped('user_ids')._clock_auto_match(again=True)

    def _clock_employee_for(self, key):
        """Employee of a clock user number: the match reviewed by Operations first, then the employee
        whose registration number or "ID de credencial" is that number."""
        self.ensure_one()
        user = self.env['hr.field.clock.user'].sudo().search(
            [('clock_id', '=', self.id), ('pin', '=', key), ('employee_id', '!=', False)], limit=1)
        if user and user.employee_id.active:
            return user.employee_id
        return self.env['hr.employee'].sudo()._field_clock_employee(key)

    def _clock_store_users(self, body):
        """Save the users the clock sent (``USER PIN=..`` on PUSH 2.x, ``user pin=..`` on 3.x) and match
        them. Fingerprints and faces only mark that the person has them; they are not stored.
        Return the number of users read."""
        self.ensure_one()
        User = self.env['hr.field.clock.user'].sudo()
        now = fields.Datetime.now()
        existing = {u.pin: u for u in self.user_ids}
        new_vals, touched = {}, User.browse()
        for line in (body or '').splitlines():
            kind, values = parse_clock_line(line)
            pin = (values.get('pin') or '').strip()[:32]
            if not pin:
                continue
            vals = {}
            if kind == 'user':
                name = ' '.join((values.get('name') or '').split())[:64]
                card = (values.get('card') or values.get('cardno') or '').strip('[] ')
                card = card.lstrip('0') if card.strip('0') else ''
                vals = {'name': name or False, 'card': card[:32] or False, 'read_on': now}
            elif kind in ('fp', 'templatev10'):
                vals = {'has_finger': True}
            elif kind == 'face':
                vals = {'has_face': True}
            elif kind == 'biodata':
                vals = {'has_finger': True} if values.get('type') == '1' else {'has_face': True}
            else:
                continue
            if pin in existing:
                existing[pin].write(vals)
                touched |= existing[pin]
            else:
                new_vals.setdefault(pin, {'clock_id': self.id, 'pin': pin}).update(vals)
        created = User.create(list(new_vals.values()))
        # A new name or card may give a match that was missing.
        touched.filtered(lambda u: not u.employee_id)._clock_auto_match()
        count = len(touched.filtered('read_on') | created.filtered('read_on'))
        if count:
            self.users_read_on = now
        return count

    def _clock_users(self):
        """Employees that should be on the clocks: active, with a registration number or badge."""
        domain = [('field_role', 'in', (False, 'supervisor', 'worker', 'staff'))]
        if len(self) == 1 and self.department_ids:
            domain.append(('department_id', 'child_of', self.department_ids.ids))
        employees = self.env['hr.employee'].sudo().search(domain)
        return employees.filtered(lambda e: self._clock_pin(e))

    def _clock_allows(self, employee):
        """True when ``employee`` may punch at this clock (by its departments; none set = everybody)."""
        self.ensure_one()
        if not self.department_ids:
            return True
        allowed = self.env['hr.department'].sudo().search([('id', 'child_of', self.department_ids.ids)])
        return employee.department_id in allowed

    def action_send_employees(self):
        """Create or update every active employee on the clock (number and name). Faces and fingerprints
        are still registered on the clock itself.

        Employees already matched with a user of the clock are left alone (they are there, with their face),
        and so is any number that the clock already uses for somebody else."""
        total = skipped = 0
        for clock in self:
            matched = clock.user_ids.filtered('employee_id')
            used = {u.pin: u.employee_id for u in matched}
            employees = clock._clock_users() - matched.mapped('employee_id')
            send = employees.filtered(lambda e: used.get(self._clock_pin(e), e) == e)
            skipped += len(employees) - len(send)
            total += len(send)
            clock._clock_queue([clock._clock_user_command(e) for e in send])
        message = _("Se mandarán %s empleados al checador en su siguiente conexión.", total)
        if skipped:
            message += " " + _("%s no se mandan porque su número ya es de otra persona en el checador.", skipped)
        return self._clock_notify(message)

    def action_remove_archived(self):
        """Delete from the clock the employees archived in Odoo (with the number they have on the clock)."""
        archived = self.env['hr.employee'].sudo().with_context(active_test=False).search([('active', '=', False)])
        total = 0
        for clock in self:
            pins = {u.pin for u in clock.user_ids if u.employee_id in archived}
            pins |= {self._clock_pin(e) for e in archived if self._clock_pin(e)}
            # A number that the clock uses for an active employee is not deleted.
            pins -= {u.pin for u in clock.user_ids if u.employee_id.active}
            total += len(pins)
            clock._clock_queue([f"DATA DELETE USERINFO PIN={pin}" for pin in sorted(pins)])
        return self._clock_notify(_("Se quitarán %s empleados dados de baja del checador.", total))

    @api.model
    def _clock_pin(self, employee):
        return ''.join(ch for ch in (employee.field_key or '') if ch.isalnum())[:24]

    @api.model
    def _clock_user_command(self, employee):
        name = ' '.join((employee.name or '').split())[:24]
        return f"DATA UPDATE USERINFO PIN={self._clock_pin(employee)}\tName={name}\tPri=0\tPasswd=\tCard=\tGrp=1\tTZ=0000000100000000\tVerify=0"

    def _clock_queue(self, commands):
        self.ensure_one()
        self.env['hr.field.clock.command'].sudo().create(
            [{'clock_id': self.id, 'command': command} for command in commands])

    def _clock_notify(self, message):
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': message, 'type': 'success'}}

    def _clock_next_commands(self, limit=50):
        """Commands for the clock's /iclock/getrequest, marked as sent."""
        self.ensure_one()
        commands = self.env['hr.field.clock.command'].sudo().search(
            [('clock_id', '=', self.id), ('state', '=', 'pending')], order='id', limit=limit)
        commands.write({'state': 'sent', 'sent_on': fields.Datetime.now()})
        return "\n".join(f"C:{c.id}:{c.command}" for c in commands)

    def _clock_command_results(self, body):
        """Lines like ``ID=12&Return=0&CMD=DATA`` sent by the clock to /iclock/devicecmd."""
        self.ensure_one()
        Command = self.env['hr.field.clock.command'].sudo()
        for line in (body or '').splitlines():
            values = dict(part.split('=', 1) for part in line.strip().split('&') if '=' in part)
            if not values.get('ID', '').isdigit():
                continue
            command = Command.search([('id', '=', int(values['ID'])), ('clock_id', '=', self.id)])
            if command:
                code = values.get('Return', '').strip()
                ok = code == '0'
                if command.command == USER_QUERY_V3:
                    # PUSH 3.x answers with the number of users sent.
                    ok = code.isdigit()
                elif command.command == USER_QUERY and not ok:
                    # The clock does not know the old order: ask with the new one.
                    self._clock_queue([USER_QUERY_V3])
                command.write({'state': 'done' if ok else 'error', 'return_code': code[:16]})

    @api.model
    def _clock_seen(self, serial, ip=None):
        """The clock that is talking to Odoo; an unknown serial number is left pending for Operations."""
        serial = (serial or '').strip()[:64]
        if not serial:
            return self.browse()
        clock = self.sudo().search([('serial', '=', serial)], limit=1)
        if not clock:
            if self.sudo().search_count([('state', '=', 'pending')]) >= MAX_PENDING_CLOCKS:
                return self.browse()
            clock = self.sudo().create({'name': _("Checador %s", serial), 'serial': serial})
        if not clock._clock_ip_allowed(ip):
            return self.browse()
        clock.write({'last_seen': fields.Datetime.now(), 'last_ip': (ip or '')[:64]})
        return clock

    def _clock_ip_allowed(self, ip):
        """The number of series travels in plain sight; with fixed IPs set, another address is refused."""
        self.ensure_one()
        allowed = {part.strip() for part in (self.allowed_ips or '').replace(';', ',').split(',') if part.strip()}
        return not allowed or (ip or '').strip() in allowed

    def _clock_read_time(self, text):
        """The time written by the clock (its own clock, in its zone) in UTC, without correcting it."""
        self.ensure_one()
        local = datetime.strptime(text.strip(), '%Y-%m-%d %H:%M:%S')
        return pytz.timezone(self.tz).localize(local).astimezone(pytz.utc).replace(tzinfo=None)

    def _clock_to_utc(self, text):
        self.ensure_one()
        return self._clock_read_time(text) - timedelta(minutes=self.time_offset)

    def _clock_learn_offset(self, times):
        """Learn how far ahead the clock's own time is from the punches it just sent (UTC, uncorrected).

        The clock sends each punch at the moment (Realtime=1), so the newest one is about "now": hours ahead
        means its clock is wrong (for example set to UTC, or to another zone than the one chosen here).
        A newest punch close to now means the clock is right again. An older punch resent later is still
        ahead, but by less: it only says the clock is at least that much ahead, which is already known."""
        self.ensure_one()
        if not times:
            return
        delta = max(times) - fields.Datetime.now()
        if delta > timedelta(minutes=self.time_offset) + CLOCK_DRIFT_TOLERANCE:
            self.time_offset = _clock_drift_minutes(delta)
        elif abs(delta) <= CLOCK_DRIFT_TOLERANCE and self.time_offset:
            self.time_offset = 0

    def _clock_receive(self, body, stamp=None):
        """Save the ATTLOG lines sent by the clock and turn them into attendances. Return the lines read."""
        self.ensure_one()
        Log = self.env['hr.field.clock.log'].sudo()
        logs = Log.browse()
        lines = [line for line in (body or '').splitlines() if line.strip()]
        punches = []
        for line in lines:
            parts = line.split('\t')
            if len(parts) < 2:
                continue
            try:
                punches.append((parts, self._clock_read_time(parts[1])))
            except ValueError:
                continue
        self._clock_learn_offset([raw for parts, raw in punches])
        shift = timedelta(minutes=self.time_offset)
        for parts, raw in punches:
            key = parts[0].strip()[:32]
            when = raw - shift
            # The clock resends what it is not sure we got: the same punch is saved once.
            if Log.search_count([('clock_id', '=', self.id), ('employee_key', '=', key), ('punch_time', '=', when)]):
                continue
            logs |= Log.create({
                'clock_id': self.id,
                'employee_key': key,
                'punch_time': when,
                'device_status': parts[2].strip()[:8] if len(parts) > 2 else False,
                'verify': parts[3].strip()[:8] if len(parts) > 3 else False,
            })
        if stamp:
            self.att_stamp = stamp[:32]
        logs._clock_process()
        return len(lines)


    def action_fix_punch_times(self):
        count = self._clock_fix_future_punches()
        if count:
            message = _("Se corrigió la hora de %s marcajes que llegaron con el reloj del checador adelantado.", count)
        else:
            message = _("No hay marcajes con hora adelantada.")
        return self._clock_notify(message)

    def _clock_fix_future_punches(self):
        """Fix the punches that were saved with the clock's time ahead (before Odoo corrected it by itself).

        A punch cannot be later than the moment it reached Odoo: the hours (in half hours) it came ahead
        are taken off. Its attendances are made again from the punches, as if they had come right; an
        attendance that also has a mark from another way (phone, office) only gets its time moved.
        Return the number of punches fixed."""
        Log = self.env['hr.field.clock.log'].sudo()
        Attendance = self.env['hr.attendance'].sudo()
        bad = Log.search([('clock_id', 'in', self.ids)]).filtered(
            lambda l: l.create_date and l.punch_time - l.create_date > CLOCK_DRIFT_TOLERANCE)
        if not bad:
            return 0
        moved = {}
        for log in bad:
            new = log.punch_time - timedelta(minutes=_clock_drift_minutes(log.punch_time - log.create_date))
            moved[log.id] = (log.punch_time, new)
            log.punch_time = new
        attendances = bad.mapped('attendance_id')
        from_clock = attendances.filtered(
            lambda a: a.in_field_clock_id and (not a.check_out or a.out_field_clock_id or a.check_out == a.check_in))
        for attendance in attendances - from_clock:
            for log in bad.filtered(lambda l: l.attendance_id == attendance):
                old, new = moved[log.id]
                vals = {name: new for name in ('check_in', 'check_out') if attendance[name] == old}
                if vals:
                    attendance.write(vals)
        redo = bad.filtered(lambda l: l.state in ('error', 'new') or l.attendance_id in from_clock)
        redo |= Log.search([('attendance_id', 'in', from_clock.ids)])
        redo.write({'state': 'new', 'attendance_id': False, 'result': False})
        from_clock.unlink()
        redo._clock_process()
        for clock in bad.mapped('clock_id'):
            clock.message_post(body=_("Se corrigió la hora de %s marcajes que llegaron con el reloj adelantado.",
                                      len(bad.filtered(lambda l: l.clock_id == clock))))
        return len(bad)

class HrFieldClockCommand(models.Model):
    """An order for the clock (create or delete a user); the clock picks it up on its next connection."""
    _name = 'hr.field.clock.command'
    _description = "Orden para el checador"
    _order = 'id desc'
    _rec_name = 'command'

    clock_id = fields.Many2one('hr.field.clock', "Checador", required=True, ondelete='cascade', index=True)
    command = fields.Char("Orden", required=True)
    state = fields.Selection([
        ('pending', "Por enviar"),
        ('sent', "Enviada"),
        ('done', "Hecha"),
        ('error', "Con error"),
    ], string="Estado", default='pending', required=True, index=True)
    sent_on = fields.Datetime("Enviada el", readonly=True)
    return_code = fields.Char("Respuesta del checador", readonly=True)


class HrFieldClockLog(models.Model):
    """Every punch the clock sent, as it came, and what Odoo did with it."""
    _name = 'hr.field.clock.log'
    _description = "Registro del checador"
    _order = 'punch_time desc, id desc'
    _rec_name = 'employee_key'

    clock_id = fields.Many2one('hr.field.clock', "Checador", required=True, ondelete='cascade', index=True)
    employee_key = fields.Char("Clave en el checador", required=True, index=True)
    employee_id = fields.Many2one('hr.employee', "Empleado", readonly=True)
    punch_time = fields.Datetime("Hora", required=True, index=True)
    device_status = fields.Char("Estado en el checador", readonly=True)
    verify = fields.Char("Verificación", readonly=True, help="1 huella, 15 rostro, 4 tarjeta, 0 contraseña.")
    state = fields.Selection([
        ('new', "Por procesar"),
        ('entry', "Entrada"),
        ('exit', "Salida"),
        ('ignored', "Ignorado"),
        ('error', "Con error"),
    ], string="Resultado", default='new', required=True, index=True)
    result = fields.Char("Detalle", readonly=True)
    attendance_id = fields.Many2one('hr.attendance', "Asistencia", readonly=True, ondelete='set null')

    def _clock_process(self):
        service = self.env['hr.field.service'].sudo()
        User = self.env['hr.field.clock.user'].sudo()
        for log in self.sorted(lambda l: (l.punch_time, l.id)):
            employee = log.clock_id._clock_employee_for(log.employee_key)
            if not employee:
                # The number shows up in Usuarios del checador so Operations can say whose it is.
                if not User.search_count([('clock_id', '=', log.clock_id.id), ('pin', '=', log.employee_key)]):
                    User.with_context(clock_no_reprocess=True).create(
                        {'clock_id': log.clock_id.id, 'pin': log.employee_key})
                log.write({'state': 'error', 'employee_id': False, 'result': _(
                    "El usuario %s del checador no está empatado con ningún empleado: elígelo en el checador, "
                    "pestaña Usuarios del checador.", log.employee_key)})
                continue
            if not log.clock_id._clock_allows(employee):
                log.write({'state': 'ignored', 'employee_id': employee.id, 'attendance_id': False, 'result': _(
                    "Su departamento (%s) no checa en este checador.", employee.department_id.name or _("sin departamento"))})
                continue
            try:
                with self.env.cr.savepoint():
                    state, result, attendance = service._punch_clock(employee, log.clock_id, log.punch_time)
            except ValidationError as e:
                state, result, attendance = 'error', e.args[0], self.env['hr.attendance']
            log.write({'employee_id': employee.id, 'state': state, 'result': result,
                       'attendance_id': attendance.id})

    def action_reprocess(self):
        """For punches that failed, e.g. after giving the employee their registration number."""
        self.filtered(lambda l: l.state in ('error', 'new'))._clock_process()


class HrFieldServiceClock(models.AbstractModel):
    _inherit = 'hr.field.service'

    @api.model
    def _punch_clock(self, employee, clock, when):
        """Entrance or exit of ``employee`` at ``when`` (UTC) from the time clock.

        There is one day per person, whichever way it was marked: a clock punch on a day that already has
        attendances (from the phone or imported late) is merged into them instead of creating another one.
        Before the first entrance it becomes the entrance, after the exit of the day it becomes the exit,
        and inside a marked period it is already covered. Without attendances that day it opens one without
        project, as the office tablet does. Office staff (without field role) get a plain Odoo attendance.
        Return (log state, detail, attendance)."""
        Attendance = self.env['hr.attendance']
        field = employee._field_is_crew()
        repeat = timedelta(minutes=REPEAT_MINUTES)
        tz = pytz.timezone(employee._field_tz() or 'UTC')
        day = pytz.utc.localize(when).astimezone(tz).date()

        # Forgot to punch out on a previous day: closed without hours for HR to fix.
        for stale in Attendance.search([('employee_id', '=', employee.id), ('check_out', '=', False),
                                        ('field_date', '<', day)]):
            if field:
                stale.write({'check_out': stale.check_in, 'field_state': 'review'})
                stale._field_add_review_reason(_("Sin salida registrada: captura la hora de salida"))
            else:
                stale.write({'check_out': stale.check_in})

        today = Attendance.search([('employee_id', '=', employee.id), ('field_date', '=', day),
                                   ('field_state', '!=', 'rejected')], order='check_in')
        if not today:
            return 'entry', _("Entrada"), self._clock_new_attendance(employee, clock, when)
        first, last = today[0], today[-1]
        if when < first.check_in:
            vals = {'check_in': when, 'in_field_clock_id': clock.id}
            if field and first.field_in_kind != 'lunch':
                vals['field_in_kind'] = 'clock'
            first.write(vals)
            return 'entry', _("Entrada (unida a la asistencia del día)"), first
        if not last.check_out and when >= last.check_in:
            if when - last.check_in < repeat:
                return 'ignored', _("Repetido: ya tenía entrada a las %s.", self._local_time(employee, last.check_in)), last
            vals = {'check_out': when, 'out_field_clock_id': clock.id}
            early = False
            if field:
                schedule = last._field_schedule()
                lunched = today.filtered(lambda a: a.field_out_kind == 'lunch' or a.field_in_kind == 'lunch')
                if last == first and not lunched and last._field_in_lunch_window(when, schedule):
                    # First exit of the day inside the lunch range: the lunch, the return opens the afternoon.
                    last.write(dict(vals, field_out_kind='lunch', field_overtime_state=False))
                    return 'exit', _("Salida a comer"), last
                late = last._field_needs_overtime_question(when)
                vals.update(field_out_kind='day', field_overtime_state='pending' if late else False)
                early = last._field_early_exit_reason(when, schedule)
            last.write(vals)
            if early:
                self._clock_review(last, early)
            return 'exit', _("Salida"), last
        covering = today.filtered(lambda a: a.check_in <= when <= (a.check_out or when))
        if covering:
            return 'ignored', _("Ya está cubierto por la asistencia de %s a %s.",
                                self._local_time(employee, covering[0].check_in),
                                self._local_time(employee, covering[0].check_out) if covering[0].check_out else '…'), covering[0]
        if not last.check_out or when < last.check_out:
            return 'ignored', _("Cae entre dos asistencias del día (comida)."), last
        if last.out_field_clock_id and when - last.check_out < repeat:
            return 'ignored', _("Repetido: ya tenía salida a las %s.", self._local_time(employee, last.check_out)), last
        if field and last.field_out_kind != 'lunch':
            # Left the site with the supervisor and punched out later at the clock: the day ends here.
            vals = {'check_out': when, 'out_field_clock_id': clock.id}
            if last._field_needs_overtime_question(when) and not last.field_overtime_state:
                vals['field_overtime_state'] = 'pending'
            last.write(vals)
            return 'exit', _("Salida (unida a la asistencia del día)"), last
        attendance = self._clock_new_attendance(employee, clock, when, after=last)
        if field:
            late = last._field_late_lunch_reason(when)
            if late:
                self._clock_review(attendance, late)
        return 'entry', _("Regreso de comer") if field else _("Entrada"), attendance

    @api.model
    def _clock_review(self, attendance, reason):
        if attendance.field_state in ('valid', False):
            attendance.field_state = 'review'
        attendance._field_add_review_reason(reason)

    @api.model
    def _clock_new_attendance(self, employee, clock, when, after=None):
        vals = {
            'employee_id': employee.id,
            'check_in': when,
            'in_field_clock_id': clock.id,
            'in_mode': 'technical',
        }
        if employee._field_is_crew():
            vals.update(field_supervisor_id=employee._field_leader().id, field_in_kind='clock', field_state='valid')
            if after:
                # Back from lunch: same project and supervisor as the morning.
                vals.update(field_in_kind='lunch', field_project_id=after.field_project_id.id,
                            field_supervisor_id=after.field_supervisor_id.id or vals['field_supervisor_id'])
        return self.env['hr.attendance'].create(vals)

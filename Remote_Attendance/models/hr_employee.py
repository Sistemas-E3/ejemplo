import base64
import re
import secrets
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

OPS_GROUP = 'Remote_Attendance.group_field_operations'
PIN_MAX_FAILURES = 5
PIN_LOCK_MINUTES = 15
# QR of the module itself, used when the "QR para vigencia de gafetes" module is not installed.
# Hexadecimal only: a USB QR reader types it the same with any keyboard layout.
QR_PREFIX = 'ASIST'
BADGE_URL = re.compile(r'/gafete/([A-Za-z0-9_-]{8,})')


def compact_key(text):
    """Employee key without spaces, dashes or case: "E-0042" -> "e0042"."""
    return re.sub(r'[^a-z0-9]', '', (text or '').lower())


UTC_ZONES = ('UTC', 'Etc/UTC', 'GMT', 'Etc/GMT', 'Universal', 'Zulu', 'Etc/Universal', 'Etc/Zulu')


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    field_role = fields.Selection([
        ('supervisor', "Supervisor de campo"),
        ('worker', "Trabajador de campo"),
        ('staff', "Personal de oficina"),
        ('office', "Kiosco de oficina"),
    ], string="Rol en campo", groups=OPS_GROUP, tracking=True,
        help="Vacío: marca en el checador y con su rostro en el teléfono de cualquier supervisor o en la tablet. "
             "Supervisor de campo: tiene su enlace y marca a cualquier empleado. Personal de oficina: marca con su rostro desde su enlace o en la tablet, sin proyecto. "
             "Kiosco de oficina: el enlace de la tablet de la entrada; reconoce a todo el personal "
             "y acepta la tarjeta (ID de credencial).")
    field_supervisor_id = fields.Many2one(
        'hr.employee', string="Supervisor de su cuadrilla", groups=OPS_GROUP, tracking=True,
        domain=[('field_role', '=', 'supervisor')], index='btree_not_null')
    field_crew_ids = fields.One2many(
        'hr.employee', 'field_supervisor_id', string="Cuadrilla", groups=OPS_GROUP)
    field_project_ids = fields.Many2many(
        'project.project', 'project_field_supervisor_rel', 'employee_id', 'project_id',
        string="Proyectos asignados", groups=OPS_GROUP,
        help="Proyectos que este supervisor puede activar. Las asigna Operaciones.")
    field_active_project_ids = fields.Many2many(
        'project.project', 'hr_employee_field_active_project_rel', 'employee_id', 'project_id',
        string="Proyectos activos", groups=OPS_GROUP, readonly=True)
    field_active_date = fields.Date("Proyectos activos del día", groups=OPS_GROUP, readonly=True)
    field_token = fields.Char("Clave del enlace", groups=OPS_GROUP, copy=False, index='btree_not_null')
    field_kiosk_url = fields.Char("Enlace de marcaje", compute='_compute_field_kiosk_url', groups=OPS_GROUP)
    field_device_ids = fields.One2many('hr.field.device', 'employee_id', string="Teléfonos", groups=OPS_GROUP)
    field_face_ids = fields.One2many('hr.field.face', 'employee_id', string="Rostros", groups=OPS_GROUP)
    field_face_count = fields.Integer("Rostros registrados", compute='_compute_field_face_count', groups=OPS_GROUP)
    field_face_consent_date = fields.Date(
        "Consentimiento biométrico", groups=OPS_GROUP, tracking=True,
        help="Fecha en que el empleado firmó el consentimiento para el uso de su rostro.")
    field_key = fields.Char(
        "Clave", compute='_compute_field_key', groups=OPS_GROUP,
        help="Número de registro del empleado (nómina); si no tiene, su ID de credencial.")
    field_pin_failures = fields.Integer(groups=OPS_GROUP, copy=False)
    field_pin_locked_until = fields.Datetime("PIN bloqueado hasta", groups=OPS_GROUP, copy=False)

    field_qr_enabled = fields.Boolean(
        "Checar con QR", groups=OPS_GROUP, tracking=True, copy=False,
        help="La persona checa en la tablet de oficina mostrando su QR (el de su gafete digital, o el que se "
             "imprime aquí). Solo el Administrador de asistencias lo activa. La tablet guarda su foto en cada "
             "marcaje como prueba.")
    field_qr_token = fields.Char(groups=OPS_GROUP, copy=False, readonly=True, index='btree_not_null')
    field_qr_value = fields.Char("Contenido del QR", compute='_compute_field_qr', groups=OPS_GROUP)
    field_qr_image = fields.Binary("QR para checar", compute='_compute_field_qr', groups=OPS_GROUP)
    field_qr_from_badge = fields.Boolean(compute='_compute_field_qr', groups=OPS_GROUP)

    _field_token_unique = models.Constraint('UNIQUE(field_token)', "La clave del enlace debe ser única.")
    _field_qr_token_unique = models.Constraint('UNIQUE(field_qr_token)', "El QR de asistencia debe ser único.")

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        employees.filtered(lambda e: e.sudo().field_qr_enabled)._field_ensure_qr()
        return employees

    def write(self, vals):
        result = super().write(vals)
        if vals.get('field_qr_enabled'):
            self._field_ensure_qr()
        return result

    def _field_uses_badge_qr(self):
        """True when the "QR para vigencia de gafetes" module is installed: its badge QR is also the attendance QR."""
        return 'badge_token' in self._fields

    def _field_ensure_qr(self):
        for employee in self.sudo():
            if employee._field_uses_badge_qr():
                if not employee.badge_token:
                    employee.badge_token = employee._new_badge_token()
            elif not employee.field_qr_token:
                employee.field_qr_token = secrets.token_hex(12)

    def _field_qr_payload(self):
        """Text inside the attendance QR: the badge link, or ASIST + the module's own code."""
        self.ensure_one()
        employee = self.sudo()
        if employee._field_uses_badge_qr():
            return employee.badge_token and f"{employee.get_base_url()}/gafete/{employee.badge_token}"
        return employee.field_qr_token and QR_PREFIX + employee.field_qr_token

    @api.depends('field_qr_enabled', 'field_qr_token')
    def _compute_field_qr(self):
        uses_badge = self._field_uses_badge_qr()
        for employee in self:
            value = employee.field_qr_enabled and employee._field_qr_payload()
            employee.field_qr_value = value or False
            employee.field_qr_from_badge = uses_badge
            employee.field_qr_image = value and base64.b64encode(self.env['ir.actions.report'].barcode(
                'QR', value, width=600, height=600, humanreadable=0, quiet=1, barLevel='M'))

    @api.model
    def _field_qr_lookup(self, text):
        """(is a QR, employee) for the text read from a QR. Not a QR: it is a card number."""
        text = (text or '').strip()
        Employee = self.sudo()
        match = BADGE_URL.search(text)
        if match:
            if not self._field_uses_badge_qr():
                return True, self.browse()
            return True, Employee.search([('badge_token', '=', match.group(1))], limit=1)
        if len(text) > len(QR_PREFIX) and text[:len(QR_PREFIX)].upper() == QR_PREFIX:
            token = text[len(QR_PREFIX):].lower()
            return True, Employee.search([('field_qr_token', '=', token)], limit=1)
        return False, self.browse()

    @api.depends('field_token')
    def _compute_field_kiosk_url(self):
        for employee in self:
            employee.field_kiosk_url = employee.field_token and f"{employee.get_base_url()}/campo/{employee.field_token}"

    def _field_key_values(self):
        """Keys that identify the employee: payroll registration number, then badge (ID de credencial)."""
        self.ensure_one()
        values = [self.registration_number] if 'registration_number' in self._fields else []
        return [value for value in values + [self.barcode] if compact_key(value)]

    @api.depends('barcode')
    def _compute_field_key(self):
        for employee in self:
            keys = employee._field_key_values()
            employee.field_key = keys[0] if keys else False

    @api.depends('field_face_ids')
    def _compute_field_face_count(self):
        for employee in self:
            employee.field_face_count = len(employee.field_face_ids)

    # ------------------------------------------------------------------
    # Actions (Operaciones)
    # ------------------------------------------------------------------

    def action_field_regenerate_token(self):
        """Create a new secret link; the previous link and its phones stop working."""
        for employee in self:
            if not employee.field_role:
                raise UserError(_("Asigna primero el rol en campo de %s.", employee.name))
            employee.sudo().field_device_ids.filtered(lambda d: d.state != 'revoked').action_revoke()
            employee.field_token = secrets.token_urlsafe(24)

    def _field_check_qr_admin(self):
        if not self.env.user.has_group(OPS_GROUP):
            raise AccessError(_("Solo el Administrador de asistencias maneja los QR para checar."))

    def action_field_regenerate_qr(self):
        """New attendance QR: the printed one (and the badge, when it is the same QR) stops working."""
        self._field_check_qr_admin()
        for employee in self.sudo():
            if employee._field_uses_badge_qr():
                employee.action_regenerate_badge_token()
            else:
                employee.field_qr_token = secrets.token_hex(12)

    def action_field_print_qr(self):
        self._field_check_qr_admin()
        employees = self.filtered('field_qr_enabled')
        if not employees:
            raise UserError(_("Activa primero \"Checar con QR\"."))
        return self.env.ref('Remote_Attendance.action_report_field_qr').report_action(employees)

    def action_field_unlock_pin(self):
        self.write({'field_pin_failures': 0, 'field_pin_locked_until': False})

    def action_field_enroll_face(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/campo/enrolar/{self.id}',
            'target': 'new',
        }

    def action_field_clear_faces(self):
        self.sudo().field_face_ids.unlink()

    @api.model
    def action_field_similar_faces(self):
        """List the registered people whose faces the kiosk could confuse (closest pairs first)."""
        from .hr_field_face import descriptor_distance, face_settings
        settings = face_settings(self.env)
        limit = settings['threshold'] + settings['margin']
        faces = []
        for face in self.env['hr.field.face'].sudo().search([('employee_id.active', '=', True)]):
            try:
                faces.append((face.employee_id, face._get_vector()))
            except (ValueError, TypeError):
                continue
        pairs = {}
        for index, (employee, vector) in enumerate(faces):
            for other, other_vector in faces[index + 1:]:
                if other == employee:
                    continue
                distance = descriptor_distance(vector, other_vector)
                key = tuple(sorted((employee.id, other.id)))
                if distance <= limit and (key not in pairs or distance < pairs[key][0]):
                    pairs[key] = (distance, employee.name, other.name)
        lines = ["%s y %s (%.2f)" % (a, b, d) for d, a, b in sorted(pairs.values())]
        if lines:
            message = _("El kiosco podría confundir a: %s. Revisa sus fotos en la ficha de cada uno "
                        "(columna «Se parece a») y vuelve a registrar las que estén mal.", "; ".join(lines[:30]))
        else:
            message = _("No hay rostros registrados que se parezcan entre sí.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Rostros parecidos"),
                'message': message,
                'type': 'warning' if lines else 'success',
                'sticky': bool(lines),
            },
        }

    # ------------------------------------------------------------------
    # Helpers used by the kiosk (called with sudo)
    # ------------------------------------------------------------------

    def _field_today(self):
        self.ensure_one()
        now = self.env.context.get('field_now') or fields.Datetime.now()
        return pytz.utc.localize(now).astimezone(pytz.timezone(self._field_tz() or 'UTC')).date()

    def _field_leader(self):
        """The supervisor whose active projects apply to this employee."""
        self.ensure_one()
        return self if self.field_role == 'supervisor' else self.field_supervisor_id

    def _field_active_projects(self):
        """Today's active projects of this supervisor, limited to the ones assigned to him.
        A supervisor with a single assigned project does not need to activate it."""
        self.ensure_one()
        if self.field_active_date != self._field_today():
            return self.field_project_ids if len(self.field_project_ids) == 1 else self.env['project.project']
        return self.field_active_project_ids & self.field_project_ids

    @api.model
    def _field_staff(self):
        """Everybody who marks attendance in the field (supervisors and workers)."""
        return self.search([('field_role', 'in', ('supervisor', 'worker'))])

    def _field_tz(self):
        """Timezone of the employee's own clock: theirs first, then their schedule's (Odoo 19 reversed it)."""
        self.ensure_one()
        zones = [self.tz, self.resource_calendar_id.tz, self.company_id.resource_calendar_id.tz,
                 self.company_id.partner_id.tz]
        # An employee left in UTC (created by a user without a zone) is not a real zone here: the first
        # real one wins, so the times are not shown 6 hours ahead.
        return next((tz for tz in zones if tz and tz not in UTC_ZONES), None) or self._field_default_tz()

    @api.model
    def _field_default_tz(self):
        """Zone for employees, schedules and company all left in UTC: the one in Asistencias › Ajustes,
        else the time clock's."""
        tz = self.env['ir.config_parameter'].sudo().get_param('Remote_Attendance.tz')
        if not tz:
            tz = self.env['hr.field.clock'].sudo().search([('state', '=', 'approved')], limit=1).tz
        return tz or 'America/Mexico_City'

    @api.model
    def _field_people(self):
        """Everybody who can mark: every active employee, with or without a role (only the office kiosk
        links, which are not people, are left out). The role only decides who has a link of their own."""
        return self.search(['|', ('field_role', '=', False), ('field_role', '!=', 'office')])

    def _field_is_crew(self):
        """Field staff: their days go to projects, with review and overtime to validate."""
        self.ensure_one()
        return self.field_role in ('supervisor', 'worker')

    def _field_candidates(self):
        """Employees that can be recognised on this owner's link.

        A supervisor's phone and the office kiosk recognise everybody registered (field and office staff),
        because supervisors borrow people from other crews; a personal link only its owner."""
        self.ensure_one()
        if self.field_role == 'supervisor':
            return self | self.field_crew_ids.filtered('active') | self._field_people()
        if self.field_role == 'office':
            return self._field_people()
        return self

    def _field_keys(self):
        """{compact key: employee} by registration number and by "ID de credencial"."""
        keys = {}
        for employee in self:
            for value in employee._field_key_values():
                keys.setdefault(compact_key(value), employee)
        return keys

    def _field_by_key(self, key):
        """Field employee whose "ID de credencial" is ``key`` (card reader or typed)."""
        key = compact_key(key)
        if not key:
            return self.browse()
        return self._field_people()._field_keys().get(key, self.browse())

    @api.model
    def _field_clock_employee(self, key):
        """Employee of a time clock user number: field staff first, then anyone (office staff)."""
        employee = self._field_by_key(key)
        if employee:
            return employee
        key = compact_key(key)
        if not key:
            return self.browse()
        domain = [('field_role', '=', False), '|', ('barcode', '!=', False)]
        domain += [('registration_number', '!=', False)] if 'registration_number' in self._fields else [('id', '=', 0)]
        return self.search(domain)._field_keys().get(key, self.browse())

    def _field_check_pin(self, pin):
        """Check the employee PIN with lockout. Return True/False, raise when locked."""
        self.ensure_one()
        now = fields.Datetime.now()
        if self.field_pin_locked_until and self.field_pin_locked_until > now:
            raise UserError(_("PIN bloqueado por intentos fallidos. Pide a Operaciones que lo desbloquee."))
        if self.pin and pin and str(pin) == self.pin:
            if self.field_pin_failures:
                self.field_pin_failures = 0
            return True
        failures = self.field_pin_failures + 1
        vals = {'field_pin_failures': failures}
        if failures >= PIN_MAX_FAILURES:
            vals.update(field_pin_failures=0, field_pin_locked_until=now + timedelta(minutes=PIN_LOCK_MINUTES))
        self.write(vals)
        return False

import re
import unicodedata

from odoo import _, api, fields, models

USER_QUERY = "DATA QUERY USERINFO"
# Firmware with PUSH 3.x does not know the old order; it is asked again with this one.
USER_QUERY_V3 = "DATA QUERY tablename=user,fielddesc=*,filter=*"
# The clock cuts names to this length.
CLOCK_NAME_LENGTH = 24


def name_words(text):
    """Words of a name without accents, case or punctuation: "José  PÉREZ-López" -> ['jose', 'perez', 'lopez']."""
    text = unicodedata.normalize('NFKD', text or '')
    text = ''.join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r'[^a-z0-9]+', ' ', text).split()


def parse_clock_line(line):
    """``USER PIN=7\tName=Juan Pérez\tCard=[0000123]`` -> ('user', {'pin': '7', 'name': 'Juan Pérez', 'card': ...}).

    Keys come in any case and, on some firmware, separated by spaces instead of tabs."""
    line = (line or '').strip()
    if not line:
        return None, {}
    kind, _sep, rest = line.partition(' ')
    if '\t' in rest:
        parts = rest.split('\t')
    else:
        # "Name=Juan Perez Pri=0": a new field starts where a word is followed by "=".
        parts = re.split(r'\s+(?=[A-Za-z]+=)', rest)
    values = {}
    for part in parts:
        key, sep, value = part.partition('=')
        if sep:
            values[key.strip().lower()] = value.strip()
    return kind.strip().lower(), values


class HrFieldClockUser(models.Model):
    """A person registered on a time clock (number, name and biometrics stay on the clock), and the Odoo
    employee their punches belong to. Operations reviews and fixes the match; nothing is sent to the clock."""
    _name = 'hr.field.clock.user'
    _description = "Usuario del checador"
    _order = 'clock_id, employee_id desc, pin'
    _rec_name = 'pin'

    clock_id = fields.Many2one('hr.field.clock', "Checador", required=True, ondelete='cascade', index=True)
    pin = fields.Char("Número en el checador", required=True, index=True)
    name = fields.Char("Nombre en el checador")
    card = fields.Char("Tarjeta en el checador")
    employee_id = fields.Many2one('hr.employee', "Empleado en Odoo", index=True, ondelete='set null')
    match = fields.Selection([
        ('number', "Por número"),
        ('card', "Por tarjeta"),
        ('name', "Por nombre (revisar)"),
        ('manual', "A mano"),
    ], string="Empate", readonly=True)
    has_face = fields.Boolean("Rostro", readonly=True)
    has_finger = fields.Boolean("Huella", readonly=True)
    read_on = fields.Datetime("Leído el", readonly=True)
    error_count = fields.Integer("Marcajes sin empleado", compute='_compute_error_count')

    _sql_constraints = [('clock_pin_unique', 'unique(clock_id, pin)', "Ese número ya está en la lista de este checador.")]

    def _compute_error_count(self):
        Log = self.env['hr.field.clock.log']
        for user in self:
            user.error_count = Log.search_count([('clock_id', '=', user.clock_id.id), ('employee_key', '=', user.pin),
                                                 ('state', '=', 'error')]) if user.id else 0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('employee_id') and not vals.get('match'):
                vals['match'] = 'manual'
        users = super().create(vals_list)
        users.filtered(lambda u: not u.employee_id)._clock_auto_match()
        users._clock_reprocess()
        return users

    def write(self, vals):
        if 'employee_id' in vals and 'match' not in vals:
            # Chosen by Operations: a new reading of the clock does not change it.
            vals['match'] = 'manual' if vals['employee_id'] else False
        result = super().write(vals)
        if 'employee_id' in vals:
            self._clock_reprocess()
        return result

    def _clock_reprocess(self):
        """Punches of these numbers that found no employee are assigned now."""
        if self.env.context.get('clock_no_reprocess'):
            return
        for user in self.filtered('employee_id'):
            self.env['hr.field.clock.log'].sudo().search([
                ('clock_id', '=', user.clock_id.id), ('employee_key', '=', user.pin), ('state', 'in', ('error', 'new')),
            ])._clock_process()

    def action_auto_match(self):
        self._clock_auto_match(again=True)

    def _clock_auto_match(self, again=False):
        """Find the employee of each clock user: by number, then by card, then by name.

        The number is the one the module already uses (payroll registration number or "ID de credencial");
        the name only counts when exactly one employee has it. Matches made by hand are kept."""
        Employee = self.env['hr.employee'].sudo()
        people = None
        for clock in self.mapped('clock_id'):
            users = self.filtered(lambda u: u.clock_id == clock and u.match != 'manual' and (again or not u.employee_id))
            if not users:
                continue
            if people is None:
                people = Employee._field_people()
                cards = {}
                for employee in people:
                    if employee.barcode:
                        cards.setdefault(employee.barcode.strip().lstrip('0'), employee)
            # Somebody already matched on this clock is not matched again by name.
            taken = (clock.user_ids - users).mapped('employee_id')
            found = {}
            for user in users:
                employee, how = Employee._field_clock_employee(user.pin), 'number'
                if not employee and user.card:
                    employee, how = cards.get(user.card.strip().lstrip('0'), Employee), 'card'
                if employee:
                    found[user] = (employee, how)
            taken |= Employee.browse([e.id for e, _how in found.values()])
            for user in users:
                if user in found:
                    continue
                employee = user._clock_by_name(people - taken)
                if employee:
                    found[user] = (employee, 'name')
                    taken |= employee
            for user in users:
                employee, how = found.get(user, (Employee, False))
                if user.employee_id != employee or user.match != how:
                    super(HrFieldClockUser, user).write({'employee_id': employee.id, 'match': how})
                    if employee:
                        user._clock_reprocess()

    def _clock_by_name(self, people):
        """The only employee whose name is this clock name, in any word order. A name cut by the clock
        counts when it is the beginning of the employee's name."""
        self.ensure_one()
        words = name_words(self.name)
        if len(words) < 2:
            return people.browse()
        cut = len((self.name or '').strip()) >= CLOCK_NAME_LENGTH - 1
        text = ' '.join(words)
        matches = people.filtered(lambda e: sorted(name_words(e.name)) == sorted(words)
                                  or (cut and ' '.join(name_words(e.name)).startswith(text)))
        return matches if len(matches) == 1 else people.browse()

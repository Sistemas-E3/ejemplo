import json
import math

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

DESCRIPTOR_SIZE = 128
# Recognition rules (system parameters ``remote_attendance.face_threshold``, ``face_margin`` and
# ``face_review``). face-api distances: the same person is usually 0.25-0.45 apart.
DEFAULT_FACE_THRESHOLD = 0.45
# The closest person must be this much closer than the next one, or nobody is chosen:
# two people that look alike to the camera are not told apart by luck.
DEFAULT_FACE_MARGIN = 0.06
# Recognised, but farther than this: the mark goes to review so HR checks the photo.
DEFAULT_FACE_REVIEW = 0.40


def parse_descriptor(value):
    """Return a list of 128 floats from a JSON string or list, or raise ValueError."""
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, (list, tuple)) or len(value) != DESCRIPTOR_SIZE:
        raise ValueError("Invalid face descriptor")
    vector = [float(v) for v in value]
    if not all(math.isfinite(v) for v in vector):
        raise ValueError("Invalid face descriptor")
    return vector


def descriptor_distance(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def face_settings(env):
    """{'threshold', 'margin', 'review'} from the system parameters, with safe defaults."""
    get = env['ir.config_parameter'].sudo().get_param
    values = {}
    for key, default in (('threshold', DEFAULT_FACE_THRESHOLD), ('margin', DEFAULT_FACE_MARGIN),
                         ('review', DEFAULT_FACE_REVIEW)):
        try:
            value = float(get('remote_attendance.face_' + key) or default)
        except ValueError:
            value = default
        values[key] = value if math.isfinite(value) and value >= 0 else default
    return values


def rank_faces(vector, faces):
    """[(distance, employee)] with the closest reference face of each employee, closest first."""
    best = {}
    for face in faces:
        try:
            distance = descriptor_distance(vector, face._get_vector())
        except (ValueError, TypeError):
            continue
        employee = face.employee_id
        if employee.id not in best or distance < best[employee.id][0]:
            best[employee.id] = (distance, employee)
    return sorted(best.values(), key=lambda item: item[0])


class HrFieldFace(models.Model):
    _name = 'hr.field.face'
    _description = "Rostro de referencia (asistencias en campo)"
    _order = 'employee_id, id'

    employee_id = fields.Many2one('hr.employee', required=True, ondelete='cascade', index=True)
    descriptor = fields.Text(
        required=True, help="Huella facial: 128 números calculados por face-api en el navegador.")
    image = fields.Image("Foto de registro", max_width=512, max_height=512, attachment=True)
    enrolled_by_id = fields.Many2one(
        'hr.employee', "Registró", readonly=True,
        help="Supervisor o kiosco que registró el rostro desde su enlace; vacío si lo registró Operaciones en Odoo.")
    device_id = fields.Many2one('hr.field.device', "Teléfono", readonly=True)
    similar_text = fields.Char(
        "Se parece a", compute='_compute_similar_text',
        help="Otra persona registrada cuyo rostro queda cerca de esta foto. Si sale alguien, el kiosco puede "
             "confundirlos: borra la foto equivocada o vuelve a registrar con buena luz.")

    @api.constrains('descriptor')
    def _check_descriptor(self):
        for face in self:
            try:
                parse_descriptor(face.descriptor)
            except (ValueError, TypeError):
                raise ValidationError(_("La huella facial no es válida."))

    def _compute_similar_text(self):
        settings = face_settings(self.env)
        limit = settings['threshold'] + settings['margin']
        others = self.sudo().search([('employee_id', 'not in', self.employee_id.ids)])
        for face in self:
            try:
                ranking = rank_faces(face._get_vector(), others)
            except (ValueError, TypeError):
                ranking = []
            if ranking and ranking[0][0] <= limit:
                face.similar_text = "%s (%.2f)" % (ranking[0][1].name, ranking[0][0])
            else:
                face.similar_text = False

    def _get_vector(self):
        self.ensure_one()
        return parse_descriptor(self.descriptor)

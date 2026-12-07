from odoo import fields, models


class HrLeaveType(models.Model):
    _inherit = "hr.leave.type"

    attendance_code = fields.Selection(
        [("V", "Vacaciones"), ("I", "Incapacidad"), ("P", "Permiso")],
        string="Letra en el reporte de asistencia",
        help="Cómo se muestra en el reporte de asistencia el día de una ausencia aprobada de este tipo. "
        "Vacío: se deduce del nombre (vacaciones, incapacidad o, si no, permiso).",
    )
    lft_vacation = fields.Boolean(
        "Vacaciones por ley (LFT)",
        help="Los días por antigüedad se asignan en este tipo de ausencia en cada aniversario.",
    )
    lft_disability = fields.Boolean(
        "Pide folio del IMSS",
        help="Al capturarla se pide el folio y el tipo de incapacidad del IMSS.",
    )

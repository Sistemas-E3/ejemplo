from odoo import fields, models


class HrLeave(models.Model):
    _inherit = "hr.leave"

    lft_disability = fields.Boolean(related="holiday_status_id.lft_disability")
    lft_imss_folio = fields.Char("Folio de incapacidad IMSS", tracking=True)
    lft_disability_kind = fields.Selection(
        [("general", "Enfermedad general"), ("work_risk", "Riesgo de trabajo"), ("maternity", "Maternidad")],
        string="Tipo de incapacidad", tracking=True,
    )

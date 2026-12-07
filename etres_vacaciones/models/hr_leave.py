from odoo import fields, models


class HrLeave(models.Model):
    _inherit = "hr.leave"

    lft_disability = fields.Boolean(related="holiday_status_id.lft_disability")
    # Datos de salud (dato sensible): solo Recursos Humanos.
    lft_imss_folio = fields.Char("Folio de incapacidad IMSS", tracking=True,
                                 groups="hr_holidays.group_hr_holidays_user")
    lft_disability_kind = fields.Selection(
        [("general", "Enfermedad general"), ("work_risk", "Riesgo de trabajo"), ("maternity", "Maternidad")],
        string="Tipo de incapacidad", tracking=True, groups="hr_holidays.group_hr_holidays_user",
    )

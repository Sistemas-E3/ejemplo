from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HrLeaveAllocation(models.Model):
    _inherit = "hr.leave.allocation"

    lft_period_start = fields.Date(
        "Aniversario", readonly=True, copy=False, index="btree_not_null",
        help="Asignación creada sola por antigüedad (LFT) en este aniversario.",
    )
    lft_years = fields.Integer("Años cumplidos", readonly=True, copy=False)
    lft_law_days = fields.Float("Días por ley", readonly=True, copy=False)
    lft_taken_before = fields.Float(
        "Días ya tomados antes", copy=False, tracking=True,
        help="Días de este periodo que la persona ya tomó antes de usar el sistema. "
        "Se restan de los días por ley.",
    )

    @api.constrains("lft_taken_before", "lft_law_days")
    def _check_lft_taken_before(self):
        for allocation in self.filtered("lft_period_start"):
            if not 0 <= allocation.lft_taken_before <= allocation.lft_law_days:
                raise ValidationError(_(
                    "Los días ya tomados deben estar entre 0 y %s (los días por ley de ese periodo).",
                    allocation.lft_law_days))

    @api.onchange("lft_taken_before")
    def _onchange_lft_taken_before(self):
        for allocation in self.filtered("lft_period_start"):
            allocation.number_of_days = max(allocation.lft_law_days - allocation.lft_taken_before, 0)

    def write(self, vals):
        if "lft_taken_before" in vals and "number_of_days" not in vals:
            result = True
            for allocation in self:
                values = dict(vals)
                if allocation.lft_period_start:
                    values["number_of_days"] = max(allocation.lft_law_days - (vals["lft_taken_before"] or 0), 0)
                result &= super(HrLeaveAllocation, allocation).write(values)
            return result
        return super().write(vals)

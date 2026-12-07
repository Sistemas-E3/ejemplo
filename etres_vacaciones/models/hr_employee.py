import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .lft import lft_vacation_days

_logger = logging.getLogger(__name__)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    lft_hire_date = fields.Date(
        "Fecha de ingreso", tracking=True, groups="hr.group_hr_user",
        help="Con esta fecha se calcula la antigüedad y los días de vacaciones de cada aniversario.",
    )
    lft_years = fields.Integer("Años de antigüedad", compute="_compute_lft", groups="hr.group_hr_user")
    lft_law_days = fields.Integer(
        "Días por ley este año", compute="_compute_lft", groups="hr.group_hr_user",
        help="Días que marca la Ley Federal del Trabajo para su antigüedad actual.",
    )
    lft_next_anniversary = fields.Date("Próximo aniversario", compute="_compute_lft", groups="hr.group_hr_user")
    lft_allocation_id = fields.Many2one(
        "hr.leave.allocation", "Vacaciones del periodo", compute="_compute_lft", groups="hr.group_hr_user",
    )
    lft_days_remaining = fields.Float(
        "Días restantes", compute="_compute_lft", groups="hr.group_hr_user",
        help="Días de vacaciones del periodo actual que todavía puede tomar (descontando las ya aprobadas).",
    )
    lft_days_taken = fields.Float("Días tomados", compute="_compute_lft", groups="hr.group_hr_user")
    lft_period_end = fields.Date("Vencen el", compute="_compute_lft", groups="hr.group_hr_user")

    # ------------------------------------------------------------------
    # Cálculo de antigüedad
    # ------------------------------------------------------------------

    def _lft_today(self):
        return fields.Date.context_today(self)

    def _lft_years_at(self, day):
        self.ensure_one()
        if not self.lft_hire_date or day < self.lft_hire_date:
            return 0
        return relativedelta(day, self.lft_hire_date).years

    def _lft_anniversary(self, years):
        """Fecha en que cumple ``years`` años (un 29 de febrero cae el 28 en años no bisiestos)."""
        self.ensure_one()
        return self.lft_hire_date + relativedelta(years=years)

    @api.depends("lft_hire_date")
    def _compute_lft(self):
        today = self._lft_today()
        Allocation = self.env["hr.leave.allocation"].sudo()
        for employee in self:
            years = employee._lft_years_at(today)
            employee.lft_years = years
            employee.lft_law_days = lft_vacation_days(years)
            employee.lft_next_anniversary = employee.lft_hire_date and employee._lft_anniversary(years + 1)
            allocation = employee.id and Allocation.search([
                ("employee_id", "=", employee.id), ("lft_period_start", "!=", False),
                ("state", "=", "validate"), ("date_from", "<=", today),
                "|", ("date_to", "=", False), ("date_to", ">=", today),
            ], order="date_from desc", limit=1) or Allocation
            employee.lft_allocation_id = allocation
            employee.lft_period_end = allocation.date_to
            employee.lft_days_taken = allocation.leaves_taken if allocation else 0.0
            employee.lft_days_remaining = (allocation.number_of_days - allocation.leaves_taken) if allocation else 0.0

    # ------------------------------------------------------------------
    # Asignación de vacaciones
    # ------------------------------------------------------------------

    @api.model
    def _lft_vacation_type(self, company=None):
        company = company or self.env.company
        LeaveType = self.env["hr.leave.type"].sudo()
        leave_type = LeaveType.search([("lft_vacation", "=", True), ("company_id", "in", [company.id, False])],
                                      order="company_id, sequence", limit=1)
        return leave_type or self.env.ref("etres_vacaciones.leave_type_vacaciones", raise_if_not_found=False)

    def _lft_create_period_allocation(self, today=None):
        """Crea, si no existe, la asignación de vacaciones del aniversario más reciente.

        El periodo empieza en el aniversario y vence un día antes del siguiente: los días que no se
        tomen en ese año se pierden. Devuelve la asignación creada (vacía si no hacía falta).
        """
        self.ensure_one()
        today = today or self._lft_today()
        Allocation = self.env["hr.leave.allocation"].sudo()
        years = self._lft_years_at(today)
        if years < 1 or not self.active:
            return Allocation
        start = self._lft_anniversary(years)
        leave_type = self._lft_vacation_type(self.company_id)
        if not leave_type:
            return Allocation
        if Allocation.search_count([("employee_id", "=", self.id), ("lft_period_start", "=", start),
                                    ("state", "!=", "refuse")], limit=1):
            return Allocation
        days = lft_vacation_days(years)
        allocation = Allocation.with_context(mail_notify_force_send=False, mail_activity_quick_update=True).create({
            "name": _("Vacaciones por ley: %(years)s.º año (%(days)s días)", years=years, days=days),
            "employee_id": self.id,
            "holiday_status_id": leave_type.id,
            "allocation_type": "regular",
            "number_of_days": days,
            "date_from": start,
            "date_to": self._lft_anniversary(years + 1) - relativedelta(days=1),
            "lft_period_start": start,
            "lft_law_days": days,
            "lft_years": years,
        })
        if allocation.state != "validate":
            allocation.action_approve()
        return allocation

    @api.model
    def _cron_lft_allocations(self):
        """Diario: asigna las vacaciones de quien cumplió años de servicio."""
        today = self._lft_today()
        employees = self.sudo().search([("lft_hire_date", "!=", False), ("lft_hire_date", "<=", today)])
        for employee in employees:
            try:
                with self.env.cr.savepoint():
                    employee._lft_create_period_allocation(today)
            except Exception:  # noqa: BLE001 - un empleado con datos malos no detiene a los demás
                _logger.exception("Vacaciones por ley: no se pudo asignar a %s (id %s)", employee.name, employee.id)

    def action_lft_compute_vacations(self):
        """Botón: asigna las vacaciones del periodo actual a los empleados seleccionados."""
        if not self.env.user.has_group("hr_holidays.group_hr_holidays_user"):
            raise UserError(_("Solo Recursos Humanos puede asignar vacaciones."))
        missing = self.filtered(lambda e: not e.lft_hire_date)
        created = self.env["hr.leave.allocation"]
        for employee in self - missing:
            created |= employee._lft_create_period_allocation()
        lines = [_("Asignaciones nuevas: %s", len(created))]
        if missing:
            lines.append(_("Sin fecha de ingreso (captúrala y vuelve a calcular): %s",
                           ", ".join(missing.mapped("name"))))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Vacaciones por ley"),
                "message": "\n".join(lines),
                "type": "warning" if missing else "success",
                "sticky": bool(missing),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def action_lft_open_allocations(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Vacaciones de %s", self.name),
            "res_model": "hr.leave.allocation",
            "view_mode": "list,form",
            "domain": [("employee_id", "=", self.id), ("lft_period_start", "!=", False)],
            "context": {"create": False},
        }

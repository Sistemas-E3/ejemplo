from odoo import api, fields, models


class Planta(models.Model):
    _name = "e4.planta"
    _description = "Planta (ubicación de grúas viajeras)"
    _inherit = ["mail.thread"]
    _order = "partner_id, name"

    name = fields.Char(string="Planta", required=True, tracking=True,
                       help="Nombre corto de la planta, por ejemplo \"Energy Loma Real\" o \"Hoffman Plant 2\".")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", string="Empresa", required=True,
                                 default=lambda self: self.env.company)
    partner_id = fields.Many2one("res.partner", string="Propietario", tracking=True)
    localizacion = fields.Text(string="Localización", tracking=True)
    responsable_id = fields.Many2one("res.users", string="Responsable",
                                     help="Responsable por defecto de las grúas nuevas de esta planta.")
    notas = fields.Text()

    grua_ids = fields.One2many("e4.grua", "planta_id", string="Grúas")
    grua_count = fields.Integer(string="Grúas", compute="_compute_conteos")
    vigentes = fields.Integer(compute="_compute_conteos")
    por_vencer = fields.Integer(string="Por vencer", compute="_compute_conteos")
    vencidos = fields.Integer(compute="_compute_conteos")
    sin_certificado = fields.Integer(string="Sin certificado", compute="_compute_conteos")
    proximo_vencimiento = fields.Date(string="Próximo vencimiento", compute="_compute_conteos",
                                      help="La vigencia más cercana entre las grúas de la planta que aún no vencen.")

    @api.depends("grua_ids.fecha_vencimiento", "grua_ids.dias_aviso", "grua_ids.active")
    @api.depends_context("tz")
    def _compute_conteos(self):
        hoy = fields.Date.context_today(self)
        for planta in self:
            estados = [g._estado_en(hoy) for g in planta.grua_ids]
            planta.grua_count = len(estados)
            planta.vigentes = estados.count("vigente")
            planta.por_vencer = estados.count("por_vencer")
            planta.vencidos = estados.count("vencido")
            planta.sin_certificado = estados.count("sin_certificado")
            futuras = [g.fecha_vencimiento for g in planta.grua_ids
                       if g.fecha_vencimiento and g.fecha_vencimiento >= hoy]
            planta.proximo_vencimiento = min(futuras) if futuras else False

    def _accion_gruas(self, filtro=None):
        self.ensure_one()
        context = {"default_planta_id": self.id}
        if filtro:
            context["search_default_%s" % filtro] = 1
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "e4.grua",
            "view_mode": "list,form",
            "domain": [("planta_id", "=", self.id)],
            "context": context,
        }

    def action_ver_gruas(self):
        return self._accion_gruas()

    def action_ver_vencidas(self):
        return self._accion_gruas("vencidas")

    def action_ver_por_vencer(self):
        return self._accion_gruas("por_vencer")

    def action_imprimir_etiquetas(self):
        return self.env.ref("certificados_e4.action_report_etiqueta_grua").report_action(self.grua_ids)

import base64
import secrets
from datetime import timedelta

from odoo import api, fields, models

ESTADOS = [
    ("sin_certificado", "Sin certificado"),
    ("vigente", "Vigente"),
    ("por_vencer", "Por vencer"),
    ("vencido", "Vencido"),
]


class Grua(models.Model):
    _name = "e4.grua"
    _description = "Grúa viajera"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(string="Grúa", required=True, tracking=True,
                       help="Nombre corto con el que se identifica la grúa, por ejemplo \"GV-15TON\".")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(related="planta_id.company_id", string="Empresa", store=True, index=True)
    tipo = fields.Char(string="Tipo", default="Viajera")
    planta_id = fields.Many2one("e4.planta", string="Planta", required=True, index=True,
                                ondelete="restrict", tracking=True)
    partner_id = fields.Many2one(related="planta_id.partner_id", string="Propietario", store=True)
    numero_serie = fields.Char(string="Identificación", tracking=True, index="trigram",
                               help="Identificación de la grúa tal como aparece en el certificado, "
                               "por ejemplo EFGV15TONPESS1026.")
    marca = fields.Char(string="Marca del polipasto")
    modelo = fields.Char()
    capacidad = fields.Char(string="Capacidad nominal", tracking=True, help="Por ejemplo \"15 TON\" o \"350KG\".")
    ubicacion = fields.Char(string="Área", tracking=True, help="Área de la planta donde está la grúa, por ejemplo ALMACEN.")
    localizacion = fields.Text(related="planta_id.localizacion")
    voltaje = fields.Char()
    claro_puente = fields.Char(string="Claro del puente", help="Por ejemplo \"13,338mm\".")
    altura_izaje = fields.Char(string="Altura de izaje", help="Por ejemplo \"3845mm\".")
    responsable_id = fields.Many2one("res.users", string="Responsable",
                                     default=lambda self: self.env.user, tracking=True,
                                     help="Recibe el aviso antes de que venza el certificado.")
    dias_aviso = fields.Integer(string="Avisar con (días)", default=30,
                                help="Días antes del vencimiento en que se avisa al responsable.")
    notas = fields.Text()

    certificado_ids = fields.One2many("e4.grua.certificado", "grua_id", string="Certificados")
    certificado_count = fields.Integer(compute="_compute_certificado_count")
    certificado_actual_id = fields.Many2one("e4.grua.certificado", string="Certificado actual",
                                            compute="_compute_certificado_actual", store=True)
    fecha_vencimiento = fields.Date(related="certificado_actual_id.fecha_vencimiento",
                                    string="Vence", store=True)
    estado = fields.Selection(ESTADOS, compute="_compute_estado", string="Estado")
    dias_restantes = fields.Integer(string="Días restantes", compute="_compute_estado",
                                    help="Días que faltan para el vencimiento; negativo si ya venció.")
    aviso_certificado_id = fields.Many2one("e4.grua.certificado", copy=False, readonly=True,
                                           help="Certificado del que ya se envió el aviso de vencimiento.")

    token = fields.Char(string="Código del QR", copy=False, index=True, readonly=True,
                        help="Código aleatorio que va dentro del QR. Al regenerarlo, "
                        "la etiqueta impresa deja de funcionar.")
    url_publica = fields.Char(string="Liga del QR", compute="_compute_qr")
    qr_image = fields.Binary(string="QR", compute="_compute_qr")
    qr_filename = fields.Char(compute="_compute_qr")

    _token_uniq = models.Constraint("unique(token)", "El código del QR debe ser único.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("token"):
                vals["token"] = self._new_token()
        return super().create(vals_list)

    @api.onchange("planta_id")
    def _onchange_planta_responsable(self):
        if self.planta_id.responsable_id:
            self.responsable_id = self.planta_id.responsable_id

    @api.model
    def _new_token(self):
        return secrets.token_urlsafe(16)

    @api.depends("certificado_ids")
    def _compute_certificado_count(self):
        for grua in self:
            grua.certificado_count = len(grua.certificado_ids)

    @api.depends("certificado_ids.fecha_vencimiento")
    def _compute_certificado_actual(self):
        for grua in self:
            certs = grua.certificado_ids.filtered("fecha_vencimiento")
            grua.certificado_actual_id = certs.sorted(
                lambda c: (c.fecha_vencimiento, c.id), reverse=True
            )[:1]

    @api.depends("fecha_vencimiento", "dias_aviso")
    @api.depends_context("tz")
    def _compute_estado(self):
        hoy = fields.Date.context_today(self)
        for grua in self:
            grua.estado = grua._estado_en(hoy)
            grua.dias_restantes = (grua.fecha_vencimiento - hoy).days if grua.fecha_vencimiento else 0

    def _estado_en(self, hoy):
        self.ensure_one()
        if not self.fecha_vencimiento:
            return "sin_certificado"
        if self.fecha_vencimiento < hoy:
            return "vencido"
        if self.fecha_vencimiento <= hoy + timedelta(days=max(self.dias_aviso, 0)):
            return "por_vencer"
        return "vigente"

    @api.depends("token", "name", "numero_serie")
    def _compute_qr(self):
        for grua in self:
            if not grua.token:
                grua.url_publica = grua.qr_image = grua.qr_filename = False
                continue
            grua.url_publica = "%s/grua/%s" % (grua.get_base_url(), grua.token)
            grua.qr_image = base64.b64encode(grua._qr_png(grua.url_publica))
            ident = grua.numero_serie or grua.name or str(grua.id)
            safe = "".join(c if c.isascii() and c.isalnum() else "_" for c in ident).strip("_")
            grua.qr_filename = "QR_grua_%s.png" % (safe or grua.id)

    def _qr_png(self, url):
        return self.env["ir.actions.report"].barcode(
            "QR", url, width=600, height=600, humanreadable=0, quiet=1, barLevel="M"
        )

    def action_regenerar_token(self):
        """Invalida el QR actual (por ejemplo, si se quiere retirar una etiqueta)."""
        for grua in self:
            grua.token = grua._new_token()
            grua.message_post(body=self.env._("Se regeneró el QR. La etiqueta anterior ya no funciona."))
        return True

    def action_ver_certificados(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Certificados"),
            "res_model": "e4.grua.certificado",
            "view_mode": "list,form",
            "domain": [("grua_id", "=", self.id)],
            "context": {"default_grua_id": self.id},
        }

    def action_imprimir_etiqueta(self):
        return self.env.ref("certificados_e4.action_report_etiqueta_grua").report_action(self)

    @api.model
    def _cron_aviso_vencimiento(self):
        """Programa una actividad al responsable cuando el certificado está por vencer."""
        tipo = self.env.ref("certificados_e4.mail_act_renovar_certificado", raise_if_not_found=False)
        gruas = self.search([("certificado_actual_id", "!=", False)])
        for grua in gruas:
            if grua.aviso_certificado_id == grua.certificado_actual_id:
                continue
            hoy = fields.Date.context_today(grua.with_company(grua.company_id))
            if grua._estado_en(hoy) not in ("por_vencer", "vencido"):
                continue
            grua.activity_schedule(
                activity_type_id=tipo.id if tipo else False,
                date_deadline=grua.fecha_vencimiento,
                summary=self.env._("Renovar certificado de %s", grua.name),
                note=self.env._("El certificado vence el %s.", grua.fecha_vencimiento.strftime("%d/%m/%Y")),
                user_id=(grua.responsable_id or grua.create_uid).id,
            )
            grua.aviso_certificado_id = grua.certificado_actual_id

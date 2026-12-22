from odoo import api, fields, models
from odoo.exceptions import ValidationError


class GruaCertificado(models.Model):
    _name = "e4.grua.certificado"
    _description = "Certificado de grúa viajera"
    _inherit = ["mail.thread"]
    _order = "fecha_vencimiento desc, id desc"

    grua_id = fields.Many2one("e4.grua", string="Grúa", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="grua_id.company_id", store=True)
    name = fields.Char(string="Folio del certificado", tracking=True)
    emitido_por = fields.Char(string="Emitido por", tracking=True,
                              help="Empresa o unidad de verificación que emite el certificado.")
    fecha_emision = fields.Date(string="Fecha de emisión", required=True, tracking=True)
    fecha_vencimiento = fields.Date(string="Fecha de vencimiento", required=True, tracking=True)
    archivo = fields.Binary(string="Certificado (PDF)", required=True, attachment=True)
    archivo_nombre = fields.Char(string="Nombre del archivo")
    notas = fields.Text()

    @api.constrains("fecha_emision", "fecha_vencimiento")
    def _check_fechas(self):
        for cert in self:
            if cert.fecha_emision and cert.fecha_vencimiento and cert.fecha_vencimiento < cert.fecha_emision:
                raise ValidationError(self.env._("La fecha de vencimiento no puede ser anterior a la de emisión."))

    @api.depends("name", "grua_id", "fecha_vencimiento")
    def _compute_display_name(self):
        for cert in self:
            partes = [cert.name or cert.grua_id.name or ""]
            if cert.fecha_vencimiento:
                partes.append(self.env._("vence %s", cert.fecha_vencimiento.strftime("%d/%m/%Y")))
            cert.display_name = " · ".join(p for p in partes if p)

    @api.model_create_multi
    def create(self, vals_list):
        certs = super().create(vals_list)
        # Al subir el certificado nuevo se cierra el aviso pendiente de renovación.
        # Si se carga un certificado viejo como historial, el aviso sigue abierto.
        gruas = certs.grua_id.filtered(lambda g: g.certificado_actual_id in certs)
        gruas.activity_feedback(
            ["certificados_e4.mail_act_renovar_certificado"],
            feedback=self.env._("Se cargó el certificado nuevo."),
        )
        for cert in certs:
            cert.grua_id.message_post(body=self.env._(
                "Certificado cargado: %(folio)s, vence el %(fecha)s.",
                folio=cert.name or "-", fecha=cert.fecha_vencimiento.strftime("%d/%m/%Y"),
            ))
        return certs

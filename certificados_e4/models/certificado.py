from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class GruaCertificado(models.Model):
    _name = "e4.grua.certificado"
    _description = "Certificado de grúa viajera"
    _inherit = ["mail.thread"]
    _order = "fecha_vencimiento desc, id desc"

    grua_id = fields.Many2one("e4.grua", string="Grúa", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="grua_id.company_id", store=True)
    name = fields.Char(string="No. de certificado", tracking=True, index="trigram",
                       help="Por ejemplo E4-1037.")
    fecha_emision = fields.Date(string="Fecha de inspección", required=True, tracking=True)
    fecha_vencimiento = fields.Date(string="Vigencia", required=True, tracking=True,
                                    compute="_compute_fecha_vencimiento", store=True, readonly=False, precompute=True,
                                    help="Se llena con un año menos un día a partir de la inspección; se puede cambiar.")
    prueba_carga = fields.Char(string="Prueba con carga", help="Carga con la que se probó, por ejemplo \"15 TON\".")
    reporte_inspeccion = fields.Char(string="Reporte de inspección", help="Por ejemplo RI-GE4-1037-2025.")
    inspector = fields.Char(string="Inspector")
    inspector_cert = fields.Char(string="Cert. No. del inspector")
    emitido_por = fields.Char(string="Emitido por", tracking=True,
                              default="Constructora Etres, S.A. de C.V.")
    archivo = fields.Binary(string="Certificado (PDF)", required=True, attachment=True)
    archivo_nombre = fields.Char(string="Nombre del archivo")
    notas = fields.Text()

    @api.depends("fecha_emision")
    def _compute_fecha_vencimiento(self):
        for cert in self:
            if cert.fecha_emision:
                cert.fecha_vencimiento = cert.fecha_emision + relativedelta(years=1, days=-1)

    @api.constrains("fecha_emision", "fecha_vencimiento")
    def _check_fechas(self):
        for cert in self:
            if cert.fecha_emision and cert.fecha_vencimiento and cert.fecha_vencimiento < cert.fecha_emision:
                raise ValidationError(self.env._("La fecha de vencimiento no puede ser anterior a la de inspección."))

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
                "Certificado cargado: %(folio)s, vigente hasta el %(fecha)s.",
                folio=cert.name or "-", fecha=cert.fecha_vencimiento.strftime("%d/%m/%Y"),
            ))
        return certs

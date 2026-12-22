import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged

PDF = base64.b64encode(b"%PDF-1.4\n%prueba\n")


class GruaCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoy = fields.Date.context_today(cls.env["e4.grua"])
        cls.planta = cls.env["e4.planta"].create({"name": "Planta prueba"})
        cls.grua = cls.env["e4.grua"].create({
            "planta_id": cls.planta.id,
            "name": "Grúa 1 - Nave 2",
            "numero_serie": "SER-001",
            "capacidad": "5 ton",
        })

    def _cert(self, emision, vence, grua=None):
        return self.env["e4.grua.certificado"].create({
            "grua_id": (grua or self.grua).id,
            "name": "CERT-%s" % vence,
            "fecha_emision": emision,
            "fecha_vencimiento": vence,
            "archivo": PDF,
            "archivo_nombre": "certificado.pdf",
        })


@tagged("post_install", "-at_install")
class TestGrua(GruaCase):

    def test_token_y_qr(self):
        self.assertTrue(self.grua.token)
        self.assertTrue(self.grua.url_publica.endswith("/grua/%s" % self.grua.token))
        self.assertTrue(self.grua.qr_image)
        otra = self.env["e4.grua"].create({"name": "Grúa 2", "planta_id": self.planta.id})
        self.assertNotEqual(otra.token, self.grua.token)

    def test_estados(self):
        self.assertEqual(self.grua.estado, "sin_certificado")
        viejo = self._cert(self.hoy - timedelta(days=400), self.hoy - timedelta(days=35))
        self.assertEqual(self.grua.estado, "vencido")
        nuevo = self._cert(self.hoy - timedelta(days=5), self.hoy + timedelta(days=360))
        self.assertEqual(self.grua.certificado_actual_id, nuevo)
        self.assertEqual(self.grua.estado, "vigente")
        nuevo.fecha_vencimiento = self.hoy + timedelta(days=10)
        self.assertEqual(self.grua.estado, "por_vencer")
        nuevo.unlink()
        self.assertEqual(self.grua.certificado_actual_id, viejo)

    def test_vigencia_un_anio(self):
        from datetime import date
        cert = self.env["e4.grua.certificado"].create({
            "grua_id": self.grua.id,
            "name": "E4-1037",
            "fecha_emision": date(2026, 10, 21),
            "archivo": PDF,
        })
        self.assertEqual(cert.fecha_vencimiento, date(2027, 10, 20))

    def test_conteos_planta(self):
        self.env["e4.grua"].create({"name": "Grúa 2", "planta_id": self.planta.id})
        self._cert(self.hoy - timedelta(days=400), self.hoy - timedelta(days=35))
        self.assertEqual(
            (self.planta.grua_count, self.planta.vencidos, self.planta.sin_certificado, self.planta.vigentes),
            (2, 1, 1, 0),
        )

    def test_fechas_invalidas(self):
        with self.assertRaises(ValidationError):
            self._cert(self.hoy, self.hoy - timedelta(days=1))

    def test_aviso_vencimiento(self):
        self._cert(self.hoy - timedelta(days=300), self.hoy + timedelta(days=20))
        self.env["e4.grua"]._cron_aviso_vencimiento()
        tipo = self.env.ref("certificados_e4.mail_act_renovar_certificado")
        actividades = self.grua.activity_ids.filtered(lambda a: a.activity_type_id == tipo)
        self.assertEqual(len(actividades), 1)
        # No se repite el aviso del mismo certificado
        self.env["e4.grua"]._cron_aviso_vencimiento()
        self.assertEqual(len(self.grua.activity_ids.filtered(lambda a: a.activity_type_id == tipo)), 1)
        # Al cargar el certificado nuevo se cierra el aviso
        self._cert(self.hoy, self.hoy + timedelta(days=365))
        self.assertFalse(self.grua.activity_ids.filtered(lambda a: a.activity_type_id == tipo))

    def test_etiqueta_pdf(self):
        # En modo de pruebas Odoo no llama a wkhtmltopdf; se revisa el HTML de la etiqueta.
        html, _tipo = self.env["ir.actions.report"]._render_qweb_html(
            "certificados_e4.action_report_etiqueta_grua", self.grua.ids
        )
        self.assertIn(b"SER-001", html)
        self.assertIn(b"data:image/png;base64", html)


@tagged("post_install", "-at_install")
class TestPaginaPublica(HttpCase, GruaCase):

    def test_pagina_vigente(self):
        self._cert(self.hoy - timedelta(days=5), self.hoy + timedelta(days=360))
        res = self.url_open("/grua/%s" % self.grua.token)
        self.assertEqual(res.status_code, 200)
        self.assertIn("VIGENTE", res.text)
        self.assertIn("SER-001", res.text)
        pdf = self.url_open("/grua/%s/certificado" % self.grua.token)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertIn("inline", pdf.headers["Content-Disposition"])

    def test_pagina_vencida(self):
        self._cert(self.hoy - timedelta(days=400), self.hoy - timedelta(days=1))
        res = self.url_open("/grua/%s" % self.grua.token)
        self.assertIn("VENCIDO", res.text)

    def test_token_invalido(self):
        res = self.url_open("/grua/no-existe")
        self.assertIn("QR NO VÁLIDO", res.text)
        self.assertEqual(self.url_open("/grua/no-existe/certificado").status_code, 404)

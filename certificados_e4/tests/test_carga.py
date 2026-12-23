import base64
import io
import zipfile
from datetime import date

from reportlab.pdfgen import canvas

from odoo.tests import TransactionCase, tagged

from ..models.lector_pdf import fecha_es, leer_certificado


def certificado_pdf(numero="E4-9037", identificacion="PRUEBA15TON0001", inspeccion="21 de octubre de 2026",
                    vigencia="20 de octubre de 2027", propietario="Energy de Prueba S. de R.L. de C.V.",
                    area="ALMACEN"):
    """PDF con el mismo acomodo que los certificados de E4 (tabla de etiquetas y valores)."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(540, 720))
    c.setFont("Helvetica", 9)

    def texto(x, y, t):
        c.drawString(x, y, t)

    texto(156, 657, "Constructora Etres, S.A. de C.V., a través de")
    texto(256, 489, "GRÚA")
    filas = [
        (471, [(28, "TIPO", "VIAJERA"), (117, "IDENTIFICACIÓN", identificacion), (358, "MARCA POLIPASTO", "SESA")]),
        (433, [(28, "ÁREA", area), (117, "CAPACIDAD NOMINAL", "15 TON"), (358, "PRUEBAS CON.", "15 TON")]),
        (399, [(28, "VOLTAJE", "220 vac"), (117, "CLARO DEL PUENTE", "13,338mm"),
               (241, "ALTURA DE IZAJE", "3845mm"), (358, "FECHA DE INSPECCIÓN", inspeccion)]),
        (359, [(28, "PROPIETARIO", propietario), (358, "VIGENCIA", vigencia)]),
    ]
    for y, columnas in filas:
        for x, etiqueta, valor in columnas:
            texto(x, y, etiqueta)
            texto(x + 20, y - 17, valor)
    texto(28, 323, "LOCALIZACIÓN")
    texto(358, 323, "NO. CERTIFICADO")
    texto(37, 306, "Boulevard Prueba No. 1160 Fracc Prueba 88715 Reynosa")
    texto(171, 291, "Mexico")
    texto(416, 289, numero)
    texto(38, 250, "siguientes registros documentales en el reporte de inspección correspondiente, con el No. RI-")
    texto(38, 236, "G%s-2026, y en cumplimiento con las secciones de las siguientes Normas y Códigos," % numero)
    texto(263, 128, "Inspector De Prueba")
    texto(313, 114, "Inspector")
    texto(293, 85, "Cert. No 26101459")
    c.showPage()
    c.save()
    return buffer.getvalue()


@tagged("post_install", "-at_install")
class TestCarga(TransactionCase):

    def test_fecha_es(self):
        self.assertEqual(fecha_es("21 de octubre de 2026"), date(2026, 10, 21))
        self.assertEqual(fecha_es("1 de Septiembre de 2027"), date(2027, 9, 1))
        self.assertEqual(fecha_es("13/06/2027"), date(2027, 6, 13))
        self.assertIsNone(fecha_es("sin fecha"))

    def test_lector(self):
        datos = leer_certificado(certificado_pdf())
        self.assertEqual(datos["identificacion"], "PRUEBA15TON0001")
        self.assertEqual(datos["numero"], "E4-9037")
        self.assertEqual(datos["area"], "ALMACEN")
        self.assertEqual(datos["claro_puente"], "13,338mm")
        self.assertEqual(datos["altura_izaje"], "3845mm")
        self.assertEqual(datos["prueba_carga"], "15 TON")
        self.assertEqual(datos["propietario"], "Energy de Prueba S. de R.L. de C.V.")
        self.assertEqual(datos["localizacion"], "Boulevard Prueba No. 1160 Fracc Prueba 88715 Reynosa Mexico")
        self.assertEqual(datos["fecha_inspeccion"], date(2026, 10, 21))
        self.assertEqual(datos["vigencia"], date(2027, 10, 20))
        self.assertEqual(datos["reporte_inspeccion"], "RI-GE4-9037-2026")
        self.assertEqual(datos["inspector"], "Inspector De Prueba")
        self.assertEqual(datos["inspector_cert"], "26101459")

    def _cargar(self, archivos):
        adjuntos = self.env["ir.attachment"].create([
            {"name": nombre, "raw": contenido} for nombre, contenido in archivos
        ])
        carga = self.env["e4.grua.carga"].create({"archivo_ids": [(6, 0, adjuntos.ids)]})
        carga.action_procesar()
        return carga

    def test_carga_masiva(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archivo_zip:
            archivo_zip.writestr("certs/NO CERT E4-9038 GV-350KG.pdf",
                                 certificado_pdf("E4-9038", "PRUEBA350KG", area="CUARTO DE CABEZAS"))
        carga = self._cargar([
            ("NO CERT E4-9037 GV-15TON.pdf", certificado_pdf()),
            ("certificados.zip", buffer.getvalue()),
            ("roto.pdf", b"esto no es un pdf"),
        ])
        self.assertIn("No se cargó", carga.resultado)
        plantas = self.env["e4.planta"].search([("partner_id.name", "=", "Energy de Prueba S. de R.L. de C.V.")])
        self.assertEqual(len(plantas), 1, "Dos grúas de la misma planta comparten planta")
        self.assertEqual(plantas.name, "Energy de Prueba - Boulevard Prueba No. 1160 Fracc")
        self.assertEqual(plantas.grua_count, 2, carga.resultado)
        grua = plantas.grua_ids.filtered(lambda g: g.numero_serie == "PRUEBA15TON0001")
        self.assertEqual(grua.name, "GV-15TON")
        self.assertEqual(grua.ubicacion, "ALMACEN")
        self.assertEqual(grua.certificado_actual_id.name, "E4-9037")
        self.assertEqual(grua.fecha_vencimiento, date(2027, 10, 20))
        self.assertTrue(grua.certificado_actual_id.archivo)

        # Renovación: misma grúa, certificado nuevo; y el repetido no se duplica.
        self._cargar([
            ("NO CERT E4-9901 GV-15TON.pdf", certificado_pdf(
                "E4-9901", inspeccion="20 de octubre de 2027", vigencia="19 de octubre de 2028", area="NAVE 2")),
            ("NO CERT E4-9037 GV-15TON.pdf", certificado_pdf()),
        ])
        self.assertEqual(len(grua.certificado_ids), 2)
        self.assertEqual(grua.certificado_actual_id.name, "E4-9901")
        self.assertEqual(grua.ubicacion, "NAVE 2")
        self.assertEqual(plantas.grua_count, 2)

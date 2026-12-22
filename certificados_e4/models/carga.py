import base64
import io
import logging
import re
import unicodedata
import zipfile

from markupsafe import Markup, escape

from odoo import fields, models

from .lector_pdf import leer_certificado

_logger = logging.getLogger(__name__)

SUFIJO_LEGAL = re.compile(r"[\s,]+S\.?\s*(A\.?|DE)\b.*$", re.IGNORECASE)
NOMBRE_EN_ARCHIVO = re.compile(r"E4[-\s]?\d+\s+(.+?)\.pdf$", re.IGNORECASE)
CAMPOS_GRUA = {
    "tipo": "tipo",
    "marca": "marca",
    "capacidad": "capacidad",
    "voltaje": "voltaje",
    "claro_puente": "claro_puente",
    "altura_izaje": "altura_izaje",
    "area": "ubicacion",
}


def _clave(texto):
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Z0-9]+", "", t.upper())


class GruaCarga(models.TransientModel):
    _name = "e4.grua.carga"
    _description = "Carga masiva de certificados de grúas"

    archivo_ids = fields.Many2many("ir.attachment", string="Certificados (PDF o ZIP)")
    estado = fields.Selection([("borrador", "Borrador"), ("hecho", "Hecho")], default="borrador")
    resultado = fields.Html(readonly=True, sanitize=False)

    # ------------------------------------------------------------------
    def _archivos(self):
        """(nombre, contenido) de cada PDF, abriendo los ZIP."""
        for adjunto in self.archivo_ids:
            contenido = adjunto.raw or b""
            if adjunto.name.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(contenido)) as archivo_zip:
                    for info in archivo_zip.infolist():
                        nombre = info.filename.rsplit("/", 1)[-1]
                        if nombre.lower().endswith(".pdf") and not nombre.startswith("."):
                            yield nombre, archivo_zip.read(info)
            else:
                yield adjunto.name, contenido

    def _partner(self, nombre):
        Partner = self.env["res.partner"]
        partner = Partner.search([("name", "=ilike", nombre), ("is_company", "=", True)], limit=1) \
            or Partner.search([("name", "=ilike", nombre)], limit=1)
        return partner or Partner.create({"name": nombre, "is_company": True})

    def _planta(self, datos, cache):
        propietario = (datos.get("propietario") or "").strip()
        localizacion = (datos.get("localizacion") or "").strip()
        llave = (_clave(propietario), _clave(localizacion))
        if llave in cache:
            return cache[llave]
        partner = self._partner(propietario) if propietario else self.env["res.partner"]
        Planta = self.env["e4.planta"].with_context(active_test=False)
        planta = Planta.search([
            ("partner_id", "=", partner.id or False),
            ("company_id", "=", self.env.company.id),
        ]).filtered(lambda p: _clave(p.localizacion) == llave[1])[:1]
        if not planta:
            corto = SUFIJO_LEGAL.sub("", propietario).strip() or propietario or "Sin propietario"
            lugar = " ".join(localizacion.split()[:5])
            planta = Planta.create({
                "name": "%s - %s" % (corto, lugar) if lugar else corto,
                "partner_id": partner.id or False,
                "localizacion": localizacion,
                "company_id": self.env.company.id,
            })
        cache[llave] = planta
        return planta

    def _procesar_uno(self, nombre, contenido, cache):
        datos = leer_certificado(contenido)
        faltan = [etiqueta for campo, etiqueta in (
            ("identificacion", "identificación"),
            ("numero", "No. de certificado"),
            ("fecha_inspeccion", "fecha de inspección"),
        ) if not datos.get(campo)]
        if faltan:
            return "error", "no se encontró %s" % ", ".join(faltan)

        Grua = self.env["e4.grua"].with_context(active_test=False)
        planta = self._planta(datos, cache)
        grua = Grua.search([
            ("numero_serie", "=ilike", datos["identificacion"]),
            ("company_id", "=", self.env.company.id),
        ], limit=1)
        valores_grua = {campo: datos[clave] for clave, campo in CAMPOS_GRUA.items() if datos.get(clave)}
        if datos.get("tipo"):
            valores_grua["tipo"] = datos["tipo"].capitalize()
        creada = False
        if not grua:
            m = NOMBRE_EN_ARCHIVO.search(nombre)
            grua = Grua.create(dict(
                valores_grua,
                name=(m.group(1).strip() if m else datos["identificacion"]),
                numero_serie=datos["identificacion"],
                planta_id=planta.id,
                responsable_id=(planta.responsable_id or self.env.user).id,
            ))
            creada = True

        if grua.certificado_ids.filtered(lambda c: _clave(c.name) == _clave(datos["numero"])):
            return "omitido", "%s ya estaba cargado en %s" % (datos["numero"], grua.name)

        cert = self.env["e4.grua.certificado"].create({
            "grua_id": grua.id,
            "name": datos["numero"],
            "fecha_emision": datos["fecha_inspeccion"],
            **({"fecha_vencimiento": datos["vigencia"]} if datos.get("vigencia") else {}),
            "prueba_carga": datos.get("prueba_carga"),
            "reporte_inspeccion": datos.get("reporte_inspeccion"),
            "inspector": datos.get("inspector"),
            "inspector_cert": datos.get("inspector_cert"),
            "archivo": base64.b64encode(contenido),
            "archivo_nombre": nombre,
        })
        if not creada and grua.certificado_actual_id == cert:
            # El certificado nuevo trae los datos más recientes de la grúa.
            grua.write(dict(valores_grua, planta_id=planta.id))
        accion = "creada" if creada else "renovada"
        return accion, "%s → %s (%s), vigente hasta %s" % (
            datos["numero"], grua.name, planta.name, cert.fecha_vencimiento.strftime("%d/%m/%Y"))

    def action_procesar(self):
        self.ensure_one()
        cache, filas = {}, []
        conteo = {"creada": 0, "renovada": 0, "omitido": 0, "error": 0}
        for nombre, contenido in self._archivos():
            try:
                with self.env.cr.savepoint():
                    tipo, detalle = self._procesar_uno(nombre, contenido, cache)
            except Exception as error:  # un PDF dañado no debe detener la carga de los demás
                _logger.warning("No se pudo leer %s", nombre, exc_info=True)
                tipo, detalle = "error", str(error) or error.__class__.__name__
                cache = {}
            conteo[tipo] += 1
            filas.append((tipo, nombre, detalle))

        etiquetas = {"creada": "Grúa nueva", "renovada": "Certificado agregado",
                     "omitido": "Ya existía", "error": "No se cargó"}
        colores = {"creada": "success", "renovada": "info", "omitido": "secondary", "error": "danger"}
        orden = {"error": 0, "creada": 1, "renovada": 2, "omitido": 3}
        renglones = Markup("").join(
            Markup('<tr><td><span class="badge text-bg-%s">%s</span></td><td>%s</td><td>%s</td></tr>') % (
                colores[t], etiquetas[t], n, d)
            for t, n, d in sorted(filas, key=lambda f: orden[f[0]])
        )
        resumen = Markup(
            "<p><b>%s</b> grúas nuevas · <b>%s</b> certificados agregados a grúas existentes · "
            "<b>%s</b> ya estaban cargados · <b>%s</b> con error</p>"
        ) % (conteo["creada"], conteo["renovada"], conteo["omitido"], conteo["error"])
        tabla = Markup('<table class="table table-sm"><thead><tr><th>Resultado</th><th>Archivo</th>'
                       '<th>Detalle</th></tr></thead><tbody>%s</tbody></table>') % renglones
        self.archivo_ids.unlink()
        self.write({"estado": "hecho", "resultado": resumen + tabla})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "name": self.env._("Resultado de la carga"),
        }

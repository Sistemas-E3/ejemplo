import base64
import mimetypes

import pytz

from odoo import fields, http
from odoo.http import request
from odoo.tools.image import image_data_uri

NO_CACHE = [
    ("Cache-Control", "no-store, max-age=0"),
    ("X-Robots-Tag", "noindex, nofollow"),
]


class GruaPublicController(http.Controller):

    def _grua(self, token):
        Grua = request.env["e4.grua"].sudo()
        return Grua.search([("token", "=", token)], limit=1) if token else Grua

    @http.route("/grua/<string:token>", type="http", auth="public", methods=["GET"], csrf=False, sitemap=False)
    def grua_page(self, token, **kw):
        grua = self._grua(token)
        tz = pytz.timezone(request.env.user.tz or "America/Matamoros")
        now = pytz.utc.localize(fields.Datetime.now()).astimezone(tz)
        cert = grua.certificado_actual_id if grua else False
        values = {
            "found": bool(grua) and grua.active,
            "grua": grua,
            "cert": cert,
            "estado": grua._estado_en(now.date()) if grua else False,
            "fmt": lambda d: d.strftime("%d/%m/%Y") if d else "",
            "token": token,
            "image_data_uri": image_data_uri,
            "checked_at": now.strftime("%d/%m/%Y %H:%M"),
        }
        response = request.render("certificados_e4.public_page", values)
        response.headers.update(dict(NO_CACHE))
        return response

    @http.route("/grua/<string:token>/certificado", type="http", auth="public", methods=["GET"], csrf=False, sitemap=False)
    def grua_certificado(self, token, download=None, **kw):
        grua = self._grua(token)
        cert = grua.certificado_actual_id if grua and grua.active else False
        if not cert or not cert.archivo:
            raise request.not_found()
        data = base64.b64decode(cert.archivo)
        filename = cert.archivo_nombre or "certificado_%s.pdf" % (grua.numero_serie or grua.id)
        mimetype = mimetypes.guess_type(filename)[0] or "application/pdf"
        disposition = "attachment" if download else "inline"
        headers = [
            ("Content-Type", mimetype),
            ("Content-Length", str(len(data))),
            ("Content-Disposition", http.content_disposition(filename, disposition)),
        ] + NO_CACHE
        return request.make_response(data, headers)

"""Lee los datos de un certificado de grúa viajera E4 a partir del PDF.

El certificado es una tabla: cada etiqueta (TIPO, IDENTIFICACIÓN, ...) tiene su valor
justo debajo. Se toman las líneas de texto con su posición y a cada valor se le asigna
la etiqueta de su renglón cuya columna empieza más cerca a la izquierda del valor.
"""
import io
import re
import unicodedata
from datetime import date

try:
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTTextLine
except ImportError:  # pdfminer.six viene con Odoo; sin él solo se pierde la lectura automática
    extract_pages = None

ETIQUETAS = {
    "TIPO": "tipo",
    "IDENTIFICACION": "identificacion",
    "MARCA POLIPASTO": "marca",
    "AREA": "area",
    "CAPACIDAD NOMINAL": "capacidad",
    "PRUEBAS CON.": "prueba_carga",
    "VOLTAJE": "voltaje",
    "CLARO DEL PUENTE": "claro_puente",
    "ALTURA DE IZAJE": "altura_izaje",
    "FECHA DE INSPECCION": "fecha_inspeccion",
    "PROPIETARIO": "propietario",
    "VIGENCIA": "vigencia",
    "LOCALIZACION": "localizacion",
    "NO. CERTIFICADO": "numero",
}

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}

# Distancia máxima (en puntos) entre la etiqueta del último renglón y su valor.
MARGEN_ULTIMO_RENGLON = 60


def _normalizar(texto):
    sin_acentos = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sin_acentos).strip().upper()


def fecha_es(texto):
    """'21 de octubre de 2026' -> date(2026, 10, 21). También acepta 21/10/2026."""
    if not texto:
        return None
    t = texto.strip().lower()
    m = re.search(r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:de\s+|del\s+)?(\d{4})", t)
    try:
        if m and m.group(2) in MESES:
            return date(int(m.group(3)), MESES[m.group(2)], int(m.group(1)))
        m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", t)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return None


def _lineas(contenido):
    lineas = []

    def recorrer(obj):
        if isinstance(obj, LTTextLine):
            texto = obj.get_text().strip()
            if texto:
                lineas.append((obj.x0, obj.x1, obj.y0, texto))
            return
        try:
            for hijo in obj:
                recorrer(hijo)
        except TypeError:
            pass

    for pagina in extract_pages(io.BytesIO(contenido), laparams=LAParams(all_texts=True), maxpages=1):
        recorrer(pagina)
    return lineas


def leer_certificado(contenido):
    """Regresa un dict con los campos encontrados en el PDF (puede venir incompleto)."""
    if extract_pages is None:
        return {}
    lineas = _lineas(contenido)
    etiquetas, valores = [], []
    for x0, x1, y, texto in lineas:
        clave = ETIQUETAS.get(_normalizar(texto))
        if clave:
            etiquetas.append((x0, y, clave))
        else:
            valores.append((x0, x1, y, texto))
    if not etiquetas:
        return {}

    # Renglones de etiquetas, de arriba hacia abajo (en PDF la y crece hacia arriba).
    renglones = {}
    for x0, y, clave in etiquetas:
        llave = next((r for r in renglones if abs(r - y) < 3), y)
        renglones.setdefault(llave, []).append((x0, clave))
    ys = sorted(renglones, reverse=True)

    datos = {}
    for i, y in enumerate(ys):
        limite = ys[i + 1] if i + 1 < len(ys) else y - MARGEN_ULTIMO_RENGLON
        columnas = sorted(renglones[y])
        encontrados = sorted(
            (v for v in valores if limite < v[2] < y),
            key=lambda v: (-v[2], v[0]),
        )
        for x0, x1, _vy, texto in encontrados:
            centro = (x0 + x1) / 2
            candidatas = [c for c in columnas if c[0] - 5 <= centro]
            clave = (candidatas[-1] if candidatas else columnas[0])[1]
            datos.setdefault(clave, []).append(texto)

    resultado = {k: " ".join(v).strip() for k, v in datos.items()}

    texto_completo = "\n".join(l[3] for l in sorted(lineas, key=lambda l: (-l[2], l[0])))
    corrido = re.sub(r"-\s*\n\s*", "-", texto_completo)
    corrido = re.sub(r"\s+", " ", corrido)
    m = re.search(r"No\.\s*(RI-[A-Z0-9-]+\d)", corrido)
    if m:
        resultado["reporte_inspeccion"] = m.group(1)
    m = re.search(r"Cert\.\s*No\.?\s*([A-Z0-9-]+)", corrido)
    if m:
        resultado["inspector_cert"] = m.group(1)
    inspector = [l for l in lineas if _normalizar(l[3]) == "INSPECTOR"]
    if inspector:
        y_insp = inspector[0][2]
        arriba = [l for l in lineas if 0 < l[2] - y_insp < 25]
        if arriba:
            resultado["inspector"] = min(arriba, key=lambda l: l[2] - y_insp)[3]

    for campo in ("fecha_inspeccion", "vigencia"):
        if campo in resultado:
            resultado[campo] = fecha_es(resultado[campo])
    return resultado

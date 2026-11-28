"""Exporta semanas de VyMC al formato Word «Programa para la reunión de entre semana».

Usa `docx_template/programa_semanal.docx` (8 semanas, una tabla por página) como plantilla: toma la
tabla de la primera semana, la clona por cada semana pedida y rellena los textos. Solo stdlib.
Los datos salen del mismo serializer que usa la app móvil (partes de Asignaciones, oraciones, canciones…).
"""
import io
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

PLANTILLA = Path(__file__).parent / 'docx_template' / 'programa_semanal.docx'

# Referencias de la guía de estudio que el Word no muestra: "(lmd lección 3 punto 3)", "lmd apéndice A punto 21. Título:"
_REF_FINAL = re.compile(r'\s*\((?:lmd|th|lff|w\d|it|lvs)[^)]*\)\s*$', re.I)
_REF_INICIO = re.compile(r'\blmd apéndice [A-Z] punto \d+\.\s*(?:Título:\s*)?', re.I)


def _titulo_corto(titulo):
    titulo = _REF_INICIO.sub('', titulo or '')
    return _REF_FINAL.sub('', titulo).strip()


def _fmt_tiempo(segundos, defecto='0:00'):
    return defecto if segundos is None else f'{segundos // 60}:{segundos % 60:02d}'


# ---------- edición de XML por regex (la plantilla es regular: filas > celdas > párrafos) ----------
_P = re.compile(r'<w:p[ >].*?</w:p>', re.S)
_TC = re.compile(r'<w:tc>.*?</w:tc>', re.S)
_TR = re.compile(r'<w:tr[ >].*?</w:tr>', re.S)


def _set_parrafo(p, texto):
    """Reemplaza el texto del párrafo conservando su formato (pPr y rPr de la primera corrida)."""
    abre = re.match(r'<w:p[^>]*>', p).group(0)
    ppr = re.search(r'<w:pPr>.*?</w:pPr>', p, re.S)
    ppr = ppr.group(0) if ppr else ''
    resto = p[len(abre):-len('</w:p>')].replace(ppr, '', 1)
    run = re.search(r'<w:r[ >].*?</w:r>', resto, re.S)
    rpr = re.search(r'<w:rPr\s*/>|<w:rPr>.*?</w:rPr>', run.group(0), re.S) if run else None
    rpr = rpr.group(0) if rpr else ''
    if texto == '' or texto is None:
        return f'{abre}{ppr}</w:p>'
    return f'{abre}{ppr}<w:r>{rpr}<w:t xml:space="preserve">{escape(str(texto))}</w:t></w:r></w:p>'


def _set_celda(celda, texto, parrafo=-1):
    """Cambia el texto de un párrafo de la celda (por defecto el último), sin tocar los demás."""
    m = list(_P.finditer(celda))[parrafo]
    return celda[:m.start()] + _set_parrafo(m.group(0), texto) + celda[m.end():]


def _rellenar_semana(tabla, datos):
    """datos: {(fila, celda[, párrafo]): texto}. Sustitución por posición, no por contenido."""
    fila_n = [-1]

    def fila_cb(mf):
        fila_n[0] += 1
        celda_n = [-1]

        def celda_cb(mc):
            celda_n[0] += 1
            celda = mc.group(0)
            for k, texto in datos.items():
                if k[0] == fila_n[0] and k[1] == celda_n[0]:
                    celda = _set_celda(celda, texto, k[2] if len(k) > 2 else -1)
            return celda

        return _TC.sub(celda_cb, mf.group(0))

    return _TR.sub(fila_cb, tabla)


def _cab_semana(semana):
    """'SEMANA 9 – 15 DE NOVIEMBRE | LECTURA SEMANAL DE LA BIBLIA JEREMÍAS 51, 52'"""
    etiqueta = semana['semana'].upper()
    if etiqueta.count(' DE ') > 1:  # cruza de mes: "30 DE NOVIEMBRE – 6 DE DICIEMBRE" -> "... AL 6 ..."
        etiqueta = etiqueta.replace(' – ', ' AL ')
    return f"{etiqueta} | LECTURA SEMANAL DE LA BIBLIA {semana['lectura_semanal'].upper()}"


def _datos_semana(s):
    """Mapa de textos de una semana. Índices (fila, celda[, párrafo]) según la plantilla."""
    partes = {p['numero']: p for p in s['partes']}
    d = {
        (2, 0, 0): _cab_semana(s),
        (2, 2): s['presidente'] or '',
        (3, 2): s['consejero'] or '',
        (5, 1): f"Canción {s['cancion_inicial']}" if s['cancion_inicial'] else '',
        (5, 3): s['oracion_inicial'] or '',
        (19, 1): f"Canción {s['cancion_intermedia']}" if s['cancion_intermedia'] else '',
        (23, 1): f"Canción {s['cancion_final']}" if s['cancion_final'] else '',
        (23, 3): s['oracion_final'] or '',
    }

    def parte(fila, numero, celda_nombre, celda_aux=None, espaciado=False):
        p = partes.get(numero)
        if not p:
            for c in (0, 1, celda_nombre) + ((celda_aux,) if celda_aux else ()):
                d[(fila, c)] = ''
            return
        mins = f'( {p["minutos"]} mins. )' if espaciado else f'({p["minutos"]} mins.)'
        titulo = _titulo_corto(p['titulo'])
        d[(fila, 0)] = _fmt_tiempo(p['tiempo'])
        d[(fila, 1)] = ' '.join(x for x in (f'{numero}.', titulo, mins if p['minutos'] else '') if x)
        d[(fila, celda_nombre)] = p['principal'] or ''
        if celda_aux:
            d[(fila, celda_aux)] = p['auxiliar'] or ''

    parte(9, 1, 2)
    parte(10, 2, 2)
    parte(11, 3, 4, 3)
    parte(14, 4, 3, 2, True)
    parte(15, 5, 3, 2, True)
    parte(16, 6, 3, 2, True)
    parte(20, 7, 2)

    est = s['estudio_biblico']
    d[(21, 0)] = _fmt_tiempo(est['tiempo'])
    nombres = [n for n in (est['conductor'], est['lector']) if n]
    d[(21, 3)] = ' / '.join(nombres)
    return d


def generar_docx(semanas):
    """semanas: iterable de SemanaVyMC -> bytes del .docx (una semana por página)."""
    from api.serializers import SemanaVyMCSerializer

    with zipfile.ZipFile(PLANTILLA) as z:
        xml = z.read('word/document.xml').decode('utf8')
        resto = {n: z.read(n) for n in z.namelist() if n != 'word/document.xml'}
        infos = {i.filename: i for i in z.infolist()}

    xml = re.sub(r' w14:(?:paraId|textId)="[^"]*"', '', xml)  # ids duplicados al clonar la tabla
    tablas = list(re.finditer(r'<w:tbl>.*?</w:tbl>', xml, re.S))
    cabecera = xml[:tablas[0].start()]
    plantilla = tablas[0].group(0)
    separador = xml[tablas[0].end():tablas[1].start()]  # párrafo vacío + salto de página
    cola = xml[tablas[-1].end():]

    ctx = {}
    bloques = []
    for sem in semanas:
        s = SemanaVyMCSerializer(sem, context=ctx).data
        bloques.append(_rellenar_semana(plantilla, _datos_semana(s)))
    if not bloques:
        raise ValueError('No hay semanas para exportar.')
    nuevo = cabecera + separador.join(bloques) + cola

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as out:
        out.writestr(infos['[Content_Types].xml'], resto.pop('[Content_Types].xml'))
        out.writestr('word/document.xml', nuevo.encode('utf8'))
        for nombre, datos in resto.items():
            out.writestr(infos[nombre], datos)
    return buf.getvalue()

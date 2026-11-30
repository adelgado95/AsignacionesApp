"""Word (.docx) del programa de privilegios, con la misma tabla y colores que el PDF (carta horizontal).

Sin plantilla: se arma el .docx a mano (zip + XML), solo librería estándar. A diferencia del PDF no tiene que caber
en una hoja: la tabla sigue en las siguientes páginas y repite el encabezado.
"""
import datetime as dt
import io
import zipfile
from xml.sax.saxutils import escape

from django.conf import settings

from .pdf import COLUMNAS, week_start

TEAL, TEAL_DARK, ZEBRA, LINEA, GRIS = '387C88', '1D4C55', 'F3F7F8', 'C8D3D6', '999999'
ANCHO_TOTAL = 14400          # twips: carta horizontal (15840) menos márgenes de 0.5"
ANCHO_FECHA = 1500
FONT_PT = 9

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                 '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                 '</Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>')
DOC_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>')
STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {NS}>'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:eastAsia="Arial"/>'
          f'<w:color w:val="222222"/><w:sz w:val="{FONT_PT * 2}"/><w:szCs w:val="{FONT_PT * 2}"/><w:lang w:val="es-ES"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '</w:styles>')


def _run(texto, negrita=False, color=None, pt=None):
    props = ''
    if negrita:
        props += '<w:b/>'
    if color:
        props += f'<w:color w:val="{color}"/>'
    if pt:
        props += f'<w:sz w:val="{int(pt * 2)}"/><w:szCs w:val="{int(pt * 2)}"/>'
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(str(texto))}</w:t></w:r>'


def _parrafo(runs, jc=None, despues=0):
    pr = f'<w:spacing w:after="{despues}"/>' + (f'<w:jc w:val="{jc}"/>' if jc else '')
    return f'<w:p><w:pPr>{pr}</w:pPr>{runs}</w:p>'


def _celda(ancho, parrafos, relleno=None, borde_sup=False):
    borde = f'<w:tcBorders><w:top w:val="single" w:sz="12" w:space="0" w:color="{TEAL}"/></w:tcBorders>' if borde_sup else ''
    shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{relleno}"/>' if relleno else ''
    return f'<w:tc><w:tcPr><w:tcW w:w="{ancho}" w:type="dxa"/>{borde}{shd}</w:tcPr>{parrafos}</w:tc>'


def _anchos():
    resto = (ANCHO_TOTAL - ANCHO_FECHA) // len(COLUMNAS)
    return [ANCHO_FECHA] + [resto] * len(COLUMNAS)


def _tabla(programas):
    anchos = _anchos()
    grid = ''.join(f'<w:gridCol w:w="{a}"/>' for a in anchos)
    encabezados = ['Fecha'] + [titulo for _, titulo in COLUMNAS]
    filas = ['<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' + ''.join(
        _celda(a, _parrafo(_run(h, negrita=True, color='FFFFFF', pt=FONT_PT - 1)), relleno=TEAL)
        for a, h in zip(anchos, encabezados)) + '</w:tr>']
    semana_anterior = None
    for i, p in enumerate(programas):
        lunes = week_start(p.fecha)
        nuevo = semana_anterior is not None and lunes != semana_anterior
        semana_anterior = lunes
        relleno = ZEBRA if i % 2 else None
        celdas = [_celda(anchos[0], _parrafo(_run(p.get_dia(), negrita=True)) + _parrafo(_run(p.fecha.strftime('%d/%m/%Y'))),
                         relleno, nuevo)]
        for a, (campo, _) in zip(anchos[1:], COLUMNAS):
            persona = getattr(p, campo)
            runs = _run(persona.name) if persona else _run('—', color=GRIS)
            celdas.append(_celda(a, _parrafo(runs), relleno, nuevo))
        filas.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>' + ''.join(celdas) + '</w:tr>')
    return ('<w:tbl><w:tblPr>'
            f'<w:tblW w:w="{ANCHO_TOTAL}" w:type="dxa"/>'
            f'<w:tblBorders><w:insideH w:val="single" w:sz="4" w:space="0" w:color="{LINEA}"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{LINEA}"/></w:tblBorders>'
            '<w:tblLayout w:type="fixed"/>'
            '<w:tblCellMar><w:top w:w="50" w:type="dxa"/><w:left w:w="80" w:type="dxa"/>'
            '<w:bottom w:w="50" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar>'
            f'</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(filas)}</w:tbl>')


def render_docx(programas, periodo: str) -> bytes:
    """`programas`: filas de ProgramaPrivilegio -> bytes del .docx, en orden ascendente por fecha."""
    programas = sorted(programas, key=lambda p: p.fecha)
    congregacion = getattr(settings, 'CONGREGACION', '')
    cuerpo = ''
    if congregacion:
        cuerpo += _parrafo(_run(congregacion, color='555555', pt=9), despues=40)
    cuerpo += _parrafo(_run('Programa de privilegios', negrita=True, color=TEAL_DARK, pt=17), despues=60)
    cuerpo += _parrafo(_run(periodo, color='333333', pt=11), despues=200)
    cuerpo += _tabla(programas)
    cuerpo += _parrafo(_run(f'Generado el {dt.date.today():%d/%m/%Y}', color='777777', pt=7.5), jc='right')
    sect = ('<w:sectPr><w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/>'
            '<w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>')
    documento = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{cuerpo}{sect}</w:body></w:document>'

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', CONTENT_TYPES)
        z.writestr('_rels/.rels', RELS)
        z.writestr('word/document.xml', documento)
        z.writestr('word/styles.xml', STYLES)
        z.writestr('word/_rels/document.xml.rels', DOC_RELS)
    return buf.getvalue()

"""Reporte de permisos de los varones (activos e inactivos): tabla en el admin y exportación a Excel (.xlsx) y PDF.

El .xlsx se arma a mano (zip + XML), solo librería estándar, igual que el Word de privilegios: no hace falta openpyxl.
El PDF usa WeasyPrint (como el de privilegios), importado solo al exportar.
"Activo" = `Person.visible`.
"""
import datetime as dt
import io
import zipfile
from xml.sax.saxutils import escape

from django.conf import settings
from django.template.loader import render_to_string

from .models import PERMISO_CHOICES, Person

ESTADOS = {'todos': 'Todos', 'activos': 'Activos', 'inactivos': 'Inactivos'}


def varones(estado='todos'):
    """Varones ordenados: activos primero, luego por nombre."""
    qs = Person.objects.filter(gender='M').select_related('user')
    if estado == 'activos':
        qs = qs.filter(visible=True)
    elif estado == 'inactivos':
        qs = qs.filter(visible=False)
    return list(qs.order_by('-visible', 'name'))


def filas(personas):
    """Una fila por persona: datos + un booleano por permiso (en el orden de PERMISO_CHOICES)."""
    roles = dict(Person.ROL_CHOICES)
    out = []
    for p in personas:
        tiene = set(p.permisos or [])
        permisos = [clave in tiene for clave, _ in PERMISO_CHOICES]
        out.append({
            'id': p.pk,
            'nombre': p.name,
            'rol': roles.get(p.rol, p.rol),
            'activo': p.visible,
            'usuario': p.user.username if p.user_id else '',
            'permisos': permisos,
            'total': sum(permisos),
        })
    return out


def totales(rows):
    """Cuántas personas tienen cada permiso."""
    return [sum(r['permisos'][i] for r in rows) for i in range(len(PERMISO_CHOICES))]


# --- Excel -------------------------------------------------------------------------------------------------

ENCABEZADOS = ['Nombre', 'Rol', 'Estado', 'Usuario', *[label for _, label in PERMISO_CHOICES], 'Total permisos']
ANCHOS = [32, 20, 11, 16, *[max(12, len(label) + 2) for _, label in PERMISO_CHOICES], 15]

# Estilos (índices de cellXfs): 0 normal, 1 encabezado, 2 centrado, 3 "Sí" verde, 4 inactivo gris, 5 título, 6 total negrita
STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
          '<fonts count="5">'
          '<font><sz val="11"/><name val="Calibri"/></font>'
          '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
          '<font><b/><sz val="11"/><color rgb="FF1D6B3A"/><name val="Calibri"/></font>'
          '<font><sz val="11"/><color rgb="FF888888"/><name val="Calibri"/></font>'
          '<font><b/><sz val="14"/><name val="Calibri"/></font>'
          '</fonts>'
          '<fills count="4">'
          '<fill><patternFill patternType="none"/></fill>'
          '<fill><patternFill patternType="gray125"/></fill>'
          '<fill><patternFill patternType="solid"><fgColor rgb="FF387C88"/><bgColor indexed="64"/></patternFill></fill>'
          '<fill><patternFill patternType="solid"><fgColor rgb="FFE6F4EA"/><bgColor indexed="64"/></patternFill></fill>'
          '</fills>'
          '<borders count="2"><border/>'
          '<border><left style="thin"><color rgb="FFC8D3D6"/></left><right style="thin"><color rgb="FFC8D3D6"/></right>'
          '<top style="thin"><color rgb="FFC8D3D6"/></top><bottom style="thin"><color rgb="FFC8D3D6"/></bottom></border>'
          '</borders>'
          '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
          '<cellXfs count="7">'
          '<xf borderId="1" applyBorder="1"/>'
          '<xf fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
          '<alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
          '<xf borderId="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center"/></xf>'
          '<xf fontId="2" fillId="3" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
          '<alignment horizontal="center"/></xf>'
          '<xf fontId="3" borderId="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center"/></xf>'
          '<xf fontId="4" applyFont="1"/>'
          '<xf fontId="2" borderId="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center"/></xf>'
          '</cellXfs>'
          '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
          '</styleSheet>')

CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                 '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                 '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                 '</Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>')
WORKBOOK = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Permisos" sheetId="1" r:id="rId1"/></sheets>'
            '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">Permisos!$A$3:${last}${end}</definedName></definedNames>'
            '</workbook>')
WORKBOOK_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                 '</Relationships>')


def _col(i):
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _texto(ref, valor, estilo=0):
    return (f'<c r="{ref}" t="inlineStr" s="{estilo}"><is><t xml:space="preserve">{escape(str(valor))}</t></is></c>')


def _numero(ref, valor, estilo=2):
    return f'<c r="{ref}" s="{estilo}"><v>{valor}</v></c>'


def render_xlsx(rows, titulo):
    """Filas de `filas()` -> bytes del .xlsx (hoja "Permisos": título, encabezado con filtro, una fila por persona, totales)."""
    n = len(ENCABEZADOS)
    last = _col(n - 1)
    xml_rows = [f'<row r="1">{_texto("A1", titulo, 5)}</row>']
    xml_rows.append('<row r="3" ht="32" customHeight="1">'
                    + ''.join(_texto(f'{_col(i)}3', h, 1) for i, h in enumerate(ENCABEZADOS)) + '</row>')
    r = 3
    for row in rows:
        r += 1
        gris = 0 if row['activo'] else 4
        cells = [
            _texto(f'A{r}', row['nombre'], gris),
            _texto(f'B{r}', row['rol'], gris),
            _texto(f'C{r}', 'Activo' if row['activo'] else 'Inactivo', 2 if row['activo'] else 4),
            _texto(f'D{r}', row['usuario'], gris),
        ]
        for i, tiene in enumerate(row['permisos']):
            ref = f'{_col(4 + i)}{r}'
            cells.append(_texto(ref, 'Sí', 3) if tiene else _texto(ref, '', 2))
        cells.append(_numero(f'{last}{r}', row['total']))
        xml_rows.append(f'<row r="{r}">' + ''.join(cells) + '</row>')
    end = r
    r += 1
    total_cells = [_texto(f'A{r}', 'Total', 6)] + [_texto(f'{_col(i)}{r}', '', 0) for i in (1, 2, 3)]
    for i, t in enumerate(totales(rows)):
        total_cells.append(_numero(f'{_col(4 + i)}{r}', t, 6))
    total_cells.append(_texto(f'{last}{r}', '', 0))
    xml_rows.append(f'<row r="{r}">' + ''.join(total_cells) + '</row>')

    cols = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(ANCHOS))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0">'
             '<pane xSplit="1" ySplit="3" topLeftCell="B4" activePane="bottomRight" state="frozen"/>'
             '</sheetView></sheetViews>'
             f'<cols>{cols}</cols>'
             f'<sheetData>{"".join(xml_rows)}</sheetData>'
             f'<autoFilter ref="A3:{last}{max(end, 3)}"/>'
             '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
             '</worksheet>')

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', CONTENT_TYPES)
        z.writestr('_rels/.rels', RELS)
        z.writestr('xl/workbook.xml', WORKBOOK.replace('{last}', last).replace('{end}', str(max(end, 3))))
        z.writestr('xl/_rels/workbook.xml.rels', WORKBOOK_RELS)
        z.writestr('xl/styles.xml', STYLES)
        z.writestr('xl/worksheets/sheet1.xml', sheet)
    return buf.getvalue()


def nombre_archivo(estado, ext='xlsx'):
    sufijo = '' if estado == 'todos' else f'-{estado}'
    return f'permisos-varones{sufijo}-{dt.date.today():%Y%m%d}.{ext}'


# --- PDF ---------------------------------------------------------------------------------------------------

def render_pdf(rows, estado):
    """Filas de `filas()` -> bytes del PDF (carta horizontal; varias hojas si hace falta, con el encabezado repetido)."""
    from weasyprint import HTML  # se carga al exportar: ocupa ~30 MB que el API no necesita
    html = render_to_string('asignaciones/permisos_pdf.html', {
        'congregacion': getattr(settings, 'CONGREGACION', ''),
        'estado': ESTADOS[estado],
        'rows': rows,
        'permisos': [label for _, label in PERMISO_CHOICES],
        'totales': totales(rows),
        'activos': sum(r['activo'] for r in rows),
        'inactivos': sum(not r['activo'] for r in rows),
        'generado': dt.date.today().strftime('%d/%m/%Y'),
    })
    return HTML(string=html).write_pdf()

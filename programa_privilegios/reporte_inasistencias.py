"""Reporte de inasistencias a los privilegios: quién ha faltado más, ordenado de más a menos.

Cuenta, por persona y en el periodo elegido, solo los privilegios ya marcados en `<privilegio>_asistio`:
True = asistió, False = no asistió (falta). Los pendientes (None, sin marcar) se ignoran por completo, y quien solo
tiene pendientes no aparece. Total = asistió + no asistió; el % de faltas es sobre ese total.
También muestra las veces que la persona fue sustituto (`Sustitucion`).
Exporta a Excel (mismo armado a mano que el reporte de permisos) y PDF (WeasyPrint, importado solo al exportar).
"""
import datetime as dt
import io
import zipfile
from collections import Counter, defaultdict

from django.conf import settings
from django.template.loader import render_to_string

from asignaciones.reporte_permisos import (
    CONTENT_TYPES, RELS, STYLES, WORKBOOK, WORKBOOK_RELS, _col, _numero, _texto,
)

from .models import ProgramaPrivilegio, Sustitucion
from .pdf import COLUMNAS

ETIQUETA = dict(COLUMNAS)
ROLES = {'publicador': 'Publicador', 'siervo_ministerial': 'Siervo Ministerial', 'anciano': 'Anciano'}


def _fecha(valor):
    try:
        return dt.date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def parse_periodo(get):
    """`desde`/`hasta` (YYYY-MM-DD, inclusivos); vacíos = sin límite."""
    return _fecha(get.get('desde')), _fecha(get.get('hasta'))


def periodo_texto(desde, hasta):
    if desde and hasta:
        return f'del {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}'
    if desde:
        return f'desde el {desde:%d/%m/%Y}'
    if hasta:
        return f'hasta el {hasta:%d/%m/%Y}'
    return 'todas las fechas'


def filas(desde=None, hasta=None):
    """Una fila por persona con algún privilegio asignado en el periodo, de más a menos faltas."""
    programas = ProgramaPrivilegio.objects.select_related(*ETIQUETA)
    sustituciones = Sustitucion.objects.select_related('persona')
    if desde:
        programas = programas.filter(fecha__gte=desde)
        sustituciones = sustituciones.filter(programa__fecha__gte=desde)
    if hasta:
        programas = programas.filter(fecha__lte=hasta)
        sustituciones = sustituciones.filter(programa__fecha__lte=hasta)

    stats = defaultdict(lambda: {'asistio': 0, 'faltas': 0, 'ultima_falta': None, 'falto_en': Counter(),
                                 'sustituyo': 0})
    personas = {}
    for p in programas:
        for campo in ETIQUETA:
            persona = getattr(p, campo)
            asistio = getattr(p, f'{campo}_asistio')
            if persona is None or asistio is None:  # sin asignar o pendiente: no cuenta
                continue
            personas[persona.pk] = persona
            s = stats[persona.pk]
            if asistio is True:
                s['asistio'] += 1
            elif asistio is False:
                s['faltas'] += 1
                s['falto_en'][ETIQUETA[campo]] += 1
                if s['ultima_falta'] is None or p.fecha > s['ultima_falta']:
                    s['ultima_falta'] = p.fecha
    for sus in sustituciones:
        if sus.persona_id in stats:  # solo como dato extra de quien ya aparece
            stats[sus.persona_id]['sustituyo'] += 1

    out = []
    for pk, s in stats.items():
        persona = personas[pk]
        total = s['asistio'] + s['faltas']
        out.append({
            'id': pk,
            'nombre': persona.name,
            'rol': ROLES.get(persona.rol, persona.rol),
            'activo': persona.visible,
            **{k: s[k] for k in ('asistio', 'faltas', 'sustituyo', 'ultima_falta')},
            'total': total,
            'porcentaje': round(100 * s['faltas'] / total),
            'falto_en': ', '.join(f'{nombre} ×{n}' if n > 1 else nombre for nombre, n in s['falto_en'].most_common()),
        })
    out.sort(key=lambda r: (-r['faltas'], -r['porcentaje'], r['nombre']))
    for i, r in enumerate(out, 1):
        r['puesto'] = i
    return out


def resumen(rows):
    return {
        'personas': len(rows),
        'con_faltas': sum(1 for r in rows if r['faltas']),
        'faltas': sum(r['faltas'] for r in rows),
        'marcados': sum(r['total'] for r in rows),
    }


def nombre_archivo(desde, hasta, ext):
    rango = ''
    if desde or hasta:
        rango = f"-{desde:%Y%m%d}" if desde else '-inicio'
        rango += f"-{hasta:%Y%m%d}" if hasta else '-hoy'
    return f'inasistencias-privilegios{rango}-{dt.date.today():%Y%m%d}.{ext}'


# --- Excel -------------------------------------------------------------------------------------------------

ENCABEZADOS = ['#', 'Persona', 'Rol', 'Estado', 'Total', 'Asistió', 'No asistió',
               '% faltas', 'Última falta', 'Faltó en', 'Sustituyó']
ANCHOS = [5, 30, 18, 10, 9, 10, 11, 10, 13, 45, 11]


def render_xlsx(rows, titulo):
    n = len(ENCABEZADOS)
    last = _col(n - 1)
    xml_rows = [f'<row r="1">{_texto("A1", titulo, 5)}</row>',
                '<row r="3" ht="30" customHeight="1">'
                + ''.join(_texto(f'{_col(i)}3', h, 1) for i, h in enumerate(ENCABEZADOS)) + '</row>']
    r = 3
    for row in rows:
        r += 1
        gris = 0 if row['activo'] else 4
        cells = [
            _numero(f'A{r}', row['puesto']),
            _texto(f'B{r}', row['nombre'], gris),
            _texto(f'C{r}', row['rol'], gris),
            _texto(f'D{r}', 'Activo' if row['activo'] else 'Inactivo', 2 if row['activo'] else 4),
            _numero(f'E{r}', row['total']),
            _numero(f'F{r}', row['asistio']),
            _numero(f'G{r}', row['faltas'], 6 if row['faltas'] else 2),
            _numero(f'H{r}', row['porcentaje']),
            _texto(f'I{r}', row['ultima_falta'].strftime('%d/%m/%Y') if row['ultima_falta'] else '', 2),
            _texto(f'J{r}', row['falto_en'], 0),
            _numero(f'K{r}', row['sustituyo']),
        ]
        xml_rows.append(f'<row r="{r}">' + ''.join(cells) + '</row>')
    end = max(r, 3)

    cols = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(ANCHOS))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0">'
             '<pane xSplit="2" ySplit="3" topLeftCell="C4" activePane="bottomRight" state="frozen"/>'
             '</sheetView></sheetViews>'
             f'<cols>{cols}</cols><sheetData>{"".join(xml_rows)}</sheetData>'
             f'<autoFilter ref="A3:{last}{end}"/>'
             '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
             '</worksheet>')
    workbook = (WORKBOOK.replace('Permisos', 'Inasistencias').replace('{last}', last).replace('{end}', str(end)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', CONTENT_TYPES)
        z.writestr('_rels/.rels', RELS)
        z.writestr('xl/workbook.xml', workbook)
        z.writestr('xl/_rels/workbook.xml.rels', WORKBOOK_RELS)
        z.writestr('xl/styles.xml', STYLES)
        z.writestr('xl/worksheets/sheet1.xml', sheet)
    return buf.getvalue()


# --- PDF ---------------------------------------------------------------------------------------------------

def render_pdf(rows, periodo):
    from weasyprint import HTML  # se carga al exportar: ocupa ~30 MB que el API no necesita
    html = render_to_string('programa_privilegios/inasistencias_pdf.html', {
        'congregacion': getattr(settings, 'CONGREGACION', ''),
        'periodo': periodo,
        'rows': rows,
        'resumen': resumen(rows),
        'generado': dt.date.today().strftime('%d/%m/%Y'),
    })
    return HTML(string=html).write_pdf()

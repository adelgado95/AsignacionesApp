"""Reporte de asignaciones: solo las filas de Asignaciones (lectura de la Biblia y "Seamos mejores maestros"), por mes y año.

Cada fila es una `Asignation`; los datos del programa (semana, sección, parte y detalle) se toman de la parte de VyMC de esa
semana y número si está cargada. Si no lo está, se deduce: sección por el número (3 = Tesoros, 4 en adelante = Maestros) y la
parte sale del tipo de asignación.
"""
import datetime as dt
import io
import zipfile

from django.utils import timezone

from vymc.models import MESES, ParteVyMC, SemanaVyMC

from .models import Asignation
from .reporte_permisos import CONTENT_TYPES, RELS, STYLES, WORKBOOK_RELS, _col, _numero, _texto

SECCIONES = dict(ParteVyMC.SECCIONES)


def _int(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def parse_params(get):
    """Mes(es) y año del filtro. Sin `filtrar` (primera carga) se muestra el mes y año actuales; con `filtrar`, lo elegido
    (ningún mes = todos los meses; año vacío = todos los años)."""
    if 'filtrar' not in get:
        hoy = timezone.localdate()
        return {'meses': [hoy.month], 'anio': hoy.year}
    meses = sorted({m for m in map(_int, get.getlist('mes')) if m and 1 <= m <= 12})
    return {'meses': meses, 'anio': _int(get.get('anio'))}


def anios_disponibles():
    anios = {f.year for f in Asignation.objects.dates('asignation_date', 'year')}
    return sorted(anios | {timezone.localdate().year}, reverse=True)


def periodo_label(params):
    meses, anio = params['meses'], params['anio']
    nombres = [MESES[m - 1] for m in meses]
    if len(nombres) > 1:
        texto = ', '.join(nombres[:-1]) + ' y ' + nombres[-1]
    else:
        texto = nombres[0] if nombres else 'todos los meses'
    if anio:
        texto += f' de {anio}'
    elif not nombres:
        texto = 'todas las fechas'
    return texto[0].upper() + texto[1:]


def partir_titulo(titulo):
    """'Empecemos conversaciones. De casa en casa. Ofrece…' -> ('Empecemos conversaciones', 'De casa en casa. Ofrece…').
    Los títulos que son pregunta ('¿Qué dirías? Análisis…') se parten después del signo de cierre."""
    t = ' '.join((titulo or '').split())
    if not t:
        return '', ''
    corte = t.find('? ') + 1 if t.startswith('¿') and '? ' in t else (t.find('. ') if '. ' in t else -1)
    if corte <= 0:
        return t.rstrip('.'), ''
    return t[:corte].rstrip('.'), t[corte:].lstrip('. ').rstrip('.')


def semana_label(lunes):
    """'9 – 15 de noviembre' (con los dos meses si la semana cruza de mes)."""
    return SemanaVyMC(fecha_inicio=lunes).semana.replace('Semana ', '', 1)


def filas(params):
    qs = Asignation.objects.filter(asignation_date__isnull=False)
    if params['anio']:
        qs = qs.filter(asignation_date__year=params['anio'])
    if params['meses']:
        qs = qs.filter(asignation_date__month__in=params['meses'])
    asignaciones = list(qs.select_related('person', 'helper', 'asignation_type')
                        .order_by('asignation_date', 'asignation_number', 'room', 'id'))

    lunes_de = lambda f: f - dt.timedelta(days=f.weekday())
    semanas = SemanaVyMC.objects.filter(fecha_inicio__in={lunes_de(a.asignation_date) for a in asignaciones}).prefetch_related('partes')
    partes = {(s.fecha_inicio, p.numero): p for s in semanas for p in s.partes.all()}

    out, lunes_anterior = [], None
    for a in asignaciones:
        lunes = lunes_de(a.asignation_date)
        parte_vymc = partes.get((lunes, a.asignation_number))
        if parte_vymc and parte_vymc.titulo:
            parte, detalle = partir_titulo(parte_vymc.titulo)
        else:
            parte, detalle = a.asignation_type.type_name.strip().capitalize(), (a.notes or '').strip()
        if parte_vymc:
            seccion = SECCIONES[parte_vymc.seccion]
        else:
            seccion = SECCIONES[ParteVyMC.TESOROS if a.asignation_number == 3 else ParteVyMC.MAESTROS]
        asignado = a.person.name + (f' / {a.helper.name}' if a.helper else '')
        out.append({
            'id': a.pk,
            'fecha': a.asignation_date,
            'semana': semana_label(lunes),
            'seccion': seccion,
            'numero': a.asignation_number,
            'parte': parte,
            'detalle': detalle,
            'asignado': asignado,
            'sala_auxiliar': a.room == 2,
            'con_programa': parte_vymc is not None,
            'nuevo_bloque': lunes_anterior is not None and lunes != lunes_anterior,
        })
        lunes_anterior = lunes
    return out


# --- Excel (.xlsx armado a mano, como el de permisos; sin librerías) -----------------------------------------------------

# Estilos de permisos + 3 más (índices 7, 8, 9): texto largo con ajuste y arriba, fecha real centrada, texto centrado arriba.
_ESTILOS = STYLES.replace('<cellXfs count="7">', '<cellXfs count="10">').replace(
    '</cellXfs>',
    '<xf borderId="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
    '<xf borderId="1" numFmtId="14" applyBorder="1" applyNumberFormat="1" applyAlignment="1"><alignment horizontal="center" vertical="top"/></xf>'
    '<xf borderId="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top"/></xf>'
    '</cellXfs>')
TEXTO, FECHA, CENTRO = 7, 8, 9
ENCABEZADOS = ['Semana', 'Fecha', 'Sección', 'Núm.', 'Parte', 'Detalle', 'Asignado a', 'Sala']
ANCHOS = [26, 12, 25, 7, 30, 72, 36, 11]
_EPOCA = dt.date(1899, 12, 30)  # origen de los números de fecha de Excel


def render_xlsx(rows, titulo):
    """Filas de `filas()` -> bytes del .xlsx (hoja "Asignaciones": título, encabezado con filtro y una fila por asignación)."""
    n = len(ENCABEZADOS)
    last = _col(n - 1)
    xml_rows = [f'<row r="1">{_texto("A1", titulo, 5)}</row>',
                '<row r="3" ht="24" customHeight="1">'
                + ''.join(_texto(f'{_col(i)}3', h, 1) for i, h in enumerate(ENCABEZADOS)) + '</row>']
    r = 3
    for row in rows:
        r += 1
        celdas = [
            _texto(f'A{r}', row['semana'], TEXTO),
            _numero(f'B{r}', (row['fecha'] - _EPOCA).days, FECHA),
            _texto(f'C{r}', row['seccion'], TEXTO),
            _numero(f'D{r}', row['numero'], CENTRO),
            _texto(f'E{r}', row['parte'], TEXTO),
            _texto(f'F{r}', row['detalle'], TEXTO),
            _texto(f'G{r}', row['asignado'], TEXTO),
            _texto(f'H{r}', 'Auxiliar' if row['sala_auxiliar'] else 'Principal', CENTRO),
        ]
        xml_rows.append(f'<row r="{r}">' + ''.join(celdas) + '</row>')
    fin = max(r, 3)
    cols = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(ANCHOS))
    hoja = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="3" topLeftCell="A4" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            f'<cols>{cols}</cols><sheetData>{"".join(xml_rows)}</sheetData>'
            f'<autoFilter ref="A3:{last}{fin}"/>'
            '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/></worksheet>')
    libro = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             '<sheets><sheet name="Asignaciones" sheetId="1" r:id="rId1"/></sheets>'
             f'<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">Asignaciones!$A$3:${last}${fin}</definedName></definedNames>'
             '</workbook>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', CONTENT_TYPES)
        z.writestr('_rels/.rels', RELS)
        z.writestr('xl/workbook.xml', libro)
        z.writestr('xl/_rels/workbook.xml.rels', WORKBOOK_RELS)
        z.writestr('xl/styles.xml', _ESTILOS)
        z.writestr('xl/worksheets/sheet1.xml', hoja)
    return buf.getvalue()


def nombre_archivo(params):
    """asignaciones-2026-11-12.xlsx (año y meses del filtro) o asignaciones-todos.xlsx."""
    partes = [str(params['anio'])] if params['anio'] else []
    partes += [f'{m:02d}' for m in params['meses']]
    return f'asignaciones-{"-".join(partes) or "todos"}.xlsx'

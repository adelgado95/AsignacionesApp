"""Exporta semanas de VyMC a CSV (para abrir en Excel): una fila por elemento del programa.

Mismos datos que la app móvil y el Word (serializer): presidente, consejero, canciones, oraciones, partes 1-7 con
sus participantes (las partes de Asignaciones salen de ahí; "A / B" = asignado / ayudante) y el estudio bíblico.
UTF-8 con BOM y separador ";" (lo que espera Excel en español). NO poner la línea `sep=;`: junto al BOM hace que Excel
ignore la codificación y abra el archivo como ANSI (vocales con acento rotas: "Ã©").
"""
import csv
import io
from datetime import date

from .models import ParteVyMC

COLUMNAS = ['Semana', 'Fecha reunión', 'Lectura semanal', 'Sección', 'Núm', 'Parte', 'Minutos',
            'Persona', 'Sala auxiliar', 'Tiempo real']
SECCION = dict(ParteVyMC.SECCIONES)
PROGRAMA = 'Programa'


def _tiempo(segundos):
    return '' if segundos is None else f'{segundos // 60}:{segundos % 60:02d}'


def _filas_semana(sem, s):
    """sem: SemanaVyMC; s: datos del serializer."""
    reunion = date.fromisoformat(s['fecha_reunion']).strftime('%d/%m/%Y')  # día de la reunión de entre semana
    base = [sem.semana.replace('Semana ', '', 1), reunion, s['lectura_semanal']]

    def fila(seccion, num, parte, minutos='', persona='', aux='', tiempo=''):
        return base + [seccion, num, parte, minutos, persona or '', aux or '', tiempo]

    cancion = lambda n: f'Canción {n}' if n else ''
    filas = [
        fila(PROGRAMA, '', 'Presidente', persona=s['presidente']),
        fila(PROGRAMA, '', 'Consejero de la sala auxiliar', persona=s['consejero']),
        fila(PROGRAMA, '', cancion(s['cancion_inicial']) or 'Canción inicial'),
        fila(PROGRAMA, '', 'Oración inicial', persona=s['oracion_inicial']),
    ]
    intermedia_puesta = False
    for p in s['partes']:
        if p['seccion'] == ParteVyMC.VIDA and not intermedia_puesta:
            filas.append(fila(SECCION[ParteVyMC.VIDA], '', cancion(s['cancion_intermedia']) or 'Canción intermedia'))
            intermedia_puesta = True
        filas.append(fila(SECCION[p['seccion']], p['numero'], p['titulo'] or '', p['minutos'] or '',
                          p['principal'], p['auxiliar'], _tiempo(p['tiempo'])))
    if not intermedia_puesta:
        filas.append(fila(SECCION[ParteVyMC.VIDA], '', cancion(s['cancion_intermedia']) or 'Canción intermedia'))
    est = s['estudio_biblico']
    filas += [
        fila(SECCION[ParteVyMC.VIDA], est['numero'], f'{est["titulo"]} (conductor)', est['minutos'],
             est['conductor'], tiempo=_tiempo(est['tiempo'])),
        fila(SECCION[ParteVyMC.VIDA], est['numero'], f'{est["titulo"]} (lector)', est['minutos'], est['lector']),
        fila(PROGRAMA, '', cancion(s['cancion_final']) or 'Canción final'),
        fila(PROGRAMA, '', 'Oración final', persona=s['oracion_final']),
    ]
    return filas


def generar_csv(semanas):
    """semanas: iterable de SemanaVyMC -> bytes (UTF-8 con BOM)."""
    from api.serializers import SemanaVyMCSerializer

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';', lineterminator='\r\n')
    w.writerow(COLUMNAS)
    ctx = {}
    n = 0
    for sem in sorted(semanas, key=lambda x: x.fecha_inicio):
        for fila in _filas_semana(sem, SemanaVyMCSerializer(sem, context=ctx).data):
            w.writerow(fila)
        n += 1
    if not n:
        raise ValueError('No hay semanas para exportar.')
    return buf.getvalue().encode('utf-8-sig')

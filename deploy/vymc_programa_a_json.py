#!/usr/bin/env python3
"""Convierte el programa de VyMC (texto pegado desde Excel/Sheets, TSV o CSV) a JSON para /api/vymc/importar/.

  python3 deploy/vymc_programa_a_json.py programa.tsv > programa.json
  python3 deploy/vymc_programa_a_json.py programa.tsv -o programa.json

Una fila por parte; columnas separadas por tab, ; o 2+ espacios (las vacías se ignoran):
  Semana | Fecha reunión | Lectura | Sección | Núm | Título | Minutos | Descripción | Fecha | Nombre(s)
  Presidente:  Semana | Fecha reunión | Lectura | Presidente | Fecha | Nombre
Parte 8 = conductor del estudio; partes 1, 2 y 7 = persona de la parte; presidente. Todo esto es de VyMC.
Partes 3-6: en la app los participantes salen de Asignaciones, NO de VyMC, así que por defecto sus nombres no se
incluyen; con --con-asignaciones se generan filas de Asignaciones ("Nombre / Ayudante").
Solo stdlib.
"""
import argparse
import csv
import io
import json
import re
import sys
from datetime import date, datetime, timedelta

MESES = {m: i for i, m in enumerate(['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
                                     'septiembre', 'octubre', 'noviembre', 'diciembre'], start=1)}
SECCIONES = {'tesoros de la biblia': 'tesoros', 'seamos mejores maestros': 'maestros', 'nuestra vida cristiana': 'vida'}
TIPOS = [('lectura de la biblia', 'LECTURA DE LA BIBLIA'), ('empecemos conversaciones', 'EMPIECE CONVERSACIONES'),
         ('hagamos revisitas', 'HAGA REVISITAS'), ('hagamos discipulos', 'HAGA DISCIPULOS'),
         ('expliquemos nuestras creencias', 'EXPLIQUE SUS CREENCIAS'), ('discurso', 'DISCURSO')]
FECHA = re.compile(r'^\d{1,2}/\d{1,2}/\d{4}$')


def sin_tildes(t):
    return t.lower().translate(str.maketrans('áéíóúü', 'aeiouu'))


def lunes_de(texto, anio):
    m = re.match(r'\s*(\d{1,2})\s*(?:-\s*\d{1,2}\s*)?de\s+([a-záéíóú]+)', texto, re.I) \
        or re.match(r'\s*(\d{1,2})\s+de\s+([a-záéíóú]+)', texto, re.I)
    if not m or sin_tildes(m.group(2)) not in MESES:
        raise ValueError(f'No entiendo la semana «{texto}» (ej. «7-13 de diciembre» o «30 de noviembre a 6 de diciembre»).')
    return date(anio, MESES[sin_tildes(m.group(2))], int(m.group(1)))


def dmy(t):
    return datetime.strptime(t, '%d/%m/%Y').date()


def tokens(linea):
    if '\t' in linea:
        partes = linea.split('\t')
    elif linea.count(';') >= 5:
        partes = next(csv.reader(io.StringIO(linea), delimiter=';'))
    else:
        partes = re.split(r' {2,}', linea)
    return [p.strip() for p in partes if p.strip()]


def tipo_de(titulo, tiene_ayudante, avisos, ref):
    t = sin_tildes(titulo)
    for prefijo, nombre in TIPOS:
        if t.startswith(prefijo):
            return nombre
    if t.lstrip('¿').startswith('que dirias'):
        nombre = 'DISCURSO' if not tiene_ayudante else 'EMPIECE CONVERSACIONES'
        avisos.append(f'{ref}: «{titulo}» no es un tipo de asignación; se usó {nombre} (cámbialo en el JSON si no es correcto).')
        return nombre
    raise ValueError(f'{ref}: no sé qué tipo de asignación es «{titulo}».')


def convertir(texto, con_asignaciones=False):
    semanas, avisos, omitidos = {}, [], 0
    for n, linea in enumerate(texto.splitlines(), start=1):
        if not linea.strip() or sin_tildes(linea).startswith('semana\t'):
            continue
        tk = tokens(linea)
        ref = f'línea {n}'
        if len(tk) < 6 or not FECHA.match(tk[1]):
            raise ValueError(f'{ref}: formato no reconocido: {linea[:80]!r}')
        reunion = dmy(tk[1])
        lunes = lunes_de(tk[0], reunion.year)
        if lunes.weekday() != 0 or not lunes <= reunion <= lunes + timedelta(days=6):
            raise ValueError(f'{ref}: «{tk[0]}» no es una semana de lunes a domingo que contenga {tk[1]}.')
        s = semanas.setdefault(lunes, {'fecha_inicio': lunes.isoformat(), 'lectura_semanal': tk[2].upper(),
                                       'partes': [], 'asignaciones': []})
        resto = tk[3:]
        if sin_tildes(resto[0]) == 'presidente':
            s['presidente'] = resto[-1]
            continue
        seccion = SECCIONES.get(sin_tildes(resto[0]))
        if seccion is None:
            raise ValueError(f'{ref}: sección desconocida «{resto[0]}».')
        numero, titulo, minutos = int(resto[1]), resto[2], int(resto[3])
        nombre = resto[-1]
        desc = ' '.join(resto[4:-2]).strip() if FECHA.match(resto[-2]) else ' '.join(resto[4:-1]).strip()
        desc = desc.rstrip('.')
        if sin_tildes(titulo).startswith('estudio biblico de la congregacion'):
            s['conductor_estudio'] = nombre  # suele ser la parte 8, pero es la 9 en semanas con 4 partes de «Seamos mejores maestros»
            continue
        asignada = numero == 3 or (seccion == 'maestros' and 'presidente de la reunion' not in sin_tildes(desc))
        if seccion == 'maestros':
            sep = ' ' if titulo.endswith(('?', '!', '.')) else '. '
            titulo = f'{titulo}{sep}{desc}' if desc else titulo
        elif numero == 2 and not titulo.endswith('.'):
            titulo += '.'
        parte = {'numero': numero, 'seccion': seccion, 'titulo': titulo, 'minutos': minutos, 'asignada': asignada}
        if asignada and not con_asignaciones:
            omitidos += 1
        elif asignada:
            persona, _, ayudante = (x.strip() for x in nombre.partition(' / '))
            s['asignaciones'].append({'fecha': dmy(resto[-2]).isoformat() if FECHA.match(resto[-2]) else reunion.isoformat(),
                                      'numero': numero, 'sala': 1, 'tipo': tipo_de(resto[2], bool(ayudante), avisos, ref),
                                      'persona': persona, 'ayudante': ayudante or None})
        else:
            parte['persona'] = nombre
        s['partes'].append(parte)
    out = []
    for lunes in sorted(semanas):
        s = semanas[lunes]
        s['partes'].sort(key=lambda p: p['numero'])
        s['asignaciones'].sort(key=lambda a: a['numero'])
        if not s['asignaciones']:
            del s['asignaciones']
        out.append(s)
    if omitidos:
        avisos.append(f'{omitidos} nombres de las partes 3-6 no se incluyen (son de Asignaciones, no de VyMC). '
                      'Usa --con-asignaciones para cargarlos como asignaciones.')
    return {'fuente': 'programa de VyMC (convertido con vymc_programa_a_json.py)', 'alias': {}, 'semanas': out}, avisos


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('entrada', help='archivo TSV/CSV (o - para stdin)')
    ap.add_argument('--con-asignaciones', action='store_true', help='incluye los nombres de las partes 3-6 como filas de Asignaciones')
    ap.add_argument('-o', '--salida', help='archivo JSON de salida (por defecto, stdout)')
    a = ap.parse_args()
    texto = sys.stdin.read() if a.entrada == '-' else open(a.entrada, encoding='utf-8-sig').read()
    try:
        datos, avisos = convertir(texto, a.con_asignaciones)
    except ValueError as e:
        sys.exit(f'Error: {e}')
    js = json.dumps(datos, ensure_ascii=False, indent=2)
    if a.salida:
        open(a.salida, 'w', encoding='utf-8').write(js + '\n')
        print(f'{len(datos["semanas"])} semanas -> {a.salida}', file=sys.stderr)
    else:
        print(js)
    for av in avisos:
        print(f'AVISO: {av}', file=sys.stderr)

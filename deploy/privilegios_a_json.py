#!/usr/bin/env python3
"""Convierte el programa de privilegios (texto pegado desde Excel/Sheets) a JSON para /api/programa-privilegios/importar/.

  python3 deploy/privilegios_a_json.py privilegios.tsv -o privilegios.json
  python3 deploy/privilegios_a_json.py privilegios.tsv --fecha 22/12/2026=24/12/2026 -o privilegios.json

Primera fila = encabezados (el orden no importa; las columnas "Fecha2/Fecha3…" repetidas se ignoran):
  Fecha | Oracion Inicio | Oracion Final | Entrada | Auditorio | Microfono1 | Microfono2 | Plataforma | Audio | Lectura | (Presidente)
Fechas d/m/aaaa. Lo mejor es copiar desde Excel (columnas con tab). Si el texto trae espacios en vez de tabs, solo se acepta
cuando no hay celdas vacías (excepto las columnas ignoradas). No corrige fechas por su cuenta: usa --fecha VIEJA=NUEVA.
Solo stdlib.
"""
import argparse
import json
import re
import sys
from datetime import datetime

COLUMNAS = {'oracion inicio': 'oracion_inicio', 'oracion final': 'oracion_final', 'entrada': 'entrada', 'auditorio': 'auditorio',
            'microfono1': 'microfono1', 'microfono 1': 'microfono1', 'microfono2': 'microfono2', 'microfono 2': 'microfono2',
            'plataforma': 'plataforma', 'audio': 'audio', 'lectura': 'lector', 'lector': 'lector', 'presidente': 'presidente'}
DIAS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
FECHA = re.compile(r'^\d{1,2}/\d{1,2}/\d{4}$')


def sin_tildes(t):
    return t.strip().lower().translate(str.maketrans('áéíóúü', 'aeiouu'))


def dmy(t):
    return datetime.strptime(t.strip(), '%d/%m/%Y').date()


def convertir(texto, correcciones=None):
    correcciones, avisos = correcciones or {}, []
    lineas = [l for l in texto.splitlines() if l.strip()]
    if not lineas:
        raise ValueError('El archivo está vacío.')
    usa_tabs = '\t' in lineas[0]
    split = (lambda l: l.split('\t')) if usa_tabs else (lambda l: re.split(r' {2,}', l.strip()))
    cab = [sin_tildes(c) for c in split(lineas[0])]
    if not cab or cab[0] != 'fecha':
        raise ValueError('La primera fila debe ser el encabezado y empezar con "Fecha".')
    if usa_tabs:
        mapa = {i: COLUMNAS[c] for i, c in enumerate(cab) if c in COLUMNAS}
        desconocidas = [c for i, c in enumerate(cab) if i and c and c not in COLUMNAS and not re.match(r'^fecha\d*$', c)]
        if desconocidas:
            raise ValueError(f'Columnas desconocidas: {desconocidas}. Esperadas: {sorted(set(COLUMNAS))}')
    else:  # sin tabs: las celdas vacías no se pueden ubicar; solo columnas con valor, en el orden del encabezado
        nombres = [COLUMNAS[c] for c in cab[1:] if c in COLUMNAS]
        mapa = {i + 1: n for i, n in enumerate(nombres)}
    programas = []
    for n, linea in enumerate(lineas[1:], start=2):
        celdas = [c.strip() for c in split(linea)]
        if not usa_tabs:
            if len(celdas) != 1 + len(mapa):
                raise ValueError(f'Fila {n}: hay {len(celdas)} valores y se esperaban {1 + len(mapa)}. '
                                 'Copia desde Excel (con tabs) para poder ubicar las celdas vacías.')
        if not FECHA.match(celdas[0]):
            raise ValueError(f'Fila {n}: fecha inválida «{celdas[0]}» (d/m/aaaa).')
        original = celdas[0]
        fecha = dmy(correcciones.get(original, original))
        if original in correcciones:
            avisos.append(f'fila {n}: la fecha {original} se cambió a {correcciones[original]} (--fecha).')
        item = {'fecha': fecha.isoformat()}
        for i, campo in mapa.items():
            if i < len(celdas) and celdas[i]:
                item[campo] = celdas[i]
        if fecha.weekday() == 6:
            avisos.append(f'fila {n}: {fecha:%d/%m/%Y} es {DIAS[fecha.weekday()]}, y no se admiten domingos. '
                          f'El importador la omitirá; si es un error de dedo usa --fecha {original}=<fecha correcta>.')
        programas.append(item)
    return {'fuente': 'programa de privilegios (convertido con privilegios_a_json.py)', 'alias': {}, 'programas': programas}, avisos


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('entrada', help='archivo TSV (o - para stdin)')
    ap.add_argument('-o', '--salida', help='archivo JSON de salida (por defecto, stdout)')
    ap.add_argument('--fecha', action='append', default=[], metavar='VIEJA=NUEVA', help='corrige una fecha (d/m/aaaa); repetible')
    a = ap.parse_args()
    try:
        corr = dict(x.split('=', 1) for x in a.fecha)
        texto = sys.stdin.read() if a.entrada == '-' else open(a.entrada, encoding='utf-8-sig').read()
        datos, avisos = convertir(texto, corr)
    except (ValueError, OSError) as e:
        sys.exit(f'Error: {e}')
    js = json.dumps(datos, ensure_ascii=False, indent=2)
    if a.salida:
        open(a.salida, 'w', encoding='utf-8').write(js + '\n')
        print(f'{len(datos["programas"])} fechas -> {a.salida}', file=sys.stderr)
    else:
        print(js)
    for av in avisos:
        print(f'AVISO: {av}', file=sys.stderr)

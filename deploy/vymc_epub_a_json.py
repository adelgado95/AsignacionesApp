#!/usr/bin/env python3
"""Convierte la guía de actividades Vida y Ministerio Cristianos (EPUB `mwb_S_AAAAMM.epub`) a JSON para /api/vymc/importar/.

  python3 -I deploy/vymc_epub_a_json.py mwb_S_202701.epub -o deploy/datos/vymc_epub_202701.json

Solo el PROGRAMA, nunca personas. La lógica vive en `vymc/epub_import.py` (la misma que usa el botón "Importar desde EPUB"
del admin de VyMC); ahí están las reglas de títulos y de numeración. Solo librería estándar (no necesita Django).
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # con `python3 -I` el directorio del script no está en el path
from vymc.epub_import import convertir  # noqa: E402

if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('epub')
    ap.add_argument('-o', '--salida', help='archivo JSON de salida (por defecto, stdout)')
    ap.add_argument('--anio', type=int, help='año de las semanas, si no se puede leer del EPUB')
    a = ap.parse_args()
    try:
        datos, avisos = convertir(a.epub, a.anio)
    except (ValueError, OSError) as e:
        sys.exit(f'Error: {e}')
    js = json.dumps(datos, ensure_ascii=False, indent=2)
    if a.salida:
        open(a.salida, 'w', encoding='utf-8').write(js + '\n')
        print(f'{len(datos["semanas"])} semanas -> {a.salida}', file=sys.stderr)
    else:
        print(js)
    for av in avisos:
        print(f'AVISO: {av}', file=sys.stderr)

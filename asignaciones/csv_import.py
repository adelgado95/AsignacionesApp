"""Importación de asignaciones desde un CSV (formulario /asignaciones/monthly/).

Columnas, por posición: Fecha, Intervención núm., Nombre, Ayudante, Se presentará en.
Este módulo solo parsea y propone coincidencias; no escribe en la BD (eso lo hace la vista
tras la confirmación del usuario).
"""
import csv
import difflib
import io
import re
import unicodedata
from datetime import date, datetime, timedelta

from .models import Asignation, AsignationType, Person

NUMEROS_VALIDOS = {n for n, _ in Asignation.ASIG_CHOICES}

# Prefijo del título de la parte (VyMC) -> nombre del AsignationType
TITULO_A_TIPO = [
    ('lectura de la biblia', 'LECTURA DE LA BIBLIA'),
    ('empecemos conversaciones', 'EMPIECE CONVERSACIONES'),
    ('hagamos revisitas', 'HAGA REVISITAS'),
    ('hagamos discipulos', 'HAGA DISCIPULOS'),
    ('expliquemos nuestras creencias', 'EXPLIQUE SUS CREENCIAS'),
    ('discurso', 'DISCURSO'),
]
# Si no hay parte VyMC para esa semana: solo estos números tienen tipo fijo
TIPO_POR_NUMERO = {3: 'LECTURA DE LA BIBLIA'}


def normalizar(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode('ascii')
    texto = re.sub(r'[^a-z0-9 ]+', ' ', texto.lower())
    return ' '.join(texto.split())


def leer_texto(archivo):
    datos = archivo.read()
    for enc in ('utf-8-sig', 'cp1252'):
        try:
            return datos.decode(enc)
        except UnicodeDecodeError:
            continue
    return datos.decode('latin-1')


def _parse_fecha(valor):
    valor = (valor or '').strip()
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y'):
        try:
            return datetime.strptime(valor, fmt).date()
        except ValueError:
            pass
    return None


def parse_csv(texto):
    """Devuelve (filas, errores). Cada fila: dict con fecha, numero, nombre, ayudante, sala, linea."""
    muestra = texto[:2048]
    try:
        dialect = csv.Sniffer().sniff(muestra, delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    filas, errores = [], []
    for linea, cols in enumerate(csv.reader(io.StringIO(texto), dialect), start=1):
        cols = [c.strip() for c in cols] + [''] * 5
        if not any(cols[:5]):
            continue
        fecha = _parse_fecha(cols[0])
        if fecha is None:
            if linea == 1:
                continue  # encabezado
            errores.append(f'Línea {linea}: fecha inválida «{cols[0]}» (use dd/mm/aaaa).')
            continue
        try:
            numero = int(cols[1])
        except ValueError:
            numero = None
        if numero not in NUMEROS_VALIDOS:
            errores.append(f'Línea {linea}: número de intervención inválido «{cols[1]}» (3 a 7).')
            continue
        if not cols[2]:
            errores.append(f'Línea {linea}: falta el nombre.')
            continue
        sala_txt = normalizar(cols[4])
        sala = 2 if 'aux' in sala_txt else 1
        filas.append({'linea': linea, 'fecha': fecha, 'numero': numero,
                      'nombre': cols[2], 'ayudante': cols[3], 'sala': sala})
    return filas, errores


class Buscador:
    """Coincidencia de nombres contra las personas visibles."""

    def __init__(self):
        self.personas = list(Person.objects.filter(visible=True).order_by('name'))
        self.por_nombre = {}
        for p in self.personas:
            self.por_nombre.setdefault(normalizar(p.name), p)

    def buscar(self, nombre):
        """-> (persona|None, 'exacta'|'aprox'|'ninguna')"""
        clave = normalizar(nombre)
        if not clave:
            return None, 'ninguna'
        if clave in self.por_nombre:
            return self.por_nombre[clave], 'exacta'
        cerca = difflib.get_close_matches(clave, self.por_nombre.keys(), n=1, cutoff=0.8)
        if cerca:
            return self.por_nombre[cerca[0]], 'aprox'
        return None, 'ninguna'


def _tipo_desde_titulo(titulo, tipos):
    t = normalizar(titulo)
    for prefijo, nombre in TITULO_A_TIPO:
        if t.startswith(prefijo):
            return tipos.get(nombre)
    return None


def tipo_sugerido(fecha, numero, tipos, con_ayudante=False):
    """Tipo de asignación según el título de la parte VyMC de esa semana (lunes–domingo)."""
    from vymc.models import ParteVyMC
    lunes = fecha - timedelta(days=fecha.weekday())
    parte = ParteVyMC.objects.filter(semana__fecha_inicio=lunes, numero=numero).first()
    if parte:
        tipo = _tipo_desde_titulo(parte.titulo, tipos)
        if tipo:
            return tipo
    if numero == 6 and not con_ayudante:
        return tipos.get('DISCURSO')  # sin ayudante = discurso de estudiante
    return tipos.get(TIPO_POR_NUMERO.get(numero))


def preparar_filas(filas):
    """Añade a cada fila: persona/ayudante sugeridos, tipo sugerido y estado frente a la BD."""
    buscador = Buscador()
    tipos = {t.type_name: t for t in AsignationType.objects.all()}
    for f in filas:
        f['persona'], f['persona_match'] = buscador.buscar(f['nombre'])
        if f['ayudante']:
            f['ayu'], f['ayu_match'] = buscador.buscar(f['ayudante'])
        else:
            f['ayu'], f['ayu_match'] = None, 'ninguna'
        f['tipo'] = tipo_sugerido(f['fecha'], f['numero'], tipos, bool(f['ayudante']))
        # Género propuesto si hay que crear la persona: sin ayudante = intervención de hermano
        f['genero_persona'] = 'M' if not f['ayudante'] else 'F'
        f['genero_ayu'] = 'F'
        existente = Asignation.objects.filter(
            asignation_date=f['fecha'], asignation_number=f['numero'], room=f['sala']
        ).select_related('person').first()
        f['existente'] = existente
        f['mismo'] = bool(existente and f['persona'] and existente.person_id == f['persona'].id)
    return filas, list(tipos.values()), buscador.personas

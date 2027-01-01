"""Convierte la guía de actividades Vida y Ministerio Cristianos (EPUB `mwb_S_AAAAMM.epub`) a JSON para /api/vymc/importar/.

  python3 -I deploy/vymc_epub_a_json.py mwb_S_202701.epub -o deploy/datos/vymc_epub_202701.json   (línea de comandos)
  admin de VyMC -> "Importar desde EPUB"                                                          (botón; usa este módulo)

Solo el PROGRAMA, nunca personas: por semana, la lectura bíblica, las 3 canciones y las partes (número, sección, título, minutos,
si son de Asignaciones). El estudio bíblico de la congregación no se incluye como parte (la app lo añade sola) y las palabras de
introducción/conclusión tampoco. Se lee el EPUB directamente (es un zip), sin extraerlo; solo librería estándar.

Reglas de los títulos (las mismas que ya usa la base):
  - Partes 1, 2, 3 y las de "Nuestra vida cristiana": solo el título ("Busquemos perlas escondidas." con punto final).
  - Partes de "Seamos mejores maestros": "<título>. <descripción de la guía>", con el escenario en minúsculas
    ("DE CASA EN CASA." -> "De casa en casa."). Máximo 255 caracteres.
  - Hay semanas con 4 partes de maestros (4-7) y con 3 de vida: la numeración sigue la guía.
Son de Asignaciones (`asignada`): la lectura de la Biblia (3) y las de "Seamos mejores maestros". Excepción: «Discurso a cargo del
presidente», que lo da una persona fija y por eso NO es de Asignaciones.
"""
import re
import unicodedata
import zipfile
from datetime import date, timedelta
from html.parser import HTMLParser

MESES = {m: i for i, m in enumerate(['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
                                     'septiembre', 'octubre', 'noviembre', 'diciembre'], start=1)}
SECCIONES = {'tesoros de la biblia': 'tesoros', 'seamos mejores maestros': 'maestros', 'nuestra vida cristiana': 'vida'}
MAX_TITULO = 255


def sin_tildes(t):
    return unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode().lower().strip()


class _Esquema(HTMLParser):
    """Lista lineal (etiqueta, texto) de los h1/h2/h3/p de una página."""

    def __init__(self):
        super().__init__()
        self.items, self.cur = [], None

    def handle_starttag(self, tag, attrs):
        if tag in ('h1', 'h2', 'h3', 'p'):
            self.cur = [tag, '']

    def handle_endtag(self, tag):
        if self.cur and tag == self.cur[0]:
            texto = ' '.join(self.cur[1].split())
            if texto:
                self.items.append((self.cur[0], texto))
            self.cur = None

    def handle_data(self, data):
        if self.cur:
            self.cur[1] += data


def esquema(html):
    p = _Esquema()
    p.feed(html)
    return p.items


def anio_del_libro(zf):
    """Año de la portada: 'Guía de actividades, enero y febrero de 2027'."""
    for nombre in zf.namelist():
        if nombre.endswith('content.opf'):
            m = re.search(r'<dc:title[^>]*>[^<]*?(\d{4})\s*</dc:title>', zf.read(nombre).decode('utf8'))
            if m:
                return int(m.group(1))
    raise ValueError('No encuentro el año en content.opf; indícalo con --anio.')


def lunes_de(h1, anio):
    m = re.match(r'\s*(\d{1,2})(?:\s*-\s*\d{1,2})?\s+DE\s+([A-ZÁÉÍÓÚÑ]+)', h1, re.I)
    if not m or sin_tildes(m.group(2)) not in MESES:
        return None
    lunes = date(anio, MESES[sin_tildes(m.group(2))], int(m.group(1)))
    if lunes.weekday() != 0:
        raise ValueError(f'«{h1}» no empieza en lunes con el año {anio} ({lunes}); usa --anio.')
    return lunes


def titulo_maestros(titulo_h3, descripcion):
    """'<título>. <descripción>' con el escenario en minúsculas y sin el punto antes del paréntesis final."""
    d = ' '.join(descripcion.split())
    d = re.sub(r'\b([A-ZÁÉÍÓÚÑ]{2,}(?: [A-ZÁÉÍÓÚÑ]{2,})*)\.', lambda m: m.group(1).capitalize() + '.', d)
    d = re.sub(r'\.\s+\(', ' (', d).rstrip('. ')
    if not d:
        return titulo_h3
    t = f'{titulo_h3}{" " if titulo_h3.endswith(("?", "!", ".")) else ". "}{d}'
    if len(t) > MAX_TITULO:  # primero la frase de relleno de los "¿Qué dirías?", luego por frases completas
        t = t.replace(' Menciona la imagen y luego pregunta:', '')
    while len(t) > MAX_TITULO and '. ' in t:
        t = t.rsplit('. ', 1)[0]
    return t


def parsear_semana(items, anio, avisos):
    semana, parte, conclusion, partes, seccion = {}, None, False, [], None
    for tag, texto in items:
        if tag == 'h1' and 'fecha_inicio' not in semana:
            lunes = lunes_de(texto, anio)
            if lunes is None:
                return None
            semana['fecha_inicio'] = lunes.isoformat()
        elif tag == 'h2':
            sec = SECCIONES.get(sin_tildes(texto))
            if sec:
                seccion, parte = sec, None
            elif 'lectura_semanal' not in semana:
                semana['lectura_semanal'] = texto.upper()
        elif tag == 'h3':
            m = re.match(r'^(\d+)\.\s*(.+)$', texto)
            if m:
                parte = {'numero': int(m.group(1)), 'h3': m.group(2).strip(), 'seccion': seccion, 'parrafos': []}
                partes.append(parte)
            elif sin_tildes(texto).startswith('palabras de conclusion'):
                parte, conclusion = None, True
            # cualquier otro h3 sin número es un subtítulo dentro de una parte: se ignora
        elif tag == 'p':
            if 'cancion_inicial' not in semana and 'Palabras de introducción' in texto:
                m = re.match(r'Canción (\d+)', texto)
                if m:
                    semana['cancion_inicial'] = int(m.group(1))
            elif conclusion:
                m = re.match(r'Canción (\d+)', texto)
                if m:
                    semana['cancion_final'] = int(m.group(1))
                    break  # lo que sigue son las notas al pie
            elif parte is None:
                m = re.fullmatch(r'Canción (\d+)', texto)
                if m:
                    semana['cancion_intermedia'] = int(m.group(1))
            else:
                parte['parrafos'].append(texto)
    if not {'fecha_inicio', 'lectura_semanal', 'cancion_inicial', 'cancion_intermedia', 'cancion_final'} <= set(semana):
        raise ValueError(f'Semana incompleta ({semana.get("fecha_inicio")}): faltan {sorted({"fecha_inicio", "lectura_semanal", "cancion_inicial", "cancion_intermedia", "cancion_final"} - set(semana))}.')

    salida = []
    for p in partes:
        if sin_tildes(p['h3']).startswith('estudio biblico'):
            continue  # la app lo añade sola (número = última parte + 1)
        if not p['parrafos']:
            raise ValueError(f'{semana["fecha_inicio"]}: la parte {p["numero"]} no trae minutos.')
        m = re.match(r'^\((\d+)\s*mins?\.\)\s*(.*)$', p['parrafos'][0])
        if not m:
            raise ValueError(f'{semana["fecha_inicio"]}: no encuentro los minutos de la parte {p["numero"]}: {p["parrafos"][0][:60]!r}')
        minutos, resto = int(m.group(1)), ' '.join([m.group(2)] + p['parrafos'][1:])
        titulo, asignada = p['h3'], False
        if p['seccion'] == 'maestros':
            titulo = titulo_maestros(p['h3'], resto)
            asignada = not sin_tildes(resto).startswith('discurso a cargo del presidente')
            if not asignada:
                avisos.append(f'{semana["fecha_inicio"]} parte {p["numero"]}: «discurso a cargo del presidente» -> asignada=false (la da una persona fija, no sale de Asignaciones).')
        elif p['numero'] == 2 and not titulo.endswith('.'):
            titulo += '.'
        elif sin_tildes(titulo) == 'lectura de la biblia':
            asignada = True
        if len(titulo) > MAX_TITULO:
            raise ValueError(f'{semana["fecha_inicio"]} parte {p["numero"]}: título de {len(titulo)} caracteres.')
        salida.append({'numero': p['numero'], 'seccion': p['seccion'], 'titulo': titulo, 'minutos': minutos, 'asignada': asignada})
    numeros = [p['numero'] for p in salida]
    if len(numeros) != len(set(numeros)) or not {1, 2, 3} <= set(numeros):
        raise ValueError(f'{semana["fecha_inicio"]}: numeración de partes rara: {numeros}')
    semana['partes'] = salida
    return {k: semana[k] for k in ('fecha_inicio', 'lectura_semanal', 'cancion_inicial', 'cancion_intermedia', 'cancion_final')} | {'partes': salida}


MAX_MIEMBRO = 5_000_000   # bytes descomprimidos por página: una guía real pesa unos 30 KB por semana
MAX_MIEMBROS = 2000


def convertir(archivo, anio=None, nombre=None):
    """`archivo`: ruta o archivo ya abierto (p. ej. el subido en el admin). -> (datos, avisos). ValueError si no es la guía."""
    avisos, semanas = [], []
    try:
        zf = zipfile.ZipFile(archivo)
    except zipfile.BadZipFile as e:
        raise ValueError('El archivo no es un EPUB válido (no se puede abrir como zip).') from e
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MIEMBROS:
            raise ValueError('El archivo tiene demasiados elementos para ser una guía de actividades.')
        anio = anio or anio_del_libro(zf)
        for info in sorted(infos, key=lambda i: i.filename):
            if not re.search(r'/\d+\.xhtml$', info.filename):
                continue  # solo las páginas de semana (no las "-extracted", la portada ni el índice)
            if info.file_size > MAX_MIEMBRO:
                raise ValueError(f'{info.filename} es demasiado grande para ser una página de la guía.')
            s = parsear_semana(esquema(zf.read(info).decode('utf8')), anio, avisos)
            if s:
                semanas.append(s)
    semanas.sort(key=lambda s: s['fecha_inicio'])
    if not semanas:
        raise ValueError('No encontré ninguna semana en el EPUB. ¿Es la guía de actividades Vida y Ministerio Cristianos?')
    nombre = nombre or (archivo if isinstance(archivo, str) else getattr(archivo, 'name', 'epub'))
    return {'fuente': f'{str(nombre).split("/")[-1]} (guía Vida y Ministerio Cristianos; solo el programa, sin personas)',
            'semanas': semanas}, avisos

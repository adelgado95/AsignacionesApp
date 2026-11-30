"""POST /api/vymc/importar/ — crea (o completa) semanas de VyMC con sus partes y, opcionalmente, sus participantes.

Pensado para cargar la guía de actividades y el programa de la congregación sin acceso al servidor. Solo staff.
Nunca toca tiempos ni cronómetros.

Cuerpo (todo lo de personas es opcional; las personas van por NOMBRE):
  {"semanas": [{
       "fecha_inicio": "2026-11-30",                       # lunes
       "lectura_semanal": "EZEQUIEL 1, 2", "cancion_inicial": 65, "cancion_intermedia": 63, "cancion_final": 134,
       "presidente": "...", "consejero": "...", "conductor_estudio": "...",
       "partes": [{"numero": 1, "seccion": "tesoros", "titulo": "...", "minutos": 10, "asignada": false,
                   "persona": "..."}],                      # persona solo en partes NO asignadas (1, 2, 7)
       "asignaciones": [{"fecha": "2026-12-03", "numero": 4, "sala": 1, "tipo": "EMPIECE CONVERSACIONES",
                         "persona": "...", "ayudante": "..."}]}],   # partes 3-6: salen de Asignaciones
   "alias": {"Nombre como viene": "Nombre como está en la base"},
   "sobrescribir": false, "solo_personas": false, "aceptar_aproximados": false, "crear_personas": false, "dry_run": false}

Reglas:
- Lo que no existe se crea. Lo que existe solo se rellena si está vacío; si ya tiene otro valor se informa en
  "difiere"/"conflicto" y NO se cambia, salvo con "sobrescribir": true.
- Nombres: coincidencia exacta (sin tildes ni mayúsculas) con una persona visible. Una coincidencia parecida NO se
  aplica sola: se informa con su sugerencia (úsese "alias", o "aceptar_aproximados"). Sin coincidencia, la fila se
  omite (o se crea la persona con "crear_personas", con género supuesto M/F que se informa).
- Las reglas de elegibilidad de VyMC (varón, visible, siervo ministerial o anciano) se informan como advertencia.
- solo_personas: NO toca títulos, minutos, canciones ni lectura (ni siquiera los vacíos) y no crea semanas ni partes;
  solo pone personas (y asignaciones si se envían) en lo que ya existe.
- Una transacción: si algo falla no se guarda nada; dry_run (también ?dry_run=1) calcula y revierte.
"""
import difflib
from datetime import timedelta

from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from asignaciones.csv_import import normalizar
from asignaciones.models import Asignation, AsignationType, Person
from vymc.models import ParteVyMC, SemanaVyMC

CAMPOS_SEMANA = ['lectura_semanal', 'cancion_inicial', 'cancion_intermedia', 'cancion_final']
PERSONAS_SEMANA = [('presidente', 'presidente'), ('consejero', 'consejero'), ('conductor_estudio', 'conductor del estudio')]
OPCIONAL = dict(required=False, allow_null=True, allow_blank=True, default=None)


# ---------------------------------------------------------------- validación del cuerpo
class ParteImportSerializer(serializers.Serializer):
    numero = serializers.IntegerField(min_value=1, max_value=20)
    seccion = serializers.ChoiceField(choices=[c for c, _ in ParteVyMC.SECCIONES])
    titulo = serializers.CharField(max_length=255, allow_blank=True, required=False, default='')
    minutos = serializers.IntegerField(min_value=1, max_value=120, required=False, allow_null=True, default=None)
    asignada = serializers.BooleanField(required=False, default=False)
    persona = serializers.CharField(max_length=255, **OPCIONAL)

    def validate(self, attrs):
        if not attrs['asignada'] and not attrs['titulo'].strip():
            raise serializers.ValidationError({'titulo': 'El título es obligatorio en partes que no son de Asignaciones.'})
        attrs['titulo'] = attrs['titulo'].strip()
        return attrs


class AsignacionImportSerializer(serializers.Serializer):
    fecha = serializers.DateField()
    numero = serializers.IntegerField(min_value=3, max_value=7)
    sala = serializers.IntegerField(min_value=1, max_value=2, required=False, default=1)
    tipo = serializers.CharField(max_length=100)
    persona = serializers.CharField(max_length=255)
    ayudante = serializers.CharField(max_length=255, **OPCIONAL)


class SemanaImportSerializer(serializers.Serializer):
    fecha_inicio = serializers.DateField()
    lectura_semanal = serializers.CharField(max_length=100)
    cancion_inicial = serializers.IntegerField(min_value=1, max_value=200, required=False, allow_null=True, default=None)
    cancion_intermedia = serializers.IntegerField(min_value=1, max_value=200, required=False, allow_null=True, default=None)
    cancion_final = serializers.IntegerField(min_value=1, max_value=200, required=False, allow_null=True, default=None)
    presidente = serializers.CharField(max_length=255, **OPCIONAL)
    consejero = serializers.CharField(max_length=255, **OPCIONAL)
    conductor_estudio = serializers.CharField(max_length=255, **OPCIONAL)
    partes = ParteImportSerializer(many=True)
    asignaciones = AsignacionImportSerializer(many=True, required=False, default=list)

    def validate_fecha_inicio(self, value):
        if value.weekday() != 0:
            raise serializers.ValidationError('La fecha de inicio debe ser un lunes.')
        return value

    def validate_partes(self, partes):
        numeros = [p['numero'] for p in partes]
        if len(numeros) != len(set(numeros)):
            raise serializers.ValidationError('Hay números de parte repetidos.')
        return partes

    def validate(self, attrs):
        lunes = attrs['fecha_inicio']
        claves = set()
        for a in attrs['asignaciones']:
            if not lunes <= a['fecha'] <= lunes + timedelta(days=6):
                raise serializers.ValidationError({'asignaciones': f'{a["fecha"]} no cae en la semana del {lunes}.'})
            clave = (a['fecha'], a['numero'], a['sala'])
            if clave in claves:
                raise serializers.ValidationError({'asignaciones': f'Asignación repetida: {clave}.'})
            claves.add(clave)
        return attrs


class ImportSerializer(serializers.Serializer):
    semanas = SemanaImportSerializer(many=True, allow_empty=False)
    alias = serializers.DictField(child=serializers.CharField(), required=False, default=dict)
    sobrescribir = serializers.BooleanField(required=False, default=False)
    solo_personas = serializers.BooleanField(required=False, default=False)
    aceptar_aproximados = serializers.BooleanField(required=False, default=False)
    crear_personas = serializers.BooleanField(required=False, default=False)
    dry_run = serializers.BooleanField(required=False, default=False)

    def validate_semanas(self, semanas):
        fechas = [s['fecha_inicio'] for s in semanas]
        if len(fechas) != len(set(fechas)):
            raise serializers.ValidationError('Hay semanas repetidas (misma fecha_inicio).')
        return semanas


# ---------------------------------------------------------------- nombres -> personas
class Resolver:
    def __init__(self, alias, aceptar_aproximados, crear_personas):
        self.alias = {normalizar(k): v for k, v in alias.items()}
        self.aceptar, self.crear = aceptar_aproximados, crear_personas
        self.todas, self.visibles = {}, {}
        for p in Person.objects.order_by('-visible', 'id'):  # visibles primero
            self.todas.setdefault(normalizar(p.name), p)
            if p.visible:
                self.visibles.setdefault(normalizar(p.name), p)
        self.cache = {}
        self.aproximadas, self.sin_coincidencia, self.creadas, self.avisos = {}, [], {}, []

    def resolver(self, nombre, genero='M'):
        nombre = ' '.join((nombre or '').split())
        if not nombre:
            return None
        key = normalizar(nombre)
        if key not in self.cache:
            self.cache[key] = self._buscar(nombre, key, genero)
        return self.cache[key]

    def _sin(self, nombre, motivo=''):
        if nombre not in [s['nombre'] for s in self.sin_coincidencia]:
            self.sin_coincidencia.append({'nombre': nombre, 'motivo': motivo or 'no hay ninguna persona con ese nombre'})

    def _sugerencia(self, key):
        # 1) todas las palabras del nombre dentro de un único nombre de la base (o al revés): "Alba Centeno" -> "Alba Rosa Centeno"
        palabras = set(key.split())
        subset = [p for k, p in self.visibles.items() if palabras <= set(k.split()) or set(k.split()) <= palabras]
        if len(subset) == 1:
            return subset[0]
        cerca = difflib.get_close_matches(key, self.visibles.keys(), n=1, cutoff=0.8)
        return self.visibles[cerca[0]] if cerca else None

    def _buscar(self, nombre, key, genero):
        if key in self.alias:
            destino = self.alias[key]
            p = self.todas.get(normalizar(destino))
            if p is None:
                self._sin(nombre, f'el alias apunta a «{destino}», que no existe')
            elif not p.visible:
                self.avisos.append(f'«{nombre}» se resolvió por alias a {p.name}, que no está visible')
            return p
        if key in self.visibles:
            return self.visibles[key]
        if key in self.todas:
            p = self.todas[key]
            self.avisos.append(f'«{nombre}» corresponde a {p.name}, que no está visible')
            return p
        sug = self._sugerencia(key)
        if sug is not None:
            self.aproximadas[nombre] = {'sugerencia': sug.name, 'aplicada': self.aceptar}
            return sug if self.aceptar else None
        if self.crear:
            p = Person.objects.create(name=nombre, gender=genero)
            self.visibles[key] = self.todas[key] = p
            self.creadas[nombre] = genero
            return p
        self._sin(nombre)
        return None

    def informe(self):
        return {
            'aproximadas': [{'nombre': n, **v} for n, v in self.aproximadas.items()],
            'sin_coincidencia': self.sin_coincidencia,
            'creadas': [{'nombre': n, 'genero': g} for n, g in self.creadas.items()],
            'avisos': self.avisos,
        }


def _elegible(p):
    return p.gender == 'M' and p.visible and p.rol in ('siervo_ministerial', 'anciano')


# ---------------------------------------------------------------- aplicar
def _aplicar_campos(obj, nuevos, sobrescribir, etiqueta=''):
    """Rellena vacíos (o todo con `sobrescribir`). Devuelve (cambios, difiere); no guarda."""
    cambios, difiere = [], []
    for campo, valor in nuevos.items():
        actual = getattr(obj, campo)
        if valor in (None, ''):
            continue
        if actual in (None, ''):
            setattr(obj, campo, valor)
            cambios.append(f'{etiqueta}{campo}')
        elif actual != valor:
            if sobrescribir:
                setattr(obj, campo, valor)
                cambios.append(f'{etiqueta}{campo}')
            else:
                difiere.append({'campo': f'{etiqueta}{campo}', 'actual': actual, 'enviado': valor})
    return cambios, difiere


class _Semana:
    """Acumula lo ocurrido en una semana."""
    def __init__(self):
        self.cambios, self.difiere, self.advertencias, self.omitidas = [], [], [], []
        self.asignaciones = []


def _poner_persona(obj, campo, etiqueta, nombre, res, sobrescribir, acc, verificar_elegible=True):
    """Asigna una persona (por nombre) a obj.campo si está vacío. Devuelve True si cambió algo."""
    if not nombre:
        return False
    persona = res.resolver(nombre, 'M')
    if persona is None:
        acc.omitidas.append(f'{etiqueta}: {nombre}')
        return False
    actual = getattr(obj, campo)
    if actual is not None and actual.pk == persona.pk:
        return False
    if actual is not None and not sobrescribir:
        acc.difiere.append({'campo': etiqueta, 'actual': actual.name, 'enviado': persona.name})
        return False
    setattr(obj, campo, persona)
    acc.cambios.append(f'{etiqueta}: {persona.name}')
    if verificar_elegible and not _elegible(persona):
        acc.advertencias.append(
            f'{persona.name} ({etiqueta}) no cumple la regla de VyMC (varón, visible, siervo ministerial o anciano): '
            f'género {persona.gender}, rol {persona.rol}, visible {persona.visible}')
    return True


def _asignaciones(semana, datos, res, sobrescribir, acc, tipos):
    for a in datos['asignaciones']:
        etiqueta = f'asignación {a["fecha"]} #{a["numero"]}'
        tipo = tipos.get(normalizar(a['tipo']))
        if tipo is None:
            raise serializers.ValidationError(
                {'asignaciones': f'Tipo de asignación desconocido: «{a["tipo"]}». Disponibles: {sorted(t.type_name for t in tipos.values())}'})
        persona = res.resolver(a['persona'], 'M' if not a['ayudante'] else 'F')
        ayudante = res.resolver(a['ayudante'], 'F') if a['ayudante'] else None
        if persona is None or (a['ayudante'] and ayudante is None):
            faltan = [n for n, p in ((a['persona'], persona), (a['ayudante'], ayudante)) if n and p is None]
            acc.asignaciones.append({'fecha': a['fecha'].isoformat(), 'numero': a['numero'], 'accion': 'omitida',
                                     'detalle': f'sin resolver: {", ".join(faltan)}'})
            continue
        texto = f'{persona.name}' + (f' / {ayudante.name}' if ayudante else '')
        existente = Asignation.objects.filter(
            asignation_date=a['fecha'], asignation_number=a['numero'], room=a['sala']).select_related('person', 'helper').first()
        item = {'fecha': a['fecha'].isoformat(), 'numero': a['numero'], 'sala': a['sala'], 'detalle': texto}
        if existente is None:
            Asignation.objects.create(person=persona, helper=ayudante, asignation_type=tipo, asignation_number=a['numero'],
                                      asignation_date=a['fecha'], room=a['sala'], attended=None)
            item['accion'] = 'creada'
        elif existente.person_id == persona.pk and existente.helper_id == (ayudante.pk if ayudante else None):
            item['accion'] = 'sin_cambios'
        elif sobrescribir:
            existente.person, existente.helper, existente.asignation_type = persona, ayudante, tipo
            existente.save()
            item.update(accion='actualizada', antes=f'{existente.person.name}')
        else:
            actual = existente.person.name + (f' / {existente.helper.name}' if existente.helper else '')
            item.update(accion='conflicto', detalle=f'ya está {actual}; se enviaba {texto}')
        acc.asignaciones.append(item)


def importar_semanas(semanas, res, sobrescribir=False, solo_personas=False):
    tipos = {normalizar(t.type_name): t for t in AsignationType.objects.all()}
    resultado = []
    for datos in semanas:
        acc = _Semana()
        semana = SemanaVyMC.objects.filter(fecha_inicio=datos['fecha_inicio']).first()
        nuevos = {c: datos[c] for c in CAMPOS_SEMANA}
        if solo_personas and semana is None:
            resultado.append({'fecha_inicio': datos['fecha_inicio'].isoformat(), 'semana': None, 'accion': 'omitida',
                              'cambios': [], 'difiere': [], 'omitidas': [], 'asignaciones': [],
                              'advertencias': ['la semana no existe y solo_personas no la crea (cárgala antes con el JSON del PDF)']})
            continue
        creada = semana is None
        if creada:
            semana = SemanaVyMC(fecha_inicio=datos['fecha_inicio'], **{k: v for k, v in nuevos.items() if v is not None})
        elif not solo_personas:
            c, d = _aplicar_campos(semana, nuevos, sobrescribir)
            acc.cambios += c
            acc.difiere += d
        for campo, etiqueta in PERSONAS_SEMANA:
            _poner_persona(semana, campo, etiqueta, datos.get(campo), res, sobrescribir, acc)
        if creada or acc.cambios:
            semana.save()

        existentes = {p.numero: p for p in semana.partes.all()}
        for p in datos['partes']:
            parte = existentes.get(p['numero'])
            nuevos_p = {'seccion': p['seccion'], 'titulo': p['titulo'], 'minutos': p['minutos'], 'asignada': p['asignada']}
            etiqueta = f'parte {p["numero"]}'
            antes = len(acc.cambios)
            if parte is None and solo_personas:
                acc.advertencias.append(f'{etiqueta} no existe y solo_personas no la crea')
                continue
            if parte is None:
                parte = ParteVyMC(semana=semana, numero=p['numero'], **nuevos_p)
                acc.cambios.append(f'{etiqueta} creada')
                nueva = True
            else:
                nueva = False
                c, d = ([], []) if solo_personas else _aplicar_campos(parte, {'titulo': p['titulo'], 'minutos': p['minutos']}, sobrescribir, f'{etiqueta}: ')
                # `asignada` y `seccion` solo se informan: cambiarlas altera de dónde salen los participantes.
                for campo in () if solo_personas else ('seccion', 'asignada'):
                    if getattr(parte, campo) != nuevos_p[campo]:
                        d.append({'campo': f'{etiqueta}: {campo}', 'actual': getattr(parte, campo), 'enviado': nuevos_p[campo]})
                acc.cambios += c
                acc.difiere += d
            if p['persona']:
                if parte.asignada:
                    acc.advertencias.append(f'{etiqueta} es de Asignaciones: se ignora la persona «{p["persona"]}» (usa "asignaciones").')
                else:
                    _poner_persona(parte, 'persona', etiqueta, p['persona'], res, sobrescribir, acc)
            if nueva or len(acc.cambios) > antes:
                parte.save()
        _asignaciones(semana, datos, res, sobrescribir, acc, tipos)
        hubo = creada or acc.cambios or any(a['accion'] in ('creada', 'actualizada') for a in acc.asignaciones)
        resultado.append({
            'fecha_inicio': datos['fecha_inicio'].isoformat(), 'semana': semana.semana,
            'accion': 'creada' if creada else 'completada' if hubo else 'sin_cambios',
            'cambios': acc.cambios, 'difiere': acc.difiere, 'advertencias': acc.advertencias,
            'omitidas': acc.omitidas, 'asignaciones': acc.asignaciones,
        })
    return resultado


class VyMCImportarView(APIView):
    permission_classes = [IsAdminUser]  # is_staff

    def post(self, request):
        ser = ImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        dry_run = data['dry_run'] or request.query_params.get('dry_run', '').lower() in ('1', 'true', 'yes', 'si', 'sí')
        with transaction.atomic():
            res = Resolver(data['alias'], data['aceptar_aproximados'], data['crear_personas'])
            semanas = importar_semanas(data['semanas'], res, data['sobrescribir'], data['solo_personas'])
            if dry_run:
                transaction.set_rollback(True)
        asign = [a for s in semanas for a in s['asignaciones']]
        resumen = {k: sum(1 for s in semanas if s['accion'] == a)
                   for k, a in (('creadas', 'creada'), ('completadas', 'completada'), ('sin_cambios', 'sin_cambios'), ('omitidas', 'omitida'))}
        resumen['con_diferencias'] = sum(1 for s in semanas if s['difiere'])
        resumen['asignaciones'] = {k: sum(1 for a in asign if a['accion'] == k)
                                   for k in ('creada', 'actualizada', 'sin_cambios', 'conflicto', 'omitida')}
        resumen['filas_omitidas_por_nombre'] = sum(len(s['omitidas']) for s in semanas) + resumen['asignaciones']['omitida']
        return Response({'dry_run': dry_run, 'sobrescribir': data['sobrescribir'], 'solo_personas': data['solo_personas'], 'resumen': resumen,
                         'personas': res.informe(), 'semanas': semanas})

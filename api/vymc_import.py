"""POST /api/vymc/importar/ — crea (o completa) semanas de VyMC con sus partes desde un JSON.

Pensado para cargar la guía de actividades (PDF) sin acceso al servidor. Solo para staff.
Nunca toca personas (presidente, consejero, conductor, participantes), tiempos ni cronómetros.

Cuerpo:  {"semanas": [{fecha_inicio, lectura_semanal, cancion_inicial, cancion_intermedia, cancion_final,
                       partes: [{numero, seccion, titulo, minutos, asignada}]}],
          "sobrescribir": false, "dry_run": false}      (dry_run también como ?dry_run=1)
- Semana que no existe: se crea con sus partes.
- Semana que existe: solo se rellenan los campos vacíos; lo que ya tiene valor y es distinto se informa en
  "difiere" y NO se cambia, salvo con "sobrescribir": true.
- Todo ocurre en una transacción: si algo falla no se guarda nada. dry_run calcula y revierte.
"""
from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from vymc.models import ParteVyMC, SemanaVyMC

CAMPOS_SEMANA = ['lectura_semanal', 'cancion_inicial', 'cancion_intermedia', 'cancion_final']


class ParteImportSerializer(serializers.Serializer):
    numero = serializers.IntegerField(min_value=1, max_value=20)
    seccion = serializers.ChoiceField(choices=[c for c, _ in ParteVyMC.SECCIONES])
    titulo = serializers.CharField(max_length=255, allow_blank=True, required=False, default='')
    minutos = serializers.IntegerField(min_value=1, max_value=120, required=False, allow_null=True, default=None)
    asignada = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        if not attrs['asignada'] and not attrs['titulo'].strip():
            raise serializers.ValidationError({'titulo': 'El título es obligatorio en partes que no son de Asignaciones.'})
        attrs['titulo'] = attrs['titulo'].strip()
        return attrs


class SemanaImportSerializer(serializers.Serializer):
    fecha_inicio = serializers.DateField()
    lectura_semanal = serializers.CharField(max_length=100)
    cancion_inicial = serializers.IntegerField(min_value=1, max_value=200, required=False, allow_null=True, default=None)
    cancion_intermedia = serializers.IntegerField(min_value=1, max_value=200, required=False, allow_null=True, default=None)
    cancion_final = serializers.IntegerField(min_value=1, max_value=200, required=False, allow_null=True, default=None)
    partes = ParteImportSerializer(many=True)

    def validate_fecha_inicio(self, value):
        if value.weekday() != 0:
            raise serializers.ValidationError('La fecha de inicio debe ser un lunes.')
        return value

    def validate_partes(self, partes):
        numeros = [p['numero'] for p in partes]
        if len(numeros) != len(set(numeros)):
            raise serializers.ValidationError('Hay números de parte repetidos.')
        return partes


class ImportSerializer(serializers.Serializer):
    semanas = SemanaImportSerializer(many=True, allow_empty=False)
    sobrescribir = serializers.BooleanField(required=False, default=False)
    dry_run = serializers.BooleanField(required=False, default=False)

    def validate_semanas(self, semanas):
        fechas = [s['fecha_inicio'] for s in semanas]
        if len(fechas) != len(set(fechas)):
            raise serializers.ValidationError('Hay semanas repetidas (misma fecha_inicio).')
        return semanas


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
                difiere.append({'campo': f'{etiqueta}{campo}', 'actual': actual, 'pdf': valor})
    return cambios, difiere


def importar_semanas(semanas, sobrescribir=False):
    resultado = []
    for datos in semanas:
        semana = SemanaVyMC.objects.filter(fecha_inicio=datos['fecha_inicio']).first()
        nuevos = {c: datos[c] for c in CAMPOS_SEMANA}
        cambios, difiere = [], []
        if semana is None:
            semana = SemanaVyMC.objects.create(fecha_inicio=datos['fecha_inicio'], **{k: v for k, v in nuevos.items() if v is not None})
            accion = 'creada'
        else:
            c, d = _aplicar_campos(semana, nuevos, sobrescribir)
            cambios += c
            difiere += d
            if c:
                semana.save()
            accion = None
        existentes = {p.numero: p for p in semana.partes.all()}
        for p in datos['partes']:
            nuevos_p = {'seccion': p['seccion'], 'titulo': p['titulo'], 'minutos': p['minutos'], 'asignada': p['asignada']}
            parte = existentes.get(p['numero'])
            if parte is None:
                ParteVyMC.objects.create(semana=semana, numero=p['numero'], **nuevos_p)
                cambios.append(f'parte {p["numero"]} creada')
                continue
            # `asignada` y `seccion` solo se informan: cambiarlas altera de dónde salen los participantes.
            c, d = _aplicar_campos(parte, {'titulo': p['titulo'], 'minutos': p['minutos']}, sobrescribir, f'parte {p["numero"]}: ')
            for campo in ('seccion', 'asignada'):
                if getattr(parte, campo) != nuevos_p[campo]:
                    d.append({'campo': f'parte {p["numero"]}: {campo}', 'actual': getattr(parte, campo), 'pdf': nuevos_p[campo]})
            if c:
                parte.save()
            cambios += c
            difiere += d
        if accion is None:
            accion = 'completada' if cambios else 'sin_cambios'
        resultado.append({'fecha_inicio': datos['fecha_inicio'].isoformat(), 'semana': semana.semana,
                          'accion': accion, 'cambios': cambios, 'difiere': difiere})
    return resultado


class VyMCImportarView(APIView):
    permission_classes = [IsAdminUser]  # is_staff

    def post(self, request):
        ser = ImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        dry_run = data['dry_run'] or request.query_params.get('dry_run', '').lower() in ('1', 'true', 'yes', 'si', 'sí')
        with transaction.atomic():
            semanas = importar_semanas(data['semanas'], data['sobrescribir'])
            if dry_run:
                transaction.set_rollback(True)
        resumen = {k: sum(1 for s in semanas if s['accion'] == a)
                   for k, a in (('creadas', 'creada'), ('completadas', 'completada'), ('sin_cambios', 'sin_cambios'))}
        resumen['con_diferencias'] = sum(1 for s in semanas if s['difiere'])
        return Response({'dry_run': dry_run, 'sobrescribir': data['sobrescribir'], 'resumen': resumen, 'semanas': semanas})

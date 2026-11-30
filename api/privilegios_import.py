"""POST /api/programa-privilegios/importar/ — carga el programa de privilegios (oraciones, acomodadores, audio, lector) por NOMBRE.

Solo staff. Mismo criterio que /api/vymc/importar/: lo que no existe se crea; lo que existe solo se rellena si está vacío
(lo distinto se informa en "difiere"); nunca toca la asistencia (`*_asistio`).

Cuerpo:
  {"programas": [{"fecha": "2026-12-03", "oracion_inicio": "...", "oracion_final": "...", "entrada": "...", "auditorio": "...",
                  "microfono1": "...", "microfono2": "...", "plataforma": "...", "audio": "...", "presidente": "...", "lector": "..."}],
   "alias": {"Nombre como viene": "Nombre como está en la base"},
   "sobrescribir": false, "aceptar_aproximados": false, "dry_run": false}

- Fechas: de lunes a viernes (reunión de entre semana, la de VyMC) o sábado. El domingo se omite y se informa.
- Nombres: exactos (sin tildes/mayúsculas) con una persona visible; los parecidos NO se aplican solos (alias / aceptar_aproximados).
- Requisitos del privilegio (varón, visible, permiso; lector: lectura_libro entre semana / lectura_atalaya sábado): si no se cumplen se
  APLICA igual y se informa en "advertencias" (como en la carga inicial del Excel); el admin los marcará al editar esa fila.
- Una transacción; dry_run (también ?dry_run=1) calcula y revierte.
"""
from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from programa_privilegios.models import MEETING_WEEKDAYS, SATURDAY, PRIVILEGE_PERMISSION, ProgramaPrivilegio, eligible_ids, required_permissions

from .vymc_import import OPCIONAL, Resolver

CAMPOS = list(PRIVILEGE_PERMISSION)
DIAS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']


class ProgramaImportSerializer(serializers.Serializer):
    fecha = serializers.DateField()
    oracion_inicio = serializers.CharField(max_length=255, **OPCIONAL)
    oracion_final = serializers.CharField(max_length=255, **OPCIONAL)
    entrada = serializers.CharField(max_length=255, **OPCIONAL)
    auditorio = serializers.CharField(max_length=255, **OPCIONAL)
    microfono1 = serializers.CharField(max_length=255, **OPCIONAL)
    microfono2 = serializers.CharField(max_length=255, **OPCIONAL)
    plataforma = serializers.CharField(max_length=255, **OPCIONAL)
    audio = serializers.CharField(max_length=255, **OPCIONAL)
    presidente = serializers.CharField(max_length=255, **OPCIONAL)
    lector = serializers.CharField(max_length=255, **OPCIONAL)


class ImportSerializer(serializers.Serializer):
    programas = ProgramaImportSerializer(many=True, allow_empty=False)
    alias = serializers.DictField(child=serializers.CharField(), required=False, default=dict)
    sobrescribir = serializers.BooleanField(required=False, default=False)
    aceptar_aproximados = serializers.BooleanField(required=False, default=False)
    dry_run = serializers.BooleanField(required=False, default=False)

    def validate_programas(self, programas):
        fechas = [p['fecha'] for p in programas]
        if len(fechas) != len(set(fechas)):
            raise serializers.ValidationError('Hay fechas repetidas.')
        return programas


def importar_programas(programas, res, sobrescribir=False):
    elegibles = {}

    def elegible(campo, fecha, persona):
        clave = (campo, fecha.weekday() == SATURDAY if campo == 'lector' else None)
        if clave not in elegibles:
            elegibles[clave] = set(eligible_ids(campo, fecha))
        return persona.pk in elegibles[clave]

    resultado = []
    for datos in programas:
        fecha = datos['fecha']
        item = {'fecha': fecha.isoformat(), 'dia': DIAS[fecha.weekday()], 'accion': None,
                'cambios': [], 'difiere': [], 'advertencias': [], 'omitidas': []}
        resultado.append(item)
        if fecha.weekday() not in MEETING_WEEKDAYS:
            item['accion'] = 'omitida'
            item['advertencias'].append(f'{fecha:%d/%m/%Y} es {item["dia"]}: solo se admiten lunes a viernes (entre semana) o sábado; no se importó')
            continue
        prog = ProgramaPrivilegio.objects.filter(fecha=fecha).first()
        creada = prog is None
        if creada:
            prog = ProgramaPrivilegio(fecha=fecha)
        for campo in CAMPOS:
            nombre = datos.get(campo)
            if not nombre:
                continue
            persona = res.resolver(nombre)
            if persona is None:
                item['omitidas'].append(f'{campo}: {nombre}')
                continue
            actual = getattr(prog, campo)
            if actual is not None and actual.pk == persona.pk:
                continue
            if actual is not None and not sobrescribir:
                item['difiere'].append({'campo': campo, 'actual': actual.name, 'enviado': persona.name})
                continue
            setattr(prog, campo, persona)
            item['cambios'].append(f'{campo}: {persona.name}')
            if not elegible(campo, fecha, persona):
                item['advertencias'].append(
                    f'{persona.name} ({campo}) no cumple los requisitos del privilegio (varón, visible y permiso '
                    f'{" / ".join(sorted(required_permissions(campo, fecha)))}; tiene: {", ".join(persona.permisos or []) or "ninguno"})')
        if item['cambios']:
            prog.save()
            item['accion'] = 'creada' if creada else 'completada'
        else:
            item['accion'] = 'omitida' if creada else 'sin_cambios'
            if creada:
                item['advertencias'].append('no se creó: ninguna persona se pudo resolver')
    return resultado


class ProgramaPrivilegiosImportarView(APIView):
    permission_classes = [IsAdminUser]  # is_staff

    def post(self, request):
        ser = ImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        dry_run = data['dry_run'] or request.query_params.get('dry_run', '').lower() in ('1', 'true', 'yes', 'si', 'sí')
        with transaction.atomic():
            res = Resolver(data['alias'], data['aceptar_aproximados'], False)
            programas = importar_programas(data['programas'], res, data['sobrescribir'])
            if dry_run:
                transaction.set_rollback(True)
        resumen = {k: sum(1 for p in programas if p['accion'] == a)
                   for k, a in (('creadas', 'creada'), ('completadas', 'completada'), ('sin_cambios', 'sin_cambios'), ('omitidas', 'omitida'))}
        resumen['con_diferencias'] = sum(1 for p in programas if p['difiere'])
        resumen['con_advertencias'] = sum(1 for p in programas if p['advertencias'])
        resumen['nombres_sin_resolver'] = sum(len(p['omitidas']) for p in programas)
        return Response({'dry_run': dry_run, 'sobrescribir': data['sobrescribir'], 'resumen': resumen,
                         'personas': res.informe(), 'programas': programas})

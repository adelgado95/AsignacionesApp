from rest_framework import viewsets, mixins, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from asignaciones.models import Person, AsignationType, Asignation
from programa_privilegios.models import MIDWEEK_WEEKDAYS, ProgramaPrivilegio, PRIVILEGE_PERMISSION, puede_marcar_asistencia, Sustitucion, eligible_ids
import calendar
from datetime import date, timedelta
from django.db.models import Q
from django.utils import timezone
from rest_framework.views import APIView
from asignaciones.changestamp import read as read_last_change
from django.db import IntegrityError, transaction
from vymc.models import SemanaVyMC, ParteVyMC, CronometroActivo
from programa_privilegios.models import ProgramaPrivilegio
from discursos.models import DiscursoPublico
from .serializers import DiscursoPublicoSerializer, SemanaVyMCSerializer, ProgramaPrivilegioSerializer, PersonSerializer, AsignationTypeSerializer, AsignationListByMonthSerializer

class PersonViewSet(viewsets.ModelViewSet):
    queryset = Person.objects.all()
    serializer_class = PersonSerializer

class AsignationTypeViewSet(viewsets.ModelViewSet):
    queryset = AsignationType.objects.all()
    serializer_class = AsignationTypeSerializer

class AsignationViewSet(viewsets.ModelViewSet):
    queryset = Asignation.objects.all()
    serializer_class = AsignationListByMonthSerializer

class AsignationByMonthViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Asignation.objects.all()
    serializer_class = AsignationListByMonthSerializer

    def get_queryset(self):
        month = self.request.query_params.get('month')
        year = self.request.query_params.get('year')
        if not month or not year:
            raise ValidationError({'detail': 'Both "month" and "year" query parameters are required.'})
        qs = self.queryset.filter(asignation_date__month=month, asignation_date__year=year)
        return qs

class AsignationEditViewSet(mixins.UpdateModelMixin,
                            mixins.RetrieveModelMixin,
                            viewsets.GenericViewSet):
    queryset = Asignation.objects.all()
    serializer_class = AsignationListByMonthSerializer


class ProgramaPrivilegioViewSet(viewsets.ReadOnlyModelViewSet):
    """Programa de privilegios (solo lectura). Filtra con ?month=&year= (opcionales)."""
    serializer_class = ProgramaPrivilegioSerializer

    def get_queryset(self):
        qs = ProgramaPrivilegio.objects.select_related(
            'oracion_inicio', 'oracion_final', 'entrada', 'auditorio',
            'microfono1', 'microfono2', 'plataforma', 'audio', 'presidente', 'lector',
        ).prefetch_related('sustituciones__persona').order_by('fecha')
        month = self.request.query_params.get('month')
        year = self.request.query_params.get('year')
        if month:
            qs = qs.filter(fecha__month=month)
        if year:
            qs = qs.filter(fecha__year=year)
        return qs

    @action(detail=True, methods=['post'])
    def asistio(self, request, pk=None):
        """Registra si la persona cumplió su privilegio: {privilegio, asistio: true|false}.

        Solo ancianos, siervos ministeriales y superusuarios. Es de un solo uso: pendiente -> asistió / no asistió;
        repetir el mismo valor es inofensivo (200), uno distinto da 409 (se corrige en el admin).
        """
        if not puede_marcar_asistencia(request.user):
            return Response({'detail': 'Solo ancianos, siervos ministeriales y superusuarios pueden marcar la asistencia.'},
                            status=status.HTTP_403_FORBIDDEN)
        programa = self.get_object()
        campo = request.data.get('privilegio')
        valor = request.data.get('asistio')
        if campo not in PRIVILEGE_PERMISSION:
            return Response({'detail': f'"privilegio" debe ser uno de: {", ".join(PRIVILEGE_PERMISSION)}.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(valor, bool):
            return Response({'detail': '"asistio" debe ser true o false.'}, status=status.HTTP_400_BAD_REQUEST)
        if getattr(programa, f'{campo}_id') is None:
            return Response({'detail': 'Ese privilegio no tiene persona asignada.'}, status=status.HTTP_400_BAD_REQUEST)
        actual = getattr(programa, f'{campo}_asistio')
        if actual is None:
            setattr(programa, f'{campo}_asistio', valor)
            programa.save(update_fields=[f'{campo}_asistio'])
        elif actual != valor:
            return Response({'detail': 'La asistencia ya está registrada; corrígela desde el admin.',
                             'asistio': actual}, status=status.HTTP_409_CONFLICT)
        return Response({'privilegio': campo, 'asistio': valor})

    def _ausencia(self, request, campo):
        """(programa, None) si se puede sustituir `campo`; (None, respuesta de error) si no."""
        if not puede_marcar_asistencia(request.user):
            return None, Response({'detail': 'Solo ancianos, siervos ministeriales y superusuarios pueden elegir sustitutos.'},
                                  status=status.HTTP_403_FORBIDDEN)
        programa = self.get_object()
        if campo not in PRIVILEGE_PERMISSION:
            return None, Response({'detail': f'"privilegio" debe ser uno de: {", ".join(PRIVILEGE_PERMISSION)}.'},
                                  status=status.HTTP_400_BAD_REQUEST)
        if getattr(programa, f'{campo}_asistio') is not False:
            return None, Response({'detail': 'Primero hay que confirmar que la persona no asistió.'},
                                  status=status.HTTP_409_CONFLICT)
        return programa, None

    @staticmethod
    def _candidatos(programa, campo):
        ids = set(eligible_ids(campo, programa.fecha)) - {getattr(programa, f'{campo}_id')}
        return Person.objects.filter(pk__in=ids).order_by('name')

    @action(detail=True, methods=['get'])
    def candidatos(self, request, pk=None):
        """?privilegio= : quiénes pueden sustituir (mismos requisitos que para asignarlo)."""
        campo = request.query_params.get('privilegio')
        programa, error = self._ausencia(request, campo)
        if error:
            return error
        return Response([{'id': p.pk, 'name': p.name} for p in self._candidatos(programa, campo)])

    @action(detail=True, methods=['post'])
    def sustituto(self, request, pk=None):
        """{privilegio, persona: id | null}: guarda, cambia o quita (null) al sustituto."""
        campo = request.data.get('privilegio')
        programa, error = self._ausencia(request, campo)
        if error:
            return error
        if 'persona' not in request.data:
            return Response({'detail': 'Falta "persona" (id, o null para quitar).'}, status=status.HTTP_400_BAD_REQUEST)
        persona_id = request.data.get('persona')
        if persona_id is None:
            # delete() por instancia para que dispare la señal de "último cambio".
            for actual in Sustitucion.objects.filter(programa=programa, privilegio=campo):
                actual.delete()
            return Response({'privilegio': campo, 'sustituto': None})
        persona = next((p for p in self._candidatos(programa, campo) if str(p.pk) == str(persona_id)), None)
        if persona is None:
            return Response({'detail': 'Esa persona no puede sustituir en este privilegio.'},
                            status=status.HTTP_400_BAD_REQUEST)
        Sustitucion.objects.update_or_create(programa=programa, privilegio=campo, defaults={'persona': persona})
        return Response({'privilegio': campo, 'sustituto': {'id': persona.pk, 'name': persona.name}})


class DiscursoPublicoViewSet(viewsets.ReadOnlyModelViewSet):
    """Discursos públicos (solo lectura; se editan en el admin). Filtra con ?month=&year= (opcionales).

    `?tipo=entrante|saliente|todos`. Sin `tipo` devuelve solo los ENTRANTES: así las versiones anteriores de la app,
    que no conocen los salientes, siguen viendo exactamente lo mismo que antes.
    """
    serializer_class = DiscursoPublicoSerializer

    def get_queryset(self):
        qs = DiscursoPublico.objects.order_by('fecha', 'nombre')
        tipo = self.request.query_params.get('tipo', DiscursoPublico.ENTRANTE)
        if tipo != 'todos':
            if tipo not in dict(DiscursoPublico.TIPOS):
                raise ValidationError({'tipo': 'Debe ser entrante, saliente o todos.'})
            qs = qs.filter(tipo=tipo)
        month = self.request.query_params.get('month')
        year = self.request.query_params.get('year')
        if month:
            qs = qs.filter(fecha__month=month)
        if year:
            qs = qs.filter(fecha__year=year)
        return qs


class SemanaVyMCViewSet(viewsets.ReadOnlyModelViewSet):
    """Programa de VyMC (solo lectura). ?month=&year= devuelve las semanas que tocan ese mes."""
    serializer_class = SemanaVyMCSerializer

    def get_queryset(self):
        qs = SemanaVyMC.objects.select_related('presidente', 'consejero', 'conductor_estudio').order_by('fecha_inicio')
        try:
            month = int(self.request.query_params.get('month', ''))
            year = int(self.request.query_params.get('year', ''))
        except ValueError:
            return qs
        first = date(year, month, 1)
        nxt = date(year + (month == 12), month % 12 + 1, 1)
        # Una semana (lunes-domingo) toca el mes si empieza hasta 6 días antes del día 1 y antes del mes siguiente.
        return qs.filter(fecha_inicio__gte=first - timedelta(days=6), fecha_inicio__lt=nxt)

    @action(detail=True, methods=['post'])
    def tiempo(self, request, pk=None):
        """Guarda la duración real (segundos) de una parte: {numero, tiempo}.

        `numero` es el de la parte en el programa; el del estudio bíblico
        (la última parte) se guarda en la semana. `tiempo: null` borra el dato.
        """
        semana = self.get_object()
        try:
            numero = int(request.data.get('numero'))
            raw = request.data.get('tiempo')
            tiempo = None if raw is None else int(raw)
        except (TypeError, ValueError):
            return Response({'detail': '"numero" y "tiempo" deben ser enteros.'}, status=status.HTTP_400_BAD_REQUEST)
        if tiempo is not None and tiempo < 0:
            return Response({'detail': '"tiempo" no puede ser negativo.'}, status=status.HTTP_400_BAD_REQUEST)

        # Si otra persona tiene el cronómetro en uso, no se sobrescribe su tiempo (los superusuarios sí pueden corregir).
        cliente = str(request.data.get('cliente') or '')[:64]
        holder = cronometro_ajeno(semana.pk, numero, request.user, cliente)
        if holder is not None and not request.user.is_superuser:
            return Response({'detail': f'Hay otra persona usando este cronómetro ({holder.nombre}).', 'por': holder.nombre},
                            status=status.HTTP_409_CONFLICT)

        partes = list(semana.partes.all())
        parte = next((p for p in partes if p.numero == numero), None)
        if parte is not None:
            parte.tiempo = tiempo
            parte.save(update_fields=['tiempo'])
        elif numero == max((p.numero for p in partes), default=0) + 1:
            semana.tiempo_estudio = tiempo
            semana.save(update_fields=['tiempo_estudio'])
        else:
            return Response({'detail': f'La semana no tiene la parte {numero}.'}, status=status.HTTP_404_NOT_FOUND)
        # Tiempo guardado: el cronómetro queda libre para los demás.
        CronometroActivo.objects.filter(_mio_q(request.user, cliente), semana=semana, numero=numero).delete()
        return Response({'numero': numero, 'tiempo': tiempo})


def _lease_corte():
    return timezone.now() - timedelta(seconds=CronometroActivo.LEASE_SEGUNDOS)


def _mio_q(user, cliente):
    """Filtro de 'candado mío': mismo usuario y, si la app envía su id, la misma instancia (pestaña/dispositivo)."""
    return Q(usuario=user, cliente=cliente) if cliente else Q(usuario=user)


def cronometro_ajeno(semana_id, numero, user, cliente=''):
    """El candado vigente de OTRA persona (u otra instancia de la app) sobre esa parte, o None."""
    return (CronometroActivo.objects.filter(semana_id=semana_id, numero=numero, latido__gte=_lease_corte())
            .exclude(_mio_q(user, cliente)).first())


def adquirir_cronometro(semana_id, numero, user, cliente=''):
    """Toma (o renueva) el candado. Devuelve None si es nuestro, o el candado de quien lo tiene.

    1) UPDATE condicional atómico: solo si es mío o está caducado. 2) Si no hay fila, INSERT: la restricción única
    de (semana, numero) hace que, si dos personas lo intentan a la vez, solo una gane (la otra recibe IntegrityError).
    """
    ahora = timezone.now()
    nombre = (getattr(getattr(user, 'person', None), 'name', '') or user.get_full_name() or user.get_username())
    qs = CronometroActivo.objects.filter(semana_id=semana_id, numero=numero)
    with transaction.atomic():
        if qs.filter(_mio_q(user, cliente) | Q(latido__lt=_lease_corte())).update(
                usuario=user, cliente=cliente, nombre=nombre, iniciado=ahora, latido=ahora):
            return None
        try:
            with transaction.atomic():
                CronometroActivo.objects.create(semana_id=semana_id, numero=numero, usuario=user, cliente=cliente,
                                                nombre=nombre, iniciado=ahora, latido=ahora)
            return None
        except IntegrityError:
            return qs.first()


class CronometrosView(APIView):
    """Cronómetros en uso (candados vigentes).

    GET  -> {cronometros: [{semana, numero, por, mio}], timestamp} (la app lo consulta cada pocos segundos).
    POST {semana, numero, accion: "iniciar" | "latido" | "liberar"}: iniciar/latido toman o renuevan el candado
         (409 + {por} si lo tiene otra persona); liberar lo suelta.
    """

    def get(self, request):
        cliente = request.query_params.get('cliente', '')
        rows = CronometroActivo.objects.filter(latido__gte=_lease_corte())
        return Response({
            'cronometros': [{'semana': c.semana_id, 'numero': c.numero, 'por': c.nombre,
                             'mio': c.usuario_id == request.user.id and (not cliente or c.cliente == cliente)}
                            for c in rows],
            # Mismo sello que /api/ultimo-cambio/: cambia cuando alguien guarda un tiempo (u otro dato del programa),
            # así la app recarga el programa en el mismo ciclo en que se entera de que el candado se liberó.
            'timestamp': read_last_change(),
        })

    def post(self, request):
        try:
            semana_id = int(request.data.get('semana'))
            numero = int(request.data.get('numero'))
        except (TypeError, ValueError):
            return Response({'detail': '"semana" y "numero" deben ser enteros.'}, status=status.HTTP_400_BAD_REQUEST)
        accion = request.data.get('accion')
        cliente = str(request.data.get('cliente') or '')[:64]
        if accion == 'liberar':
            CronometroActivo.objects.filter(_mio_q(request.user, cliente), semana_id=semana_id, numero=numero).delete()
            return Response({'ok': True})
        if accion not in ('iniciar', 'latido'):
            return Response({'detail': '"accion" debe ser iniciar, latido o liberar.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            semana = SemanaVyMC.objects.get(pk=semana_id)
        except SemanaVyMC.DoesNotExist:
            return Response({'detail': 'La semana no existe.'}, status=status.HTTP_404_NOT_FOUND)
        ultimo = max(semana.partes.values_list('numero', flat=True), default=0) + 1
        if not (semana.partes.filter(numero=numero).exists() or numero == ultimo):
            return Response({'detail': f'La semana no tiene la parte {numero}.'}, status=status.HTTP_404_NOT_FOUND)
        if accion == 'latido':
            # El latido solo RENUEVA un candado que ya es mío; nunca lo crea (un latido rezagado que llegue después
            # de guardar/liberar no debe volver a bloquear la parte).
            if CronometroActivo.objects.filter(_mio_q(request.user, cliente), semana_id=semana_id, numero=numero).update(latido=timezone.now()):
                return Response({'ok': True})
            holder = cronometro_ajeno(semana_id, numero, request.user, cliente)
            if holder is None:
                return Response({'detail': 'No tienes el candado de este cronómetro.'}, status=status.HTTP_410_GONE)
        else:
            holder = adquirir_cronometro(semana_id, numero, request.user, cliente)
        if holder is not None:
            return Response({'detail': f'Hay otra persona usando este cronómetro ({holder.nombre}).', 'por': holder.nombre},
                            status=status.HTTP_409_CONFLICT)
        return Response({'ok': True})


class UltimoCambioView(APIView):
    """GET /api/ultimo-cambio/ — {timestamp}: cambia cada vez que se modifica algo que muestra la app.
    La app lo consulta cada minuto y recarga sus datos solo si el valor cambió."""

    def get(self, request):
        return Response({'timestamp': read_last_change()})


# --- Mis partes: lo que le toca al usuario logueado en los próximos 3 meses ---

PRIVILEGIO_LABELS = {
    'presidente': 'Presidente',
    'oracion_inicio': 'Oración inicial',
    'oracion_final': 'Oración final',
    'lector': 'Lector',
    'entrada': 'Entrada',
    'auditorio': 'Auditorio',
    'microfono1': 'Micrófono 1',
    'microfono2': 'Micrófono 2',
    'plataforma': 'Plataforma',
    'audio': 'Audio',
}
DIAS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']


def add_months(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


class MisPartesView(APIView):
    """GET /api/mis-partes/ — privilegios, partes de VyMC y asignaciones del usuario
    (vía su Person vinculada) desde hoy hasta dentro de 3 meses, agrupados por día."""

    def get(self, request):
        person = getattr(request.user, 'person', None)  # None si el usuario no está vinculado
        hoy = timezone.localdate()
        hasta = add_months(hoy, 3)
        out = {
            'person': {'id': person.pk, 'name': person.name} if person else None,
            'desde': hoy.isoformat(), 'hasta': hasta.isoformat(), 'dias': [],
        }
        if person is None:
            return Response(out)

        dias = {}

        def add(fecha, tipo, texto):
            items = dias.setdefault(fecha, [])
            if not any(i['texto'] == texto for i in items):  # p. ej. presidente en Privilegios y en VyMC
                items.append({'tipo': tipo, 'texto': texto})

        # 1) Programa de privilegios
        campos = list(PRIVILEGIO_LABELS)
        filtro = Q()
        for c in campos:
            filtro |= Q(**{c: person})
        for p in ProgramaPrivilegio.objects.filter(fecha__range=(hoy, hasta)).filter(filtro):
            for c in campos:
                if getattr(p, f'{c}_id') == person.pk:
                    add(p.fecha, 'privilegio', PRIVILEGIO_LABELS[c])

        # 2) Partes de VyMC. La reunión es la de entre semana de esa semana (lunes a viernes: la fila de Privilegios que
        #    haya, el jueves si hay varias); sin fila, el jueves.
        entre_semana = {}
        for pr in ProgramaPrivilegio.objects.filter(
                fecha__range=(hoy - timedelta(days=6), hasta + timedelta(days=6))).order_by('fecha'):
            if pr.fecha.weekday() in MIDWEEK_WEEKDAYS:
                lunes = pr.fecha - timedelta(days=pr.fecha.weekday())
                if lunes not in entre_semana or pr.fecha.weekday() == 3:
                    entre_semana[lunes] = pr.fecha
        for sem in SemanaVyMC.objects.filter(
                fecha_inicio__gte=hoy - timedelta(days=6), fecha_inicio__lte=hasta).prefetch_related('partes'):
            reunion = entre_semana.get(sem.fecha_inicio, sem.fecha_inicio + timedelta(days=3))
            if not (hoy <= reunion <= hasta):
                continue
            if sem.presidente_id == person.pk:
                add(reunion, 'vymc', 'Presidente')
            if sem.consejero_id == person.pk:
                add(reunion, 'vymc', 'Consejero de la sala auxiliar')
            for pt in sem.partes.all():
                if pt.persona_id == person.pk:
                    add(reunion, 'vymc', f'{pt.numero}. {pt.titulo}' if pt.titulo else f'Parte {pt.numero}')
            if sem.conductor_estudio_id == person.pk:
                add(reunion, 'vymc', 'Estudio bíblico (conductor)')

        # 3) Asignaciones (como participante o ayudante)
        asignaciones = (Asignation.objects.select_related('person', 'helper', 'asignation_type')
                        .filter(asignation_date__range=(hoy, hasta))
                        .filter(Q(person=person) | Q(helper=person)))
        for a in asignaciones:
            titulo = a.asignation_type.type_name.strip().capitalize()  # corto: el detalle está en VyMC
            sala = ' (sala auxiliar)' if a.room == 2 else ''
            if a.person_id == person.pk:
                con = f' con {a.helper.name}' if a.helper else ''
                add(a.asignation_date, 'asignacion', f'{a.asignation_number}. {titulo}{sala}{con}')
            else:
                add(a.asignation_date, 'asignacion', f'Ayudante de {a.person.name}: {a.asignation_number}. {titulo}{sala}')

        out['dias'] = [
            {'fecha': f.isoformat(), 'dia': DIAS[f.weekday()], 'partes': dias[f]} for f in sorted(dias)
        ]
        return Response(out)

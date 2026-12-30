"""Asignaciones por mes, versión 2 (/asignaciones/v2/).

Las mismas funciones que la página clásica (/asignaciones/monthly/), que sigue igual:
mes/año, "Guardar como mes por defecto" y "Guardar fecha" (mismos archivos, así las dos páginas quedan sincronizadas),
Descargar Programa, Imprimir Asignaciones, Importar CSV, lista del mes, editar, imagen S-89 y nueva asignación.
Mejoras: buscador de persona/ayudante, historial (3 últimas asignaciones y ayudas) al elegir a alguien, edición en la
misma página, eliminar, lista agrupada por fecha con búsqueda, resumen del mes y avisos al guardar. Solo admins.
"""
import datetime as dt

from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Max, Min, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import load_default_date_from_file, save_default_date_to_file
from .models import Asignation, AsignationType, Person
from .views import get_default_month_year, set_default_month_year

MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre',
         'Noviembre', 'Diciembre']
DIAS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
ASISTENCIA = {None: 'Pendiente', 'pendiente': 'Pendiente', 'Asistio': 'Asistió', 'no asistio': 'No asistió'}
HISTORIAL = 3


class AsignacionForm(forms.ModelForm):
    asignation_date = forms.DateField(label='Fecha', widget=forms.DateInput(attrs={'type': 'date'}))

    class Meta:
        model = Asignation
        fields = ['person', 'asignation_type', 'asignation_number', 'asignation_date', 'helper', 'room',
                  'attended', 'notes']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['person'].queryset = Person.objects.all()
        self.fields['helper'].queryset = Person.objects.all()
        self.fields['helper'].required = False
        self.fields['attended'].required = False
        self.fields['notes'].required = False
        self.fields['notes'].widget.attrs['rows'] = 2
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')

    def clean(self):
        data = super().clean()
        if data.get('person') and data.get('helper') and data['person'] == data['helper']:
            self.add_error('helper', 'El ayudante no puede ser la misma persona asignada.')
        return data


def _mes_anio(request):
    try:
        month, year = int(request.GET['month']), int(request.GET['year'])
        if 1 <= month <= 12 and 1900 < year < 3000:
            return month, year
    except (KeyError, ValueError):
        pass
    return get_default_month_year()


def _url(month, year):
    return f"{reverse('asignaciones_v2')}?month={month}&year={year}"


def _fecha_defecto():
    """La fecha guardada con "Guardar fecha" (compartida con la página clásica), solo si es una fecha válida."""
    valor = (load_default_date_from_file() or '').strip()
    try:
        return dt.date.fromisoformat(valor).isoformat()
    except ValueError:
        return ''


def _dias(fecha, hoy):
    return None if fecha is None else (hoy - fecha).days


def personas_json(incluir_ids=()):
    """Personas para el buscador: activas (+ las de la lista del mes aunque estén inactivas), con días desde su
    última asignación y su última ayuda. Una sola consulta (antes eran varias por persona)."""
    hoy = timezone.localdate()
    qs = (Person.objects.filter(Q(visible=True) | Q(pk__in=list(incluir_ids)))
          .annotate(ultima=Max('asignation__asignation_date'),
                    ultima_ayuda=Max('assisted_asignations__asignation_date'))
          .order_by('name'))
    return [{
        'id': p.pk, 'nombre': p.name, 'genero': p.gender, 'activo': p.visible,
        'ultima': p.ultima.isoformat() if p.ultima else None, 'dias': _dias(p.ultima, hoy),
        'ultima_ayuda': p.ultima_ayuda.isoformat() if p.ultima_ayuda else None,
        'dias_ayuda': _dias(p.ultima_ayuda, hoy),
    } for p in qs]


def avisos(asig):
    """Avisos que no bloquean: la persona/ayudante ya tiene otra parte ese día; número y sala repetidos."""
    out = []
    mismo_dia = Asignation.objects.filter(asignation_date=asig.asignation_date).exclude(pk=asig.pk)
    for persona, rol in ((asig.person, 'asignado'), (asig.helper, 'ayudante')):
        if persona and mismo_dia.filter(Q(person=persona) | Q(helper=persona)).exists():
            out.append(f'{persona.name} ({rol}) ya tiene otra asignación el {asig.asignation_date:%d/%m/%Y}.')
    if mismo_dia.filter(asignation_number=asig.asignation_number, room=asig.room).exists():
        out.append(f'Ya hay otra asignación número {asig.asignation_number} en Sala {asig.room} '
                   f'el {asig.asignation_date:%d/%m/%Y}.')
    return out


@staff_member_required
def asignaciones_v2(request):
    month, year = _mes_anio(request)
    form = None
    editando = None

    if request.method == 'POST':
        accion = request.POST.get('accion')
        try:
            month, year = int(request.POST.get('month', month)), int(request.POST.get('year', year))
        except ValueError:
            pass
        if accion == 'mes_defecto':
            set_default_month_year(month, year)
            messages.success(request, f'{MESES[month - 1]} {year} quedó como mes por defecto.')
            return redirect(_url(month, year))
        if accion == 'fecha_defecto':
            fecha = request.POST.get('asignation_date', '')
            save_default_date_to_file(fecha)
            messages.success(request, f'Fecha por defecto guardada: {fecha or "(vacía)"}.')
            return redirect(_url(month, year))
        if accion in ('crear', 'editar'):
            instancia = get_object_or_404(Asignation, pk=request.POST.get('id')) if accion == 'editar' else None
            form = AsignacionForm(request.POST, instance=instancia)
            if form.is_valid():
                asig = form.save()
                messages.success(request, f'{"Guardados los cambios de" if instancia else "Creada la asignación de"} '
                                          f'{asig.person.name} ({asig.asignation_date:%d/%m/%Y}).')
                for aviso in avisos(asig):
                    messages.warning(request, aviso)
                d = asig.asignation_date
                return redirect(_url(d.month, d.year))
            editando = instancia
            messages.error(request, 'Revisa los campos marcados.')

    asignaciones = list(Asignation.objects
                        .filter(asignation_date__year=year, asignation_date__month=month)
                        .select_related('person', 'helper', 'asignation_type')
                        .order_by('asignation_date', 'room', 'asignation_number'))
    grupos = []
    for a in asignaciones:
        if not grupos or grupos[-1]['fecha'] != a.asignation_date:
            grupos.append({'fecha': a.asignation_date, 'dia': DIAS[a.asignation_date.weekday()], 'filas': []})
        a.asistencia = ASISTENCIA.get(a.attended, a.attended or 'Pendiente')
        a.datos = {  # para llenar el formulario al editar
            'id': a.pk, 'person': a.person_id, 'helper': a.helper_id, 'asignation_type': a.asignation_type_id,
            'asignation_number': a.asignation_number, 'asignation_date': a.asignation_date.isoformat(),
            'room': a.room, 'attended': a.attended or '', 'notes': a.notes or '',
        }
        grupos[-1]['filas'].append(a)

    default_date = _fecha_defecto()
    if form is None:
        form = AsignacionForm(initial={'asignation_date': default_date or None, 'asignation_number': 3,
                                       'room': 1, 'attended': 'pendiente'})

    rango = Asignation.objects.aggregate(min=Min('asignation_date'), max=Max('asignation_date'))
    hoy = timezone.localdate()
    primero = (rango['min'] or hoy).year
    ultimo = max((rango['max'] or hoy).year, hoy.year) + 1
    anterior = (month - 1, year) if month > 1 else (12, year - 1)
    siguiente = (month + 1, year) if month < 12 else (1, year + 1)
    ids_mes = {a.person_id for a in asignaciones} | {a.helper_id for a in asignaciones if a.helper_id}
    default_month, default_year = get_default_month_year()

    return render(request, 'asignaciones_v2/pagina.html', {
        'title': 'Asignaciones por mes',
        'month': month, 'year': year, 'mes_nombre': MESES[month - 1],
        'meses': list(enumerate(MESES, 1)), 'anios': range(primero, ultimo + 1),
        'anterior_url': _url(*anterior), 'siguiente_url': _url(*siguiente),
        'es_mes_defecto': (month, year) == (default_month, default_year),
        'grupos': grupos,
        'resumen': {
            'total': len(asignaciones),
            'sala1': sum(a.room == 1 for a in asignaciones), 'sala2': sum(a.room == 2 for a in asignaciones),
            'pendientes': sum(a.attended in (None, 'pendiente') for a in asignaciones),
            'asistio': sum(a.attended == 'Asistio' for a in asignaciones),
            'no_asistio': sum(a.attended == 'no asistio' for a in asignaciones),
        },
        'form': form, 'editando': editando, 'default_date': default_date,
        'editables': [a.datos for a in asignaciones],
        'personas': personas_json(ids_mes),
        'tipos': [{'id': t.pk, 'nombre': t.type_name, 'solo_varones': 'LECTURA' in t.type_name.upper()}
                  for t in AsignationType.objects.order_by('type_name')],
        'historial_url': reverse('asignaciones_v2_historial', args=[0]),
    })


@staff_member_required
@require_POST
def eliminar_v2(request, asignation_id):
    asig = get_object_or_404(Asignation, pk=asignation_id)
    d, nombre = asig.asignation_date, asig.person.name
    asig.delete()
    messages.success(request, f'Eliminada la asignación de {nombre} ({d:%d/%m/%Y}).')
    return redirect(_url(d.month, d.year) if d else reverse('asignaciones_v2'))


@staff_member_required
def historial_v2(request, person_id):
    """Las 3 últimas asignaciones de la persona y las 3 últimas veces que fue ayudante (JSON)."""
    persona = get_object_or_404(Person, pk=person_id)
    hoy = timezone.localdate()

    def fila(a, otro):
        return {
            'fecha': a.asignation_date.isoformat() if a.asignation_date else None,
            'dias': _dias(a.asignation_date, hoy),
            'tipo': a.asignation_type.type_name, 'numero': a.asignation_number, 'sala': a.room,
            'otro': otro.name if otro else None,
            'asistencia': ASISTENCIA.get(a.attended, a.attended or 'Pendiente'),
        }

    asignado = (Asignation.objects.filter(person=persona).select_related('asignation_type', 'helper')
                .order_by('-asignation_date', '-pk')[:HISTORIAL])
    ayudante = (Asignation.objects.filter(helper=persona).select_related('asignation_type', 'person')
                .order_by('-asignation_date', '-pk')[:HISTORIAL])
    return JsonResponse({
        'id': persona.pk, 'nombre': persona.name, 'genero': persona.gender, 'activo': persona.visible,
        'asignaciones': [fila(a, a.helper) for a in asignado],
        'ayudas': [fila(a, a.person) for a in ayudante],
        'total_asignaciones': Asignation.objects.filter(person=persona).count(),
        'total_ayudas': Asignation.objects.filter(helper=persona).count(),
    })

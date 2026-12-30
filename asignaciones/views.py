import csv
import os
import json
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.http import HttpResponse
# Create your views here.
from django.shortcuts import render, get_object_or_404, redirect
from .models import Asignation
from .forms import AsignationForm, save_default_date_to_file, load_default_date_from_file
from django.template.loader import render_to_string
from io import BytesIO


import tempfile

from datetime import datetime, date, timedelta
from django.utils.timezone import now
from .models import Person, Asignation

import tempfile
import unicodedata
import re


@staff_member_required  # antes era pública
def asignation_list(request):
    date_filter = request.GET.get('date')
    asignations = Asignation.objects.filter(asignation_date=date_filter).order_by('asignation_date', 'room','asignation_number')\
        if date_filter else Asignation.objects.all().order_by('asignation_date', 'room','asignation_number')

    if request.method == 'POST':
        form = AsignationForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('asignation_list')  # Refresh page after saving
    else:
        form = AsignationForm()

    return render(request, 'asignation_list.html', {'asignations': asignations, 'form': form})


CONFIG_PATH = os.path.join(settings.BASE_DIR, 'config.json')

def get_default_month_year():
    try:
        with open(CONFIG_PATH, 'r') as f:
            data = json.load(f)
            return int(data.get('default_month', datetime.today().month)), int(data.get('default_year', datetime.today().year))
    except (FileNotFoundError, json.JSONDecodeError):
        return datetime.today().month, datetime.today().year

def set_default_month_year(month, year):
    with open(CONFIG_PATH, 'w') as f:
        json.dump({'default_month': month, 'default_year': year}, f)


def get_default_month_year():
    try:
        with open(CONFIG_PATH, 'r') as f:
            data = json.load(f)
            return int(data.get('default_month', datetime.today().month)), int(data.get('default_year', datetime.today().year))
    except (FileNotFoundError, json.JSONDecodeError):
        return datetime.today().month, datetime.today().year

def set_default_month_year(month, year):
    with open(CONFIG_PATH, 'w') as f:
        json.dump({'default_month': int(month), 'default_year': int(year)}, f)

@staff_member_required  # antes era pública
def asignation_list_by_month(request):
    # Si se hizo POST para guardar mes por defecto
    if request.method == 'POST' and request.POST.get('set_default_month'):
        set_default_month_year(request.POST['month'], request.POST['year'])
        return redirect('asignation_list_by_month')

    if request.method == 'POST' and request.POST.get('set_default_date'):
        print(request.POST)
        save_default_date_to_file(request.POST.get('asignation_date', ''))
        return redirect('asignation_list_by_month')

    month = request.GET.get('month')
    year = request.GET.get('year')
    if not month or not year:
        month, year = get_default_month_year()
    month = int(month)
    year = int(year)

    asignations = Asignation.objects.filter(
        asignation_date__year=year,
        asignation_date__month=month
    ).order_by('asignation_date', 'room', 'asignation_number')

    # Solo en GET o cuando no es un POST de guardado, carga la fecha por defecto
    if request.method == 'POST' and not request.POST.get('set_default_month') and not request.POST.get('set_default_date'):
        form = AsignationForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('asignation_list_by_month')
    else:
        # Aquí se carga la fecha por defecto
        initial = {}
        default_date = load_default_date_from_file()
        if default_date:
            initial['asignation_date'] = default_date
        form = AsignationForm(initial=initial)

    context = {
        'asignations': asignations,
        'form': form,
        'selected_month': month,
        'selected_year': year,
        'month_range': range(1, 13),
        'year_range': range(2020, 2031),
        'default_date': default_date,
    }
    return render(request, 'asignation_list_by_month.html', context)

def clean_filename(text):
    """
    Normalize string for safe filenames
    """
    text = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode('ascii')
    text = re.sub(r'[^a-zA-Z0-9_-]+', '_', text)
    return text.strip('_')


@staff_member_required  # antes era pública
def s89_pdf_view(request, asignation_id):
    """
    Generate S-89 PDF.
    
    Usage:
    - /s89/?id=5              -> single asignation
    - /s89/?ids=1,2,3        -> multiple asignations
    """
    from weasyprint import HTML, CSS
    from pdf2image import convert_from_bytes
    asignation = [get_object_or_404(Asignation, id=asignation_id)][0]
    print(asignation.__dict__)

    html_string = render_to_string('s_89.html', {
        'asignation': asignation
    })
 # ✅ Build filename
    person_name = clean_filename(asignation.person)
    date_str = asignation.asignation_date.strftime('%Y-%m-%d') if asignation.asignation_date else 'no_date'
    room_str = f"Sala{asignation.room}"

    filename = f"{person_name}_{date_str}_{room_str}.png"
    css = CSS(string='@page { size: letter portrait; margin: 0; }')

    pdf_bytes = HTML(string=html_string).write_pdf(stylesheets=[css])

    # 2. Convert PDF → image (first page only)
    images = convert_from_bytes(
        pdf_bytes,
        dpi=200,
        first_page=1,
        last_page=1
    )

    image = images[0]

    # 3. Convert PIL Image → HTTP response
    img_io = BytesIO()
    image.save(img_io, format='PNG')
    img_io.seek(0)

    response = HttpResponse(content_type='image/png')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response.write(img_io.read())
    return response

@staff_member_required  # antes era pública
def s89_pdf_grid_view(request, year, month):
    from weasyprint import HTML, CSS
    asignations = Asignation.objects.filter(
        asignation_date__year=year,
        asignation_date__month=month
    ).order_by('asignation_date', 'asignation_number', 'room')

    html_string = render_to_string('s_89_grid.html', {
        'asignations': asignations
    })

    css = CSS(string='@page { size: letter landscape; margin: 0; }')

    pdf = HTML(string=html_string).write_pdf(stylesheets=[css])

    filename = "asignaciones.pdf"

    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    return response

@staff_member_required  # antes era pública
def asignation_edit(request, asignation_id):
    asignation = get_object_or_404(Asignation, id=asignation_id)

    if request.method == 'GET':
        form = AsignationForm(request.POST, instance=asignation)
        if form.is_valid():
            form.save()
            return redirect('asignation_list_by_month')
    else:
        form = AsignationForm(instance=asignation)

    context = {
        'form': form,
        'edit_mode': True,
        'asignation': asignation,
    }
    return render(request, 'asignation_edit.html', context)

@staff_member_required  # antes era pública
def asignation_pdf_by_month(request):
    from weasyprint import HTML, CSS
    month = request.GET.get('month')
    year = request.GET.get('year')

    today = datetime.today()
    month = int(month) if month else today.month
    year = int(year) if year else today.year

    asignations = Asignation.objects.filter(
        asignation_date__year=year,
        asignation_date__month=month
    ).order_by('asignation_date','asignation_number','room')

    html_string = render_to_string('asignation_pdf_template.html', {
        'asignations': asignations,
        'month': month,
        'year': year,
    })

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'filename=asignaciones_{month}_{year}.pdf'
    css = CSS(string='@page { size: letter portrait; }')

    with tempfile.NamedTemporaryFile(delete=True) as output:
        HTML(string=html_string).write_pdf(output.name, stylesheets=[css])
        output.seek(0)
        response.write(output.read())

    return response

@staff_member_required  # antes era pública
def asignation_matrix_by_month(request):
    today = now().date()
    # Primer día del mes hace 2 meses atrás
    first_day = (today.replace(day=1) - timedelta(days=62)).replace(day=1)
    # Último día de este mes
    last_day = (today.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)

    # Generar lista de semanas (lunes a domingo)
    weeks = []
    current = first_day
    while current <= last_day:
        week_start = current - timedelta(days=current.weekday())
        week_end = week_start + timedelta(days=6)
        if week_start > last_day:
            break
        weeks.append((week_start, min(week_end, last_day)))
        current = week_end + timedelta(days=1)

    persons = Person.objects.filter(visible=True).order_by('name')
    asignations = Asignation.objects.filter(asignation_date__gte=first_day, asignation_date__lte=last_day)

    # Diccionario: {person_id: {week_index: asignation}}
    matrix = {}
    for person in persons:
        matrix[person.id] = {}
        for i, (start, end) in enumerate(weeks):
            asigna = asignations.filter(person=person, asignation_date__gte=start, asignation_date__lte=end).first()
            matrix[person.id][i] = asigna

    context = {
        'persons': persons,
        'weeks': weeks,
        'matrix': matrix,
    }
    return render(request, 'asignation_matrix_by_month.html', context)

from collections import OrderedDict

@staff_member_required  # antes era pública
def asignation_matrix_by_day(request):
    today = now().date()
    first_day = (today.replace(day=1) - timedelta(days=180)).replace(day=1)
    last_day = today

    persons = Person.objects.filter(visible=True).order_by('name')
    asignations = Asignation.objects.filter(asignation_date__gte=first_day, asignation_date__lte=last_day)
    persons_with_asignation_ids = list(asignations.values_list('person_id', flat=True).distinct())

    # Fechas únicas ordenadas en descendente (izquierda -> derecha)
    dates = sorted(set(a.asignation_date for a in asignations), reverse=True)

    # Agrupar fechas por mes para pintar un encabezado compacto en la tabla
    month_groups_dict = OrderedDict()
    for date_ in dates:
        month_key = (date_.year, date_.month)
        month_groups_dict.setdefault(month_key, []).append(date_)

    month_groups = [
        {
            'first_date': grouped_dates[0],
            'dates': grouped_dates,
        }
        for grouped_dates in month_groups_dict.values()
    ]

    # Matriz: {persona.id: {fecha: asignacion}}
    matrix = {}
    for person in persons:
        matrix[person.id] = {}
        for date_ in dates:
            asigna = asignations.filter(person=person, asignation_date=date_).first()
            matrix[person.id][date_] = asigna

    context = {
        'persons': persons,
        'dates': dates,
        'month_groups': month_groups,
        'persons_with_asignation_ids': persons_with_asignation_ids,
        'matrix': matrix,
    }
    return render(request, 'asignation_matrix_by_day.html', context)


# ---------------------------------------------------------------------------
# Importar asignaciones desde CSV (vista previa -> confirmar)
# ---------------------------------------------------------------------------
from django.contrib import messages
from django.db import transaction
from django.contrib.admin.views.decorators import staff_member_required
from django.views.decorators.http import require_POST
from .models import AsignationType
from . import csv_import


def _persona_desde_post(request, valor, nombre, genero, creadas):
    """valor: id de persona, 'new' (crear con `nombre`) o ''. Reutiliza personas creadas en esta importación."""
    if not valor:
        return None
    if valor == 'new':
        clave = csv_import.normalizar(nombre)
        if clave not in creadas:
            creadas[clave] = Person.objects.create(
                name=' '.join(nombre.split()).title(), gender='F' if genero == 'F' else 'M')
        return creadas[clave]
    return Person.objects.get(pk=int(valor))


@staff_member_required
@require_POST
def asignation_import_csv(request):
    month, year = request.POST.get('month'), request.POST.get('year')
    # A qué página volver: la v2 envía volver=v2; la página clásica no envía nada.
    volver = 'v2' if request.POST.get('volver') == 'v2' else ''
    destino = 'asignaciones_v2' if volver else 'asignation_list_by_month'

    # Paso 2: confirmar
    if request.POST.get('confirmar'):
        total = int(request.POST.get('total', 0))
        creadas, nuevas, omitidas = {}, 0, 0
        try:
            with transaction.atomic():
                for i in range(total):
                    if not request.POST.get(f'incluir_{i}'):
                        omitidas += 1
                        continue
                    nombre = request.POST.get(f'nombre_{i}', '')
                    persona = _persona_desde_post(request, request.POST.get(f'persona_{i}'), nombre,
                                                  request.POST.get(f'gp_{i}'), creadas)
                    ayudante = _persona_desde_post(request, request.POST.get(f'ayudante_{i}'),
                                                   request.POST.get(f'ayunombre_{i}', ''),
                                                   request.POST.get(f'ga_{i}'), creadas)
                    tipo = AsignationType.objects.filter(pk=request.POST.get(f'tipo_{i}')).first()
                    fecha = csv_import._parse_fecha(request.POST.get(f'fecha_{i}'))
                    if not (persona and tipo and fecha):
                        raise ValueError(f'Fila {i + 1}: falta persona, tipo o fecha.')
                    Asignation.objects.create(
                        person=persona, helper=ayudante, asignation_type=tipo,
                        asignation_number=int(request.POST[f'numero_{i}']), asignation_date=fecha,
                        room=int(request.POST[f'sala_{i}']), attended=None)
                    nuevas += 1
        except (ValueError, KeyError, Person.DoesNotExist) as e:
            messages.error(request, f'No se importó nada: {e}')
            return redirect(destino)
        messages.success(request, f'Importadas {nuevas} asignaciones ({omitidas} omitidas, '
                                  f'{len(creadas)} personas nuevas).')
        url = redirect(destino).url
        return redirect(f'{url}?month={month}&year={year}' if month and year else url)

    # Paso 1: subir y previsualizar
    archivo = request.FILES.get('csv_file')
    if not archivo:
        messages.error(request, 'Seleccione un archivo CSV.')
        return redirect(destino)
    filas, errores = csv_import.parse_csv(csv_import.leer_texto(archivo))
    if not filas:
        messages.error(request, 'El CSV no tiene filas válidas. ' + ' '.join(errores[:5]))
        return redirect(destino)
    filas, tipos, personas = csv_import.preparar_filas(filas)
    return render(request, 'asignation_import_preview.html', {
        'filas': filas, 'errores': errores, 'tipos': tipos, 'personas': personas,
        'month': month, 'year': year, 'volver': volver,
    })

from django.contrib import admin, messages
import json
from datetime import date, timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from .csv_export import generar_csv
from .docx_export import generar_docx
from .epub_import import convertir as convertir_epub
from .models import MESES, ParteVyMC, SemanaVyMC

# Estructura habitual del programa: (numero, seccion, titulo, minutos, asignada)
PARTES_BASE = [
    (1, 'tesoros', '', 10, False),
    (2, 'tesoros', 'Busquemos perlas escondidas.', 10, False),
    (3, 'tesoros', 'Lectura de la Biblia', 4, True),
    (4, 'maestros', '', 3, True),
    (5, 'maestros', '', 4, True),
    (6, 'maestros', '', 5, True),
    (7, 'vida', '', 15, False),
]


def reset_button(semana_id, numero):
    # Handled by static/vymc/reset_tiempo.js (POST to the API, then reload).
    return format_html(
        '<button type="button" class="button vymc-reset-tiempo" data-semana="{}" data-numero="{}">Resetear tiempo</button>',
        semana_id, numero)


class ParteInline(admin.TabularInline):
    model = ParteVyMC
    extra = 0
    fields = ('numero', 'seccion', 'titulo', 'minutos', 'asignada', 'persona', 'tiempo', 'resetear')
    readonly_fields = ('resetear',)

    @admin.display(description='')
    def resetear(self, obj):
        if obj is None or obj.pk is None or obj.tiempo is None:
            return '-'
        return reset_button(obj.semana_id, obj.numero)


@admin.register(SemanaVyMC)
class SemanaVyMCAdmin(admin.ModelAdmin):
    list_display = ('semana', 'lectura_semanal', 'presidente', 'consejero')
    date_hierarchy = 'fecha_inicio'
    inlines = [ParteInline]
    readonly_fields = ('resetear_estudio', 'descargar_word', 'descargar_csv')
    actions = ['exportar_word', 'exportar_csv']
    fieldsets = (
        (None, {'fields': ('fecha_inicio', 'lectura_semanal', 'presidente', 'consejero', 'descargar_word', 'descargar_csv')}),
        ('Canciones', {'fields': ('cancion_inicial', 'cancion_intermedia', 'cancion_final')}),
        ('Estudio bíblico de la congregación', {'fields': ('conductor_estudio', 'tiempo_estudio', 'resetear_estudio')}),
    )

    @admin.display(description='')
    def resetear_estudio(self, obj):
        # The study is the last part: its number is the highest part number + 1 (same rule as the API).
        if obj is None or obj.pk is None or obj.tiempo_estudio is None:
            return '-'
        numero = max((p.numero for p in obj.partes.all()), default=0) + 1
        return reset_button(obj.pk, numero)

    class Media:
        js = ('vymc/reset_tiempo.js',)

    # --- Exportar al formato Word "Programa para la reunión de entre semana" ---
    @staticmethod
    def _respuesta_word(semanas, nombre=None):
        semanas = sorted(semanas, key=lambda x: x.fecha_inicio)
        if nombre is None:
            nombre = f'programa_VyMC_{semanas[0].fecha_inicio:%Y-%m-%d}'
            if len(semanas) > 1:
                nombre += f'_a_{semanas[-1].fecha_inicio:%Y-%m-%d}'
        resp = HttpResponse(
            generar_docx(semanas),
            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        resp['Content-Disposition'] = f'attachment; filename="{nombre}.docx"'
        return resp

    @staticmethod
    def _respuesta_csv(semanas, nombre=None):
        semanas = sorted(semanas, key=lambda x: x.fecha_inicio)
        if nombre is None:
            nombre = f'programa_VyMC_{semanas[0].fecha_inicio:%Y-%m-%d}'
            if len(semanas) > 1:
                nombre += f'_a_{semanas[-1].fecha_inicio:%Y-%m-%d}'
        resp = HttpResponse(generar_csv(semanas), content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = f'attachment; filename="{nombre}.csv"'
        return resp

    @admin.action(description='Exportar semanas seleccionadas a CSV (Excel)')
    def exportar_csv(self, request, queryset):
        return self._respuesta_csv(list(queryset))

    @admin.action(description='Exportar semanas seleccionadas a Word')
    def exportar_word(self, request, queryset):
        return self._respuesta_word(list(queryset))

    def get_urls(self):
        return [
            path('exportar-mes/', self.admin_site.admin_view(self.word_mes_view), name='vymc_semanavymc_word_mes'),
            path('<int:pk>/word/', self.admin_site.admin_view(self.word_view), name='vymc_semanavymc_word'),
            path('importar-epub/', self.admin_site.admin_view(self.importar_epub_view), name='vymc_semanavymc_importar_epub'),
            path('exportar-mes-csv/', self.admin_site.admin_view(self.csv_mes_view), name='vymc_semanavymc_csv_mes'),
            path('<int:pk>/csv/', self.admin_site.admin_view(self.csv_view), name='vymc_semanavymc_csv'),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        hoy = date.today()
        extra_context = {
            **(extra_context or {}),
            'word_mes': {
                'url': reverse('admin:vymc_semanavymc_word_mes'),
                'url_csv': reverse('admin:vymc_semanavymc_csv_mes'),
                'url_importar_epub': reverse('admin:vymc_semanavymc_importar_epub'),
                'meses': list(enumerate(MESES, start=1)),
                'anios': range(hoy.year - 1, hoy.year + 3),
                'mes': hoy.month, 'anio': hoy.year,
            },
        }
        return super().changelist_view(request, extra_context)

    def _semanas_del_mes(self, request):
        """Semanas (lunes–domingo) que tocan el mes elegido, como /api/vymc/. None si no hay (ya avisó al usuario)."""
        try:
            mes, anio = int(request.GET['mes']), int(request.GET['anio'])
            primero = date(anio, mes, 1)
        except (KeyError, ValueError):
            messages.error(request, 'Elige un mes y un año válidos.')
            return None
        ultimo = (primero.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        semanas = list(SemanaVyMC.objects.filter(
            fecha_inicio__lte=ultimo, fecha_inicio__gte=primero - timedelta(days=6)))
        if not semanas:
            messages.warning(request, f'No hay semanas de VyMC cargadas para {MESES[mes - 1]} de {anio}.')
            return None
        return semanas, f'programa_VyMC_{anio}-{mes:02d}'

    def word_mes_view(self, request):
        """Un Word con una página por semana que toca el mes."""
        r = self._semanas_del_mes(request)
        if r is None:
            return redirect('admin:vymc_semanavymc_changelist')
        return self._respuesta_word(r[0], nombre=r[1])

    def csv_mes_view(self, request):
        """Un CSV (Excel) con las semanas que tocan el mes."""
        r = self._semanas_del_mes(request)
        if r is None:
            return redirect('admin:vymc_semanavymc_changelist')
        return self._respuesta_csv(r[0], nombre=r[1])

    # --- Importar el programa desde la guía de actividades (EPUB): subir -> vista previa -> confirmar ---------------------
    def importar_epub_view(self, request):
        """Lee el EPUB, muestra qué se crearía/completaría (simulación) y, al confirmar, lo aplica.

        Mismas reglas que /api/vymc/importar/: solo programa (sin personas), crea lo que falta y rellena campos vacíos;
        nunca cambia un título o dato ya cargado (lo que difiere solo se informa). Todo en una transacción.
        """
        if not (self.has_add_permission(request) and self.has_change_permission(request)):
            raise PermissionDenied
        from api.vymc_import import ImportSerializer, Resolver, importar_semanas  # import tardío: api depende de vymc

        lista = reverse('admin:vymc_semanavymc_changelist')
        ctx = {**self.admin_site.each_context(request), 'opts': self.model._meta, 'title': 'Importar programa desde EPUB',
               'lista_url': lista}

        def correr(datos, aplicar):
            ser = ImportSerializer(data={'semanas': datos['semanas']})
            ser.is_valid(raise_exception=True)
            with transaction.atomic():
                resultado = importar_semanas(ser.validated_data['semanas'], Resolver({}, False, False))
                if not aplicar:
                    transaction.set_rollback(True)
            return resultado

        try:
            if request.method == 'POST' and request.POST.get('confirmar'):
                datos = json.loads(request.POST.get('datos', ''))
                resultado = correr(datos, aplicar=True)
                n = lambda a: sum(1 for r in resultado if r['accion'] == a)
                messages.success(request, f'Programa importado: {n("creada")} semanas creadas, {n("completada")} completadas, '
                                          f'{n("sin_cambios")} sin cambios.')
                return redirect(lista)
            if request.method == 'POST' and request.FILES.get('epub'):
                archivo = request.FILES['epub']
                anio = request.POST.get('anio', '').strip()
                datos, avisos = convertir_epub(archivo, int(anio) if anio.isdigit() else None, nombre=archivo.name)
                resultado = correr(datos, aplicar=False)
                por_fecha = {s['fecha_inicio']: s for s in datos['semanas']}
                ctx.update(
                    vista_previa=[{'datos': por_fecha[r['fecha_inicio']], **r} for r in resultado],
                    avisos=avisos, archivo=archivo.name,
                    datos_json=json.dumps(datos, ensure_ascii=False),
                    hay_cambios=any(r['accion'] in ('creada', 'completada') for r in resultado),
                    con_diferencias=sum(1 for r in resultado if r['difiere']))
        except json.JSONDecodeError:
            messages.error(request, 'Los datos de la vista previa no son válidos. Sube el EPUB otra vez.')
        except ValueError as e:  # EPUB que no es la guía, año ilegible, etc. (los errores de validación del API son otra clase)
            messages.error(request, str(e))
        except Exception as e:  # noqa: BLE001 -- ValidationError de DRF u otro fallo al aplicar: no se guardó nada
            detalle = getattr(e, 'detail', None) or str(e)
            messages.error(request, f'No se importó nada: {detalle}')
        return TemplateResponse(request, 'admin/vymc/semanavymc/importar_epub.html', ctx)

    def csv_view(self, request, pk):
        return self._respuesta_csv([self.get_object(request, str(pk))])

    def word_view(self, request, pk):
        return self._respuesta_word([self.get_object(request, str(pk))])

    @admin.display(description='Word')
    def descargar_word(self, obj):
        if obj is None or obj.pk is None:
            return '-'
        return format_html('<a class="button" href="{}">Descargar Word</a>',
                           reverse('admin:vymc_semanavymc_word', args=[obj.pk]))

    @admin.display(description='CSV (Excel)')
    def descargar_csv(self, obj):
        if obj is None or obj.pk is None:
            return '-'
        return format_html('<a class="button" href="{}">Descargar CSV</a>',
                           reverse('admin:vymc_semanavymc_csv', args=[obj.pk]))

    def get_inline_instances(self, request, obj=None):
        # Las partes se editan después de crear la semana, ya con la estructura base.
        return super().get_inline_instances(request, obj) if obj else []

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        semana = form.instance
        if not change and not semana.partes.exists():
            ParteVyMC.objects.bulk_create([
                ParteVyMC(semana=semana, numero=n, seccion=s, titulo=t, minutos=m, asignada=a)
                for n, s, t, m, a in PARTES_BASE
            ])
            messages.info(request, 'Se crearon las partes base. Completa títulos y participantes abajo.')

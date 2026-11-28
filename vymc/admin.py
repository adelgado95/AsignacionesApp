from django.contrib import admin, messages
from datetime import date, timedelta

from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.html import format_html

from .docx_export import generar_docx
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
    readonly_fields = ('resetear_estudio', 'descargar_word')
    actions = ['exportar_word']
    fieldsets = (
        (None, {'fields': ('fecha_inicio', 'lectura_semanal', 'presidente', 'consejero', 'descargar_word')}),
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

    @admin.action(description='Exportar semanas seleccionadas a Word')
    def exportar_word(self, request, queryset):
        return self._respuesta_word(list(queryset))

    def get_urls(self):
        return [
            path('exportar-mes/', self.admin_site.admin_view(self.word_mes_view), name='vymc_semanavymc_word_mes'),
            path('<int:pk>/word/', self.admin_site.admin_view(self.word_view), name='vymc_semanavymc_word'),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        hoy = date.today()
        extra_context = {
            **(extra_context or {}),
            'word_mes': {
                'url': reverse('admin:vymc_semanavymc_word_mes'),
                'meses': list(enumerate(MESES, start=1)),
                'anios': range(hoy.year - 1, hoy.year + 3),
                'mes': hoy.month, 'anio': hoy.year,
            },
        }
        return super().changelist_view(request, extra_context)

    def word_mes_view(self, request):
        """Un Word con una página por semana que toca el mes (lunes–domingo), como /api/vymc/."""
        try:
            mes, anio = int(request.GET['mes']), int(request.GET['anio'])
            primero = date(anio, mes, 1)
        except (KeyError, ValueError):
            messages.error(request, 'Elige un mes y un año válidos.')
            return redirect('admin:vymc_semanavymc_changelist')
        ultimo = (primero.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        semanas = list(SemanaVyMC.objects.filter(
            fecha_inicio__lte=ultimo, fecha_inicio__gte=primero - timedelta(days=6)))
        if not semanas:
            messages.warning(request, f'No hay semanas de VyMC cargadas para {MESES[mes - 1]} de {anio}.')
            return redirect('admin:vymc_semanavymc_changelist')
        return self._respuesta_word(semanas, nombre=f'programa_VyMC_{anio}-{mes:02d}')

    def word_view(self, request, pk):
        return self._respuesta_word([self.get_object(request, str(pk))])

    @admin.display(description='Word')
    def descargar_word(self, obj):
        if obj is None or obj.pk is None:
            return '-'
        return format_html('<a class="button" href="{}">Descargar Word</a>',
                           reverse('admin:vymc_semanavymc_word', args=[obj.pk]))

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

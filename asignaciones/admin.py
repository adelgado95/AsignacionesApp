from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.shortcuts import render, redirect
from django.utils.html import format_html
from django import forms
from .models import Person, AsignationType, Asignation, PERMISO_CHOICES
from .forms import AsignationForm
from . import reporte_asignaciones, reporte_permisos
from vymc.models import MESES

class AsignationAdmin(admin.ModelAdmin):
    list_display = ('person', 'asignation_type', 'asignation_date', 'helper', 'tiempo_display')
    list_filter = ('asignation_date', 'asignation_type')
    search_fields = ('person__name', 'asignation_type__type_name', 'helper__name')  # Added required search_fields
    change_list_template = 'admin/asignaciones/asignation/change_list.html'
#    autocomplete_fields = ('person', 'helper', 'asignation_type')  # Now this won't cause errors

    @admin.display(description='Tiempo', ordering='tiempo')
    def tiempo_display(self, obj):
        return obj.tiempo_display

    def asignation_view(self, request):
        """Custom admin view to list and add asignations by date."""
        date_filter = request.GET.get('date')
        asignations = Asignation.objects.filter(asignation_date=date_filter) if date_filter else Asignation.objects.all()

        if request.method == 'POST':
            form = AsignationForm(request.POST)
            if form.is_valid():
                form.save()
                return redirect(request.path)  # Refresh after saving
        else:
            form = AsignationForm()

        return render(request, 'admin/asignation_list.html', {'asignations': asignations, 'form': form})

    def get_urls(self):
        """Registers the custom admin view."""
        urls = super().get_urls()
        custom_urls = [
            path('asignations/', self.admin_site.admin_view(self.asignation_view), name='asignation-list'),
            path('reporte-asignaciones/', self.admin_site.admin_view(self.reporte_asignaciones),
                 name='asignaciones_asignation_reporte'),
            path('reporte-asignaciones/excel/', self.admin_site.admin_view(self.reporte_asignaciones_excel),
                 name='asignaciones_asignation_reporte_excel'),
        ]
        return custom_urls + urls

    def reporte_asignaciones(self, request):
        """Solo las asignaciones: semana, sección, número, parte, detalle y asignado a; filtro por meses (varios) y año."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        params = reporte_asignaciones.parse_params(request.GET)
        rows = reporte_asignaciones.filas(params)
        context = {
            **self.admin_site.each_context(request),
            'opts': self.opts,
            'title': 'Reporte de asignaciones',
            'rows': rows,
            'meses': [(i + 1, nombre.capitalize(), (i + 1) in params['meses']) for i, nombre in enumerate(MESES)],
            'meses_label': ', '.join(MESES[m - 1].capitalize() for m in params['meses']) or 'Todos',
            'anios': reporte_asignaciones.anios_disponibles(),
            'anio': params['anio'],
            'periodo': reporte_asignaciones.periodo_label(params),
            'semanas': len({r['semana'] for r in rows}),
            'sin_programa': sum(not r['con_programa'] for r in rows),
            'limpiar_url': reverse('admin:asignaciones_asignation_reporte') + '?filtrar=1',
            # El Excel respeta el filtro de la pantalla; sin `filtrar` aplica el mismo mes y año por defecto.
            'excel_url': reverse('admin:asignaciones_asignation_reporte_excel') + '?' + request.GET.urlencode(),
            'changelist_url': reverse('admin:asignaciones_asignation_changelist'),
        }
        return TemplateResponse(request, 'admin/asignaciones/asignation/reporte_asignaciones.html', context)

    def reporte_asignaciones_excel(self, request):
        """El mismo reporte (mismos filtros) como .xlsx."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        params = reporte_asignaciones.parse_params(request.GET)
        rows = reporte_asignaciones.filas(params)
        if not rows:
            messages.warning(request, 'No hay asignaciones con ese filtro: no se generó el Excel.')
            return redirect(reverse('admin:asignaciones_asignation_reporte') + '?' + request.GET.urlencode())
        titulo = f'Reporte de asignaciones: {reporte_asignaciones.periodo_label(params)}'
        return HttpResponse(
            reporte_asignaciones.render_xlsx(rows, titulo),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition': f'attachment; filename="{reporte_asignaciones.nombre_archivo(params)}"'})

    def asignation_link(self, obj):
        return format_html('<a href="{}">Manage Asignations</a>', '/admin/asignations/')
    asignation_link.short_description = "Manage Asignations"

class PersonAdminForm(forms.ModelForm):
    permisos = forms.MultipleChoiceField(
        choices=PERMISO_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Person
        fields = '__all__'


class PersonAdmin(admin.ModelAdmin):
    form = PersonAdminForm
    list_display = ('name', 'rol', 'gender', 'visible', 'user')
    autocomplete_fields = ('user',)
    list_filter = ('rol', 'gender', 'visible')
    search_fields = ('name', 'user__username')
    change_list_template = 'admin/asignaciones/person/change_list.html'

    # --- Reporte de permisos (varones) ----------------------------------------------------------------------
    def get_urls(self):
        base = f'{self.opts.app_label}_{self.opts.model_name}'
        return [
            path('reporte-permisos/', self.admin_site.admin_view(self.reporte_permisos),
                 name=f'{base}_reporte_permisos'),
            path('reporte-permisos/excel/', self.admin_site.admin_view(self.reporte_permisos_excel),
                 name=f'{base}_reporte_permisos_excel'),
            path('reporte-permisos/pdf/', self.admin_site.admin_view(self.reporte_permisos_pdf),
                 name=f'{base}_reporte_permisos_pdf'),
        ] + super().get_urls()

    @staticmethod
    def _estado(request):
        estado = request.GET.get('estado', 'todos')
        return estado if estado in reporte_permisos.ESTADOS else 'todos'

    def reporte_permisos(self, request):
        """Tabla de permisos de los varones, activos e inactivos, con botones para exportar a Excel y PDF."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        estado = self._estado(request)
        rows = reporte_permisos.filas(reporte_permisos.varones(estado))
        base = f'admin:{self.opts.app_label}_{self.opts.model_name}'
        context = {
            **self.admin_site.each_context(request),
            'opts': self.opts,
            'title': 'Reporte de permisos (varones)',
            'rows': rows,
            'permisos': [label for _, label in reporte_permisos.PERMISO_CHOICES],
            'totales': reporte_permisos.totales(rows),
            'activos': sum(r['activo'] for r in rows),
            'inactivos': sum(not r['activo'] for r in rows),
            'estado': estado,
            'estados': reporte_permisos.ESTADOS.items(),
            'excel_url': f"{reverse(base + '_reporte_permisos_excel')}?estado={estado}",
            'pdf_url': f"{reverse(base + '_reporte_permisos_pdf')}?estado={estado}",
            'changelist_url': reverse(base + '_changelist'),
        }
        return TemplateResponse(request, 'admin/asignaciones/person/reporte_permisos.html', context)

    def reporte_permisos_excel(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        estado = self._estado(request)
        rows = reporte_permisos.filas(reporte_permisos.varones(estado))
        titulo = f'Permisos de varones ({reporte_permisos.ESTADOS[estado].lower()})'
        return HttpResponse(
            reporte_permisos.render_xlsx(rows, titulo),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition': f'attachment; filename="{reporte_permisos.nombre_archivo(estado)}"'})

    def reporte_permisos_pdf(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        estado = self._estado(request)
        rows = reporte_permisos.filas(reporte_permisos.varones(estado))
        return HttpResponse(
            reporte_permisos.render_pdf(rows, estado), content_type='application/pdf',
            headers={'Content-Disposition': f'inline; filename="{reporte_permisos.nombre_archivo(estado, "pdf")}"'})


admin.site.register(Person, PersonAdmin)
admin.site.register(AsignationType)
admin.site.register(Asignation, AsignationAdmin)



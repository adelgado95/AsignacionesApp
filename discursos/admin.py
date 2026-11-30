from django.contrib import admin

from .models import DiscursoPublico


@admin.register(DiscursoPublico)
class DiscursoPublicoAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'tipo', 'titulo', 'nombre', 'congregacion', 'contacto', 'cancion')
    list_filter = ('tipo', 'fecha', 'congregacion')
    search_fields = ('titulo', 'nombre', 'congregacion', 'contacto')
    date_hierarchy = 'fecha'

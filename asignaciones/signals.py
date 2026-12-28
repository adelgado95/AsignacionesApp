from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from django.utils.timezone import now
from .models import Asignation, Person

def _dias_desde(queryset):
    ultima = queryset.order_by('-asignation_date').first()
    if ultima and ultima.asignation_date:
        return (now().date() - ultima.asignation_date).days
    return 999  # sin asignaciones


def _actualizar_dias(person):
    """days_from_last_asignation: última vez como asignado. days_from_last_helper: última vez como ayudante."""
    if person is None or not Person.objects.filter(pk=person.pk).exists():
        return  # sin ayudante, o persona borrada en cascada
    person.days_from_last_asignation = _dias_desde(Asignation.objects.filter(person=person))
    person.days_from_last_helper = _dias_desde(Asignation.objects.filter(helper=person))
    person.save(update_fields=['days_from_last_asignation', 'days_from_last_helper'])


@receiver([post_save, post_delete], sender=Asignation)
def update_days_from_last_asignation(sender, instance, **kwargs):
    """Recalcula ambos contadores del asignado y del ayudante de la asignación."""
    _actualizar_dias(instance.person)
    _actualizar_dias(instance.helper)



# --- "Último cambio": cualquier alta/edición/baja de lo que muestra la app actualiza el archivo de timestamp ---
from django.db import transaction  # noqa: E402

from discursos.models import DiscursoPublico  # noqa: E402
from programa_privilegios.models import ProgramaPrivilegio, Sustitucion  # noqa: E402
from vymc.models import ParteVyMC, SemanaVyMC  # noqa: E402

from .changestamp import touch  # noqa: E402


def _bump(sender, **kwargs):
    transaction.on_commit(touch)  # tras confirmar el guardado, para que la app ya vea los datos nuevos


for _model in (ProgramaPrivilegio, SemanaVyMC, ParteVyMC, Asignation, Person, DiscursoPublico, Sustitucion):
    for _signal in (post_save, post_delete):
        _signal.connect(_bump, sender=_model, weak=False, dispatch_uid=f'changestamp-{_signal.__class__.__name__}-{_model.__name__}')

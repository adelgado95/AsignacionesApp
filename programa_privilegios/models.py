from django.core.exceptions import ValidationError
from django.db import models
from django.utils.deconstruct import deconstructible

from asignaciones.models import Person

THURSDAY, SATURDAY = 3, 5
# Reunión de entre semana (la de VyMC): cualquier día de lunes a viernes (jueves por defecto; p. ej. martes en una semana festiva).
# El sábado es la reunión del fin de semana (sin VyMC). El domingo no se admite.
MIDWEEK_WEEKDAYS = (0, 1, 2, 3, 4)
MEETING_WEEKDAYS = MIDWEEK_WEEKDAYS + (SATURDAY,)
DIAS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']

# Cada privilegio -> permiso que debe tener la persona (ver Person.permisos).
PRIVILEGE_PERMISSION = {
    'oracion_inicio': 'oracion',
    'oracion_final': 'oracion',
    'entrada': 'entrada_y_auditorio',
    'auditorio': 'entrada_y_auditorio',
    'microfono1': 'acomodador',
    'microfono2': 'acomodador',
    'plataforma': 'acomodador',
    'audio': 'audio',
    'presidente': 'presidente',
    # Entre semana se lee el estudio de la congregación (Lectura Libro); el sábado, La Atalaya.
    'lector': ('lectura_libro', 'lectura_atalaya'),
}
# Solo estos roles pueden presidir; el resto de privilegios admite cualquier rol.
PRESIDENT_ROLES = ('siervo_ministerial', 'anciano')


def required_permissions(field, fecha=None):
    """Permisos que sirven para `field` (basta uno). El lector depende del día."""
    permiso = PRIVILEGE_PERMISSION[field]
    perms = {permiso} if isinstance(permiso, str) else set(permiso)
    if field == 'lector' and fecha is not None:
        perms = {'lectura_atalaya'} if fecha.weekday() == SATURDAY else {'lectura_libro'}
    return perms


def eligible_ids(field, fecha=None):
    """IDs de las personas que pueden ocupar el privilegio `field`.

    Hombres visibles con el permiso correspondiente; para presidente, además
    siervo ministerial o anciano. Se filtra en Python porque SQLite no soporta
    `contains` sobre JSONField.
    """
    perms = required_permissions(field, fecha)
    qs = Person.objects.filter(gender='M', visible=True)
    if field == 'presidente':
        qs = qs.filter(rol__in=PRESIDENT_ROLES)
    return [p.pk for p in qs if perms & set(p.permisos or [])]


@deconstructible
class EligibleFor:
    """limit_choices_to serializable para las migraciones."""

    def __init__(self, field):
        self.field = field

    def __call__(self):
        return {'pk__in': eligible_ids(self.field)}

    def __eq__(self, other):
        return isinstance(other, EligibleFor) and other.field == self.field


def _privilege(field, related):
    return models.ForeignKey(
        Person,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=related,
        limit_choices_to=EligibleFor(field),
    )


def _asistio(label):
    # None = pendiente, True = asistió, False = no asistió.
    return models.BooleanField(
        f'Asistió ({label})', null=True, blank=True, default=None,
        help_text='Vacío = pendiente. La app lo marca una sola vez; aquí se puede corregir.')


def puede_marcar_asistencia(user):
    """Ancianos y siervos ministeriales (según la Person vinculada al usuario) marcan la asistencia.

    Un superusuario siempre puede, tenga o no una Person vinculada.
    """
    if getattr(user, 'is_superuser', False):
        return True
    person = getattr(user, 'person', None)
    return bool(person and person.rol in PRESIDENT_ROLES)


class ProgramaPrivilegio(models.Model):
    fecha = models.DateField(unique=True, help_text='Lunes a viernes (reunión de entre semana) o sábado')
    oracion_inicio = _privilege('oracion_inicio', '+')
    oracion_final = _privilege('oracion_final', '+')
    entrada = _privilege('entrada', '+')
    auditorio = _privilege('auditorio', '+')
    microfono1 = _privilege('microfono1', '+')
    microfono2 = _privilege('microfono2', '+')
    plataforma = _privilege('plataforma', '+')
    audio = _privilege('audio', '+')
    presidente = _privilege('presidente', '+')
    lector = _privilege('lector', '+')

    # Si la persona cumplió su privilegio: un booleano nulo por privilegio, `<privilegio>_asistio`.
    oracion_inicio_asistio = _asistio('oración inicial')
    oracion_final_asistio = _asistio('oración final')
    entrada_asistio = _asistio('entrada')
    auditorio_asistio = _asistio('auditorio')
    microfono1_asistio = _asistio('micrófono 1')
    microfono2_asistio = _asistio('micrófono 2')
    plataforma_asistio = _asistio('plataforma')
    audio_asistio = _asistio('audio')
    presidente_asistio = _asistio('presidente')
    lector_asistio = _asistio('lector')

    class Meta:
        ordering = ['-fecha']
        verbose_name = 'Programa de privilegios'
        verbose_name_plural = 'Programas de privilegios'

    def __str__(self):
        return f"Privilegios {self.fecha:%d/%m/%Y} ({self.get_dia()})"

    def get_dia(self):
        return DIAS[self.fecha.weekday()]

    def clean(self):
        errors = {}
        if self.fecha and self.fecha.weekday() not in MEETING_WEEKDAYS:
            errors['fecha'] = 'La fecha debe ser de lunes a viernes (entre semana) o sábado.'
        for field in PRIVILEGE_PERMISSION:
            person_id = getattr(self, f'{field}_id')
            if person_id and person_id not in eligible_ids(field, self.fecha):
                errors[field] = 'Esta persona no cumple los requisitos para este privilegio.'
        if errors:
            raise ValidationError(errors)


class Sustitucion(models.Model):
    """Quién hizo un privilegio cuando la persona asignada no asistió (`<privilegio>_asistio` = False)."""
    programa = models.ForeignKey(ProgramaPrivilegio, on_delete=models.CASCADE, related_name='sustituciones')
    privilegio = models.CharField(max_length=20, choices=[(f, f.replace('_', ' ').capitalize()) for f in PRIVILEGE_PERMISSION])
    persona = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='+', verbose_name='sustituto')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['programa', 'privilegio'], name='sustitucion_unica_por_privilegio')]
        verbose_name = 'Sustitución'
        verbose_name_plural = 'Sustituciones'

    def __str__(self):
        return f'{self.get_privilegio_display()}: {self.persona}'

    def clean(self):
        if not (self.persona_id and self.privilegio and self.programa_id):
            return
        if self.persona_id == getattr(self.programa, f'{self.privilegio}_id'):
            raise ValidationError({'persona': 'El sustituto no puede ser la persona asignada.'})
        if self.persona_id not in eligible_ids(self.privilegio, self.programa.fecha):
            raise ValidationError({'persona': 'Esta persona no cumple los requisitos para este privilegio.'})

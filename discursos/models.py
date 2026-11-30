from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class DiscursoPublico(models.Model):
    ENTRANTE, SALIENTE = 'entrante', 'saliente'
    TIPOS = [
        (ENTRANTE, 'Entrante (orador visitante que viene a esta congregación)'),
        (SALIENTE, 'Saliente (orador nuestro que va a otra congregación)'),
    ]

    tipo = models.CharField(
        'Tipo', max_length=10, choices=TIPOS, default=ENTRANTE,
        help_text='Entrante: viene un orador de otra congregación. Saliente: un orador nuestro va a dar el discurso a otra congregación.')
    titulo = models.CharField('Título', max_length=255, blank=True, default='', help_text='Título del discurso')
    nombre = models.CharField('Nombre', max_length=150, help_text='Entrante: el orador que nos visita. Saliente: nuestro orador.')
    congregacion = models.CharField(
        'Congregación', max_length=150,
        help_text='Entrante: congregación de origen del orador. Saliente: congregación a la que va.')
    fecha = models.DateField('Fecha')
    contacto = models.CharField('Contacto', max_length=100, blank=True, help_text='Teléfono u otro dato de contacto (del orador o de la congregación)')
    cancion = models.PositiveSmallIntegerField(
        'Canción número', null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(200)])

    class Meta:
        ordering = ['fecha', 'nombre']
        indexes = [models.Index(fields=['tipo', 'fecha'])]
        verbose_name = 'Discurso público'
        verbose_name_plural = 'Discursos públicos'

    def __str__(self):
        flecha = '→' if self.tipo == self.SALIENTE else '←'
        return f'{self.fecha} {flecha} {self.titulo or "(sin título)"} – {self.nombre} ({self.congregacion})'

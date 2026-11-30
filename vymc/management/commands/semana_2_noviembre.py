import datetime as d
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from vymc.models import ParteVyMC, SemanaVyMC

# Semana del 2 al 8 de noviembre de 2026, tomada de la guía mwb_S_202611.pdf (la primera semana del PDF;
# las demás ya estaban cargadas). Los participantes (presidente, partes 1/2/7, conductor) no salen del PDF.
LUNES = d.date(2026, 11, 2)
SEMANA = dict(lectura_semanal='JEREMÍAS 49, 50', cancion_inicial=1, cancion_intermedia=44, cancion_final=33)
# (numero, seccion, titulo, minutos, asignada)
PARTES = [
    (1, 'tesoros', 'Ayudamos a otros a beneficiarse de la misericordia de Jehová', 10, False),
    (2, 'tesoros', 'Busquemos perlas escondidas.', 10, False),
    (3, 'tesoros', 'Lectura de la Biblia', 4, True),
    (4, 'maestros', 'Empecemos conversaciones. De casa en casa. Enseña una verdad bíblica (lmd lección 1 punto 5)', 3, True),
    (5, 'maestros', 'Hagamos revisitas. De casa en casa. Visitas a alguien para conversar sobre un tema, '
                    'pero la persona quiere hablar de un tema distinto (lmd lección 9 punto 3)', 4, True),
    (6, 'maestros', 'Hagamos discípulos (lff lección 20 punto 4; lmd lección 11 punto 4)', 5, True),
    (7, 'vida', 'Nunca olviden lo que Jehová recuerda', 15, False),
]


class Command(BaseCommand):
    help = (
        'Crea la semana del 2 al 8 de noviembre de 2026 (lectura, canciones y partes 1-7) desde la guía mwb_S_202611. '
        'Si la semana ya existe no la modifica. Usa --dry-run para ver qué haría. '
        'Requiere SQL_FILE para que quede claro qué base se edita.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Muestra los cambios sin guardar nada.')

    def handle(self, *args, **options):
        if not os.environ.get('SQL_FILE'):
            raise CommandError('Define SQL_FILE con la base a editar, p. ej. SQL_FILE=data/prod.sqlite3')
        self.stdout.write(f"Base de datos: {settings.DATABASES['default']['NAME']}")
        if SemanaVyMC.objects.filter(fecha_inicio=LUNES).exists():
            self.stdout.write(self.style.WARNING(f'La semana del {LUNES} ya existe: no se tocó nada.'))
            return
        with transaction.atomic():
            semana = SemanaVyMC.objects.create(fecha_inicio=LUNES, **SEMANA)
            for numero, seccion, titulo, minutos, asignada in PARTES:
                ParteVyMC.objects.create(semana=semana, numero=numero, seccion=seccion, titulo=titulo,
                                         minutos=minutos, asignada=asignada)
                self.stdout.write(f'  {numero}. {titulo} ({minutos} mins.){" [de Asignaciones]" if asignada else ""}')
            self.stdout.write(f'{semana.semana}: {SEMANA["lectura_semanal"]}, canciones '
                              f'{SEMANA["cancion_inicial"]}/{SEMANA["cancion_intermedia"]}/{SEMANA["cancion_final"]}')
            if options['dry_run']:
                transaction.set_rollback(True)
        if options['dry_run']:
            self.stdout.write(self.style.WARNING('\n--dry-run: no se guardó nada.'))
        else:
            self.stdout.write(self.style.SUCCESS('\nListo: semana creada.'))

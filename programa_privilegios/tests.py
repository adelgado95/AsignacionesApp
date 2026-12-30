import datetime as dt
import io
import zipfile

from django.contrib.auth import get_user_model
from django.test import TestCase

from asignaciones.models import Person

from .models import ProgramaPrivilegio, Sustitucion

URL = '/admin/programa_privilegios/programaprivilegio/reporte-inasistencias/'


class ReporteInasistenciasTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('jefe', password='pw12345!'))
        self.ana = Person.objects.create(name='Ana')      # 2 faltas
        self.beto = Person.objects.create(name='Beto')    # 1 falta, 1 asistió
        self.ciro = Person.objects.create(name='Ciro')    # 1 asistió + 1 pendiente; sustituyó una vez
        self.dani = Person.objects.create(name='Dani')    # solo pendientes: no debe aparecer
        jueves = ProgramaPrivilegio.objects.create(
            fecha=dt.date(2026, 12, 3), audio=self.ana, audio_asistio=False,
            lector=self.beto, lector_asistio=False, presidente=self.ciro, presidente_asistio=True)
        ProgramaPrivilegio.objects.create(
            fecha=dt.date(2026, 12, 10), audio=self.ana, audio_asistio=False,
            lector=self.beto, lector_asistio=True, presidente=self.ciro,
            oracion_inicio=self.dani)
        Sustitucion.objects.create(programa=jueves, privilegio='audio', persona=self.ciro)
        Sustitucion.objects.create(programa=jueves, privilegio='lector', persona=self.dani)

    def test_orden_de_mas_a_menos_faltas_sin_pendientes(self):
        resp = self.client.get(URL)
        self.assertEqual(resp.status_code, 200)
        rows = resp.context['rows']
        self.assertEqual([r['nombre'] for r in rows], ['Ana', 'Beto', 'Ciro'])  # Dani solo tiene pendientes
        ana, beto, ciro = rows
        self.assertEqual((ana['faltas'], ana['total'], ana['porcentaje'], ana['falto_en']), (2, 2, 100, 'Audio ×2'))
        self.assertEqual(ana['ultima_falta'], dt.date(2026, 12, 10))
        self.assertEqual((beto['faltas'], beto['asistio'], beto['total'], beto['porcentaje']), (1, 1, 2, 50))
        # Ciro: su privilegio pendiente no cuenta en el total.
        self.assertEqual((ciro['faltas'], ciro['asistio'], ciro['total'], ciro['sustituyo']), (0, 1, 1, 1))
        self.assertNotIn('pendientes', ciro)

    def test_filtro_por_fechas(self):
        rows = self.client.get(URL, {'desde': '2026-12-05'}).context['rows']
        # Ese día Ciro y Dani estaban pendientes: no aparecen.
        self.assertEqual([(r['nombre'], r['faltas']) for r in rows], [('Ana', 1), ('Beto', 0)])

    def test_exportaciones(self):
        resp = self.client.get(URL + 'excel/', {'hasta': '2026-12-31'})
        self.assertIn('spreadsheetml', resp['Content-Type'])
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            sheet = z.read('xl/worksheets/sheet1.xml').decode()
        self.assertLess(sheet.index('Ana'), sheet.index('Beto'))
        resp = self.client.get(URL + 'pdf/')
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertTrue(resp.content.startswith(b'%PDF'))

    def test_boton_y_acceso(self):
        self.assertContains(self.client.get('/admin/programa_privilegios/programaprivilegio/'), 'Reporte de inasistencias')
        self.client.logout()
        self.assertEqual(self.client.get(URL).status_code, 302)

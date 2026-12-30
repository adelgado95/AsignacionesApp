import io
import zipfile

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Person


class ReportePermisosTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('jefe', password='pw12345!')
        Person.objects.create(name='Ana Activa', gender='F', permisos=['oracion'])
        Person.objects.create(name='Beto Activo', gender='M', rol='anciano', permisos=['oracion', 'audio'])
        Person.objects.create(name='Carlos Inactivo', gender='M', visible=False, permisos=['acomodador'])
        self.client.force_login(self.admin)

    def test_tabla_solo_varones_activos_e_inactivos(self):
        resp = self.client.get('/admin/asignaciones/person/reporte-permisos/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([r['nombre'] for r in resp.context['rows']], ['Beto Activo', 'Carlos Inactivo'])
        self.assertContains(resp, 'Exportar a Excel')
        self.assertNotContains(resp, 'Ana Activa')
        resp = self.client.get('/admin/asignaciones/person/reporte-permisos/?estado=inactivos')
        self.assertEqual([r['nombre'] for r in resp.context['rows']], ['Carlos Inactivo'])

    def test_excel(self):
        resp = self.client.get('/admin/asignaciones/person/reporte-permisos/excel/?estado=todos')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('spreadsheetml', resp['Content-Type'])
        self.assertIn('permisos-varones-', resp['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            self.assertIsNone(z.testzip())
            sheet = z.read('xl/worksheets/sheet1.xml').decode()
        self.assertIn('Beto Activo', sheet)
        self.assertIn('Carlos Inactivo', sheet)
        self.assertNotIn('Ana Activa', sheet)

    def test_pdf(self):
        resp = self.client.get('/admin/asignaciones/person/reporte-permisos/pdf/?estado=activos')
        self.assertEqual((resp.status_code, resp['Content-Type']), (200, 'application/pdf'))
        self.assertTrue(resp.content.startswith(b'%PDF'))
        self.assertIn('permisos-varones-activos-', resp['Content-Disposition'])
        self.assertContains(self.client.get('/admin/asignaciones/person/reporte-permisos/'), 'Exportar PDF')

    def test_requiere_admin(self):
        self.client.logout()
        for fmt in ('excel', 'pdf'):
            resp = self.client.get(f'/admin/asignaciones/person/reporte-permisos/{fmt}/')
            self.assertEqual(resp.status_code, 302)  # al login del admin

    def test_boton_en_la_lista(self):
        resp = self.client.get('/admin/asignaciones/person/')
        self.assertContains(resp, 'Reporte de permisos (varones)')

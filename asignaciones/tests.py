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


import datetime as dt
import json
import os
import tempfile
from unittest import mock

from .models import Asignation, AsignationType


class PaginaClasicaRequiereLoginTests(TestCase):
    def test_sin_login_redirige_al_login(self):
        for url in ('/asignaciones/monthly/', '/asignaciones/dynamic/', '/asignaciones/asignation-matrix/',
                    '/asignaciones/asignations/pdf/', '/asignaciones/asignations/edit/1/',
                    '/asignaciones/asignations/print/1/', '/asignaciones/asignations/print-grid/2026/12/',
                    '/asignaciones/v2/', '/asignaciones/v2/historial/1/'):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, url)
            self.assertIn('/admin/login/', resp['Location'], url)


class AsignacionesV2Tests(TestCase):
    def setUp(self):
        # Los archivos de "mes por defecto" y "fecha por defecto" van a una carpeta temporal, no a los reales.
        self.tmp = tempfile.TemporaryDirectory()
        cfg, fecha = os.path.join(self.tmp.name, 'config.json'), os.path.join(self.tmp.name, 'default_date.txt')
        for patch in (mock.patch('asignaciones.views.CONFIG_PATH', cfg), mock.patch('asignaciones.forms.DEFAULT_DATE_FILE', fecha)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        self.client.force_login(get_user_model().objects.create_superuser('jefe', password='pw12345!'))
        self.lectura = AsignationType.objects.create(type_name='LECTURA DE LA BIBLIA')
        self.revisita = AsignationType.objects.create(type_name='HAGA REVISITAS')
        self.ana = Person.objects.create(name='Ána López', gender='F')
        self.beto = Person.objects.create(name='Beto', gender='M')
        self.ciro = Person.objects.create(name='Ciro', gender='M', visible=False)
        for i, d in enumerate((1, 8, 15, 22)):  # 4 asignaciones de Beto; Ana ayuda en 2
            Asignation.objects.create(person=self.beto, asignation_type=self.revisita, asignation_number=4,
                                      asignation_date=dt.date(2026, 12, d), room=1,
                                      helper=self.ana if i % 2 else None)

    def url(self, **kw):
        return '/asignaciones/v2/?' + '&'.join(f'{k}={v}' for k, v in {'month': 12, 'year': 2026, **kw}.items())

    def test_pagina_lista_agrupada_y_buscador(self):
        resp = self.client.get(self.url())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['resumen']['total'], 4)
        self.assertEqual(len(resp.context['grupos']), 4)
        nombres = [p['nombre'] for p in resp.context['personas']]
        self.assertIn('Ána López', nombres)
        self.assertNotIn('Ciro', nombres)  # inactivo y sin asignaciones en el mes
        beto = next(p for p in resp.context['personas'] if p['nombre'] == 'Beto')
        self.assertEqual(beto['ultima'], '2026-12-22')
        for texto in ('Descargar Programa', 'Imprimir Asignaciones', 'Importar CSV', 'Guardar fecha',
                      'Gen Imagen', 'datos-personas'):
            self.assertContains(resp, texto)
        self.assertTrue(next(t for t in resp.context['tipos'] if t['nombre'] == 'LECTURA DE LA BIBLIA')['solo_varones'])

    def test_historial_tres_ultimas(self):
        h = self.client.get(f'/asignaciones/v2/historial/{self.beto.pk}/').json()
        self.assertEqual([a['fecha'] for a in h['asignaciones']], ['2026-12-22', '2026-12-15', '2026-12-08'])
        self.assertEqual((h['total_asignaciones'], h['ayudas']), (4, []))
        self.assertEqual(h['asignaciones'][0]['otro'], 'Ána López')
        h = self.client.get(f'/asignaciones/v2/historial/{self.ana.pk}/').json()
        self.assertEqual([(a['fecha'], a['otro']) for a in h['ayudas']], [('2026-12-22', 'Beto'), ('2026-12-08', 'Beto')])
        self.assertEqual(h['asignaciones'], [])

    def datos(self, **kw):
        return {'accion': 'crear', 'month': 12, 'year': 2026, 'person': self.ana.pk, 'asignation_type': self.revisita.pk,
                'asignation_number': 5, 'asignation_date': '2026-12-29', 'helper': '', 'room': 2,
                'attended': 'pendiente', 'notes': '', **kw}

    def test_crear_editar_eliminar_y_avisos(self):
        resp = self.client.post('/asignaciones/v2/', self.datos(), follow=True)
        nueva = Asignation.objects.get(person=self.ana)
        self.assertRedirects(resp, self.url())
        # Editar: mismo día y número/sala que otra -> se guarda, con avisos
        resp = self.client.post('/asignaciones/v2/', self.datos(accion='editar', id=nueva.pk, asignation_date='2026-12-22',
                                                               asignation_number=4, room=1), follow=True)
        nueva.refresh_from_db()
        self.assertEqual(nueva.asignation_date, dt.date(2026, 12, 22))
        avisos = [str(m) for m in resp.context['messages']]
        self.assertTrue(any('ya tiene otra asignación' in m for m in avisos), avisos)
        self.assertTrue(any('número 4 en Sala 1' in m for m in avisos), avisos)
        # El ayudante no puede ser la misma persona
        resp = self.client.post('/asignaciones/v2/', self.datos(helper=self.ana.pk))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Asignation.objects.filter(person=self.ana).count(), 1)
        # Eliminar
        self.client.post(f'/asignaciones/v2/eliminar/{nueva.pk}/')
        self.assertFalse(Asignation.objects.filter(pk=nueva.pk).exists())

    def test_mes_y_fecha_por_defecto_compartidos_con_la_clasica(self):
        from .forms import load_default_date_from_file
        from .views import get_default_month_year
        self.client.post('/asignaciones/v2/', {'accion': 'mes_defecto', 'month': 1, 'year': 2027})
        self.assertEqual(get_default_month_year(), (1, 2027))
        resp = self.client.get('/asignaciones/v2/')
        self.assertEqual((resp.context['month'], resp.context['year']), (1, 2027))
        self.client.post('/asignaciones/v2/', {'accion': 'fecha_defecto', 'month': 1, 'year': 2027,
                                               'asignation_date': '2027-01-07'})
        self.assertEqual(load_default_date_from_file(), '2027-01-07')
        self.assertEqual(self.client.get('/asignaciones/v2/').context['default_date'], '2027-01-07')

    def test_importar_csv_vuelve_a_la_v2(self):
        resp = self.client.post('/asignaciones/monthly/importar-csv/', {'volver': 'v2', 'month': 12, 'year': 2026})
        self.assertTrue(resp['Location'].startswith('/asignaciones/v2/'))
        resp = self.client.post('/asignaciones/monthly/importar-csv/', {'month': 12, 'year': 2026})
        self.assertTrue(resp['Location'].startswith('/asignaciones/monthly/'))


class ReporteAsignacionesTests(TestCase):
    """Reporte de asignaciones del admin: semana, sección, número, parte, detalle y asignado a, con filtro de meses y año."""

    URL = '/admin/asignaciones/asignation/reporte-asignaciones/'

    def setUp(self):
        import datetime as dt
        from vymc.models import ParteVyMC, SemanaVyMC
        from .models import Asignation, AsignationType
        self.admin = get_user_model().objects.create_superuser('jefe2', password='pw12345!')
        self.client.force_login(self.admin)
        mk = lambda n, g='F': Person.objects.create(name=n, gender=g)
        nora, raquel, mario, ana = mk('Nora Salinas'), mk('Raquel Obando'), mk('Mario Machado', 'M'), mk('Ana Sola')
        conv = AsignationType.objects.create(type_name='EMPIECE CONVERSACIONES')
        lect = AsignationType.objects.create(type_name='LECTURA DE LA BIBLIA')
        disc = AsignationType.objects.create(type_name='DISCURSO')
        # Semana con programa de VyMC cargado (9–15 de noviembre de 2026)
        semana = SemanaVyMC.objects.create(fecha_inicio=dt.date(2026, 11, 9), lectura_semanal='JEREMÍAS 51, 52')
        ParteVyMC.objects.create(semana=semana, numero=3, seccion='tesoros', titulo='Lectura de la Biblia', minutos=4, asignada=True)
        ParteVyMC.objects.create(semana=semana, numero=4, seccion='maestros', asignada=True, minutos=3,
                                 titulo='Empecemos conversaciones. De casa en casa. Ofrece un curso bíblico (lmd lección 3 punto 3)')
        ParteVyMC.objects.create(semana=semana, numero=6, seccion='maestros', asignada=True, minutos=5,
                                 titulo='¿Qué dirías? Análisis con el auditorio. De casa en casa. ¿Qué texto mostrarías?')
        d12 = dt.date(2026, 11, 12)
        Asignation.objects.create(person=mario, asignation_type=lect, asignation_number=3, asignation_date=d12)
        Asignation.objects.create(person=nora, helper=raquel, asignation_type=conv, asignation_number=4, asignation_date=d12)
        Asignation.objects.create(person=ana, asignation_type=disc, asignation_number=6, asignation_date=d12, room=2)
        # Semana sin programa de VyMC (diciembre) y otras fechas para probar los filtros
        Asignation.objects.create(person=nora, helper=raquel, asignation_type=conv, asignation_number=5,
                                  asignation_date=dt.date(2026, 12, 3), notes='De casa en casa')
        Asignation.objects.create(person=mario, asignation_type=lect, asignation_number=3, asignation_date=dt.date(2027, 1, 7))

    def rows(self, query=''):
        resp = self.client.get(self.URL + query)
        self.assertEqual(resp.status_code, 200)
        return resp.context['rows']

    def test_columnas_con_programa_de_vymc(self):
        r = self.rows('?filtrar=1&mes=11&anio=2026')
        self.assertEqual([x['numero'] for x in r], [3, 4, 6])
        lectura, conversaciones, quedirias = r
        self.assertEqual(lectura['semana'], '9 – 15 de noviembre')
        self.assertEqual((lectura['seccion'], lectura['parte'], lectura['detalle'], lectura['asignado']),
                         ('Tesoros de la Biblia', 'Lectura de la Biblia', '', 'Mario Machado'))
        self.assertEqual((conversaciones['seccion'], conversaciones['parte'], conversaciones['detalle'], conversaciones['asignado']),
                         ('Seamos mejores maestros', 'Empecemos conversaciones',
                          'De casa en casa. Ofrece un curso bíblico (lmd lección 3 punto 3)', 'Nora Salinas / Raquel Obando'))
        self.assertEqual((quedirias['parte'], quedirias['detalle']), ('¿Qué dirías?', 'Análisis con el auditorio. De casa en casa. ¿Qué texto mostrarías?'))
        self.assertTrue(quedirias['sala_auxiliar'] and not conversaciones['sala_auxiliar'])
        self.assertTrue(all(x['con_programa'] for x in r))

    def test_sin_programa_deduce_seccion_y_parte(self):
        (fila,) = self.rows('?filtrar=1&mes=12&anio=2026')
        self.assertEqual((fila['seccion'], fila['parte'], fila['detalle'], fila['con_programa']),
                         ('Seamos mejores maestros', 'Empiece conversaciones', 'De casa en casa', False))
        self.assertEqual(fila['semana'], '30 de noviembre – 6 de diciembre')

    def test_meses_multiples_y_anio(self):
        r = self.rows('?filtrar=1&mes=11&mes=12&anio=2026')
        self.assertEqual(len(r), 4)
        self.assertEqual([x['fecha'].month for x in r], [11, 11, 11, 12])
        self.assertEqual(len(self.rows('?filtrar=1&mes=12&mes=1')), 2)                 # todos los años: dic 2026 y ene 2027
        self.assertEqual(len(self.rows('?filtrar=1&anio=2026')), 4)                    # sin meses = todos los meses del año
        self.assertEqual(len(self.rows('?filtrar=1')), 5)                              # sin filtros
        self.assertEqual(self.rows('?filtrar=1&mes=2&anio=2026'), [])

    def test_sin_parametros_muestra_el_mes_actual(self):
        import datetime as dt
        from django.utils import timezone
        from .models import Asignation, AsignationType
        hoy = timezone.localdate()
        Asignation.objects.create(person=Person.objects.get(name='Ana Sola'), asignation_type=AsignationType.objects.get(type_name='DISCURSO'),
                                  asignation_number=6, asignation_date=hoy)
        r = self.rows()
        self.assertTrue(r and all(x['fecha'].month == hoy.month and x['fecha'].year == hoy.year for x in r))

    def test_nuevo_bloque_al_cambiar_de_semana(self):
        r = self.rows('?filtrar=1&mes=11&mes=12&anio=2026')
        self.assertEqual([x['nuevo_bloque'] for x in r], [False, False, False, True])

    def test_pagina_y_boton(self):
        resp = self.client.get(self.URL + '?filtrar=1&mes=11&anio=2026')
        self.assertContains(resp, 'Nora Salinas / Raquel Obando')
        self.assertContains(resp, 'name="mes"')
        self.assertContains(resp, 'Ana Sola</a> <span class="badge badge-info">sala auxiliar</span>')  # el nombre va enlazado y con la etiqueta de sala
        self.assertContains(resp, '3 asignaciones en 1 semana')
        lista = self.client.get('/admin/asignaciones/asignation/')
        self.assertContains(lista, 'Reporte de asignaciones')

    def test_requiere_admin(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.URL).status_code, 302)

    def test_excel_respeta_el_filtro(self):
        import io, re, zipfile
        resp = self.client.get(self.URL + 'excel/?filtrar=1&mes=11&mes=12&anio=2026')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('spreadsheetml', resp['Content-Type'])
        self.assertIn('asignaciones-2026-11-12.xlsx', resp['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            self.assertIsNone(z.testzip())
            hoja = z.read('xl/worksheets/sheet1.xml').decode()
            z.read('xl/styles.xml'), z.read('xl/workbook.xml')
        textos = re.findall(r'<t[^>]*>([^<]*)</t>', hoja)
        for esperado in ('Semana', 'Asignado a', 'Nora Salinas / Raquel Obando', 'Lectura de la Biblia', 'Empecemos conversaciones',
                         '30 de noviembre – 6 de diciembre', 'Auxiliar', 'Principal'):
            self.assertIn(esperado, textos)
        self.assertEqual(hoja.count('<row '), 2 + 4)            # título, encabezado y 4 asignaciones (nov + dic de 2026)
        self.assertNotIn('2027', ''.join(textos).replace('Reporte', ''))  # enero de 2027 queda fuera
        self.assertIn('numFmtId="14"', zipfile.ZipFile(io.BytesIO(resp.content)).read('xl/styles.xml').decode())

    def test_excel_vacio_avisa_y_vuelve_al_reporte(self):
        resp = self.client.get(self.URL + 'excel/?filtrar=1&mes=2&anio=2026')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('reporte-asignaciones/?filtrar=1', resp['Location'])

    def test_boton_excel_lleva_el_filtro_actual(self):
        resp = self.client.get(self.URL + '?filtrar=1&mes=11&mes=12&anio=2026')
        self.assertContains(resp, 'Exportar a Excel')
        self.assertContains(resp, 'reporte-asignaciones/excel/?filtrar=1&amp;mes=11&amp;mes=12&amp;anio=2026')

    def test_excel_requiere_admin(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.URL + 'excel/').status_code, 302)

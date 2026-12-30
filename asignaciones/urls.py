from django.urls import path, include
from .views import asignation_list, asignation_list_by_month, asignation_edit, asignation_pdf_by_month, s89_pdf_view, s89_pdf_grid_view
from api.serializers import PersonViewSet, AsignationTypeViewSet, AsignationViewSet
from rest_framework.routers import DefaultRouter
from . import views
from . import views_v2

router = DefaultRouter()
router.register(r'persons', PersonViewSet)
router.register(r'asignation-types', AsignationTypeViewSet)
router.register(r'asignations', AsignationViewSet)

urlpatterns = router.urls


urlpatterns = [
    path('dynamic/', asignation_list, name='asignation_list'),
#    path('api/', include(router.urls)),
    path('monthly/', asignation_list_by_month, name='asignation_list_by_month'),
    path('asignations/edit/<int:asignation_id>/', asignation_edit, name='asignation_edit'),
    path('asignations/print/<int:asignation_id>/', s89_pdf_view, name='asignation_print'),
    path('asignations/print-grid/<int:year>/<int:month>/', s89_pdf_grid_view, name='asignation_print_grid'),
    path('asignations/pdf/', asignation_pdf_by_month, name='asignation_pdf_by_month'),
    path('monthly/importar-csv/', views.asignation_import_csv, name='asignation_import_csv'),
    path('asignation-matrix/', views.asignation_matrix_by_day, name='asignation_matrix_by_day'),
    # Versión 2 de "Por mes" (la clásica sigue en monthly/)
    path('v2/', views_v2.asignaciones_v2, name='asignaciones_v2'),
    path('v2/historial/<int:person_id>/', views_v2.historial_v2, name='asignaciones_v2_historial'),
    path('v2/eliminar/<int:asignation_id>/', views_v2.eliminar_v2, name='asignaciones_v2_eliminar'),
]
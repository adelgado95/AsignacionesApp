from django.urls import path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .vymc_import import VyMCImportarView
from .privilegios_import import ProgramaPrivilegiosImportarView
from .views import PersonViewSet, AsignationTypeViewSet, AsignationViewSet, AsignationByMonthViewSet, AsignationEditViewSet, ProgramaPrivilegioViewSet, SemanaVyMCViewSet, DiscursoPublicoViewSet, MisPartesView, UltimoCambioView, CronometrosView

router = DefaultRouter()
router.register(r'persons', PersonViewSet)
router.register(r'asignation-types', AsignationTypeViewSet)
router.register(r'asignations', AsignationViewSet)
router.register(r'asignations-by-month', AsignationByMonthViewSet, basename='asignations-by-month')
router.register(r'programa-privilegios', ProgramaPrivilegioViewSet, basename='programa-privilegios')
router.register(r'discursos-publicos', DiscursoPublicoViewSet, basename='discursos-publicos')
router.register(r'vymc', SemanaVyMCViewSet, basename='vymc')
router.register(r'asignations-edit', AsignationEditViewSet, basename='asignations-edit')

urlpatterns = [
    # Login with a Django username/password -> {access, refresh}
    path('auth/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('programa-privilegios/importar/', ProgramaPrivilegiosImportarView.as_view(), name='privilegios-importar'),  # antes del router
    path('vymc/importar/', VyMCImportarView.as_view(), name='vymc-importar'),  # antes del router: 'importar' no es un pk
    path('mis-partes/', MisPartesView.as_view(), name='mis-partes'),
    path('cronometros/', CronometrosView.as_view(), name='cronometros'),
    path('ultimo-cambio/', UltimoCambioView.as_view(), name='ultimo-cambio'),
    path('auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
] + router.urls

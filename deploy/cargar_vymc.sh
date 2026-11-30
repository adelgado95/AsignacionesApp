#!/usr/bin/env bash
# Carga semanas de VyMC (JSON de la guía de actividades) a un servidor SOLO por API, sin acceso por SSH ni a la base.
#
#   ./deploy/cargar_vymc.sh https://central.admincong.online                 # simulación (dry-run), no guarda nada
#   ./deploy/cargar_vymc.sh https://central.admincong.online --aplicar       # guarda
#   ./deploy/cargar_vymc.sh URL [archivo.json] [--aplicar] [--sobrescribir] [--aceptar-aproximados] [--crear-personas] [--solo-personas]
#
# --solo-personas: NO toca títulos, minutos, canciones ni lectura (ni los vacíos); solo pone personas en lo ya existente.
# PROGRAMA DE PRIVILEGIOS (oraciones, acomodadores, audio, lector): mismo script con --privilegios
#   ./deploy/cargar_vymc.sh https://central.admincong.online deploy/datos/privilegios_dic2026.json --privilegios            # simula
#   ./deploy/cargar_vymc.sh https://central.admincong.online deploy/datos/privilegios_dic2026.json --privilegios --aplicar  # guarda
#   (admite --sobrescribir y --aceptar-aproximados; las personas van por nombre, solo se rellenan privilegios vacíos)
# Mismo script para local y producción (solo cambia la URL):
#   ./deploy/cargar_vymc.sh http://localhost:8000 deploy/datos/programa_dic2026.json
#   ./deploy/cargar_vymc.sh https://central.admincong.online deploy/datos/programa_dic2026.json
# Nombres: se buscan por nombre exacto (sin tildes/mayúsculas). Los parecidos NO se aplican solos: salen en el resumen
# con su sugerencia; corrige con "alias" en el JSON o usa --aceptar-aproximados. --crear-personas crea las que no existan.
#
# Pide usuario y contraseña (la contraseña no se muestra ni queda en el historial ni en la lista de procesos).
# Sin interacción: VYMC_USER y VYMC_PASSWORD en el entorno. El usuario debe ser staff (is_staff).
# Por defecto NO sobrescribe lo ya cargado: solo crea semanas/partes que faltan y rellena campos vacíos; lo que
# difiere del JSON se muestra en "difiere". --sobrescribir cambia título/minutos/canciones/lectura existentes.
# Nunca toca personas, tiempos del cronómetro ni quién participa. Requiere curl y python3.
set -euo pipefail

URL="${1:-}"; shift || true
[[ "$URL" =~ ^https?://[A-Za-z0-9._-]+(:[0-9]+)?$ ]] || {
  echo "Uso: $0 https://servidor [archivo.json] [--aplicar] [--sobrescribir]   (URL sin barra final)" >&2; exit 1; }
ARCHIVO="$(cd "$(dirname "$0")" && pwd)/vymc_mwb_202611.json"
APLICAR=0; SOBRE=0; APROX=0; CREAR=0; SOLO=0; PRIV=0
for a in "$@"; do
  case "$a" in
    --aplicar) APLICAR=1 ;;
    --sobrescribir) SOBRE=1 ;;
    --aceptar-aproximados) APROX=1 ;;
    --crear-personas) CREAR=1 ;;
    --solo-personas) SOLO=1 ;;
    --privilegios) PRIV=1 ;;
    *.json) ARCHIVO="$a" ;;
    *) echo "Argumento desconocido: $a" >&2; exit 1 ;;
  esac
done
[ -f "$ARCHIVO" ] || { echo "No existe $ARCHIVO" >&2; exit 1; }
command -v curl >/dev/null && command -v python3 >/dev/null || { echo "Faltan curl y/o python3." >&2; exit 1; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT; chmod 700 "$TMP"

USUARIO="${VYMC_USER:-}"; PASS="${VYMC_PASSWORD:-}"
[ -n "$USUARIO" ] || read -r -p "Usuario: " USUARIO
[ -n "$PASS" ] || { read -r -s -p "Contraseña: " PASS; echo; }

# Login: el cuerpo viaja por stdin (la contraseña no aparece en la línea de comandos).
TOKEN="$(U="$USUARIO" P="$PASS" python3 -c 'import json,os;print(json.dumps({"username":os.environ["U"],"password":os.environ["P"]}))' \
  | curl -sS --max-time 30 -X POST "$URL/api/auth/token/" -H 'Content-Type: application/json' --data-binary @- \
  | python3 -c 'import json,sys
d=json.load(sys.stdin)
print(d.get("access") or "")')"
unset PASS
[ -n "$TOKEN" ] || { echo "No se pudo iniciar sesión (usuario o contraseña incorrectos)." >&2; exit 1; }
printf 'Authorization: Bearer %s\n' "$TOKEN" > "$TMP/h"; chmod 600 "$TMP/h"; unset TOKEN

# Arma el cuerpo: el JSON del archivo + sobrescribir (y dry_run si no se pidió --aplicar).
python3 - "$ARCHIVO" "$SOBRE" "$APLICAR" "$APROX" "$CREAR" "$SOLO" "$PRIV" > "$TMP/body.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
d["sobrescribir"] = sys.argv[2] == "1"
d["dry_run"] = sys.argv[3] != "1"
d["aceptar_aproximados"] = sys.argv[4] == "1"
d["crear_personas"] = sys.argv[5] == "1"
if sys.argv[7] == "1":  # privilegios: sin crear_personas ni solo_personas
    d.pop("crear_personas"); d["programas"] = d.get("programas", [])
else:
    d["solo_personas"] = sys.argv[6] == "1"
print(json.dumps(d, ensure_ascii=False))
PY

if [ "$APLICAR" = 1 ]; then echo "==> APLICANDO en $URL"; else echo "==> SIMULACIÓN (dry-run) en $URL: no se guarda nada; usa --aplicar para guardar"; fi
if [ "$PRIV" = 1 ]; then ENDPOINT="api/programa-privilegios/importar/"; else ENDPOINT="api/vymc/importar/"; fi
CODE="$(curl -sS --max-time 120 -o "$TMP/out.json" -w '%{http_code}' -X POST "$URL/$ENDPOINT" \
  -H @"$TMP/h" -H 'Content-Type: application/json' --data-binary @"$TMP/body.json")"
python3 -m json.tool --no-ensure-ascii < "$TMP/out.json" 2>/dev/null || cat "$TMP/out.json"
if [ "$CODE" = 200 ]; then python3 - "$TMP/out.json" "$PRIV" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
r, p = d["resumen"], d["personas"]
print("\n===== RESUMEN (%s) =====" % ("SIMULACIÓN" if d["dry_run"] else "APLICADO"))
items = d.get("programas") if sys.argv[2] == "1" else d["semanas"]
clave = "fecha" if sys.argv[2] == "1" else "fecha_inicio"
print(("Fechas" if sys.argv[2] == "1" else "Semanas") + ": %d creadas, %d completadas, %d sin cambios, %d omitidas, %d con diferencias" % (r["creadas"], r["completadas"], r["sin_cambios"], r.get("omitidas", 0), r["con_diferencias"]))
a = r.get("asignaciones", {})
if any(a.values()): print("Asignaciones:", ", ".join("%s %d" % (k, v) for k, v in a.items() if v))
for x in p["aproximadas"]: print("  PARECIDO  «%s» -> %s (%s)" % (x["nombre"], x["sugerencia"], "aplicado" if x["aplicada"] else "NO aplicado: usa alias"))
for x in p["sin_coincidencia"]: print("  SIN COINCIDENCIA  «%s»: %s" % (x["nombre"], x["motivo"]))
for x in p["creadas"]: print("  PERSONA CREADA  %s (%s)" % (x["nombre"], x["genero"]))
for x in p["avisos"]: print("  AVISO  " + x)
for s in items:
    k = s[clave]
    if sys.argv[2] == "1" and s["accion"] == "omitida": print("  FECHA OMITIDA %s (%s)" % (k, s["dia"]))
    for o in s["omitidas"]: print("  OMITIDO %s  %s" % (k, o))
    for w in s["advertencias"]: print("  ADVERTENCIA %s  %s" % (k, w))
    for f in s["difiere"]: print("  DIFIERE %s  %s: tiene «%s», se enviaba «%s»" % (k, f["campo"], f["actual"], f["enviado"]))
PY
fi
case "$CODE" in
  200) ;;
  403) echo "HTTP 403: el usuario no es staff." >&2; exit 1 ;;
  400) echo "HTTP 400: el JSON no es válido (ver detalle arriba); no se guardó nada." >&2; exit 1 ;;
  *) echo "HTTP $CODE" >&2; exit 1 ;;
esac

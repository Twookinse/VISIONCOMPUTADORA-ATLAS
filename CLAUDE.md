# Nex Vision (VISIONCOMPUTADORA-ATLAS) — contexto para Claude

Sistema de visión por computadora para la cocina y el almacén del karaoke **Nex (La Paz)**: 3 cámaras
(`cocina_1`, `cocina_2`, `almacen`) cuentan cuándo se **levantan** y **devuelven** jarras y utensilios,
guardan una foto de evidencia por evento y lo muestran en un panel web. Lo usan los **dueños de Nex**
(no técnicos). El usuario (desarrollador) habla español: responder en español, con lenguaje claro.

## Estado (diciembre 2026)

- Rama de trabajo: **`claude/vigilant-franklin-vov3sh`**. PR abierto hacia `RamaNueva`:
  https://github.com/Twookinse/VISIONCOMPUTADORA-ATLAS/pull/1 (aún no fusionado; `RamaNueva` sigue en v0.6.1).
- Rama **`datos/roboflow-nex`**: dataset de Roboflow (`datasets/nex_roboflow`, YOLOv11, 943 imágenes,
  38 clases, etiquetas en polígonos) y modelo `models/custom/jarras_nex_v2.pt`. **No fusionar** (solo almacén).
- `main` solo tiene el esqueleto inicial y `jarras_nex_v1.pt`.
- El usuario ya **instaló** la app en su PC (`C:\PROYECTOSIA\VISIONCOMPUTADORA-ATLAS`, PowerShell, entorno
  `.venv` creado por el instalador) y la está probando con videos (sin cámaras RTSP todavía).
- Último trabajo: eliminar registros falsos de objetos quietos sin perder levantamientos (ver "Conteo").

## Comandos que se le dan al usuario (Windows / PowerShell)

Actualizar: `git pull` en la carpeta; luego menú Inicio → **Detener Nex Vision** y abrir el ícono
**Nex Vision** (el servidor corre en segundo plano y no toma cambios sin reiniciar).
Tests: `.venv\Scripts\python -m pytest tests -v`. Un comando por bloque de código.

## Arquitectura

| Carpeta | Qué hay |
|---|---|
| `src/events/event_engine.py` | **Motor de eventos** (zona por objeto, elevación, confirmación, cambios de ID). Corazón del conteo. |
| `src/analysis/kitchen.py` | Normaliza clases, descarta duplicados, arma detecciones (base, borde superior, altura) para el motor. |
| `src/detection/tracker.py` | YOLO + ByteTrack (`config/trackers/bytetrack_cocina.yaml`), seguimiento en dos etapas. |
| `src/live/` | Monitoreo en vivo: un monitor por cámara + uno de "demo" (`pool.py`), lector RTSP con reconexión. |
| `src/pipeline/` | Análisis de videos grabados (un solo motor para dashboard, API y `scripts/run_counting.py`). |
| `src/api/main.py` | FastAPI: API, WebSocket, MJPEG, CSV, arranque automático de cámaras, mantenimiento. |
| `dashboard/` | React + Vite. **`dashboard/dist` se sube al repo**: tras cambiar `dashboard/src`, `npm run build` y commitear dist. |
| `app/` | App de escritorio: `servidor.py` (supervisor, logs), `abrir_nex.pyw` (ícono), `detener_nex.pyw`. |
| `instalar/` | Instalador Windows (`instalar.ps1`: solo ASCII, compatible con PowerShell 5.1). |
| `tools/` | **Herramientas de medición** (banco de pruebas, grabar salida del detector, trazar cajas, evaluar/inspeccionar modelos). |
| `training/` | Notebook de Colab (generado por `build_notebook.py`; hay un test que exige que esté al día). |
| `docs/GUIA_INSTALACION.md`, `dashboard/public/guia.html` | Guía de instalación y guía de uso (botón Ayuda). |

## Conteo: reglas y decisiones (con datos)

Un evento = cambio confirmado de ubicación de un objeto seguido (zona ↔ fuera). Reglas actuales del motor:
- **Levantado sobre la mesa**: cuenta si sube la **caja completa** (borde superior e inferior) más de 0,5
  alturas respecto de su reposo (mediana de los últimos segundos). Solo el borde inferior no basta: el detector
  hace saltar ese borde en objetos quietos (era la causa del "Taper LEVANTADO" falso que reportó el usuario).
- Salir/entrar de una zona también exige que la caja se haya desplazado (no solo su base).
- Cambio de ID: solo hereda estado si reaparece a ≤ 1,5 tamaños del objeto (antes 15% de la diagonal: tapers
  vecinos heredaban estado y daban salida+entrada falsas).
- Cajas duplicadas de la misma clase (una ≥ 70% dentro de otra): se queda la de mayor confianza.
- Confirmación: ≥ 3–4 frames **y** ≥ **0,25 s**. Banco: 0,15 s → registros falsos; 0,35 s o más → se pierde la
  mitad de los levantamientos (el detector pierde el objeto en el aire tras ~0,3 s).
- ByteTrack en dos etapas (detecciones 0,10–0,25 solo continúan objetos ya seguidos): 4/8 levantamientos
  vs 3/8 usando solo detecciones fuertes, sin falsos extra.
- Las reproducciones con video se guardan en modo `demo` (y los tramos/análisis cancelados en `prueba`): no
  cuentan en las métricas salvo que se marque "Incluir pruebas con video" en el panel.

**Antes y después de tocar el conteo, medir** (no confiar en tests sintéticos):
1. `python -m pytest tests -v` — incluye `tests/test_detector_real.py`, que reproduce la salida **real** de
   YOLO + ByteTrack grabada (no necesita el modelo). Comprobado que falla con las versiones anteriores.
2. Banco con el modelo real (`tools/banco_pruebas.py`, ver su docstring). Referencia actual (v2, commit 096d6fd):
   **quietas 0 falsos/20, levantamientos 4/8 (1 evento de más), mano 0 falsos/4**.

## Modelo

| | v1 (38 clases) | v2 (21 clases, actual) |
|---|---|---|
| mAP50 val / test (clases fusionadas) | 0,772 / 0,718 | 0,784 / 0,731 |
| Jarra mAP50 val / test | 0,929 / 0,797 | 0,939 / 0,871 |
| Jarras en movimiento detectadas | 73% | 80% |

- Clases fusionadas con `config/class_mapping.json` (Jarra1..5 eran jarras **específicas**, Persona1..6 personas).
- Dataset: 251 fotos originales ×5 aumentos; **"Resize 512x512 Stretch"** (deforma 16:9 → cuadrado; en
  inferencia no se deforma). Proyecto público en Roboflow Universe (posible tema de privacidad, ya avisado).
- Mejor época de v2: 31 de 71 → faltan datos, no épocas.

## Entorno de desarrollo en la nube (sesión Claude)

Tests rápidos sin PyTorch: instalar `fastapi sqlalchemy httpx opencv-python-headless numpy pytest
python-multipart pyyaml websockets` y crear un paquete falso `ultralytics/__init__.py` con
`class YOLO: def __init__(self, *a, **k): self.names = {}`; correr con `PYTHONPATH=<carpeta_stub> pytest tests`.
Para el banco o evaluar modelos: entorno aparte con `ultralytics==8.4.176 lap==0.5.13` (trae torch de PyPI).
Datos: `git fetch origin datos/roboflow-nex`; dataset con
`git archive origin/datos/roboflow-nex datasets | tar -x -C <dir>`; modelo con
`git show origin/datos/roboflow-nex:models/custom/jarras_nex_v2.pt > <dir>/jarras_nex_v2.pt` (bash, no PowerShell).

## Reglas del proyecto

- Nunca subir `config/cameras.json` (claves RTSP), `.env`, `output/`, ni `.pt` a la rama de código.
- Las claves RTSP se muestran siempre enmascaradas (`rtsp://admin:****@...`), también en logs.
- Código y comentarios en español sin tildes; textos para el usuario con tildes.
- Commits en español, uno por tema, con el detalle del problema y la evidencia.

## Próximos pasos sugeridos (por impacto)

1. **El detector pierde objetos levantados** (4 de 8 levantamientos simulados no se cuentan porque el objeto
   desaparece en el aire; tapers de ~21 px). Es el mayor límite. Solución: más imágenes de jarras/tapers **en la
   mano** y siendo trasladados; Roboflow v3 con "Fit (black edges)" en vez de "Stretch"; probar `imgsz=960`.
   Herramienta útil a construir: extraer de videos reales los cuadros donde un objeto seguido se pierde, y
   pre-etiquetarlos con el modelo para que el usuario solo corrija en Roboflow.
2. **Usar a las personas como evidencia**: un objeto que desaparece de su lugar con una persona cerca y vuelve
   más tarde probablemente fue levantado (recuperaría levantamientos perdidos); y un "levantado" sin nadie
   cerca es sospechoso (filtraría falsos). `Persona` ya se detecta pero hoy se ignora.
3. **Validación real**: contar a mano tramos de 1–2 min de videos reales (`run_counting.py --start-seconds
   --max-seconds` + `count_validator.py` con segundos por evento). Necesario para dar números a los dueños.
4. En el local: verificar que las zonas coincidan con las cámaras reales y ajustar `max_fps_por_camara` con
   `scripts/verificar_sistema.py`.
5. Fusionar el PR #1 en `RamaNueva` cuando el usuario lo valide.
6. Panel: permitir ocultar/borrar registros erróneos (los falsos antiguos siguen en la base de datos).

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
- Su `config/cameras.json` (local, no está en git) apuntaba a **v1** hasta el 8/12, luego a v2, y desde el
  9/12 a **v4** (`models/custom/jarras_nex_v4.pt`, entrenado con "Fit 640"; ver "PLAN DE ENTREGA").
- **17/12: el conteo queda CONGELADO** (decisión del usuario: v6, `"clases_contadas": "todas"`, sin más
  experimentos de motor ni de modelo). Lo que se presenta: cada movimiento con hora y foto, comprobable por los
  dueños; los números son aproximados. Trabajo de ese día: mejoras de los REGISTROS del panel (ver "Panel:
  registros") y luego dejarlo listo para instalar en el local.
- Trabajo del 9/12: diagnóstico evento por evento del conteo real (COCINA 1 VIDEO 1, 296–420 s): recall
  0/14 con v2 y v4; 10 de los 14 eventos nunca llegan al motor como detección dentro de una zona (ver
  "Diagnóstico evento por evento"). Luego regla 7 del motor (levantado que se pierde en el aire): 0/14 → 2/14,
  sin falsos nuevos en validación. Antes: `scripts/extraer_perdidos.py` (fotos de objetos que el detector pierde).

## Comandos que se le dan al usuario (Windows / PowerShell)

Actualizar: `git pull` en la carpeta; luego menú Inicio → **Detener Nex Vision** y abrir el ícono
**Nex Vision** (el servidor corre en segundo plano y no toma cambios sin reiniciar).
Tests: `.venv\Scripts\python -m pytest tests -v`. Un comando por bloque de código.

## Arquitectura

| Carpeta | Qué hay |
|---|---|
| `src/events/event_engine.py` | **Motor de eventos** (zona por objeto, elevación, confirmación, cambios de ID). Corazón del conteo. |
| `src/analysis/kitchen.py` | Normaliza clases, descarta duplicados, arma detecciones (base, borde superior, altura) para el motor. |
| `scripts/extraer_manipulacion.py` | Fotos para etiquetar de momentos con movimiento dentro de las zonas (manos trabajando), con las cajas del modelo; excluye tramos de medida. |
| `src/dataset/objetos_perdidos.py` | Encuentra los objetos seguidos que el detector pierde y les da prioridad (lógica pura, la usa `scripts/extraer_perdidos.py`). |
| `src/detection/tracker.py` | YOLO + ByteTrack (`config/trackers/bytetrack_cocina.yaml`), seguimiento en dos etapas. |
| `src/live/` | Monitoreo en vivo: un monitor por cámara + uno de "demo" (`pool.py`), lector RTSP con reconexión. |
| `src/pipeline/` | Análisis de videos grabados (un solo motor para dashboard, API y `scripts/run_counting.py`). |
| `src/api/main.py` | FastAPI: API, WebSocket, MJPEG, CSV, arranque automático de cámaras, mantenimiento. |
| `dashboard/` | React + Vite. **`dashboard/dist` se sube al repo**: tras cambiar `dashboard/src`, `npm run build` y commitear dist. |
| `app/` | App de escritorio: `servidor.py` (supervisor, logs), `abrir_nex.pyw` (ícono), `detener_nex.pyw`. |
| `instalar/` | Instalador Windows (`instalar.ps1`: solo ASCII, compatible con PowerShell 5.1). |
| `tools/` | **Herramientas de medición** (banco de pruebas, grabar salida del detector, reproducir una grabación por el motor sin el modelo, trazar cajas, evaluar/inspeccionar modelos). |
| `training/` | Notebook de Colab (generado por `build_notebook.py`; hay un test que exige que esté al día). |
| `docs/GUIA_INSTALACION.md`, `dashboard/public/guia.html` | Guía de instalación y guía de uso (botón Ayuda). |

## Panel: registros (17/12)

- **"Marcar como error"**: columnas `marcado_error` / `marcado_error_en` en `kitchen_events` (migración automática
  al arrancar). `POST /api/events/{id}/error` con `{"marcado": true|false}`. El registro y su foto no se borran.
  `apply_event_filters(errores=...)`: `"excluir"` por defecto (números, gráfico, totales, CSV y "Eventos en BD"
  de cada cámara no cuentan los marcados), `"incluir"` (la tabla los muestra tachados; `/api/events` usa este
  por defecto y devuelve `marcados_error`), `"solo"` (filtro "Registros: Marcados como error"; el CSV acepta
  `errores=solo` y se llama `..._marcados_error.csv`). Si se vuelve a analizar el mismo video grabado, sus
  registros se reemplazan y las marcas se pierden (en vivo no pasa).
- Tabla para los dueños: Nro, Fecha y hora, Cámara, Objeto, Movimiento ("Levantado"/"Devuelto") y miniatura de
  la foto. El botón "Marcar como error" está SOLO en la ventana de la foto (decisión del usuario: la columna con un
  botón por fila recargaba la tabla; el error se decide mirando la foto); en la tabla el marcado queda tachado con
  la etiqueta "Marcado como error". Para qué sirve (charla con el usuario): el dueño no quiere mirar el metraje;
  descarta con un clic un número raro tras ver la foto, y en las primeras semanas en el local los marcados miden
  cuántos errores da el sistema con las cámaras reales y qué fotos etiquetar. Se quitaron Track, Zona ROI y segundo/cuadro (el usuario: el dueño conoce su cocina y le
  interesan los objetos, no las zonas). El CSV conserva la zona como "Lugar". En vivo la hora es la real (se
  guarda al registrar, ~1 s después del movimiento por la espera de pares).
- Visor de fotos: clic en la miniatura; "← Anterior / Siguiente →" (y flechas del teclado) recorre las fotos de
  la tabla; "Pantalla completa" o clic en la foto; Esc cierra; "Marcar como error" también desde ahí.
  Si no convence la navegación, se vuelve atrás sin tocar lo demás.
- `/` (index.html) y `guia.html` se sirven con `Cache-Control: no-cache`: tras actualizar y reiniciar, la ventana
  del ícono (Chrome/Edge en modo app, perfil propio) seguía mostrando el panel viejo guardado. La primera vez
  después de este cambio hace falta Ctrl+F5 en esa ventana (la copia vieja no traía el encabezado).
- Arreglo de paso: `create_session_factory` ahora usa un candado. Al arrancar con una BD vieja, los pedidos
  simultáneos del panel migraban dos veces y uno fallaba con "duplicate column" (visto probando el panel sobre
  una copia de la BD del usuario; test `test_base_vieja_con_pedidos_simultaneos_al_arrancar`).

## Entrega al local: instalador sin código (17/12)

Decisión del usuario: llevar UN instalador; en la PC del dueño (una PC sencilla, sin datos de procesador/RAM
todavía) no debe quedar el código fuente; los registros empiezan vacíos; sin "Probar con video". No le preocupa
que se copie el modelo (no se cifra). El usuario lo instalará primero en su PC para probarlo.
- `empaquetar/construir.ps1` (ASCII) arma `NexVision_Setup_<versión>.exe` en `D:\VISIONCOMPUTADORA ATLAS`
  (trabajo en `D:\NexVision_construccion`: SIN espacios, el compilador falla con ellos; C: tiene ~13 GB libres).
  Pasos: Nuitka 4.4.4 compila `src/` a un solo `src.cp311-win_amd64.pyd` (MinGW64 descargado por Nuitka); Python
  propio = copia del Python 3.11.9 base sin `site-packages`, con `python311._pth` (`DLLs`, `Lib`,
  `Lib\site-packages`, `..`) y las librerías de requirements.txt (sin pytest) instaladas con `pip --target`
  desde el venv de Nuitka; carpeta limpia (app/, scripts verificar_sistema y draw_zones, config de ejemplo,
  zonas, trackers, modelo v6, dashboard/dist, `.env` con `NEX_PRUEBAS_CON_VIDEO=0` y `YOLO_OFFLINE=1`,
  "Verificar el sistema.bat", "Dibujar zonas.bat"); prueba la carpeta (src es .pyd, PROJECT_ROOT correcto,
  /api/status responde) y llama a Inno Setup 6 (`empaquetar/nexvision.iss`, UTF-8 con BOM, instalado con winget
  por usuario en `%LOCALAPPDATA%\Programs\Inno Setup 6`).
- Problemas encontrados armándolo: (1) con `import site` en el `._pth` el Python del paquete VE las librerías
  personales del usuario (`AppData\Roaming\Python\Python311\site-packages`: IPython, etc.) → sin `import site`;
  (2) `ensurepip` dentro de ese Python se colgó → `pip --target` desde afuera; (3) la caché de Nuitka en la
  carpeta virtualizada de la app de Claude (`AppData\Local\Packages\Claude_...`) hacía que gcc no viera sus
  cabeceras → `NUITKA_CACHE_DIR` en D:; (4) el antivirus hace MUY lenta la extracción de MinGW (12.000 archivos,
  ~45 min) y de torch: si se corta a medias quedan cabeceras faltantes ("windows.h: No such file").
- Recorte: se quitan `torch\include`, `torch\share`, `torch\lib\*.lib` y algunas carpetas de tests (~9.500 archivos
  de cabeceras C++ que solo sirven para compilar). La prueba del paso 5 detecta con el modelo para confirmar que
  torch sigue funcionando. Instalador 1.0.0: 180 MB (carpeta 855 MB). Instalación de prueba sin el recorte: 25 min
  en D: (antivirus). Rearmar el instalador reutilizando compilador y librerías: ~1 h (casi todo copias).
- Prueba de instalación sin administrador: `/CURRENTUSER /VERYSILENT /DIR=D:\NexVision_prueba_inst
  /TASKS="escritorio"` con un instalador armado con `/DNombre="Nex Vision PRUEBA"` (accesos con otro nombre para
  no pisar los de desarrollo; `PrivilegesRequiredOverridesAllowed=commandline`).
- Instalador: `C:\NexVision` (permisos de escritura para usuarios), tareas: ícono en el escritorio, arranque automático, no suspender,
  acceso desde el celular (`app/acceso_remoto.pyw`: contraseña al azar en .env, regla de firewall, deja
  ACCESO_REMOTO.txt). Al actualizar conserva output/, config/cameras.json (enlaces RTSP), config/zones/ y .env
  (`onlyifdoesntexist`); reemplaza entero el Python y src.pyd. Antes de instalar detiene el servidor.
- Versión del local: `NEX_PRUEBAS_CON_VIDEO=0` → panel sin bloque de grabaciones, sin "Probar con video" ni
  filtro "Incluir pruebas con video"; la API responde 403 a subir/contar/reproducir videos.
- `app/empezar_de_cero.pyw` (acceso dentro de C:\NexVision, no en el menú del personal): tras las pruebas del día
  de la instalación, MUEVE base, fotos y respaldos diarios a `output/respaldos/antes_de_empezar_de_cero_<fecha>/`.
- `scripts/draw_zones.py --camara cocina_1`: usa el RTSP guardado y el archivo de zonas de esa cámara.
- Guía nueva `docs/GUIA_INSTALACION.md`: qué pedir antes (foto de la etiqueta del DVR, usuario de SOLO VISTA en
  el grabador para no pedir la clave del dueño, datos de la PC, cable), qué llevar, día de instalación, semanas
  1–2, plan B HDMI + capturadora (no programado). Los enlaces RTSP ya se guardan una sola vez (Guardar RTSP) y
  las cámaras arrancan solas (pregunta del usuario).

## Conteo: reglas y decisiones (con datos)

Un evento = cambio confirmado de ubicación de un objeto seguido (zona ↔ fuera). Reglas actuales del motor:
- **Levantado sobre la mesa**: cuenta si sube la **caja completa** (borde superior e inferior) más de 0,5
  alturas respecto de su reposo (mediana de los últimos segundos). Solo el borde inferior no basta: el detector
  hace saltar ese borde en objetos quietos (era la causa del "Taper LEVANTADO" falso que reportó el usuario).
- Salir/entrar de una zona también exige que la caja se haya desplazado (no solo su base).
- Cambio de ID: solo hereda estado si reaparece a ≤ 1,5 tamaños del objeto (antes 15% de la diagonal: tapers
  vecinos heredaban estado y daban salida+entrada falsas).
- **Levantado que se pierde en el aire (regla 7, 9/12)**: un objeto quieto en una zona (≥ 1 s) que **ya se
  estaba moviendo** al dejar de verse (centro y borde superior corridos > 0,35 alturas de su reposo) y no se ve
  ≥ 2 s, sin ningún objeto detectado en su lugar ni caja ajena que lo tape, cuenta "levantado" a la hora en que
  se dejó de ver; al reaparecer en su lugar y apoyarse, "devuelto". La foto marca "estaba aquí". Un objeto
  levantado que vuelve con otro ID conserva su posición de reposo → la devolución sale a su hora real (antes
  ~2 s tarde). Motivo: el detector no ve las jarras en la mano (ver "Diagnóstico evento por evento").
  **Sin exigir movimiento NO sirve**: en la validación (COCINA 1, 0–290 s, v2) daba 24 eventos falsos por ≤ 1
  real (personas que tapan objetos > 2 s, cuchillo y jarra de licuadora que el detector deja de ver sin que
  nadie los toque, un corte de la señal 36–72 s). Tampoco sirvieron: exigir verse en ≥ 70% de los cuadros
  (redundante con el movimiento) ni recordar 120 s los objetos levantados (solo agregaba una "devolución"
  dudosa de una bolsa). Límite: no cuenta un objeto que se pierde en el mismo instante en que lo agarran.
- Cajas duplicadas de la misma clase (una ≥ 70% dentro de otra): se queda la de mayor confianza.
- **Clases que se registran**: `clases_contadas` en `config/cameras.json` (`DEFAULT_COUNTED_CLASSES` en
  `src/config/cameras.py`). **Desde el 16/12 (v6) se registran TODAS otra vez** (decisión del usuario; plantilla
  `"todas"`); poner `["Jarra", "Jarra Licuadora"]` para volver a solo jarras. Con v6, contar todas suma en
  COCINA 1 + COCINA 2 VIDEO 1: a 8 cuadros/s 1 real (Botella 298,5 = la del conteo manual) y 2 falsos (bolsa
  tomada por Taper 327,6; recipiente naranja como Botella 346,0); a 20 cuadros/s 4 reales (Botella 297,95,
  290,2/292,7 en COCINA 2, recipiente sacado del Congelador 333,8) y 4 falsos (Botella 288,15/290,4 tapada por
  la cabeza de la señora; bolsas como Taper 275,6 y 327,3). Del 13/12 al 16/12 (v5) se registraban solo jarras.
  **Selector del panel (16/12, noche; decisión del usuario para la presentación): se registran TODAS las clases
  (`"todas"`, también en el config local) y el panel tiene "Mostrar: Todos los objetos / Solo jarras"** (filtra
  registros, números, gráfico y CSV con `solo_jarras=true` en `/api/events`, `/api/metrics/hourly` y
  `/api/events/export.csv`; `apply_event_filters(solo_jarras=...)` usa `JAR_ONLY_CLASSES`; por defecto "Todos";
  el navegador recuerda la elección en localStorage `nex_solo_jarras`). Así no se pierde nada y los tapers falsos
  se esquivan con un clic. Antes, durante unas horas: todas MENOS Taper en el config local (respaldo en
  `output/respaldos/cameras.json.sin_taper_16-12`; el anterior a eso en `cameras.json.antes_sin_taper`). Motivo:
  demo en vivo de COCINA 2 VIDEO 1 con v6 (hasta 345 s, revisada a ojo): 10 registros = 5 reales (Botella
  290,2/292,65; Jarra tapa naranja 292,95/299,0; Jarra de vidrio 325,75), 1 probable (Jarra 313,0) y 4 falsos,
  TODOS Taper (275,65 recipiente quieto con gente pasando; 324,05 recipiente que queda a la vista al quitar una
  bolsa; 343,95 puñado de verduras; 344,15 recipiente tapado por la cabeza). Reproduciendo las grabaciones v6
  sin Taper: no aparece ningún evento nuevo; COCINA 1 igual (v6 no da eventos de Taper ahí); COCINA 2 a 8 cuadros/s
  quita 327,6 (falso), a 20 quita 275,6 y 327,3 (falsos) y 333,8 (el único taper real visto: sacado del
  Congelador). El usuario quiere volver a ver todo después: `"clases_contadas": "todas"`.
  Demo en vivo sin Taper, COCINA 2 VIDEO 2 0–578 s (v6, ~9 cuadros/s; video que aportó fotos al entrenamiento,
  sin conteo manual), revisada a ojo: 20 registros = 12 reales (jarras/jarrones 83,25, 127,95/132,3, 168,8 →
  177,25 al mueble del fondo, 299,35 (~2 s tarde), 415,05, 534,1, 574,45/577,2; Jarra Licuadora 255,85; **Caja de
  Cerveza al Congelador 408,8**), 1 probable (231,45), 3 dudosos (par 13,5 lev Mesa de Centro + dev Zona de
  Lavado en el mismo instante, jarra en la mano del señor en el lavadero; 571,7) y 4 falsos (29,7 recipiente en
  las manos; 186,55 jarra con colador que no se mueve; par 201,2/215,7 jarra de licuadora quieta en el mueble del
  fondo con una cabeza delante).
  Demo COCINA 2 VIDEO 3 0–533 s (v6, sin Taper; también aportó fotos al entrenamiento), revisada a ojo: 17
  registros, todos "Jarra"/"Jarra Licuadora" = 7 reales (Jarra Licuadora 181,9; 252,5; 268,75 botella rosada
  devuelta, llamada Jarra; 287,4 vaso de vidrio; par 454,15 = jarrón del mueble del fondo a la mesa, los dos
  registros en el mismo instante; 476,5 jarra de licuadora a su base), 1 probable (256,2), 2 dudosos (205,95,
  266,35) y 7 falsos: **4 con la jarra en la mano mientras la señora sirve encima de la mesa** (493,9 dev, 498,7
  lev, 506,35 dev, 532,4 dev), 67,45 (le sacan la tapa naranja a la jarra, que no se mueve), 113,65 y 265,45
  (jarras quietas). Patrón nuevo: una jarra que se sirve en el aire sobre la zona da "devuelto" sin apoyarse.
  La demo de COCINA 2 VIDEO 1 tras volver a "todas" dio exactamente los mismos 10 registros que antes.
  **"Devuelto solo si queda quieta" (17/12): probado y DESCARTADO (revertido, sin commit de código).** Exigía que
  la caja (centro y borde superior) quedara quieta 0,5–1,5 s (≤ 0,25–0,4 alturas) en la zona antes de contar
  "entrada". Primera versión: a 8 cuadros/s pierde la devolución real 359,2 de COCINA 1 (la jarra reaparece con
  ID nuevo "fuera" y el motor solo la deja entrar mientras se mueve) y por eso también el lev real 451,9; a 20
  pierde la devolución de la jarra naranja 307,0 (al apoyarla el detector la sigue con un 2.º ID que "nace" en la
  mesa). Con el ajuste (si entró moviéndose, esperar a que quede quieta) recupera 308,5 y 353,7 (reales) en
  COCINA 1 a 8, pero en COCINA 2 VIDEO 3 (grabación nueva v6 a 8 cuadros/s) **agrega falsos de servir en la
  mano**: 533,07 Jarra Licuadora "devuelta" mientras la vierten y 271,73 botella rosada en la mano (tiras en
  `output/medicion_v6/regla8_c2v3`). Motivo de fondo: al servir, la jarra se sostiene QUIETA en el aire; la
  quietud no separa servir de apoyar. Además, la grabación a 8 cuadros/s de VIDEO 3 no reproduce los 4 falsos de
  servir de la demo en vivo (da 8 eventos, ninguno en 490–535 s): el seguimiento cambia mucho según qué cuadros
  se analizan, así que esos falsos no se pueden medir de forma repetible. Grabaciones nuevas:
  `COCINA_2_VIDEO_2_8fps_jarras_nex_v6.json.gz` y `COCINA_2_VIDEO_3_8fps_jarras_nex_v6.json.gz`.
  Los demás objetos se siguen igual (el motor los usa), pero sus eventos quedan en `analyzer.uncounted`. Motivo:
  con v5, 8 de los 10 falsos de COCINA 1 (demo 0–490 s) y COCINA 2 VIDEO 1 eran tapers, botellas y bolsas
  (personas encima; verduras tomadas por tapers). Solo jarras: COCINA 1 5/5 correctos (236,65 Jarra Licuadora,
  309,9, 353,6, 452,0, 458,7); COCINA 2 260–400 s: 298,15 lev (dudoso: ya la traía en la mano), 301,05 dev
  (real), 330,6 dev (FALSO: recipiente de vidrio que tapaba el brazo), 373,25 lev (real, "estaba aquí").
  Las herramientas de medición (banco, `reproducir_grabacion.py`, `run_counting.py --contar-todas`) cuentan
  todas las clases para comparar con lo anterior.
- **Pares casi simultáneos (13/12, `KitchenAnalyzer`, `PAIR_WINDOW_S = 1.0`)**: un levantado y un devuelto del
  mismo tipo de objeto, en la misma zona y a ≤ 1,5 tamaños, a menos de 1 s, se anulan los dos (el detector marca
  la jarra quieta con dos cajas, entera y solo tapa, y el seguimiento salta). Cada evento espera 1 s antes de
  registrarse; la foto sigue siendo del cuadro del evento (`take_evidence`); al terminar un video o detener una
  cámara se llama `flush()`. Medido con v5: anula los pares falsos de 297 s (a 20 y 10 cuadros/s; en la demo del
  usuario, 292,15/292,2) y no toca ningún evento real; banco 16:9 igual (4/8, 0 de más) a 30 y a 8 cuadros/s.
  Aprobado "por ahora": quitarlo si no convence (`pair_window_s=None`).
- **Ritmo de análisis**: en vivo, 8 imágenes por segundo por cámara (con 4 el banco cuenta 1/8 levantamientos;
  con 6–7,5, 3–4/8; ver "HALLAZGO CLAVE" abajo). Medir siempre al ritmo en vivo con `--fps-analisis`.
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
   Confirmado de nuevo en diciembre (4/8). Con los mismos videos reescalados a 16:9 (1280×720, como las
   cámaras) da 2/8: el banco cuadrado no subestima al modelo por el formato.
   Con la regla 7 (9/12, reproduciendo cajas grabadas en la PC del usuario; motor anterior → nuevo):
   v2 cuadrado 4/8 (1 de más) → 4/8 (1); v2 16:9 3/8 (1) → 4/8 (1) (en esta PC v2 16:9 daba 3/8, no 2/8);
   v4 cuadrado 0/8 → 1/8; **v4 16:9 4/8 (2) → 5/8 (2)**. Quietas 0/20 y mano 0/4 en todos. El banco
   oficial (`banco_pruebas.py evaluar`, v2 16:9, motor nuevo) da lo mismo que la reproducción, evento por evento.
3. **Tramos reales**: grabar con `tools/grabar_detector.py` (una vez por modelo y tramo) y reproducir con
   `tools/reproducir_grabacion.py` (segundos, sin el modelo; da los mismos eventos que `run_counting.py`) +
   `scripts/count_validator.py`. Grabaciones en `output/grabaciones/` (solo en la PC del usuario): COCINA 1
   VIDEO 1 0–290, 290–425 (tramo del conteo manual) y 420–490 s, con v2 y v4. Validar SIEMPRE en un tramo que
   no se usó para ajustar y revisar a ojo cada evento nuevo (los tramos sin conteo manual no miden recall).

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

### Mejorar el modelo: fotos de los objetos que pierde

`scripts/extraer_perdidos.py` (lógica en `src/dataset/objetos_perdidos.py`) recorre videos reales con YOLO +
ByteTrack y detecta cuándo un objeto seguido ≥ 0,5 s deja de verse. Mientras sigue perdido, guarda fotos a los
0,2 / 0,6 / 1,2 / 2 s. Las pre-etiqueta con una instancia aparte del modelo, con nombres fusionados ("Jarra", no
"Jarra1"), y arma `para_roboflow/` (YOLO + data.yaml), `revisar/` (fotos con marcas), `informe.csv` y `LEEME.txt`.
- **Señal clave, "dejó su lugar"**: compara la imagen donde estaba el objeto antes y después de perderlo
  (1 − correlación de un parche gris de 24×24, robusta a la luz). Parpadeos ≤ 0,003; objetos levantados o tapados
  por una mano ≥ 0,108 (umbral 0,1). El brillo medio NO separa (el ruido de cámara llega a 0,028).
- Prioridad: dejó su lugar +2, se movía (≥ 0,35 alturas en 0,6 s) +2, reapareció en otro lugar +2, persona
  cerca +1, perdido ≥ 0,5 s +1. Un parpadeo (sigue en su lugar) vale 0–1, da 1 sola foto y solo se elige 1 por
  objeto (número estable aunque el tracker cambie el ID).
- Banco con el modelo real (32 escenas): las 8 de levantar y las 4 de mano tienen un episodio "dejó su lugar"
  (prioridad ≥ 2). Las 20 quietas no tienen ninguno (40 parpadeos, prioridad ≤ 1).
- Pesos de prioridad elegidos a mano con el banco: validarlos con lo que el usuario encuentre en videos reales.
- **Primer video real** (COCINA 1 VIDEO 1, primeros 5 min): v1 → 239 perdidos (38 dejaron su lugar, 201
  parpadeos); v2 → 189 (37 dejaron su lugar, 152 parpadeos). v2 parpadea 24% menos pero pierde igual los objetos
  movidos: confirma que faltan fotos de objetos en la mano/movidos, no solo un mejor modelo.
- **Fotos de revisión del usuario (3 ejemplos del video real)**: 1 perfecta (jarra de licuadora en la mano en el
  lavadero, el modelo no la ve); 2 inútiles (el cuerpo de una persona tapa el lugar: el objeto no se ve). El
  usuario además no entendía qué pasaba: los objetos son chicos y el recuadro naranja parecía "sigue detectado".
  Cambios: **tapado por persona** (≥ 70% de la caja dentro de una Persona en la muestra) no cuenta como "dejó su
  lugar" ni suma "persona cerca", da 1 foto salvo que después el lugar quede a la vista y vacío; y la foto de
  revisión trae debajo un **zoom "antes / ahora"** de la zona (caja + 1 tamaño por lado, franja del 40% del alto).
  Banco tras el cambio: los 12 levantar/mano siguen con prioridad ≥ 3; quietas ≤ 1; 9 "tapados" (objetos quietos
  detrás de personas quietas).
  Video real tras el cambio (mismos 5 min, v2): 189 perdidos = 14 dejaron su lugar, 28 tapados por una persona,
  147 parpadeos (antes 37 "dejaron su lugar": ~23 eran personas tapando). 60 fotos → el usuario pasa a Roboflow.
- **Roboflow (8/12)**: el usuario corrigió las 58 fotos (COCINA 1) y generó la **versión 2 del dataset** (1216
  imágenes, 512×512 Stretch; v1 tenía 943). Subió la carpeta dos veces: Roboflow descarta duplicados, no infló
  nada. Las fotos anotadas van directo al Dataset (el lote "2 images" de Auto Label eran 2 sin cajas: no usar
  Auto Label, gasta créditos). El proyecto tiene una clase vacía "." → el notebook fusiona con `--drop-unmapped`.
  Notebook listo para entrenar `jarras_nex_v3` con la misma receta que v2 y compararlos en val/test.
  Decisión: entrenar ya con COCINA 1 para validar el método antes de etiquetar COCINA 2 y ALMACÉN.
- **Resultado jarras_nex_v3 (dataset v2, 9/12)**: NO mejora, se sigue con v2. Colab val mAP50 0,793→0,807,
  test 0,740→0,742 (Jarra test 0,873→0,777, Jarra Licuadora val 0,962→0,840: pocas instancias, ruido); mejor
  época 38/78. Banco 4/8 igual (0 eventos de más vs 1). Video real: dejaron su lugar 14→13, parpadeos
  147→221 (+50%). Las 58 fotos son ~5% del train: poco volumen. Ojo: val/test (52/26 fotos originales) casi no
  tienen objetos en la mano → no miden el objetivo; falta un test de "objetos en la mano".
  Siguiente experimento (sin etiquetar): versión 3 del dataset con **"Fit (black edges)" 640×640** en vez de
  "Stretch 512×512" (el entrenamiento deformaba 16:9 → cuadrado y la inferencia no) → `jarras_nex_v4` (notebook
  listo). Compararlo con el banco **`--16x9`** (cuadros a 1280×720; v2 ahí: quietas 0/20, levantar 2/8, mano 0/4),
  no con el cuadrado estirado.
- **Resultado jarras_nex_v4 (dataset v3 "Fit 640", 9/12): PRIMERA MEJORA REAL.** Colab sobre val/test sin
  deformar (como llegan las cámaras): mAP50-95 val 0,493→0,619, test 0,479→0,578; mAP50 test 0,691→0,715
  (Taper 0,859→0,900, Persona 0,801→0,858, Jarra 0,854→0,814). Ojo: v2 en val estirado daba 0,793 y en val sin
  deformar 0,723 → v2 rinde peor en el formato real. Mejor época 71/111. Banco `--16x9`: levantar 2/8 → **4/8**
  (2 eventos de más: levantar_04 lev a 4,77 s + dev), quietas 0/20, mano 0/4. Video real (5 min): dejaron su
  lugar 14→9, tapados 28→33, parpadeos 147→186. Sesgo: las 58 fotos son de esos mismos 5 min. Pendiente antes de
  adoptarlo: conteo real en un tramo NO etiquetado (min 5–7) con v2 y v4 contra conteo manual del usuario.
- **Conteo real vs manual (COCINA 1 VIDEO 1, 5:00–7:00, 9/12) — EL SISTEMA CASI NO CUENTA:** el usuario vio
  ~13 eventos (lev/dev): 5:02 Jarra lev, 5:08 dev; Jarra Licuadora 5:21/5:27, 5:32/5:37, 5:38/5:40; Jarra
  5:53/5:59; Jarra lev 6:20 y 6:22 (y Botella 4:57/5:00). v2 registró 1 evento (Taper salida 314,8 s: FALSO);
  v4 registró 1 (Jarra entrada 307,9 s: correcto = 5:08). Recall ≈ 0–1/13. Zonas de cocina_1 revisadas sobre una
  foto real: bien ubicadas. Hipótesis: el detector pierde el objeto en la mano; la jarra de licuadora quizá se
  detecta como "Licuadora" (clase ignorada) cuando está en su base. Para diagnosticar: `tools/grabar_detector.py`
  ahora graba un tramo (--desde/--hasta, mismo salto de cuadros que el conteo, TODAS las clases con nombre crudo,
  .json.gz) que el usuario puede compartir. Video de 60 fps → el conteo procesa 1 de cada 3 cuadros.
- **Diagnóstico evento por evento (9/12, grabaciones v2 y v4 de 290–425 s + cuadros del video):** son **14
  eventos** (8 lev + 6 dev), guardados en `tests/ground_truth/conteo_manual.json` (`count_validator.py` ahora
  compara también las devoluciones con las "entradas" e informa aparte los eventos de clases no anotadas).
  Recall real = **0/14 con los dos modelos**: el único acierto de v4 (Jarra entrada 307,9 s) es casualidad — es
  la jarra blanca de al lado, que heredó por cambio de ID el estado "FUERA" de un vaso del fondo y "entró" cuando
  su caja creció. Causas (imágenes en `output/diagnostico_conteo/`, solo en la PC del usuario):
  - **Jarra Licuadora (6 eventos, 321–340)**: ni v2 ni v4 la detectan NUNCA, ni en su base (mueble del fondo,
    x≈960–1020, y≈0–80, cortada por el borde superior; dentro de "Mesa de Electrodomesticos") ni en la mano
    vertiendo por un colador. Tampoco sale como "Licuadora": la hipótesis (b) no aplica. Además el señor la tapa
    con el cuerpo al sacarla y devolverla.
  - **Jarra de tapa naranja (302/308) y jarra blanca (353/359)**: se detectan bien en reposo en la Mesa de Centro
    (conf ~0,75–0,9), pero el detector las pierde al agarrarlas y **no las ve en la mano durante 5–6 s** aunque
    están grandes y a la vista. Con conf 0,03 e imgsz 1280 tampoco: es falta de datos, no umbral ni resolución.
    La blanca llegó a subir 0,6 s antes de perderse, pero la caja completa pasó 0,5 alturas solo en el último
    cuadro. Al volver, el ID nuevo hereda "Mesa de Centro" (o el viejo ya se olvidó: lost_seconds = 6) → nada.
  - **Botella (297/300)**: detectada solo 0,4 s (292 s); luego la tapa la cabeza de la señora hasta que la
    levanta. v2 no la detecta nunca. Su base queda fuera del polígono (franja del fondo de la mesa).
  - **Vasos de vidrio del fondo (380/382)**: detectados a ratos como "Jarra" (IDs de < 1 s), fuera de toda zona.
  - **"Taper salida 314,8 s" (v2)**: es la señora levantando una **bolsa de verduras** de la Mesa de Centro, que
    el modelo llama "Taper" (id30 apoyada → id32 en el aire, hereda bien su estado). El motor hizo lo correcto;
    el error es de CLASE (bolsa ≠ taper). (Corrección: primero se atribuyó a que heredaba el estado del taper
    vecino id11; no es así, id30 estaba más cerca. Un cambio de ID "más estricto" (tamaño parecido, radio según
    el tamaño menor) se probó y se descartó: no quitaba este evento y rompía `quieta_cocina_2`, donde la misma
    jarra se detecta con una caja corta y otra alta.)
  - Pérdidas largas con reaparición en el mismo lugar (IoU ≥ 0,3), v4: las 2 jarras reales (6,3 y 5,3 s) y 2
    tapers/bolsas de la señora (16 y 7,7 s); v2: 1 jarra real y 6 tapers/bolsas. "Dejó su lugar" (1 − correlación
    del parche) da 0,45–0,92 en las jarras reales, pero 0,13–0,69 en los tapers/bolsas manipulados: no separa
    sola. Techo con el modelo actual arreglando solo el motor: **4/14** (las dos jarras de la Mesa de Centro).
  - Línea base oficial (`run_counting.py --start-seconds 290 --max-seconds 130`, salida en `output/linea_base_v2`
    y `_v4`): v2 lev 0/8, dev 0/6 + 1 Taper salida (clase no anotada); v4 lev 0/8, dev 1/6 (la casualidad).
    Reproducir las grabaciones `output/grabaciones/COCINA_1_VIDEO_1_290-425s_*.json.gz` por KitchenAnalyzer da
    exactamente los mismos eventos → sirve para medir cambios del motor en segundos, sin correr el modelo.
- **Arreglos del motor (9/12, aprobados B y C)**:
  - **C (cambio de ID más estricto): descartado.** Su motivo era el Taper de 314,8 s, que resultó ser otra cosa
    (ver la corrección arriba), y rompía `quieta_cocina_2`.
  - **B → regla 7 estricta** (ver "Conteo: reglas"). Tramo manual 296–420 s: v2 lev 0/8 → 1/8, dev 0/6 → 1/6
    (jarra blanca 353/359; queda el Taper/bolsa de 314,75 s); v4 lev 0/8 → 1/8, dev 1/6 → 2/6 (la misma jarra +
    la casualidad de 307,9 s). La jarra naranja (302/308) NO se recupera: se pierde en el mismo instante en que
    la agarran. Validación sin ningún evento nuevo, ni falso ni real: 0–290 s (v2 y v4) y 420–490 s (v2 y v4).
    La primera versión (sin exigir movimiento) recuperaba las 2 jarras (4/14 con v4) pero daba 24 falsos en
    0–290 s: se descartó por eso.
  - Conclusión: el motor ya no puede recuperar más; **10 de los 14 eventos dependen del modelo** (jarra de
    licuadora nunca detectada, jarras invisibles en la mano, botella y vasos del fondo).
- **Resultado jarras_nex_v5 (dataset v4 = v3 + ~200 fotos de manipulación, Fit 640, 12/12): mejora chica, mixta.**
  Colab (vs v4): test mAP50 0,717→0,725, Jarra test 0,814→0,865, Jarra Licuadora 0,495→0,272 (solo 2–5
  instancias en val/test: ruido). extraer_perdidos 5 min: dejaron su lugar 9→11, parpadeos 186→158.
  Banco 16:9 (motor con regla 7): v4 5/8 (2 de más) → **v5 4/8 (0 de más)**, quietas 0/20, mano 0/4.
  Tramo manual 290–420: v5 lev 1/8 (353,6), dev 1/6 (309,9 = la jarra naranja volviendo, real) + 1 par falso
  lev/dev Jarra 297,05/297,3 (0,25 s entre sí); v4 lev 1/8, dev 2/6 (353/359 + la casualidad de 307,9).
  Validación revisada a ojo: 420–490 (nunca usado para entrenar) v5 cuenta **jarra blanca lev 452,0 / dev 458,7
  REAL** (v4: nada); 0–290 v5 cuenta Jarra Licuadora lev 236,65 en el lavadero (REAL, primera vez que se
  detecta; ese tramo sí aportó fotos al entrenamiento) y un par Taper 109,4/113,75 probablemente falso (la cabeza
  del señor tapa el taper, que sigue en su lugar). Total eventos reales contados: v4 2 → v5 5; falsos: v4 1 → v5 4.
  En la mano sigue sin ver la jarra naranja (0/100 cuadros) y ve poco la blanca (13/100, v4 2/100).
  **Decisión (12/12): el sistema usa v5** (`config/cameras.json` local; respaldo en
  `output/respaldos/cameras.json.antes_v5`). La plantilla y `FALLBACK_MODEL` siguen en v4.
- **Regla 8 "lugar vacío" (12/12): probada y DESCARTADA** (rama `claude/lugar-vacio`, commit 275cb28, no
  fusionar). Contaba "levantado" si un objeto quieto deja de verse con una persona al lado y luego su lugar
  queda a la vista y con la imagen cambiada (1 − correlación ≥ 0,1) durante 1 s. Con v5 e imágenes del video:
  tramo manual +3 eventos y 0 aciertos (un balde que sigue en su lugar, una bolsa, un vaso 4 s antes del
  conteo manual); validación +1 falso (vaso rojo que sigue en su lugar). Los objetos que siguen ahí dan 0,10–0,27
  de cambio porque el parche de referencia incluye a la persona que se acerca; con umbral 0,35 no queda nada útil.
  La jarra naranja (302 s) falla por otra causa: al moverse la señora reaparece la jarra blanca vecina y hereda
  su estado (cambio de ID a ≤ 1,5 tamaños) → el motor nunca la da por perdida.
- **Resultado jarras_nex_v5s (mismo dataset v4, modelo base yolo11s, 12/12)**: Colab test mAP50 0,725→0,726,
  Jarra Licuadora test 0,272→0,495 (2 instancias), Persona 0,890→0,853. A 20 cuadros/s (como el análisis de
  videos): banco 16:9 **7/8 sin eventos de más** (v5 4/8); tramo manual 290–420: lev Botella 298,35 (real, primera
  vez) y Jarra 353,3, dev 359,1 (reales) + la casualidad de 307,9 (jarra blanca), 0 falsos; 420–490: solo dev 458,7
  (se le escapa el lev de 452); 0–290: el par Taper 109,7/113,8 (falso, lo tapa la cabeza) y Botella 288,25 (FALSO:
  la tapa la cabeza de la señora; lo dan todos los modelos). Velocidad en la PC del local (Ryzen 5 5500U, CPU,
  imgsz 640): **yolo11n 63 ms por cuadro, yolo11s 218 ms** → con 3 cámaras, v5s no llega a 2 cuadros/s por cámara.
- **HALLAZGO CLAVE (12/12): el monitoreo en vivo analiza 4 cuadros/s por cámara (`DEFAULT_MAX_FPS` en
  `src/api/main.py`) y TODAS las mediciones anteriores se hicieron a 20 (videos) o 30 (banco).** A 4 cuadros/s el
  conteo casi desaparece: banco 16:9 v5 4/8 → **1/8**, v5s 7/8 → **1/8** (a 1,5 cuadros/s 0/8); quietas y mano
  0 falsos. Video real (290–420 + 420–490), v5 por ritmo: 20 cuadros/s 4 reales + 2 falsos; **10 cuadros/s 5
  reales (353,7/359,2, 310,0, 451,8/458,8) + 2 falsos (par 297,4)**; 6,7 cuadros/s 2 reales (+ casualidad 308,25);
  4 cuadros/s 2 reales (353,75/359,75). v5s a 4 cuadros/s: 0 eventos. Causa: el detector ve el objeto subiendo
  solo 0,3–0,7 s antes de perderlo; a 4 cuadros/s eso es 1–2 cuadros (no alcanza ni la elevación ni la regla 7).
  Bajar `min_frames` (1–3) no cambia nada. Herramientas: `grabar_detector.py --fps-analisis N` y
  `banco_pruebas.py evaluar --fps-analisis N`. **Conclusión: para el modo en vivo importa más analizar ~10
  cuadros/s por cámara que un modelo más grande**; v5 (yolo11n) necesita ~2× de velocidad para 3 cámaras a
  10 cuadros/s (30 × 63 ms > 1 s). v5s se descarta para esta PC.
- **Velocidad real y OpenVINO (12/12)**: OpenVINO 2026.5 (instalado en `.venv`, modelo exportado en
  `models/custom/jarras_nex_v5_openvino_model/`, ignorado por git) **no acelera en este Ryzen 5 5500U**: 47 ms
  vs 45 ms de PyTorch con 1 cámara, y con 3 cámaras en paralelo rinde peor (4–6 vs 8–9 cuadros/s). Medido sin
  otras cargas, **PyTorch da 8–9 cuadros/s por cámara con 3 cámaras a la vez** (igual con 2, 3 o 6 hilos de
  torch): el límite de 4 lo pone `verificar_sistema.py` (60% de la capacidad: 0,6 × 22 / 3 ≈ 4), no la PC. (Los
  63 ms medidos antes eran con otra carga.) Banco 16:9 con v5 por ritmo: 4 → 1/8, 6 → 3/8, 7,5 → 4/8, 10 → 3/8,
  30 → 4/8 (0 falsos en todos). Video real a 7,5: 2 reales (353,73/359,33) + casualidad 308,53 + par Taper falso
  109/114; 420–490 nada (a 10 y 20 sí cuenta 452/458). El salto grande está entre 4 y 6 cuadros/s.
  **Decisión (13/12): el modo en vivo analiza 8 cuadros/s por cámara** (`DEFAULT_MAX_FPS = 8` en
  `src/api/main.py`, plantilla `cameras.example.json`). `verificar_sistema.py` ahora mide las cámaras EN
  PARALELO (un modelo por cámara, como en vivo), recomienda hasta 8 sin margen y avisa si la PC da < 6 o si
  el valor configurado es < 6. En la PC del local: 8,7 cuadros/s por cámara con 3 cámaras. Sin verificar con
  cámaras reales (720p a 1000 KB/s, más compresión que los videos 1080p del DVR).
- **Seguidor visual de jarras (13/12): probado y DESCARTADO** (rama `claude/seguidor-jarras`, commit 25b9446, no
  fusionar). Flujo óptico propio (MedianFlow; OpenCV 5 no trae CSRT/KCF) desde la última caja de una jarra quieta
  que el detector pierde con una persona al lado; "levantada" si se aleja > 0,6 alturas 0,25 s con colores
  parecidos (histograma H-S). Solo jarras, v5: COCINA 1 0–490 con colores ≥ 0,5 no recupera la jarra naranja
  (cabeza de la señora en el recuadro; una jarra transparente toma los colores del fondo) y agrega un par falso
  106,7/107,75 (sigue la cabeza del señor); con ≥ 0,2 detecta la naranja (301,35, real) pero se anula con una
  "devolución" de la jarra blanca vecina y deja 106,7 falso. COCINA 2 0–474: sin cambios. Mismo dilema que la
  regla 8: lo que recupera el caso real también se pega a las personas.
  Grabaciones nuevas (v5, 20 cuadros/s): COCINA 1 0–490 continuo, COCINA 2 VIDEO 1 0–474 (y VIDEO 2 y 3 completos).
  En COCINA 2 VIDEO 1 completo, solo jarras: 298,15 lev, 301,05 dev, 325,95 lev, 345,3 dev, 373,25 lev.
- **Segunda ronda de etiquetado, solo jarras (13/12)**: `scripts/extraer_jarras_en_mano.py` (usa las grabaciones del
  detector + el video). "mano": jarra quieta ≥ 1 s que se pierde con una persona al lado y cuyo lugar queda a la
  vista (sin persona delante ≥ 50%) y cambiado (1 − correlación ≥ 0,1); fotos a 0,5/1/1,6/2,4/3,2 s. "licuadora":
  personas en la zona donde el modelo ve "Licuadora". "confusion": "Jarra" que dura < 1 s. Proponer la caja de la
  jarra con flujo óptico se probó y no sirve (sigue a la persona que pasa). Paquete armado:
  `output/para_etiquetar/jarras/20261213-144102` = 139 fotos (100 mano, 27 licuadora, 12 confusiones; COCINA 1 sin
  285–490 s + COCINA 2 videos 1–3). Revisión a ojo de una muestra: ~la mitad de las "mano" muestran de verdad la
  jarra en la mano (COCINA 2 videos 2–3: cocina llena, manos trabajando sobre objetos chicos); por eso el LEEME pide
  marcar TODAS las jarras visibles en cada foto. El usuario etiquetó las 139 (16/12); notebook listo para `jarras_nex_v6` (dataset versión 5, yolo11n). Siguiente: versión 5 del dataset (Fit 640,
  mismos aumentos) → `jarras_nex_v6` con la receta de v5 → medir igual que v5 (banco 16:9 a 30 y 8 cuadros/s, tramo
  manual, validación 0–285 y 420–490, COCINA 2 a ojo).
- **Resultado jarras_nex_v6 (dataset versión 5 = versión 4 + las 139 fotos de jarras, yolo11n, 16/12): ve más
  jarras, con más falsos.** Todo revisado a ojo con tiras de cuadros (`output/medicion_v6/`, solo en la PC del
  usuario); solo jarras (`clases_contadas`). Banco 16:9: a 30 cuadros/s 4/8 sin eventos de más (igual que v5); a 8,
  4/8 con 1 de más (levantar_02 lev sin dev; v5 0 de más). Quietas 0/20, mano 0/4.
  **A 8 cuadros/s (ritmo en vivo)**: COCINA 1 0–490 v5 3 reales (308,5 dev naranja, 353,7/359,3) y 0 falsos →
  v6 5 reales (236,8 Jarra Licuadora, **302,5 lev jarra naranja: primera vez en vivo**, 359,2, 451,9/458,9) + 1
  falso (458,9 "lev" desde Mesa de Electrodomésticos junto a la devolución real: la jarra pasa en alto por esa
  zona) + 1 dudoso (334,7: la caja está en el colador mientras vierten la jarra de licuadora). COCINA 2 VIDEO 1
  0–474 v5 1 (314,9) → v6 299,2 dev real, 314,7 y 326,8 lev probablemente reales (jarra de vidrio vertiendo),
  293,2 dudoso (ya en la mano), 331,9 FALSO (recipiente naranja quieto).
  **A 20 cuadros/s (análisis de videos)**: COCINA 1 v5 5 reales / 0 falsos → v6 7 reales (suma la naranja
  301,9/307,0) + 4 falsos (287,8 la cabeza de la señora pasa delante de la jarra; 297,05 recipiente del mueble del
  fondo; 299,55 la gorra blanca de la señora como "Jarra"; 304,05 "dev" de la jarra blanca quieta) + 1 dudoso
  (334,75 colador). COCINA 2 v6: 299,05 y 373,35 reales, 313,0 probable, 4 falsos en 325–340 s (vaso de vidrio
  quieto, bolsa en la mano, recipiente naranja, bol de vidrio: la cocinera trabaja con recipientes de vidrio que
  v6 llama "Jarra") + 3 dudosos. Los falsos nuevos son cabezas/gorras y recipientes de vidrio confundidos con
  jarras: candidatos a una tanda chica de fotos de "no jarra".
  **Decisión (16/12): el sistema usa v6** (config local, plantilla y `FALLBACK_MODEL`; respaldo en
  `output/respaldos/cameras.json.antes_v6`) y vuelve a contar todas las clases. "Estaba aquí" (regla 7) sigue
  funcionando con v6: lo usan 236,8 (Jarra Licuadora), 451,9 y 373,35 (reales) y 334,7 (dudoso).
- La fusión (`merge_dataset_classes.py`) acepta clases que ya tienen el nombre nuevo (identidad), así un
  export de Roboflow con "Jarra1" y "Jarra" se fusiona bien. `class_mapping.json` no cambió.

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

0. **PLAN DE ENTREGA (decidido 9/12, sin más experimentos)**: (1) el sistema usa **v4** desde el 9/12
   (`modelo_default` en `config/cameras.json` y en la plantilla; respaldo del cameras.json anterior en
   `output/respaldos/cameras.json.antes_v4`); (2) UNA ronda de etiquetado de ~200 fotos de manipulación, armada con
   `scripts/extraer_manipulacion.py` (COCINA 1 sin 285–425 s + COCINA 2 videos 1–3, 50 por video; elige los
   momentos con más movimiento dentro de las zonas y trae las cajas de v4): agregar "Jarra" en la mano y "Jarra
   Licuadora" (base y mano), borrar las bolsas marcadas como "Taper"; (3) dataset nuevo con "Fit (black edges)"
   640 → entrenar `jarras_nex_v5` con la receta de v4; (4) medir UNA vez (banco 16:9 + tramo manual 290–420 s con
   `grabar_detector.py` + `reproducir_grabacion.py` + `count_validator.py`) y quedarse con v5 solo si cuenta más
   sin más falsos. Pendiente de confirmar: (D) si la franja del fondo de la Mesa de Centro es parte de la mesa.
   `jarras_nex_v4.pt` solo está en la PC del usuario (no en la rama de datos) y la guía de instalación aún
   nombra v2.
   Problema conocido aparte: la jarra blanca (307,9 s, v4) "entra" a la zona cuando su caja crece y su base
   cruza el borde del polígono, sin moverse.
1. **El detector pierde objetos levantados** (4 de 8 levantamientos simulados no se cuentan porque el objeto
   desaparece en el aire; tapers de ~21 px). Es el mayor límite. Solución: más imágenes de jarras/tapers **en la
   mano** y siendo trasladados; Roboflow v3 con "Fit (black edges)" en vez de "Stretch"; probar `imgsz=960`.
   La herramienta ya existe (`scripts/extraer_perdidos.py`): falta que el usuario la corra con videos reales,
   corrija en Roboflow, genere v3 y se reentrene; luego comparar con el banco y `tools/evaluar_modelo.py`.
2. **Usar a las personas como evidencia**: un objeto que desaparece de su lugar con una persona cerca y vuelve
   más tarde probablemente fue levantado (recuperaría levantamientos perdidos); y un "levantado" sin nadie
   cerca es sospechoso (filtraría falsos). `Persona` ya se detecta pero hoy se ignora.
3. **Validación real**: contar a mano tramos de 1–2 min de videos reales (`run_counting.py --start-seconds
   --max-seconds` + `count_validator.py` con segundos por evento). Necesario para dar números a los dueños.
4. En el local: verificar que las zonas coincidan con las cámaras reales y ajustar `max_fps_por_camara` con
   `scripts/verificar_sistema.py`.
5. Fusionar el PR #1 en `RamaNueva` cuando el usuario lo valide.
6. ~~Panel: permitir ocultar/borrar registros erróneos~~ Hecho el 17/12 ("Marcar como error").

# VISIONCOMPUTADORA-ATLAS (Nex Vision AI)

Sistema de analisis por vision computacional multi-camara para la cocina y almacen del karaoke Nex (La Paz). Utiliza las 3 camaras del local (`Cocina 1`, `Cocina 2` y `Almacen`) para registrar automaticamente movimientos de jarras, utensilios e insumos y mostrarlos en un panel web en tiempo real.

## Estructura del proyecto

- `config/cameras.example.json` - Plantilla de la configuracion de las 3 camaras. Al arrancar, el servidor crea `config/cameras.json` (ignorado por Git) donde se guardan los enlaces RTSP con la clave del DVR.
- `config/zones/` - Poligonos de zonas ROI por camara (`cocina_1.json`, `cocina_2.json`, `almacen.json`).
- `config/trackers/` - Parametros de ByteTrack ajustados para oclusiones en cocina.
- `models/custom/` - Modelos YOLO11 entrenados con las camaras de Nex (`jarras_nex_v2.pt`, 21 clases; no se suben a Git).
- `src/detection/` - Wrappers de deteccion y tracking (YOLO + ByteTrack).
- `src/events/` - Manejo de zonas ROI y motor de eventos de entrada/salida con histeresis.
- `src/analysis/` - Logica de cocina y normalizacion de clases de Nex.
- `src/config/` - Carga y actualizacion de configuracion multi-camara.
- `src/db/` - Modelos SQLAlchemy y persistencia en SQLite (`output/nex_vision.db`).
- `src/api/` - Backend FastAPI (API REST, WebSocket en vivo y streaming MJPEG).
- `src/pipeline/` - Analisis completo de videos grabados (un solo motor para el Dashboard, `/api/pipeline/*` y `scripts/run_counting.py`) y trabajos en segundo plano con progreso.
- `src/live/` - Monitoreo en vivo de las 3 camaras a la vez: lector RTSP/USB (ultimo frame, reconexion automatica), sesiones de conteo y limite de FPS por camara.
- `app/` - App de escritorio: icono "Nex Vision", servidor en segundo plano con reinicio automatico y logs, ventana de carga.
- `instalar/` - Instalador para Windows (`Instalar_Nex.bat`) y desinstalador.
- `docs/GUIA_INSTALACION.md` - Guia para instalar el sistema en el local. La guia de uso para el personal esta en el panel (boton **Ayuda**).
- `tools/` - Herramientas de medicion: banco de pruebas del conteo con el modelo real, grabar la salida del detector para tests, trazar cajas, evaluar e inspeccionar modelos.
- `training/` - Notebook de Google Colab para reentrenar el modelo (`entrenar_modelo_nex.ipynb`) con las clases fusionadas de `config/class_mapping.json`.
- `dashboard/` - Frontend en React + Vite con selector multi-camara y filtros.
- `scripts/` - Utilidades CLI (`run_counting.py`, `draw_zones.py`, `extract_frames.py`, `count_validator.py`, `verificar_sistema.py`).
- `Iniciar_Nex.bat` - Modo diagnostico: inicia el servidor con la consola visible para ver errores.

## Instalacion en el local de Nex

Ver **[docs/GUIA_INSTALACION.md](docs/GUIA_INSTALACION.md)**. En resumen:

1. Copiar el proyecto a `C:\NexVision` (fuera de OneDrive) y el modelo `jarras_nex_v2.pt` a `models\custom\`.
2. Doble clic en `instalar\Instalar_Nex.bat`: crea el entorno, instala las librerias, el icono **Nex Vision** y el arranque automatico.
3. Abrir **Nex Vision**, guardar el enlace RTSP de cada camara y verificar con `scripts\verificar_sistema.py --probar-camaras`.

## Uso diario

- **El conteo de las 3 camaras empieza solo** al encender la PC (en segundo plano, sin ventanas).
- El icono **Nex Vision** abre el panel en su propia ventana. Cerrar la ventana **no** detiene el conteo.
- **Detener Nex Vision** (menu Inicio) apaga todo, solo para mantenimiento.
- Datos en `output\`: base de datos, fotos de evidencia (se borran solas tras 90 dias), respaldo diario de la base de datos (14 dias) y logs.
- Para desarrollo: `Iniciar_Nex.bat` (modo diagnostico) o `cd dashboard && npm run dev`. Despues de cambiar `dashboard/src`, ejecutar `npm run build` y subir `dashboard/dist`.

## Seguridad

- **Claves RTSP:** se guardan solo en `config/cameras.json`, que no se sube a GitHub. El Dashboard, la API, la base de datos y el video muestran siempre el enlace oculto (`rtsp://admin:****@IP/...`). Para cambiar la clave hay que escribir el enlace completo de nuevo.
- **Acceso desde otros equipos (celular, otra PC):** desde la propia PC del servidor se entra sin contrasena. Para permitir el acceso desde la red del local, copiar `.env.example` como `.env` y definir `NEX_PASSWORD` (el usuario por defecto es `nex`). Si `NEX_PASSWORD` esta vacia, el acceso remoto queda bloqueado.
- **Archivos permitidos:** la API solo carga modelos de `models/`, zonas de `config/zones/`, trackers de `config/trackers/` y videos de `videos/`. La subida de videos acepta solo `.mp4`, `.avi`, `.mov` y `.mkv`, nunca sobrescribe un archivo existente y tiene un limite de tamano (`NEX_MAX_UPLOAD_MB`, 4096 MB por defecto).

## Pruebas

```
python -m pytest tests -v
```

## Reentrenar el modelo

El dataset de Roboflow (`nex-cocina-oficial` v1) tiene 38 clases, muchas de ellas numeradas por objeto o persona (`Jarra1..Jarra5`, `Persona1..Persona6`). `config/class_mapping.json` las fusiona en 21 clases por tipo de objeto, sin volver a etiquetar.

1. Abrir `training/entrenar_modelo_nex.ipynb` en Google Colab (GPU T4) y ejecutar todas las celdas.
2. Copiar el `jarras_nex_v2.pt` descargado a `models/custom/`.
3. En `config/cameras.json`, cambiar `"modelo_default"` a `"models/custom/jarras_nex_v2.pt"`.

Para fusionar un dataset en la PC: `python scripts/merge_dataset_classes.py --src datasets/nex_roboflow --dst datasets/nex_v2`.

### Juntar fotos de los objetos que el modelo pierde

El mayor limite del conteo es que el modelo deja de ver la jarra o el taper cuando esta en la mano o en el aire. `scripts/extraer_perdidos.py` recorre videos reales, encuentra esos momentos y guarda las fotos ya pre-etiquetadas por el modelo, listas para subir a Roboflow y corregir:

```
python scripts/extraer_perdidos.py --source "videos/COCINA 1 VIDEO 1.mp4"
```

Crea `output/para_etiquetar/<fecha-hora>/` con `para_roboflow/` (subir esta carpeta), `revisar/` (las mismas fotos con marcas: en naranja donde se perdio el objeto), `informe.csv` y `LEEME.txt` con los pasos. Prioriza los objetos que dejaron su lugar (levantados o movidos); los que siguen en su lugar y el detector solo "parpadeo" van al final, con una sola foto. Opciones utiles: `--max-imagenes 60` (por video), `--clases Jarra Taper`, `--start-seconds` y `--max-seconds`.

Las etiquetas propuestas usan los nombres generales (`Jarra`, `Persona`...); la fusion de clases acepta tanto esos como los viejos (`Jarra1`, `Persona2`...).

"""
API REST y Servidor Unificado Multi-Camara con FastAPI para Nex Vision AI.

Incluye:
- Gestion centralizada de las 3 camaras de Nex (config/cameras.json):
  cocina_1, cocina_2 y almacen, con soporte para configurar URLs RTSP
  directamente desde el Dashboard al desplegar en el local.
- Endpoints de eventos y metricas por hora filtrables por camara, fecha,
  zona ROI y clase de objeto (/api/events, /api/metrics/hourly).
- Monitoreo en TIEMPO REAL optimizado para camaras 720p RTSP y videos 1080p 60fps
  (/api/live/*) con cambio rapido de camara y streaming MJPEG fluido.
- Analisis de videos grabados con seguimiento de progreso en vivo (/api/pipeline/*).
- Entrega directa del Dashboard React compilado (dashboard/dist/) en http://localhost:8000.
"""

import asyncio
import csv
import io
import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional, List

from fastapi import FastAPI, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.db.database import get_db, get_db_url, create_session_factory, PROJECT_ROOT
from src.db.models import PipelineRun, KitchenEvent, save_report_to_db
from src.db.queries import (
    FilterError,
    SHIFTS,
    apply_event_filters,
    event_hour_expr,
    get_jornada_start_hour,
    jornada_bounds,
    jornada_hour_order,
)
from src.utils.maintenance import DEFAULT_PHOTO_DAYS, MaintenanceThread
from src.utils.video_meta import resolve_video_start
from src.events.zones import load_zones
from src.live.capture import is_live_source
from src.live.pool import DEMO_KEY, CameraMonitorPool
from src.pipeline.jobs import JobBusyError, VideoAnalysisJobs
from src.pipeline.video_analysis import AnalysisRequest
from src.analysis.kitchen import (
    DEFAULT_JAR_CLASSES,
    JAR_ONLY_CLASSES,
)
from src.config.cameras import (
    InvalidRtspUrl,
    get_cameras,
    get_camera_by_id,
    get_default_model,
    load_cameras_config,
    update_camera_rtsp,
    detect_camera_for_source,
    public_camera,
    unmask_source,
)
from src.config.settings import cors_origins, max_upload_bytes, video_tests_enabled
from src.api.auth import AccessControlMiddleware
from src.utils.security import (
    UnsafePathError,
    mask_rtsp_url,
    mask_text,
    sanitize_upload_name,
    unique_destination,
    validate_model_path,
    validate_source,
    validate_tracker_path,
    validate_zones_path,
)

OUTPUT_DIR = PROJECT_ROOT / "output"
SNAPSHOTS_DIR = OUTPUT_DIR / "snapshots"
VIDEOS_DIR = PROJECT_ROOT / "videos"
DASHBOARD_DIST = PROJECT_ROOT / "dashboard" / "dist"


def _resolve_camera_and_zones(camera_id: Optional[str], source: Optional[str], zones_override: Optional[str]):
    """Resuelve camera_id, archivo de zonas y fuente a partir de config/cameras.json."""
    cam_cfg = get_camera_by_id(camera_id) if camera_id else None
    if not cam_cfg and source:
        cam_cfg = detect_camera_for_source(source)
    if not cam_cfg:
        cams = get_cameras()
        cam_cfg = cams[0] if cams else None

    resolved_cam_id = cam_cfg["id"] if cam_cfg else (camera_id or "cocina_1")
    resolved_zones = zones_override or (
        cam_cfg["zones_file"] if cam_cfg else "config/zones/cocina_1.json"
    )
    resolved_source = unmask_source(source)
    if not resolved_source and cam_cfg:
        resolved_source = cam_cfg.get("rtsp_url") or cam_cfg.get("default_video") or "0"
    return resolved_cam_id, resolved_source, resolved_zones


def _validate_inputs(camera_id: Optional[str], source: Optional[str], zones: Optional[str],
                     model: Optional[str], tracker: Optional[str] = None, allow_stream: bool = False):
    """Resuelve la camara y valida que todas las rutas apunten a archivos permitidos.

    Evita que la API lea o cargue archivos fuera de videos/, models/ y config/
    (un .pt arbitrario puede ejecutar codigo al cargarse).

    Returns:
        (camera_id, source, zones, model, tracker) normalizados.
    """
    cam_id, resolved_src, resolved_zones = _resolve_camera_and_zones(camera_id, source, zones)
    try:
        src = validate_source(resolved_src, allow_stream=allow_stream)
        zones_rel = validate_zones_path(resolved_zones)
        model_rel = validate_model_path(model or get_default_model())
        tracker_rel = validate_tracker_path(tracker) if tracker else None
    except UnsafePathError as exc:
        raise HTTPException(status_code=400, detail=mask_text(str(exc), resolved_src))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return cam_id, src, zones_rel, model_rel, tracker_rel


def _analysis_request(req) -> AnalysisRequest:
    """Valida un PipelineRunRequest y lo convierte en AnalysisRequest (HTTP 400/404 si no es valido)."""
    cam_id, source, zones, model, tracker = _validate_inputs(
        req.camera_id, req.source, req.zones, req.model, tracker=req.tracker, allow_stream=False
    )
    start_dt, start_estimated = _parse_video_start_or_400(source, req.video_start)
    return AnalysisRequest(
        camera_id=cam_id,
        source=source,
        zones_file=zones,
        model=model,
        tracker=tracker,
        confidence=req.confidence,
        min_frames=req.min_frames,
        skip_frames=req.skip_frames,
        max_seconds=req.max_seconds,
        start_seconds=req.start_seconds,
        classes=req.classes,
        video_start=start_dt,
        start_estimated=start_estimated,
    )


def _require_video_tests():
    """403 si esta instalacion no tiene pruebas con video (version del local, NEX_PRUEBAS_CON_VIDEO=0)."""
    if not video_tests_enabled():
        raise HTTPException(status_code=403, detail="Las pruebas con video no estan disponibles en esta instalacion.")


def _start_job_or_409(request: AnalysisRequest):
    try:
        return pipeline_job.start(request)
    except JobBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def _parse_video_start_or_400(source: str, video_start: Optional[str]):
    """Resuelve la hora real de inicio del video; 400 si el usuario envio un valor invalido."""
    start_dt, estimated = resolve_video_start(source, video_start)
    if video_start and estimated:
        raise HTTPException(
            status_code=400,
            detail="Fecha/hora de inicio invalida. Usa el formato YYYY-MM-DDTHH:MM",
        )
    return start_dt, estimated


logger = logging.getLogger("nex.api")

# Un monitor por camara (cuentan en paralelo) mas uno para demos con videos grabados
live_monitors = CameraMonitorPool(snapshots_dir=SNAPSHOTS_DIR)
# Imagenes analizadas por segundo y por camara. Con menos de ~6 el conteo pierde la mayoria de los
# levantamientos (el detector ve el objeto subiendo solo 0,3-0,7 s antes de perderlo): banco 16:9 con
# jarras_nex_v5, 4/s -> 1/8, 6/s -> 3/8, 7,5/s -> 4/8. La PC del local (Ryzen 5 5500U, sin tarjeta
# grafica) analiza 8-9/s por camara con 3 camaras a la vez; si no alcanza, cada camara analiza menos
# (siempre la imagen mas reciente: no se atrasa).
DEFAULT_MAX_FPS = 8.0
pipeline_job = VideoAnalysisJobs(snapshots_dir=SNAPSHOTS_DIR, output_dir=OUTPUT_DIR)


def seed_existing_reports_if_empty():
    """Si la base de datos esta vacia, importa los reportes *_conteo.json de output/."""
    session_local = create_session_factory()
    db = session_local()
    try:
        has_runs = db.query(PipelineRun).first() is not None
        if has_runs or not OUTPUT_DIR.exists():
            return
    finally:
        db.close()

    for report_file in sorted(OUTPUT_DIR.glob("*_conteo.json")):
        try:
            with open(report_file, "r", encoding="utf-8") as f:
                report = json.load(f)
            save_report_to_db(report)
        except Exception:
            pass


def max_fps_per_camera():
    """Limite de FPS por camara ("max_fps_por_camara" en config/cameras.json)."""
    try:
        value = float(load_cameras_config().get("max_fps_por_camara", DEFAULT_MAX_FPS))
    except (TypeError, ValueError):
        value = DEFAULT_MAX_FPS
    return value if value > 0 else None


def start_camera(camera_id: str, source: Optional[str] = None, model: Optional[str] = None,
                 zones: Optional[str] = None, confidence: float = 0.25,
                 view_mode: Optional[str] = None, show_zones: Optional[bool] = None):
    """Valida y arranca el monitor de una camara (o la demo si la fuente es un video grabado)."""
    if source and source.strip() and not is_live_source(source.strip()):
        _require_video_tests()
    cam_id, src, zones_rel, model_rel, _ = _validate_inputs(camera_id, source, zones, model, allow_stream=True)
    key = cam_id if is_live_source(src) else DEMO_KEY
    if key == DEMO_KEY:
        _require_video_tests()
    live_monitors.start(
        key, source=src, camera_id=cam_id, model=model_rel, zones=zones_rel, confidence=confidence,
        view_mode=view_mode, show_zones=show_zones,
        max_fps=max_fps_per_camera() if key != DEMO_KEY else None,
    )
    return key


def autostart_cameras():
    """Arranca el conteo de todas las camaras activas que tienen enlace RTSP.

    Se desactiva con "monitoreo_automatico": false en config/cameras.json.
    """
    try:
        if not load_cameras_config().get("monitoreo_automatico", True):
            return []
        cameras = get_cameras()
    except Exception as exc:  # noqa: BLE001 - un config.json invalido no debe impedir abrir el panel
        logger.error("No se pudo leer config/cameras.json para el arranque automatico: %s", exc)
        return []
    started = []
    for cam in cameras:
        if not cam.get("activa", True) or not (cam.get("rtsp_url") or "").strip():
            continue
        try:
            start_camera(cam["id"])
            started.append(cam["id"])
            logger.info("Monitoreo automatico iniciado: %s", cam["id"])
        except Exception as exc:  # noqa: BLE001 - una camara mal configurada no debe frenar a las demas
            detail = getattr(exc, "detail", str(exc))
            logger.error("No se pudo iniciar la camara %s: %s", cam["id"], detail)
    return started


def photo_retention_days():
    """Dias que se conservan las fotos de evidencia ("dias_conservar_fotos"; 0 = siempre)."""
    try:
        return int(load_cameras_config().get("dias_conservar_fotos", DEFAULT_PHOTO_DAYS))
    except (TypeError, ValueError):
        return DEFAULT_PHOTO_DAYS


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_existing_reports_if_empty()
    maintenance = MaintenanceThread(
        SNAPSHOTS_DIR, get_db_url, OUTPUT_DIR / "respaldos", photo_retention_days
    ).start()
    autostart_cameras()
    yield
    maintenance.stop()
    live_monitors.stop_all()
    pipeline_job.cancel()


app = FastAPI(
    title="Nex Vision AI - API y Servidor Multi-Camara",
    description="API REST, Streaming en Tiempo Real (3 camaras de Nex) y Dashboard.",
    version="0.6.0",
    lifespan=lifespan,
)

# CORS solo para el Dashboard en modo desarrollo (Vite en :5173). En produccion el
# Dashboard se sirve desde el mismo origen y no necesita CORS.
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type", "Authorization"],
)
# Se agrega al final para que se ejecute primero: la propia PC entra libre y los
# demas equipos necesitan usuario/contrasena (ver src/api/auth.py).
app.add_middleware(AccessControlMiddleware)


class PipelineRunRequest(BaseModel):
    source: str = "videos/COCINA 1 VIDEO 1.mp4"
    camera_id: Optional[str] = None
    model: Optional[str] = None  # None = "modelo_default" de config/cameras.json
    zones: Optional[str] = None
    tracker: str = "config/trackers/bytetrack_cocina.yaml"
    confidence: float = 0.25
    min_frames: int = 4
    skip_frames: int = 0
    max_seconds: float = 0.0
    start_seconds: float = 0.0
    classes: Optional[List[str]] = None
    video_start: Optional[str] = None  # Hora real de inicio de la grabacion (YYYY-MM-DDTHH:MM)


class LiveStopRequest(BaseModel):
    camera_id: Optional[str] = None  # cocina_1, cocina_2, almacen o "demo" (None = la que se esta viendo)
    todas: bool = False


class LiveStartRequest(BaseModel):
    source: Optional[str] = None
    camera_id: Optional[str] = "cocina_1"
    model: Optional[str] = None  # None = "modelo_default" de config/cameras.json
    zones: Optional[str] = None
    confidence: float = 0.25
    view_mode: Optional[str] = "limpia"
    show_zones: Optional[bool] = True


class LiveDisplayRequest(BaseModel):
    view_mode: Optional[str] = None
    show_zones: Optional[bool] = None


class CameraUpdateRequest(BaseModel):
    rtsp_url: str = ""


@app.get("/api/status")
def api_status():
    return {
        "servicio": "Nex Vision AI - Servidor Multi-Camara",
        "estado": "activo",
        "version": "0.6.0",
        "documentacion_swagger": "/docs",
        "pruebas_con_video": video_tests_enabled(),
        "monitoreo_en_vivo": live_monitors.status_all(),
        "analisis_video": pipeline_job.status(),
    }


@app.get("/api/classes")
def list_classes(db: Session = Depends(get_db)):
    """Devuelve las clases normalizadas de objetos de cocina disponibles para filtrar."""
    db_classes = [r[0] for r in db.query(KitchenEvent.class_name).distinct().all() if r[0]]
    merged = list(dict.fromkeys(DEFAULT_JAR_CLASSES + sorted(db_classes)))
    return {"clases": merged}


@app.get("/api/videos")
def list_available_videos():
    """Lista los archivos de video en videos/ junto con su camara asignada."""
    videos = []
    videos_detail = []
    if video_tests_enabled() and VIDEOS_DIR.exists():
        for ext in ("*.mp4", "*.avi", "*.mov", "*.mkv"):
            for f in sorted(VIDEOS_DIR.glob(ext)):
                rel = f"videos/{f.name}"
                cam = detect_camera_for_source(rel)
                start_dt, start_estimated = resolve_video_start(f.name)
                videos.append(rel)
                videos_detail.append({
                    "inicio_detectado": None if start_estimated else start_dt.isoformat(timespec="minutes"),
                    "path": rel,
                    "name": f.name,
                    "camera_id": cam["id"] if cam else "cocina_1",
                    "zones_file": cam["zones_file"] if cam else "config/zones/cocina_1.json",
                })
    return {"videos": videos, "detalle": videos_detail}


@app.post("/api/videos/upload")
async def upload_video(file: UploadFile = File(...)):
    """Recibe un archivo de video subido por el usuario y lo guarda en videos/.

    Solo acepta extensiones de video, nunca sobrescribe un archivo existente
    (agrega ' (1)', ' (2)'...) y limita el tamano (NEX_MAX_UPLOAD_MB).
    """
    _require_video_tests()
    try:
        safe_name = sanitize_upload_name(file.filename)
    except UnsafePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    dest_path = unique_destination(VIDEOS_DIR, safe_name)
    tmp_path = dest_path.with_name(dest_path.name + ".part")
    limit = max_upload_bytes()
    written = 0
    try:
        with open(tmp_path, "wb") as buffer:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"El video supera el limite de {limit // (1024 * 1024)} MB",
                    )
                buffer.write(chunk)
        tmp_path.replace(dest_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    safe_name = dest_path.name
    rel_path = f"videos/{safe_name}"
    cam = detect_camera_for_source(rel_path)
    return {
        "mensaje": f"Video '{safe_name}' cargado correctamente",
        "video_path": rel_path,
        "camera_id": cam["id"] if cam else "cocina_1",
    }


@app.get("/api/shifts")
def list_shifts():
    """Turnos disponibles y hora de inicio de la jornada (config/cameras.json)."""
    return {
        "jornada_inicio_hora": get_jornada_start_hour(),
        "turnos": {k: {"label": v["label"], "horas": v["hours"]} for k, v in SHIFTS.items()},
    }


@app.get("/api/events")
def list_events(
    camera_id: Optional[str] = Query(None, description="Filtrar por camara: cocina_1, cocina_2, almacen"),
    date: Optional[str] = Query(None, description="Filtrar por JORNADA YYYY-MM-DD (de 08:00 a 07:59 del dia siguiente)"),
    shift: Optional[str] = Query(None, description="Turno: todos, dia, tarde, noche"),
    class_name: Optional[str] = Query(None, description="Filtrar por clase (ej: Jarra, Taper, Olla)"),
    solo_jarras: bool = Query(False, description="Solo Jarra y Jarra Licuadora (selector del panel)"),
    event_type: Optional[str] = Query(None, description="Filtrar por tipo: 'salida' o 'entrada'"),
    zone: Optional[str] = Query(None, description="Filtrar por nombre de zona ROI"),
    include_demo: bool = Query(False, description="Incluir reproducciones con marcas de videos (demo)"),
    errores: str = Query("incluir", description="Marcados como error: incluir (tachados), excluir o solo"),
    limit: int = Query(300, ge=1, le=2000, description="Maximo de eventos a devolver"),
    db: Session = Depends(get_db),
):
    """Lista los eventos registrados en SQLite con filtros opcionales.

    'total' es la cantidad real de eventos que cumplen el filtro; 'mostrados'
    la cantidad devuelta en esta respuesta (limitada por 'limit'); 'marcados_error'
    cuantos del filtro estan marcados como error (no cuentan en los numeros).
    """
    try:
        query = apply_event_filters(
            db.query(KitchenEvent), camera_id=camera_id, date=date, shift=shift,
            class_name=class_name, event_type=event_type, zone=zone, include_demo=include_demo,
            solo_jarras=solo_jarras, errores=errores,
        )
    except FilterError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    total = query.count()
    marcados = total if errores == "solo" else 0 if errores == "excluir" else \
        query.filter(KitchenEvent.marcado_error.is_(True)).count()
    events = query.order_by(KitchenEvent.created_at.desc(), KitchenEvent.id.desc()).limit(limit).all()
    return {
        "total": total,
        "mostrados": len(events),
        "marcados_error": marcados,
        "eventos": [e.to_dict() for e in events],
    }


class EventErrorRequest(BaseModel):
    marcado: bool = True


@app.post("/api/events/{event_id}/error")
def mark_event_error(event_id: int, req: EventErrorRequest, db: Session = Depends(get_db)):
    """Marca (o desmarca) un registro como error desde el panel.

    El registro y su foto NO se borran: solo dejan de contar en los numeros, el
    grafico y la descarga a Excel. Se puede desmarcar en cualquier momento.
    """
    ev = db.query(KitchenEvent).filter(KitchenEvent.id == event_id).first()
    if ev is None:
        raise HTTPException(status_code=404, detail=f"Registro #{event_id} no encontrado")
    ev.marcado_error = bool(req.marcado)
    ev.marcado_error_en = datetime.now() if req.marcado else None
    db.commit()
    db.refresh(ev)
    logger.info("Registro #%s %s", event_id, "marcado como error" if req.marcado else "desmarcado")
    return {
        "mensaje": f"Registro #{event_id} " + ("marcado como error" if req.marcado else "vuelve a contar"),
        "evento": ev.to_dict(),
    }


@app.get("/api/events/export.csv")
def export_events_csv(
    camera_id: Optional[str] = Query(None),
    date: Optional[str] = Query(None, description="Jornada YYYY-MM-DD"),
    shift: Optional[str] = Query(None),
    class_name: Optional[str] = Query(None),
    solo_jarras: bool = Query(False, description="Solo Jarra y Jarra Licuadora (selector del panel)"),
    include_demo: bool = Query(False, description="Incluir pruebas con videos grabados"),
    errores: str = Query("excluir", description="Marcados como error: excluir (por defecto) o solo"),
    db: Session = Depends(get_db),
):
    """Descarga los eventos del filtro en CSV (se abre directo en Excel).

    Los registros marcados como error no se incluyen, salvo que se pida errores=solo
    (descarga solo los marcados, para revisarlos aparte).
    """
    if errores not in ("excluir", "solo"):
        raise HTTPException(status_code=400, detail="Valor de errores invalido. Usa: excluir, solo")
    try:
        query = apply_event_filters(db.query(KitchenEvent), camera_id=camera_id, date=date, shift=shift,
                                    class_name=class_name, include_demo=include_demo, solo_jarras=solo_jarras,
                                    errores=errores)
    except FilterError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")  # ";" para Excel en espanol
    writer.writerow(["Fecha y hora", "Camara", "Objeto", "Movimiento", "Lugar", "Segundo del video", "Foto",
                     "Origen"])
    for ev in query.order_by(KitchenEvent.created_at).all():
        writer.writerow([
            ev.created_at.strftime("%Y-%m-%d %H:%M:%S") if ev.created_at else "",
            ev.camera_id,
            ev.class_name,
            "Levantado" if ev.event_type == "salida" else "Devuelto",
            ev.zone,
            ev.time_s,
            ev.snapshot_file or "",
            "Prueba con video" if ev.mode in ("demo", "prueba") else "Camara en vivo" if ev.mode == "live" else "Video analizado",
        ])
    name = (f"nex_eventos_{date or 'todo'}{'_' + camera_id if camera_id else ''}"
            f"{'_jarras' if solo_jarras else ''}{'_marcados_error' if errores == 'solo' else ''}.csv")
    # BOM UTF-8 para que Excel muestre bien los acentos
    return Response(content="\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/metrics/hourly")
def hourly_metrics(
    camera_id: Optional[str] = Query(None, description="Filtrar por camara: cocina_1, cocina_2, almacen"),
    date: Optional[str] = Query(None, description="Filtrar por JORNADA YYYY-MM-DD (de 08:00 a 07:59 del dia siguiente)"),
    shift: Optional[str] = Query(None, description="Turno: todos, dia, tarde, noche"),
    class_name: Optional[str] = Query(None, description="Filtrar por clase especifica (ej: Jarra)"),
    solo_jarras: bool = Query(False, description="Solo Jarra y Jarra Licuadora (selector del panel)"),
    include_demo: bool = Query(False, description="Incluir reproducciones con marcas de videos (demo)"),
    db: Session = Depends(get_db),
):
    """Devuelve los KPIs y conteos agrupados por hora, clase y zona (calculados en SQL).

    Los totales consideran TODOS los eventos del filtro (sin limite de cantidad).
    'por_hora' viene ordenado desde la hora de inicio de la jornada.
    """
    hour_col = event_hour_expr().label("hora")
    try:
        query = apply_event_filters(
            db.query(
                hour_col,
                KitchenEvent.class_name,
                KitchenEvent.zone,
                KitchenEvent.event_type,
                func.count(KitchenEvent.id),
            ),
            camera_id=camera_id, date=date, shift=shift,
            class_name=class_name, include_demo=include_demo, solo_jarras=solo_jarras,
        )
    except FilterError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    rows = query.group_by(
        hour_col, KitchenEvent.class_name, KitchenEvent.zone, KitchenEvent.event_type
    ).all()

    hourly = {
        h: {
            "hora": f"{h:02d}:00",
            "jarras_levantadas": 0,
            "jarras_devueltas": 0,
            "objetos_levantados": 0,
            "objetos_devueltos": 0,
            "por_clase": {},
        }
        for h in range(24)
    }
    totales_por_clase = {}
    totales_por_zona = {}

    for hour, cls_name, zone_name, ev_type, count in rows:
        bucket = hourly[int(hour or 0) % 24]
        key = "levantados" if ev_type == "salida" else "devueltos"
        is_jar = cls_name in JAR_ONLY_CLASSES
        for target in (
            bucket["por_clase"].setdefault(cls_name, {"levantados": 0, "devueltos": 0}),
            totales_por_clase.setdefault(cls_name, {"levantados": 0, "devueltos": 0}),
            totales_por_zona.setdefault(zone_name, {"levantados": 0, "devueltos": 0}),
        ):
            target[key] += count
        if ev_type == "salida":
            bucket["objetos_levantados"] += count
            if is_jar:
                bucket["jarras_levantadas"] += count
        else:
            bucket["objetos_devueltos"] += count
            if is_jar:
                bucket["jarras_devueltas"] += count

    ordered = [hourly[h] for h in jornada_hour_order()]
    active_hours = [b for b in ordered if b["objetos_levantados"] or b["objetos_devueltos"]]
    jornada = None
    if date:
        j_start, j_end = jornada_bounds(date)
        jornada = {"inicio": j_start.isoformat(), "fin": j_end.isoformat()}

    objetos_lev = sum(b["objetos_levantados"] for b in ordered)
    objetos_dev = sum(b["objetos_devueltos"] for b in ordered)
    return {
        "camera_id": camera_id or "todas",
        "fecha": date or "todas",
        "jornada": jornada,
        "turno": shift or "todos",
        "clase_filtro": class_name or "todas",
        "solo_jarras": solo_jarras,
        "jarras_levantadas_total": sum(b["jarras_levantadas"] for b in ordered),
        "jarras_devueltas_total": sum(b["jarras_devueltas"] for b in ordered),
        "objetos_levantados_total": objetos_lev,
        "objetos_devueltos_total": objetos_dev,
        "total_eventos": objetos_lev + objetos_dev,
        "totales_por_clase": totales_por_clase,
        "totales_por_zona": totales_por_zona,
        "horas_con_actividad": active_hours,
        "por_hora": ordered,
    }


@app.get("/api/runs")
def list_runs(
    camera_id: Optional[str] = Query(None, description="Filtrar corridas por camara"),
    db: Session = Depends(get_db),
):
    """Lista las ejecuciones del pipeline guardadas en la base de datos."""
    query = db.query(PipelineRun)
    if camera_id:
        query = query.filter(PipelineRun.camera_id == camera_id)
    runs = query.order_by(PipelineRun.id.desc()).all()
    return {
        "total": len(runs),
        "corridas": [r.to_dict() for r in runs],
    }


@app.get("/api/cameras")
def list_cameras(db: Session = Depends(get_db)):
    """Devuelve las 3 camaras de Nex configuradas en config/cameras.json y su estado."""
    cams_cfg = get_cameras()
    default_model = get_default_model()
    model_label = Path(default_model).name if (PROJECT_ROOT / default_model).is_file() \
        else f"{Path(default_model).name} (no encontrado)"
    result = []

    for cam in cams_cfg:
        cam_id = cam["id"]
        zones_path = PROJECT_ROOT / cam["zones_file"]
        loaded_zones = load_zones(zones_path)
        last_run = (
            db.query(PipelineRun)
            .filter(PipelineRun.camera_id == cam_id)
            .order_by(PipelineRun.id.desc())
            .first()
        )
        events_count = db.query(KitchenEvent).filter(
            KitchenEvent.camera_id == cam_id, KitchenEvent.marcado_error.is_(False)
        ).count()
        live_info = live_monitors.status(cam_id)
        is_this_live = live_info["activo"]
        rtsp_url = (cam.get("rtsp_url") or "").strip()
        if is_this_live:
            estado = "reconectando" if live_info["conexion"] in ("reconectando", "conectando") else "en_vivo"
        else:
            estado = "rtsp_listo" if rtsp_url else "modo_video"

        result.append({
            "id": cam_id,
            "nombre": cam["nombre"],
            "ubicacion": cam.get("ubicacion", ""),
            "estado": estado,
            "monitoreo": live_info,
            "resolucion": live_info.get("resolucion") if is_this_live else cam.get("resolucion_esperada", "720p"),
            "zones_file": cam["zones_file"],
            "zonas_lista": [z.name for z in loaded_zones],
            "zona_roi": f"{len(loaded_zones)} zonas configuradas" if loaded_zones else "Sin configurar",
            "rtsp_url": mask_rtsp_url(rtsp_url),
            "default_video": cam.get("default_video", ""),
            "modelo": model_label,
            "eventos_registrados": events_count,
            "ultima_actividad": last_run.created_at.isoformat() if last_run and last_run.created_at else None,
            "fuente_actual": live_info["fuente"] if is_this_live else (
                mask_rtsp_url(rtsp_url) or cam.get("default_video", "")
            ),
        })

    return {"camaras": result}


@app.put("/api/cameras/{camera_id}")
def save_camera_rtsp_endpoint(camera_id: str, req: CameraUpdateRequest):
    """Guarda el enlace RTSP de una camara en config/cameras.json (listo para el local de Nex).

    La respuesta devuelve el enlace enmascarado (rtsp://usuario:****@IP/...).
    """
    try:
        updated = update_camera_rtsp(camera_id, req.rtsp_url)
    except InvalidRtspUrl as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Camara '{camera_id}' no encontrada")
    return {
        "mensaje": f"Enlace RTSP guardado para {updated['nombre']}",
        "camara": public_camera(updated),
    }


@app.get("/api/snapshots/{filename}")
def get_event_snapshot(filename: str):
    """Sirve la foto de evidencia (snapshot) capturada en el instante de un evento."""
    safe_name = Path(filename).name
    file_path = SNAPSHOTS_DIR / safe_name
    if file_path.suffix.lower() != ".jpg" or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Captura no encontrada")
    return FileResponse(str(file_path), media_type="image/jpeg")


@app.post("/api/live/start")
def start_live_monitoring(req: LiveStartRequest):
    """Inicia el conteo en vivo de una camara, o una demo con un video grabado.

    Cada camara tiene su propio monitor: iniciar una no detiene las demas, y una
    demo con video grabado no interrumpe el conteo en vivo.
    """
    key = start_camera(req.camera_id, req.source, req.model, req.zones, req.confidence,
                       req.view_mode, req.show_zones)
    return {"mensaje": "Monitoreo en tiempo real iniciado", "clave": key, "estado": live_monitors.status_all()}


@app.post("/api/live/display")
def update_live_display(req: LiveDisplayRequest):
    """Cambia en caliente el modo visual (limpia/solo_jarras/tecnica) y visibilidad de zonas."""
    live_monitors.set_display(view_mode=req.view_mode, show_zones=req.show_zones)
    return {"mensaje": "Modo visual actualizado", "estado": live_monitors.status_all()}


@app.post("/api/live/stop")
def stop_live_monitoring(req: Optional[LiveStopRequest] = None):
    """Detiene el conteo de una camara (o la demo). Con "todas": true detiene todo."""
    req = req or LiveStopRequest()
    if req.todas:
        live_monitors.stop_all()
    else:
        key = req.camera_id or live_monitors.focus
        if key:
            live_monitors.stop(key)
    return {"mensaje": "Monitoreo detenido", "estado": live_monitors.status_all()}


@app.get("/api/live/status")
def get_live_status():
    """Estado de todos los monitores ("monitores") y del que se esta viendo (campos de primer nivel)."""
    return live_monitors.status_all()


@app.get("/api/live/stream")
async def stream_live_video(camera_id: Optional[str] = Query(None, description="cocina_1, cocina_2, almacen o demo")):
    """Transmite el video procesado de una camara (MJPEG) sin bloquear hilos."""
    key = camera_id or live_monitors.focus

    async def generate():
        last_sent, last_time = None, 0.0
        while live_monitors.is_running(key):
            frame_bytes = live_monitors.latest_jpeg(key)
            now = time.monotonic()
            # Enviar solo frames nuevos (o repetir 1 vez por segundo para mantener la conexion)
            if frame_bytes and (frame_bytes is not last_sent or now - last_time > 1.0):
                last_sent, last_time = frame_bytes, now
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
                )
            await asyncio.sleep(0.04)

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.post("/api/pipeline/start")
def start_pipeline_job(req: PipelineRunRequest):
    """Inicia el analisis de un video en segundo plano con progreso en vivo."""
    _require_video_tests()
    _start_job_or_409(_analysis_request(req))
    return {"mensaje": "Analisis iniciado en segundo plano", "estado": pipeline_job.status()}


@app.get("/api/pipeline/status")
def get_pipeline_job_status():
    """Consulta el progreso (%) del analisis de video en segundo plano."""
    return pipeline_job.status()


@app.post("/api/pipeline/cancel")
def cancel_pipeline_job():
    """Cancela un analisis de video largo guardando lo contado hasta ese momento."""
    pipeline_job.cancel()
    return {"mensaje": "Cancelacion solicitada", "estado": pipeline_job.status()}


@app.post("/api/pipeline/run")
async def run_pipeline_endpoint(req: PipelineRunRequest):
    """Analiza un video completo y responde cuando termina (pensado para scripts y Swagger).

    Usa el mismo motor que el Dashboard (/api/pipeline/start): un solo analisis a
    la vez (409 si hay otro en curso). La espera no bloquea el servidor.
    """
    _require_video_tests()
    job = _start_job_or_409(_analysis_request(req))
    while job.running:
        await asyncio.sleep(0.5)
    if job.error:
        raise HTTPException(status_code=500, detail=job.error)
    return {
        "run_id": job.run_id,
        "mensaje": "Video procesado y eventos guardados en SQLite",
        "reporte": job.report,
    }


@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket):
    """Canal WebSocket para enviar actualizaciones en vivo al Dashboard."""
    await websocket.accept()
    last_seen_id = -1
    try:
        while True:
            session_local = create_session_factory()
            db = session_local()
            try:
                latest = db.query(KitchenEvent).order_by(KitchenEvent.id.desc()).first()
                total_events = db.query(KitchenEvent).count()
                current_id = latest.id if latest else 0
                if current_id != last_seen_id:
                    last_seen_id = current_id
                    await websocket.send_json({
                        "type": "sync",
                        "total_events": total_events,
                        "latest_event": latest.to_dict() if latest else None,
                        "live": live_monitors.status_all(),
                        "timestamp": datetime.now().isoformat(),
                    })
            finally:
                db.close()
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


# Servir el Dashboard React compilado (dashboard/dist) directamente en /
if (DASHBOARD_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(DASHBOARD_DIST / "assets")), name="assets")


# Archivos sueltos de la raiz del Dashboard (icono, manifest de la app, guia de uso)
DASHBOARD_ROOT_FILES = {"favicon.png", "icon-192.png", "icon-512.png", "manifest.webmanifest", "guia.html"}
# index.html y la guia cambian con cada actualizacion: el navegador debe preguntar siempre si hay una
# version nueva (si no, tras "git pull" + reiniciar seguia mostrando el panel viejo guardado en cache).
# Los archivos de assets/ llevan un codigo en el nombre que cambia con cada compilacion: no hace falta.
NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/{filename}", include_in_schema=False)
def dashboard_root_file(filename: str):
    """Sirve los archivos de dashboard/dist/ que van en la raiz (no las rutas de la API)."""
    safe = Path(filename).name
    path = DASHBOARD_DIST / safe
    if safe not in DASHBOARD_ROOT_FILES or not path.is_file():
        raise HTTPException(status_code=404, detail="No encontrado")
    media = "application/manifest+json" if safe.endswith(".webmanifest") else None
    headers = NO_CACHE if safe.endswith(".html") else None
    return FileResponse(str(path), media_type=media, headers=headers)


@app.get("/")
def serve_dashboard_or_status():
    """Sirve el Dashboard React si esta compilado, o el JSON de estado de la API."""
    index_file = DASHBOARD_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file), headers=NO_CACHE)
    return api_status()

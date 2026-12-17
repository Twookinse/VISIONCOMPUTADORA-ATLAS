"""
Verifica que Nex Vision este listo para funcionar en esta PC.

Revisa: version de Python, librerias, modelo YOLO, zonas, camaras, Dashboard,
espacio en disco y mide la VELOCIDAD de la PC para recomendar cuantas imagenes
por segundo puede analizar cada camara (max_fps_por_camara).

Uso:
    python scripts/verificar_sistema.py
    python scripts/verificar_sistema.py --probar-camaras     (intenta conectarse a cada RTSP)
    python scripts/verificar_sistema.py --sin-velocidad      (omite la medicion de velocidad)
"""

import argparse
import importlib
import importlib.metadata
import json
import shutil
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

OK, WARN, FAIL = "[ OK ]", "[AVISO]", "[FALTA]"
# Imagenes por segundo y por camara: por debajo de MIN_FPS_CONTEO el conteo pierde la mayoria de los
# levantamientos (banco 16:9, jarras_nex_v5: 4/s -> 1/8, 6/s -> 3/8, 7,5/s -> 4/8); mas de 8 no mejora.
MIN_FPS_CONTEO = 6.0
MAX_FPS_RECOMENDADO = 8.0
results = []


def report(status, title, detail=""):
    results.append(status)
    print(f"{status} {title}" + (f"\n         {detail}" if detail else ""))


def expected_versions():
    pins = {}
    req = PROJECT_ROOT / "requirements.txt"
    for line in req.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[name.strip().lower()] = version.strip()
    return pins


def check_python():
    v = sys.version_info
    if (3, 10) <= (v.major, v.minor) <= (3, 12):
        report(OK, f"Python {v.major}.{v.minor}.{v.micro}")
    else:
        report(WARN, f"Python {v.major}.{v.minor}", "Se recomienda Python 3.11 (es la version probada).")


def check_packages():
    pins = expected_versions()
    modules = {"fastapi": "fastapi", "uvicorn": "uvicorn", "websockets": "websockets",
               "sqlalchemy": "sqlalchemy", "opencv-python": "cv2", "ultralytics": "ultralytics",
               "torch": "torch", "lap": "lap", "pyyaml": "yaml"}
    missing = []
    for package, module in modules.items():
        try:
            mod = importlib.import_module(module)
        except ImportError:
            missing.append(package)
            continue
        # Version del paquete instalado (cv2.__version__ dice "5.0.0" y el paquete es 5.0.0.93)
        try:
            version = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            version = getattr(mod, "__version__", "")
        pin = pins.get(package)
        if pin and version and not version.startswith(pin.split("+")[0]):
            report(WARN, f"{package} {version}", f"requirements.txt pide {pin}")
    if missing:
        report(FAIL, "Librerias de Python", f"Faltan: {', '.join(missing)}. Ejecuta: pip install -r requirements.txt")
    else:
        report(OK, "Librerias de Python instaladas")


def check_config():
    from src.config.cameras import get_cameras, get_default_model, load_cameras_config
    from src.events.zones import load_zones
    from src.utils.security import mask_rtsp_url

    cfg = load_cameras_config()
    cameras = get_cameras()
    model = get_default_model()
    model_path = PROJECT_ROOT / model
    if model_path.is_file():
        report(OK, f"Modelo: {model} ({model_path.stat().st_size / 1e6:.1f} MB)")
    else:
        report(FAIL, f"Modelo no encontrado: {model}",
               "Copia el archivo .pt a models/custom/ (ver docs/GUIA_INSTALACION.md).")

    with_rtsp = 0
    for cam in cameras:
        zones = load_zones(PROJECT_ROOT / cam["zones_file"])
        rtsp = (cam.get("rtsp_url") or "").strip()
        with_rtsp += bool(rtsp and cam.get("activa", True))
        status = OK if zones else FAIL
        detail = f"{len(zones)} zonas | RTSP: {mask_rtsp_url(rtsp) if rtsp else 'sin configurar'}"
        if not cam.get("activa", True):
            detail += " | DESACTIVADA"
        report(status if rtsp or not zones else WARN, f"Camara {cam['id']} ({cam.get('nombre', '')})", detail)
    if not with_rtsp:
        report(WARN, "Ninguna camara tiene enlace RTSP",
               "Configuralos desde el panel (Guardar RTSP) o en config/cameras.json.")
    auto = cfg.get("monitoreo_automatico", True)
    report(OK if auto else WARN, f"Monitoreo automatico al iniciar: {'SI' if auto else 'NO'}")
    return cameras, model_path, cfg


def check_files():
    dist = PROJECT_ROOT / "dashboard" / "dist" / "index.html"
    report(OK if dist.is_file() else FAIL, "Panel (dashboard/dist)",
           "" if dist.is_file() else "Falta compilar el panel: cd dashboard; npm install; npm run build")
    output = PROJECT_ROOT / "output"
    output.mkdir(exist_ok=True)
    try:
        probe = output / ".prueba_escritura"
        probe.write_text("ok")
        probe.unlink()
        report(OK, "Carpeta output/ con permiso de escritura")
    except OSError as exc:
        report(FAIL, "No se puede escribir en output/", str(exc))
    free_gb = shutil.disk_usage(PROJECT_ROOT).free / 1e9
    report(OK if free_gb >= 5 else WARN, f"Espacio libre en disco: {free_gb:.0f} GB",
           "" if free_gb >= 5 else "Se recomiendan al menos 5 GB libres para fotos y respaldos.")
    env = PROJECT_ROOT / ".env"
    has_password = env.is_file() and any(
        line.strip().startswith("NEX_PASSWORD=") and line.split("=", 1)[1].strip()
        for line in env.read_text(encoding="utf-8").splitlines()
    )
    report(OK if has_password else WARN, "Acceso desde otros equipos (celular)",
           "Habilitado con contrasena." if has_password else
           "Bloqueado: solo se puede usar desde esta PC (define NEX_PASSWORD en .env para habilitarlo).")


def measure_speed(model_path, n_cameras):
    """Mide el tiempo de analisis por imagen y recomienda el limite de FPS por camara."""
    if not model_path.is_file():
        return None
    import numpy as np
    from ultralytics import YOLO

    import threading

    cameras = max(1, n_cameras)
    frame = (np.random.default_rng(0).random((720, 1280, 3)) * 255).astype("uint8")
    # Un modelo por camara, todas a la vez (como el monitoreo en vivo: un hilo por camara)
    models = [YOLO(str(model_path)) for _ in range(cameras)]
    for model in models:
        for _ in range(3):  # calentamiento
            model.predict(frame, imgsz=640, verbose=False)
    counts = [0] * cameras
    end = time.perf_counter() + 8

    def work(k):
        while time.perf_counter() < end:
            models[k].predict(frame, imgsz=640, verbose=False)
            counts[k] += 1

    threads = [threading.Thread(target=work, args=(k,)) for k in range(cameras)]
    start = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    per_camera = min(counts) / (time.perf_counter() - start)
    # Sin margen: si la PC no alcanza, cada camara analiza menos (siempre la imagen mas reciente).
    # Hasta 8: mas no mejora el conteo en el banco y deja la PC sin respiro.
    recommended = max(1, min(int(MAX_FPS_RECOMENDADO), int(per_camera)))
    detail = f"Recomendado para {cameras} camara(s): max_fps_por_camara = {recommended}"
    if per_camera < MIN_FPS_CONTEO:
        report(WARN, f"Velocidad: {per_camera:.1f} imagenes/s por camara con {cameras} camara(s) a la vez",
               f"{detail}. Con menos de {MIN_FPS_CONTEO:g} por camara se pierden la mayoria de los "
               "levantamientos: usa menos camaras o una PC mas potente.")
    else:
        report(OK, f"Velocidad: {per_camera:.1f} imagenes/s por camara con {cameras} camara(s) a la vez", detail)
    return recommended


def probe_cameras(cameras):
    from src.live.capture import open_capture
    from src.utils.security import mask_rtsp_url

    for cam in cameras:
        rtsp = (cam.get("rtsp_url") or "").strip()
        if not rtsp:
            continue
        cap = open_capture(rtsp)
        ok, frame = (cap.read() if cap.isOpened() else (False, None))
        cap.release()
        if ok and frame is not None:
            report(OK, f"Conexion {cam['id']}: {frame.shape[1]}x{frame.shape[0]}", mask_rtsp_url(rtsp))
        else:
            report(FAIL, f"Conexion {cam['id']}: no responde",
                   f"{mask_rtsp_url(rtsp)} - revisa IP, usuario, clave y que la PC este en la red del DVR.")


def main():
    parser = argparse.ArgumentParser(description="Verificar la instalacion de Nex Vision")
    parser.add_argument("--probar-camaras", action="store_true", help="Conectarse a cada camara RTSP")
    parser.add_argument("--sin-velocidad", action="store_true", help="No medir la velocidad de la PC")
    args = parser.parse_args()

    print("=" * 64)
    print(" NEX VISION - VERIFICACION DEL SISTEMA")
    print("=" * 64)
    check_python()
    check_packages()
    if FAIL in results:
        print("\nInstala las librerias antes de continuar.")
        sys.exit(1)
    cameras, model_path, cfg = check_config()
    check_files()
    if args.probar_camaras:
        probe_cameras(cameras)
    if not args.sin_velocidad:
        n_cams = sum(1 for c in cameras if (c.get("rtsp_url") or "").strip() and c.get("activa", True)) or len(cameras)
        recommended = measure_speed(model_path, n_cams)
        configured = cfg.get("max_fps_por_camara", MAX_FPS_RECOMENDADO)
        if configured and float(configured) < MIN_FPS_CONTEO and recommended and recommended >= MIN_FPS_CONTEO:
            report(WARN, f"max_fps_por_camara = {configured} es bajo",
                   f"Con menos de {MIN_FPS_CONTEO:g} imagenes por segundo se pierden levantamientos: "
                   f"subelo a {recommended} en config/cameras.json.")
        elif recommended and configured and float(configured) > recommended:
            report(OK, f"max_fps_por_camara = {configured}",
                   f"Esta PC analiza unas {recommended} por camara: cada camara analizara las que alcance "
                   "(siempre la imagen mas reciente, sin atrasarse).")

    print("=" * 64)
    fails, warns = results.count(FAIL), results.count(WARN)
    if fails:
        print(f" Hay {fails} problema(s) que impiden el funcionamiento y {warns} aviso(s).")
    elif warns:
        print(f" Listo para funcionar, con {warns} aviso(s) para revisar.")
    else:
        print(" Todo listo.")
    print("=" * 64)
    print(json.dumps({"problemas": fails, "avisos": warns}))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()

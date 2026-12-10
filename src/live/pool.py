"""
Monitoreo simultaneo de varias camaras.

Cada camara (cocina_1, cocina_2, almacen) tiene su propio LiveMonitor, que cuenta
de forma independiente y continua. Ademas hay un monitor aparte ("demo") para
reproducir videos grabados con marcas: asi, mirar una grabacion NO detiene el
conteo en vivo de ninguna camara.

El Dashboard solo elige cual de ellos ver (/api/live/stream?camera_id=...).
"""

import threading

from src.live.monitor import VIEW_MODES, LiveMonitor

DEMO_KEY = "demo"


class CameraMonitorPool:
    """Conjunto de monitores en vivo, uno por camara mas uno para demos.

    Args:
        snapshots_dir: Carpeta de las fotos de evidencia.
        monitor_factory: Crea un LiveMonitor (se reemplaza en las pruebas).
    """

    def __init__(self, snapshots_dir, monitor_factory=None):
        self.snapshots_dir = snapshots_dir
        self._monitor_factory = monitor_factory or (lambda: LiveMonitor(snapshots_dir=snapshots_dir))
        self._monitors = {}
        self._lock = threading.Lock()
        self.focus = None          # Ultimo monitor iniciado (el que se muestra por defecto)
        self.view_mode = "limpia"
        self.show_zones = True

    # ------------------------------------------------------------------
    def _get(self, key, create=False):
        with self._lock:
            monitor = self._monitors.get(key)
            if monitor is None and create:
                monitor = self._monitor_factory()
                monitor.set_display(self.view_mode, self.show_zones)
                self._monitors[key] = monitor
            return monitor

    def keys(self):
        with self._lock:
            return list(self._monitors)

    def is_running(self, key=None):
        monitor = self._get(key or self.focus)
        return bool(monitor and monitor.running)

    def running_keys(self):
        return [k for k in self.keys() if self.is_running(k)]

    def latest_jpeg(self, key=None):
        monitor = self._get(key or self.focus)
        return monitor.latest_jpeg if monitor else None

    # ------------------------------------------------------------------
    def start(self, key, source, camera_id, model, zones, confidence=0.25,
              view_mode=None, show_zones=None, max_fps=None):
        """Inicia (o reinicia) el monitor `key` sin tocar los demas."""
        self.set_display(view_mode, show_zones)
        monitor = self._get(key, create=True)
        session = monitor.start(source, camera_id, model, zones, confidence, max_fps=max_fps)
        self.focus = key
        return session

    def stop(self, key):
        monitor = self._get(key)
        if monitor:
            monitor.stop()

    def stop_all(self):
        for key in self.keys():
            self.stop(key)

    def set_display(self, view_mode=None, show_zones=None):
        """Modo visual comun a todas las camaras (se aplica en caliente)."""
        if view_mode in VIEW_MODES:
            self.view_mode = view_mode
        if show_zones is not None:
            self.show_zones = bool(show_zones)
        for key in self.keys():
            self._get(key).set_display(self.view_mode, self.show_zones)

    # ------------------------------------------------------------------
    def status(self, key=None):
        key = key or self.focus
        monitor = self._get(key) if key else None
        if monitor is None:
            return {"clave": key, "activo": False, "conexion": "detenido", "camera_id": key or "",
                    "fuente": "", "fps": 0.0, "error": None, "es_demo": key == DEMO_KEY}
        return {"clave": key, "es_demo": key == DEMO_KEY, **monitor.status()}

    def status_all(self):
        """Estado de todos los monitores.

        Los campos de primer nivel corresponden al monitor en foco (compatibilidad
        con versiones anteriores del Dashboard).
        """
        monitors = {key: self.status(key) for key in self.keys()}
        focus = self.focus if self.focus in monitors else next(
            (k for k, s in monitors.items() if s["activo"]), None)
        base = self.status(focus) if focus else self.status(None)
        cameras_live = [s for k, s in monitors.items() if k != DEMO_KEY and s["activo"]]
        return {
            **base,
            "view_mode": self.view_mode,
            "show_zones": self.show_zones,
            "foco": focus,
            "monitores": monitors,
            "camaras_en_vivo": len([s for s in cameras_live if s["conexion"] == "en_vivo"]),
            "camaras_reconectando": len([s for s in cameras_live if s["conexion"] in ("reconectando", "conectando")]),
        }

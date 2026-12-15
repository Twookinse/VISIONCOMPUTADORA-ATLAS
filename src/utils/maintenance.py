"""
Mantenimiento automatico para que el sistema funcione meses sin atencion:

- Borra las fotos de evidencia mas antiguas que "dias_conservar_fotos"
  (config/cameras.json, 90 dias por defecto) para que el disco no se llene.
- Respalda la base de datos una vez al dia en output/respaldos/ y conserva
  los ultimos 14 respaldos.

Se ejecuta al iniciar el servidor y luego cada 6 horas, en un hilo aparte.
"""

import logging
import sqlite3
import threading
import time
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger("nex.mantenimiento")

DEFAULT_PHOTO_DAYS = 90
DEFAULT_BACKUPS_KEPT = 14
INTERVAL_SECONDS = 6 * 3600


def cleanup_snapshots(snapshots_dir, days, now=None):
    """Borra las fotos .jpg mas antiguas que `days` dias. Devuelve cuantas borro."""
    snapshots_dir = Path(snapshots_dir)
    if days is None or days <= 0 or not snapshots_dir.is_dir():
        return 0
    limit = (now or time.time()) - days * 86400
    removed = 0
    for photo in snapshots_dir.glob("*.jpg"):
        try:
            if photo.stat().st_mtime < limit:
                photo.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def sqlite_path_from_url(url):
    """Ruta del archivo de una URL sqlite:///... (None si no es un archivo SQLite)."""
    if not url or not url.startswith("sqlite:///") or ":memory:" in url:
        return None
    return Path(url[len("sqlite:///"):])


def backup_database(db_path, backups_dir, keep=DEFAULT_BACKUPS_KEPT, today=None):
    """Copia segura de la base de datos (funciona aunque este en uso). Una por dia.

    Returns:
        Ruta del respaldo creado, o None si ya existia el de hoy o no hay base de datos.
    """
    db_path = Path(db_path)
    if not db_path.is_file():
        return None
    backups_dir = Path(backups_dir)
    backups_dir.mkdir(parents=True, exist_ok=True)
    day = (today or date.today()).isoformat()
    target = backups_dir / f"{db_path.stem}_{day}.db"
    created = None
    if not target.exists():
        tmp = target.with_suffix(".tmp")
        src = sqlite3.connect(str(db_path))
        dst = sqlite3.connect(str(tmp))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        tmp.replace(target)
        created = target
    backups = sorted(backups_dir.glob(f"{db_path.stem}_*.db"))
    for old in backups[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)
    return created


class MaintenanceThread:
    """Ejecuta el mantenimiento al iniciar y luego cada `interval` segundos."""

    def __init__(self, snapshots_dir, db_url_fn, backups_dir, photo_days_fn, interval=INTERVAL_SECONDS):
        self.snapshots_dir = snapshots_dir
        self.db_url_fn = db_url_fn
        self.backups_dir = backups_dir
        self.photo_days_fn = photo_days_fn
        self.interval = interval
        self._stop = threading.Event()
        self._thread = None
        self.last_run = None

    def run_once(self):
        try:
            removed = cleanup_snapshots(self.snapshots_dir, self.photo_days_fn())
            if removed:
                logger.info("Mantenimiento: %s fotos de evidencia antiguas eliminadas", removed)
            db_path = sqlite_path_from_url(self.db_url_fn())
            if db_path:
                backup = backup_database(db_path, self.backups_dir)
                if backup:
                    logger.info("Respaldo diario de la base de datos: %s", backup.name)
        except Exception:  # noqa: BLE001 - el mantenimiento nunca debe tumbar el servidor
            logger.exception("Error en el mantenimiento automatico")
        self.last_run = datetime.now()

    def _loop(self):
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(self.interval)

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True, name="nex-mantenimiento")
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

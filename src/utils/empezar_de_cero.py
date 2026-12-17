"""
"Empezar de cero": deja el sistema sin registros (para despues de las pruebas del
dia de la instalacion en el local).

No borra nada: MUEVE la base de datos, las fotos de evidencia y los respaldos
diarios a output/respaldos/antes_de_empezar_de_cero_<fecha-hora>/. Al volver a
arrancar, el servidor crea una base de datos vacia.

Debe ejecutarse con el servidor DETENIDO (lo hace app/empezar_de_cero.pyw).
"""

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

DB_NAME = "nex_vision.db"
ARCHIVE_PREFIX = "antes_de_empezar_de_cero_"


def count_events(db_path):
    """Cantidad de movimientos registrados en la base de datos (0 si no existe o no se puede leer)."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return 0
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            return conn.execute("SELECT COUNT(*) FROM kitchen_events").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def count_photos(snapshots_dir):
    snapshots_dir = Path(snapshots_dir)
    return sum(1 for _ in snapshots_dir.glob("*.jpg")) if snapshots_dir.is_dir() else 0


def archive_records(output_dir, now=None):
    """Mueve base de datos, fotos y respaldos diarios a una carpeta de archivo.

    Returns:
        (carpeta_de_archivo o None si no habia nada que mover, lista de nombres movidos)
    """
    output_dir = Path(output_dir)
    backups_dir = output_dir / "respaldos"
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    archive = backups_dir / f"{ARCHIVE_PREFIX}{stamp}"

    candidates = [output_dir / name for name in (DB_NAME, DB_NAME + "-wal", DB_NAME + "-shm", "snapshots")]
    # Respaldos diarios (nex_vision_AAAA-MM-DD.db): tambien tienen los registros de prueba
    if backups_dir.is_dir():
        candidates += sorted(backups_dir.glob(f"{Path(DB_NAME).stem}_*.db"))
    to_move = [p for p in candidates if p.exists()]
    if not to_move:
        return None, []

    archive.mkdir(parents=True, exist_ok=False)
    moved = []
    for path in to_move:
        dest_dir = archive / "respaldos_diarios" if path.parent == backups_dir else archive
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(dest_dir / path.name))
        moved.append(path.name)
    return archive, moved

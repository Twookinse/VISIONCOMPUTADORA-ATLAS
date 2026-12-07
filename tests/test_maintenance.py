"""
Pruebas del mantenimiento automatico (fotos antiguas y respaldos de la base de
datos) y de la exportacion de eventos a CSV.

Uso:
    python -m pytest tests/test_maintenance.py -v
"""

import os
import sqlite3
import sys
import time
from datetime import date, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

import src.api.main as api
from src.db.database import create_session_factory, get_db
from src.db.models import save_report_to_db
from src.utils.maintenance import (
    MaintenanceThread,
    backup_database,
    cleanup_snapshots,
    sqlite_path_from_url,
)


def test_borra_solo_fotos_antiguas(tmp_path):
    old, new, other = tmp_path / "vieja.jpg", tmp_path / "nueva.jpg", tmp_path / "nota.txt"
    for f in (old, new, other):
        f.write_bytes(b"x")
    hace_100_dias = time.time() - 100 * 86400
    os.utime(old, (hace_100_dias, hace_100_dias))
    os.utime(other, (hace_100_dias, hace_100_dias))
    assert cleanup_snapshots(tmp_path, days=90) == 1
    assert not old.exists() and new.exists() and other.exists()
    assert cleanup_snapshots(tmp_path, days=0) == 0  # 0 = conservar siempre


def make_db(path, rows=3):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE t (x INTEGER)")
    con.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    con.commit()
    con.close()


def test_respaldo_diario_y_rotacion(tmp_path):
    db = tmp_path / "nex_vision.db"
    make_db(db)
    backups = tmp_path / "respaldos"
    first = backup_database(db, backups, keep=3, today=date(2026, 12, 1))
    assert first.name == "nex_vision_2026-12-01.db"
    assert backup_database(db, backups, keep=3, today=date(2026, 12, 1)) is None  # uno por dia
    for d in range(2, 7):
        backup_database(db, backups, keep=3, today=date(2026, 12, d))
    names = sorted(p.name for p in backups.glob("*.db"))
    assert names == ["nex_vision_2026-12-04.db", "nex_vision_2026-12-05.db", "nex_vision_2026-12-06.db"]
    con = sqlite3.connect(backups / names[-1])
    assert con.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    con.close()


def test_ruta_sqlite_desde_url():
    assert sqlite_path_from_url("sqlite:///C:/nex/output/nex_vision.db") == Path("C:/nex/output/nex_vision.db")
    assert sqlite_path_from_url("sqlite:///:memory:") is None
    assert sqlite_path_from_url("postgresql://x") is None


def test_mantenimiento_no_falla_aunque_haya_errores(tmp_path):
    m = MaintenanceThread(tmp_path, lambda: (_ for _ in ()).throw(RuntimeError("x")), tmp_path, lambda: 90)
    m.run_once()  # el error se registra en el log, no se propaga
    assert m.last_run is not None


def test_exportar_csv(tmp_path):
    db_path = tmp_path / "csv.db"
    save_report_to_db({
        "camera_id": "cocina_1", "fuente": "videos/a.mp4",
        "eventos": [
            {"frame": 1, "time_s": 5.0, "track_id": 1, "class_name": "Jarra", "zone": "Mesa de Centro",
             "event_type": "salida", "snapshot_file": "foto.jpg"},
            {"frame": 2, "time_s": 9.0, "track_id": 1, "class_name": "Jarra", "zone": "Zona de Lavado",
             "event_type": "entrada"},
        ],
    }, db_path=db_path, video_start=datetime(2026, 11, 22, 21, 30))
    session_local = create_session_factory(db_path=db_path)

    def override():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    api.app.dependency_overrides[get_db] = override
    try:
        client = TestClient(api.app, client=("127.0.0.1", 50000))
        res = client.get("/api/events/export.csv?date=2026-11-22&camera_id=cocina_1")
    finally:
        api.app.dependency_overrides.clear()
    assert res.status_code == 200
    assert "attachment" in res.headers["content-disposition"]
    text = res.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0].startswith("Fecha y hora;Camara;Objeto")
    assert lines[1] == "2026-11-22 21:30:05;cocina_1;Jarra;Levantado;Mesa de Centro;5.0;foto.jpg;Video analizado"
    assert lines[2].split(";")[3] == "Devuelto"

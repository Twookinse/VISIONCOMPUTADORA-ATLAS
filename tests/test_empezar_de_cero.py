"""Pruebas de "Empezar de cero": mueve (no borra) base de datos, fotos y respaldos diarios."""

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.empezar_de_cero import archive_records, count_events, count_photos  # noqa: E402


def _base_con_eventos(path, n):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE kitchen_events (id INTEGER PRIMARY KEY, class_name TEXT)")
    conn.executemany("INSERT INTO kitchen_events (class_name) VALUES (?)", [("Jarra",)] * n)
    conn.commit()
    conn.close()


def test_mueve_registros_fotos_y_respaldos_sin_borrar(tmp_path):
    out = tmp_path / "output"
    (out / "snapshots").mkdir(parents=True)
    (out / "respaldos").mkdir()
    (out / "logs").mkdir()
    _base_con_eventos(out / "nex_vision.db", 3)
    (out / "snapshots" / "a.jpg").write_bytes(b"foto")
    (out / "snapshots" / "b.jpg").write_bytes(b"foto")
    (out / "respaldos" / "nex_vision_2026-12-16.db").write_bytes(b"respaldo")
    (out / "logs" / "nex_vision.log").write_text("log")

    assert count_events(out / "nex_vision.db") == 3
    assert count_photos(out / "snapshots") == 2

    archive, moved = archive_records(out, now=datetime(2026, 12, 20, 9, 30, 0))

    assert archive == out / "respaldos" / "antes_de_empezar_de_cero_20261220-093000"
    assert set(moved) == {"nex_vision.db", "snapshots", "nex_vision_2026-12-16.db"}
    assert not (out / "nex_vision.db").exists()
    assert not (out / "snapshots").exists()
    assert not list((out / "respaldos").glob("nex_vision_*.db"))
    # Todo sigue guardado en la carpeta de archivo
    assert count_events(archive / "nex_vision.db") == 3
    assert count_photos(archive / "snapshots") == 2
    assert (archive / "respaldos_diarios" / "nex_vision_2026-12-16.db").read_bytes() == b"respaldo"
    # Los logs no se tocan
    assert (out / "logs" / "nex_vision.log").exists()
    assert count_events(out / "nex_vision.db") == 0


def test_sin_registros_no_hace_nada(tmp_path):
    archive, moved = archive_records(tmp_path / "output")
    assert archive is None and moved == []
    assert count_events(tmp_path / "no_existe.db") == 0
    assert count_photos(tmp_path / "no_existe") == 0

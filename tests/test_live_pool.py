"""
Pruebas del monitoreo simultaneo de varias camaras (src/live/pool.py) y de su
arranque automatico, con camaras y detector simulados.

Uso:
    python -m pytest tests/test_live_pool.py -v
"""

import json
import sys
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "tests"))

from fastapi.testclient import TestClient

import src.api.main as api
from src.config import cameras as cameras_cfg
from src.db.database import create_session_factory
from src.live.monitor import LiveMonitor
from src.live.pool import DEMO_KEY, CameraMonitorPool
from test_live_monitor import FakeTracker, fake_reader_factory, wait_until

CAMS = {
    "cocina_1": "rtsp://admin:A@10.0.0.1/ch1",
    "cocina_2": "rtsp://admin:B@10.0.0.2/ch1",
    "almacen": "rtsp://admin:C@10.0.0.3/ch1",
}
ZONES = "config/zones/cocina_1.json"


@pytest.fixture
def pool(tmp_path):
    FakeTracker.load_delay = 0.0
    db = create_session_factory(db_path=tmp_path / "pool.db")
    readers = fake_reader_factory({url: 40 + 60 * i for i, url in enumerate(CAMS.values())})

    def make_monitor():
        return LiveMonitor(snapshots_dir=tmp_path / "snaps", tracker_factory=FakeTracker,
                           reader_factory=readers, session_factory=db, stop_timeout=0.3)

    p = CameraMonitorPool(tmp_path / "snaps", monitor_factory=make_monitor)
    yield p
    p.stop_all()


def start_all(pool, max_fps=None):
    for cam, url in CAMS.items():
        pool.start(cam, url, cam, "models/x.pt", ZONES, max_fps=max_fps)


def test_las_tres_camaras_cuentan_a_la_vez(pool):
    start_all(pool)
    assert wait_until(lambda: all(pool.status(c)["conexion"] == "en_vivo" for c in CAMS))
    assert sorted(pool.running_keys()) == sorted(CAMS)
    status = pool.status_all()
    assert status["camaras_en_vivo"] == 3
    assert set(status["monitores"]) == set(CAMS)
    assert "Clave" not in json.dumps(status)  # claves RTSP ocultas


def test_detener_una_no_afecta_a_las_demas(pool):
    start_all(pool)
    assert wait_until(lambda: len(pool.running_keys()) == 3)
    pool.stop("cocina_2")
    assert not pool.is_running("cocina_2")
    time.sleep(0.3)
    assert pool.is_running("cocina_1") and pool.is_running("almacen")


def test_demo_no_interrumpe_el_conteo_en_vivo(pool):
    start_all(pool)
    assert wait_until(lambda: len(pool.running_keys()) == 3)
    pool.start(DEMO_KEY, CAMS["cocina_1"], "cocina_1", "models/x.pt", ZONES)
    assert pool.focus == DEMO_KEY
    assert wait_until(lambda: pool.is_running(DEMO_KEY))
    assert len([k for k in pool.running_keys() if k != DEMO_KEY]) == 3
    # la demo no cuenta como camara en vivo
    assert wait_until(lambda: pool.status_all()["camaras_en_vivo"] == 3)


def test_cada_camara_transmite_su_propia_imagen(pool):
    start_all(pool)
    assert wait_until(lambda: all(pool.status(c)["conexion"] == "en_vivo" for c in CAMS))
    time.sleep(0.3)
    frames = {cam: pool.latest_jpeg(cam) for cam in CAMS}
    assert all(frames.values())
    assert len(set(frames.values())) == 3


def test_limite_de_fps_por_camara(pool):
    pool.start("cocina_1", CAMS["cocina_1"], "cocina_1", "models/x.pt", ZONES, max_fps=5)
    session = pool._get("cocina_1").session
    assert wait_until(lambda: session.connection == "en_vivo")
    time.sleep(1.5)
    # La camara simulada entrega ~200 frames/s; con el limite se analizan ~5 por segundo
    assert 3 <= session.fps_actual <= 7
    assert pool.status("cocina_1")["fps_maximo"] == 5


def test_modo_visual_comun(pool):
    start_all(pool)
    pool.set_display("tecnica", False)
    assert all(pool._get(c).view_mode == "tecnica" and not pool._get(c).show_zones for c in CAMS)


# ---------------------------------------------------------------------
# Arranque automatico y API
# ---------------------------------------------------------------------
def write_cameras(tmp_path, monkeypatch, cameras, **extra):
    path = tmp_path / "cameras.json"
    path.write_text(json.dumps({"camaras": cameras, **extra}), encoding="utf-8")
    monkeypatch.setattr(cameras_cfg, "CAMERAS_CONFIG_PATH", path)


def test_arranque_automatico_solo_camaras_activas_con_rtsp(tmp_path, monkeypatch):
    write_cameras(tmp_path, monkeypatch, [
        {"id": "cocina_1", "rtsp_url": CAMS["cocina_1"], "activa": True},
        {"id": "cocina_2", "rtsp_url": "", "activa": True},           # sin RTSP
        {"id": "almacen", "rtsp_url": CAMS["almacen"], "activa": False},  # desactivada
    ])
    started = []
    monkeypatch.setattr(api, "start_camera", lambda cam_id, *a, **k: started.append(cam_id) or cam_id)
    assert api.autostart_cameras() == ["cocina_1"]
    assert started == ["cocina_1"]


def test_arranque_automatico_desactivable(tmp_path, monkeypatch):
    write_cameras(tmp_path, monkeypatch, [{"id": "cocina_1", "rtsp_url": CAMS["cocina_1"]}],
                  monitoreo_automatico=False)
    monkeypatch.setattr(api, "start_camera", lambda *a, **k: pytest.fail("no debia arrancar"))
    assert api.autostart_cameras() == []


def test_una_camara_con_error_no_frena_a_las_demas(tmp_path, monkeypatch):
    write_cameras(tmp_path, monkeypatch, [
        {"id": "cocina_1", "rtsp_url": CAMS["cocina_1"]},
        {"id": "cocina_2", "rtsp_url": CAMS["cocina_2"]},
    ])

    def fake_start(cam_id, *a, **k):
        if cam_id == "cocina_1":
            raise RuntimeError("modelo no encontrado")
        return cam_id

    monkeypatch.setattr(api, "start_camera", fake_start)
    assert api.autostart_cameras() == ["cocina_2"]


def test_limite_de_fps_configurable(tmp_path, monkeypatch):
    write_cameras(tmp_path, monkeypatch, [], max_fps_por_camara=2.5)
    assert api.max_fps_per_camera() == 2.5
    write_cameras(tmp_path, monkeypatch, [])
    assert api.max_fps_per_camera() == api.DEFAULT_MAX_FPS
    write_cameras(tmp_path, monkeypatch, [], max_fps_por_camara=0)
    assert api.max_fps_per_camera() is None  # 0 = sin limite


def test_api_stop_y_status(pool, monkeypatch):
    monkeypatch.setattr(api, "live_monitors", pool)
    start_all(pool)
    assert wait_until(lambda: len(pool.running_keys()) == 3)
    client = TestClient(api.app, client=("127.0.0.1", 50000))
    status = client.get("/api/live/status").json()
    assert set(status["monitores"]) == set(CAMS)
    res = client.post("/api/live/stop", json={"camera_id": "almacen"})
    assert res.status_code == 200
    assert sorted(pool.running_keys()) == ["cocina_1", "cocina_2"]
    client.post("/api/live/stop", json={"todas": True})
    assert pool.running_keys() == []

"""
Pruebas de la base de datos SQLite, normalizacion de clases Nex y endpoints Multi-Camara.

Uso:
    python -m pytest tests/test_api.py -v
    python tests/test_api.py
"""

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Usar una base de datos temporal de prueba en output/
TEST_DB_PATH = PROJECT_ROOT / "output" / "test_nex_vision.db"
TEST_DB_PATH.parent.mkdir(parents=True, exist_ok=True)  # output/ no existe en un clon nuevo
if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()
os.environ["NEX_DB_URL"] = f"sqlite:///{TEST_DB_PATH}"

from fastapi.testclient import TestClient
from src.api.main import app
from src.analysis.kitchen import normalize_class_name
from src.db.database import dispose_all_engines
from src.db.models import save_report_to_db

# Simula la propia PC del servidor (los demas equipos necesitan contrasena)
client = TestClient(app, client=("127.0.0.1", 50000))


def _cleanup_test_db():
    dispose_all_engines()
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture(scope="module", autouse=True)
def sample_data():
    """Con pytest: carga los datos de ejemplo una vez y borra la BD al terminar."""
    setup_sample_data()
    yield
    _cleanup_test_db()


def setup_sample_data():
    fixed_time = datetime(2026, 11, 22, 21, 30, 0)

    report_cam1 = {
        "camera_id": "cocina_1",
        "fuente": "videos/COCINA 1 VIDEO 1.mp4",
        "modelo": "models/custom/jarras_nex_v1.pt",
        "zonas_archivo": "config/zones/cocina_1.json",
        "frames_procesados": 1800,
        "duracion_video_s": 30.0,
        "tiempo_proceso_s": 12.0,
        "jarras_levantadas": 2,
        "jarras_devueltas": 1,
        "objetos_levantados_total": 3,
        "objetos_devueltos_total": 1,
        "eventos": [
            {
                "frame": 300,
                "time_s": 5.0,
                "track_id": 1,
                "class_name": "Jarra",
                "zone": "Mesa de Centro",
                "event_type": "salida",
            },
            {
                "frame": 420,
                "time_s": 7.0,
                "track_id": 1,
                "class_name": "Jarra",
                "zone": "Mesa de Centro",
                "event_type": "entrada",
            },
            {
                "frame": 600,
                "time_s": 10.0,
                "track_id": 2,
                "class_name": "Jarra",
                "zone": "Mesa de Centro",
                "event_type": "salida",
            },
            {
                "frame": 900,
                "time_s": 15.0,
                "track_id": 5,
                "class_name": "Taper",
                "zone": "Mesa de Centro",
                "event_type": "salida",
            },
        ],
    }

    report_cam2 = {
        "camera_id": "cocina_2",
        "fuente": "videos/COCINA 2 VIDEO 1.mp4",
        "modelo": "models/custom/jarras_nex_v1.pt",
        "zonas_archivo": "config/zones/cocina_2.json",
        "frames_procesados": 1800,
        "duracion_video_s": 30.0,
        "tiempo_proceso_s": 12.0,
        "jarras_levantadas": 0,
        "jarras_devueltas": 0,
        "objetos_levantados_total": 1,
        "objetos_devueltos_total": 0,
        "eventos": [
            {
                "frame": 500,
                "time_s": 8.33,
                "track_id": 9,
                "class_name": "Olla",
                "zone": "Mesa de Centro",
                "event_type": "salida",
            },
        ],
    }

    save_report_to_db(report_cam1, db_path=TEST_DB_PATH, created_at=fixed_time)
    save_report_to_db(report_cam2, db_path=TEST_DB_PATH, created_at=fixed_time)


def test_class_normalization():
    assert normalize_class_name("Jarra 1") == "Jarra"
    assert normalize_class_name("Jarra2") == "Jarra"
    assert normalize_class_name("Jarra5") == "Jarra"
    assert normalize_class_name("JarraLicuadora") == "Jarra Licuadora"
    assert normalize_class_name("Taper4") == "Taper"
    assert normalize_class_name("olla1") == "Olla"
    assert normalize_class_name("Vaso1") == "Vaso"
    assert normalize_class_name("CajaCerveza") == "Caja de Cerveza"
    # Fijos y personas deben ignorarse
    assert normalize_class_name("Persona1") is None
    assert normalize_class_name("Persona6") is None
    assert normalize_class_name("Microondas") is None
    assert normalize_class_name("Basurero") is None
    assert normalize_class_name("Licuadora2") is None


def test_list_events_and_camera_filters():
    res = client.get("/api/events")
    assert res.status_code == 200
    assert res.json()["total"] == 5

    # Filtrar solo cocina_1
    res_c1 = client.get("/api/events?camera_id=cocina_1")
    assert res_c1.status_code == 200
    assert res_c1.json()["total"] == 4

    # Filtrar solo cocina_2
    res_c2 = client.get("/api/events?camera_id=cocina_2")
    assert res_c2.status_code == 200
    assert res_c2.json()["total"] == 1
    assert res_c2.json()["eventos"][0]["class_name"] == "Olla"

    # Filtrar Jarra salida
    res_jar = client.get("/api/events?camera_id=cocina_1&class_name=Jarra&event_type=salida")
    assert res_jar.status_code == 200
    assert res_jar.json()["total"] == 2


def test_filtro_solo_jarras():
    """Selector "Solo jarras" del panel: se registran todos los objetos y se filtra al mostrar."""
    res = client.get("/api/events?solo_jarras=true")
    assert res.status_code == 200
    assert res.json()["total"] == 3
    assert {e["class_name"] for e in res.json()["eventos"]} == {"Jarra"}

    # Los numeros de arriba y el grafico usan el mismo filtro
    hr = client.get("/api/metrics/hourly?date=2026-11-22&solo_jarras=true").json()
    assert hr["solo_jarras"] is True
    assert hr["objetos_levantados_total"] == 2
    assert hr["jarras_levantadas_total"] == 2
    assert set(hr["totales_por_clase"]) == {"Jarra"}

    # La descarga para Excel tambien
    csv_res = client.get("/api/events/export.csv?solo_jarras=true")
    assert csv_res.status_code == 200
    lineas = [l for l in csv_res.text.strip().splitlines()[1:] if l]
    assert len(lineas) == 3 and all(";Jarra;" in l for l in lineas)
    assert "_jarras" in csv_res.headers["content-disposition"]

    # Sin el filtro se ven todos (Taper y Olla incluidos)
    assert client.get("/api/events").json()["total"] == 5


def _id_evento(class_name, event_type="salida"):
    eventos = client.get(f"/api/events?class_name={class_name}&event_type={event_type}").json()["eventos"]
    return eventos[0]["id"]


def test_marcar_como_error_no_cuenta_y_se_puede_desmarcar():
    """Boton "Marcar como error": el registro no se borra, pero deja de contar en numeros, grafico y CSV."""
    taper_id = _id_evento("Taper")
    base_hr = client.get("/api/metrics/hourly?date=2026-11-22").json()
    assert base_hr["objetos_levantados_total"] == 4
    cam1_antes = next(c for c in client.get("/api/cameras").json()["camaras"] if c["id"] == "cocina_1")

    try:
        res = client.post(f"/api/events/{taper_id}/error", json={"marcado": True})
        assert res.status_code == 200
        assert res.json()["evento"]["marcado_error"] is True
        assert res.json()["evento"]["marcado_error_en"]

        # La tabla lo sigue mostrando (tachado) y dice cuantos hay marcados
        lista = client.get("/api/events").json()
        assert lista["total"] == 5 and lista["marcados_error"] == 1
        assert next(e for e in lista["eventos"] if e["id"] == taper_id)["marcado_error"] is True

        # Filtro "Solo los marcados como error"
        solo = client.get("/api/events?errores=solo").json()
        assert solo["total"] == 1 and solo["eventos"][0]["id"] == taper_id
        assert client.get("/api/events?errores=excluir").json()["total"] == 4

        # Numeros y grafico: ya no cuenta
        hr = client.get("/api/metrics/hourly?date=2026-11-22").json()
        assert hr["objetos_levantados_total"] == 3
        assert hr["total_eventos"] == base_hr["total_eventos"] - 1
        assert "Taper" not in hr["totales_por_clase"]
        assert sum(h["objetos_levantados"] for h in hr["por_hora"]) == 3
        # Las jarras no cambian
        assert hr["jarras_levantadas_total"] == base_hr["jarras_levantadas_total"]

        # Excel (CSV): no aparece; con errores=solo se descargan solo los marcados
        csv_txt = client.get("/api/events/export.csv").text
        assert ";Taper;" not in csv_txt
        solo_csv = client.get("/api/events/export.csv?errores=solo")
        filas = [l for l in solo_csv.text.strip().splitlines()[1:] if l]
        assert len(filas) == 1 and ";Taper;" in filas[0]
        assert "_marcados_error" in solo_csv.headers["content-disposition"]

        # Contador de la ficha de la camara
        cam1 = next(c for c in client.get("/api/cameras").json()["camaras"] if c["id"] == "cocina_1")
        assert cam1["eventos_registrados"] == cam1_antes["eventos_registrados"] - 1
    finally:
        # Desmarcar: vuelve a contar como antes
        res = client.post(f"/api/events/{taper_id}/error", json={"marcado": False})
        assert res.status_code == 200
        assert res.json()["evento"]["marcado_error"] is False
        assert res.json()["evento"]["marcado_error_en"] is None

    assert client.get("/api/metrics/hourly?date=2026-11-22").json()["objetos_levantados_total"] == 4
    assert client.get("/api/events").json()["marcados_error"] == 0
    assert ";Taper;" in client.get("/api/events/export.csv").text


def test_marcar_como_error_errores_de_uso():
    assert client.post("/api/events/999999/error", json={"marcado": True}).status_code == 404
    assert client.get("/api/events?errores=cualquiera").status_code == 400
    assert client.get("/api/events/export.csv?errores=incluir").status_code == 400


def test_base_de_datos_vieja_se_actualiza_sin_perder_registros(tmp_path):
    """Una base creada antes del boton "Marcar como error" recibe las columnas nuevas al arrancar."""
    import sqlite3
    from src.db.database import create_session_factory
    from src.db.models import KitchenEvent

    db_file = tmp_path / "vieja.db"
    con = sqlite3.connect(db_file)
    con.executescript("""
        CREATE TABLE pipeline_runs (id INTEGER PRIMARY KEY, created_at DATETIME, camera_id VARCHAR,
            source VARCHAR NOT NULL, model VARCHAR NOT NULL, zones_file VARCHAR NOT NULL, mode VARCHAR,
            video_start DATETIME, start_time_estimated BOOLEAN, source_key VARCHAR,
            frames_processed INTEGER, video_duration_s FLOAT, process_time_s FLOAT,
            jarras_levantadas INTEGER, jarras_devueltas INTEGER,
            objetos_levantados_total INTEGER, objetos_devueltos_total INTEGER);
        CREATE TABLE kitchen_events (id INTEGER PRIMARY KEY, run_id INTEGER, created_at DATETIME,
            camera_id VARCHAR, mode VARCHAR, source VARCHAR NOT NULL, frame INTEGER NOT NULL,
            time_s FLOAT NOT NULL, track_id INTEGER NOT NULL, class_name VARCHAR NOT NULL,
            zone VARCHAR NOT NULL, event_type VARCHAR NOT NULL, snapshot_file VARCHAR);
        INSERT INTO kitchen_events (created_at, camera_id, mode, source, frame, time_s, track_id,
            class_name, zone, event_type, snapshot_file)
            VALUES ('2026-12-01 22:00:00', 'cocina_1', 'live', 'EN_VIVO', 10, 1.0, 3, 'Jarra',
            'Mesa de Centro', 'salida', '');
    """)
    con.close()

    try:
        db = create_session_factory(db_path=db_file)()
        try:
            ev = db.query(KitchenEvent).one()
            assert ev.marcado_error is False and ev.marcado_error_en is None
        finally:
            db.close()
    finally:
        dispose_all_engines()  # libera el archivo (Windows); la BD de prueba se reabre sola


def test_base_vieja_con_pedidos_simultaneos_al_arrancar(tmp_path):
    """Varios pedidos a la vez al arrancar no deben migrar dos veces ("duplicate column")."""
    import sqlite3
    import threading
    from src.db.database import create_session_factory

    db_file = tmp_path / "vieja2.db"
    con = sqlite3.connect(db_file)
    con.executescript("""
        CREATE TABLE kitchen_events (id INTEGER PRIMARY KEY, run_id INTEGER, created_at DATETIME,
            camera_id VARCHAR, mode VARCHAR, source VARCHAR NOT NULL, frame INTEGER NOT NULL,
            time_s FLOAT NOT NULL, track_id INTEGER NOT NULL, class_name VARCHAR NOT NULL,
            zone VARCHAR NOT NULL, event_type VARCHAR NOT NULL, snapshot_file VARCHAR);
    """)
    con.close()

    errores = []
    inicio = threading.Barrier(6)

    def abrir():
        inicio.wait()
        try:
            create_session_factory(db_path=db_file)
        except Exception as exc:  # noqa: BLE001
            errores.append(exc)

    hilos = [threading.Thread(target=abrir) for _ in range(6)]
    try:
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        assert errores == []
    finally:
        dispose_all_engines()


def test_panel_y_guia_no_quedan_en_cache():
    """Tras actualizar, el navegador debe pedir el panel nuevo (antes mostraba el viejo guardado)."""
    from src.api.main import DASHBOARD_DIST
    if not (DASHBOARD_DIST / "index.html").is_file():
        pytest.skip("dashboard/dist no compilado")
    res = client.get("/")
    assert res.status_code == 200 and res.headers["cache-control"] == "no-cache"
    guia = client.get("/guia.html")
    assert guia.status_code == 200 and guia.headers["cache-control"] == "no-cache"


def test_hourly_metrics_and_cameras():
    res = client.get("/api/metrics/hourly?date=2026-11-22&camera_id=cocina_1")
    assert res.status_code == 200
    data = res.json()
    assert data["jarras_levantadas_total"] == 2
    assert data["objetos_levantados_total"] == 3
    assert data["totales_por_clase"]["Jarra"]["levantados"] == 2
    assert data["totales_por_clase"]["Taper"]["levantados"] == 1

    # Verificar las 3 camaras de Nex configuradas
    cams_res = client.get("/api/cameras")
    assert cams_res.status_code == 200
    cams = cams_res.json()["camaras"]
    cam_ids = [c["id"] for c in cams]
    assert "cocina_1" in cam_ids
    assert "cocina_2" in cam_ids
    assert "almacen" in cam_ids


def test_runs_classes_and_swagger():
    res = client.get("/api/runs")
    assert res.status_code == 200
    assert res.json()["total"] == 2

    cls_res = client.get("/api/classes")
    assert cls_res.status_code == 200
    assert "Jarra" in cls_res.json()["clases"]

    docs = client.get("/docs")
    assert docs.status_code == 200


if __name__ == "__main__":
    setup_sample_data()
    for test in (
        test_class_normalization,
        test_list_events_and_camera_filters,
        test_hourly_metrics_and_cameras,
        test_runs_classes_and_swagger,
    ):
        test()
        print(f"OK  {test.__name__}")
    _cleanup_test_db()


def test_version_del_local_sin_pruebas_con_video(monkeypatch):
    """Con NEX_PRUEBAS_CON_VIDEO=0 (instalacion del local) no se puede subir, contar ni reproducir videos."""
    assert client.get("/api/status").json()["pruebas_con_video"] is True
    monkeypatch.setenv("NEX_PRUEBAS_CON_VIDEO", "0")
    assert client.get("/api/status").json()["pruebas_con_video"] is False
    assert client.get("/api/videos").json() == {"videos": [], "detalle": []}
    res = client.post("/api/videos/upload", files={"file": ("prueba.mp4", b"x", "video/mp4")})
    assert res.status_code == 403
    for ruta in ("/api/pipeline/start", "/api/pipeline/run"):
        res = client.post(ruta, json={"source": "videos/COCINA 1 VIDEO 1.mp4", "camera_id": "cocina_1"})
        assert res.status_code == 403, ruta
    res = client.post("/api/live/start", json={"source": "videos/COCINA 1 VIDEO 1.mp4", "camera_id": "cocina_1"})
    assert res.status_code == 403
    assert "no estan disponibles" in res.json()["detail"]

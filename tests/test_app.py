"""
Pruebas de la app de escritorio (app/) y de los archivos del Dashboard que se
sirven en la raiz (icono, manifest).

Uso:
    python -m pytest tests/test_app.py -v
"""

import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "app"))

from fastapi.testclient import TestClient

import servidor
import src.api.main as api


def load_pyw(name):
    """Importa un archivo .pyw (Python no lo reconoce como modulo por la extension)."""
    loader = SourceFileLoader(name, str(PROJECT_ROOT / "app" / f"{name}.pyw"))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_servidor_no_responde_en_puerto_libre(monkeypatch):
    monkeypatch.setattr(servidor, "STATUS_URL", "http://127.0.0.1:1/api/status")
    assert servidor.server_responding(timeout=0.2) is False


def test_pids_y_detener_sin_servidor(tmp_path, monkeypatch):
    monkeypatch.setattr(servidor, "PID_FILE", tmp_path / "servidor.pid")
    monkeypatch.setattr(servidor, "server_responding", lambda timeout=1.5: False)
    assert servidor.read_pids() == {}
    (tmp_path / "servidor.pid").write_text(json.dumps({"supervisor": 999999, "servidor": 999998}))
    assert servidor.read_pids()["servidor"] == 999998
    assert servidor.stop_server(timeout=0.5) is True
    assert not (tmp_path / "servidor.pid").exists()


def test_procesos_sin_ventana_en_windows(monkeypatch):
    monkeypatch.setattr(servidor, "IS_WINDOWS", True)
    flags = servidor.hidden_process_flags(detached=True)["creationflags"]
    assert flags & servidor.CREATE_NO_WINDOW and flags & servidor.DETACHED_PROCESS


def test_lanzador_usa_navegador_en_modo_app(monkeypatch):
    abrir = load_pyw("abrir_nex")
    calls = []
    monkeypatch.setattr(abrir, "browser_candidates", lambda: ["/usr/bin/msedge"])
    monkeypatch.setattr(abrir.subprocess, "Popen", lambda args, **kw: calls.append(args))
    assert abrir.open_app_window("http://localhost:8000") is True
    assert "--app=http://localhost:8000" in calls[0]


def test_lanzador_sin_edge_usa_el_navegador(monkeypatch):
    abrir = load_pyw("abrir_nex")
    opened = []
    monkeypatch.setattr(abrir, "browser_candidates", lambda: [])
    monkeypatch.setattr(abrir.webbrowser, "open", lambda url: opened.append(url) or True)
    assert abrir.open_app_window("http://localhost:8000") is True
    assert opened == ["http://localhost:8000"]


def test_icono_existe():
    assert (PROJECT_ROOT / "app" / "nex_vision.ico").is_file()
    assert (PROJECT_ROOT / "app" / "nex_vision.png").is_file()


@pytest.fixture
def dist(tmp_path, monkeypatch):
    (tmp_path / "manifest.webmanifest").write_text('{"name": "Nex Vision"}')
    (tmp_path / "favicon.png").write_bytes(b"png")
    (tmp_path / "secreto.txt").write_text("x")
    monkeypatch.setattr(api, "DASHBOARD_DIST", tmp_path)
    return TestClient(api.app, client=("127.0.0.1", 50000))


def test_archivos_de_la_raiz_del_dashboard(dist):
    res = dist.get("/manifest.webmanifest")
    assert res.status_code == 200 and "manifest" in res.headers["content-type"]
    assert dist.get("/favicon.png").status_code == 200
    assert dist.get("/secreto.txt").status_code == 404      # solo archivos permitidos
    assert dist.get("/api/status").status_code == 200        # no tapa las rutas de la API
    assert dist.get("/docs").status_code == 200

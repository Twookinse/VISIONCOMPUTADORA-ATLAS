"""
Servidor de Nex Vision en segundo plano (sin ventana de consola).

- Una sola instancia: si ya esta funcionando, no abre otra.
- Supervisor: si el servidor se cierra por un error, se vuelve a iniciar solo
  (esperando 5 s, 10 s, 20 s... hasta 60 s si falla seguido).
- Registro de actividad en output/logs/ (nex_vision.log y supervisor.log).

Lo usan el icono "Nex Vision" y el arranque automatico de Windows:
    pythonw app/servidor.py            iniciar (supervisor)
    python  app/servidor.py --stop     detener
    python  app/servidor.py --status   ver si esta funcionando
"""

import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.config.settings import load_env_file  # noqa: E402

load_env_file()  # Permite definir NEX_PORT / NEX_HOST en el archivo .env

PORT = int(os.environ.get("NEX_PORT", "8000"))
HOST = os.environ.get("NEX_HOST", "0.0.0.0")
OUTPUT_DIR = ROOT / "output"
LOG_DIR = OUTPUT_DIR / "logs"
PID_FILE = OUTPUT_DIR / "servidor.pid"
STATUS_URL = f"http://127.0.0.1:{PORT}/api/status"
APP_URL = f"http://localhost:{PORT}"

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

logger = logging.getLogger("nex.supervisor")


# ---------------------------------------------------------------------
# Utilidades (tambien las usan abrir_nex.pyw y detener_nex.pyw)
# ---------------------------------------------------------------------
def server_responding(timeout=1.5):
    """True si Nex Vision esta respondiendo en el puerto configurado."""
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=timeout) as res:
            return res.status == 200 and "Nex Vision" in res.read(2000).decode("utf-8", "ignore")
    except (OSError, ValueError):
        return False


def port_in_use():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def ensure_std_streams():
    """Con pythonw (sin consola) sys.stdout/stderr son None y algunas librerias fallan al escribir."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(LOG_DIR / "errores_servidor.log", "a", encoding="utf-8")


def setup_logging(name):
    ensure_std_streams()
    handler = RotatingFileHandler(LOG_DIR / f"{name}.log", maxBytes=5 * 1024 * 1024, backupCount=5,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    if sys.stderr is not None and sys.stderr.isatty():
        root.addHandler(logging.StreamHandler())


def hidden_process_flags(detached=False):
    """Banderas para que Windows no muestre una ventana de consola."""
    if not IS_WINDOWS:
        return {"start_new_session": detached}
    flags = CREATE_NO_WINDOW
    if detached:
        flags |= DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    return {"creationflags": flags}


def start_in_background():
    """Inicia el supervisor como proceso independiente (sin ventana)."""
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve())],
        cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, **hidden_process_flags(detached=True),
    )


def read_pids():
    try:
        return json.loads(PID_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stop_server(timeout=10.0):
    """Detiene el supervisor y el servidor. Devuelve True si quedo detenido."""
    pids = read_pids()
    for pid in (pids.get("supervisor"), pids.get("servidor")):
        if not pid:
            continue
        try:
            if IS_WINDOWS:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               **hidden_process_flags())
            else:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and server_responding(timeout=0.5):
        time.sleep(0.3)
    stopped = not server_responding(timeout=0.5)
    if stopped:
        PID_FILE.unlink(missing_ok=True)
    return stopped


# ---------------------------------------------------------------------
# Servidor (proceso hijo) y supervisor
# ---------------------------------------------------------------------
def run_worker():
    """Proceso que ejecuta la API y el Dashboard (lo inicia el supervisor)."""
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    setup_logging("nex_vision")
    import uvicorn

    from src.api.main import app

    logging.getLogger("nex").info("Servidor iniciando en %s:%s", HOST, PORT)
    uvicorn.run(app, host=HOST, port=PORT, log_config=None, access_log=False)


def run_supervisor():
    setup_logging("supervisor")
    if server_responding():
        logger.info("Nex Vision ya esta en funcionamiento: no se abre otra instancia")
        return 0
    if port_in_use():
        logger.error("El puerto %s esta ocupado por otro programa. Cierralo o cambia NEX_PORT.", PORT)
        return 1

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    state = {"child": None, "stopping": False}

    def on_signal(signum, _frame):
        state["stopping"] = True
        child = state["child"]
        if child and child.poll() is None:
            child.terminate()

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, on_signal)

    fast_failures = 0
    logger.info("Supervisor iniciado (pid %s)", os.getpid())
    while not state["stopping"]:
        started = time.monotonic()
        with open(LOG_DIR / "errores_servidor.log", "a", encoding="utf-8") as err:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--worker"],
                cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                **hidden_process_flags(),
            )
            state["child"] = child
            PID_FILE.write_text(json.dumps({"supervisor": os.getpid(), "servidor": child.pid}), encoding="utf-8")
            code = child.wait()
        if state["stopping"]:
            break
        fast_failures = fast_failures + 1 if time.monotonic() - started < 60 else 1
        delay = min(60, 5 * 2 ** (fast_failures - 1))
        logger.warning("El servidor se cerro (codigo %s). Se reinicia en %s s.", code, delay)
        for _ in range(delay * 10):
            if state["stopping"]:
                break
            time.sleep(0.1)

    PID_FILE.unlink(missing_ok=True)
    logger.info("Supervisor detenido")
    return 0


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--worker":
        run_worker()
    elif arg == "--stop":
        ok = stop_server()
        print("Nex Vision detenido" if ok else "No se pudo detener Nex Vision")
        sys.exit(0 if ok else 1)
    elif arg == "--status":
        running = server_responding()
        print(f"Nex Vision {'en funcionamiento' if running else 'detenido'} ({APP_URL})")
        sys.exit(0 if running else 1)
    else:
        sys.exit(run_supervisor())


if __name__ == "__main__":
    main()

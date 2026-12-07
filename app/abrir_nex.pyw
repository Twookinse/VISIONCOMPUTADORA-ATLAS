"""
Icono "Nex Vision": abre el panel en una ventana propia (sin barras de navegador).

Si el servidor no esta funcionando lo inicia en segundo plano y muestra una
pantalla de carga hasta que este listo. Si ya esta funcionando (por ejemplo,
porque arranco solo al encender la PC), abre el panel directamente.
"""

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import servidor  # noqa: E402

WINDOW_SIZE = "1440,900"


def browser_candidates():
    """Edge (viene con Windows) y Chrome, que permiten abrir una ventana tipo aplicacion."""
    found = [shutil.which(name) for name in ("msedge", "chrome", "google-chrome", "chromium")]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if not base:
            continue
        found += [
            str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"),
        ]
    return [p for p in dict.fromkeys(found) if p and Path(p).is_file()]


def open_app_window(url):
    """Abre `url` en una ventana de aplicacion con perfil propio; si no hay Edge/Chrome, en el navegador."""
    profile = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NexVision" / "ventana"
    for browser in browser_candidates():
        try:
            subprocess.Popen(
                [browser, f"--app={url}", f"--window-size={WINDOW_SIZE}", f"--user-data-dir={profile}",
                 "--no-first-run", "--no-default-browser-check"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **servidor.hidden_process_flags(detached=True),
            )
            return True
        except OSError:
            continue
    return webbrowser.open(url)


def wait_until_ready(timeout=180):
    """Espera a que el servidor responda mostrando una ventana de carga con el logo."""
    import threading
    import time

    state = {"ready": False, "done": False}

    def poll():
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not state["ready"]:
            state["ready"] = servidor.server_responding(timeout=1.0)
            if not state["ready"]:
                time.sleep(1.0)
        state["done"] = True

    threading.Thread(target=poll, daemon=True).start()
    try:
        import tkinter as tk
    except ImportError:  # Python sin Tkinter: esperar sin ventana
        while not state["done"]:
            time.sleep(0.5)
        return state["ready"]

    bg, fg, muted = "#3b4151", "#ffffff", "#c9ced6"
    root = tk.Tk()
    root.title("Nex Vision")
    root.overrideredirect(True)
    root.configure(bg=bg)
    w, h = 440, 300
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")
    root.attributes("-topmost", True)
    try:
        logo = tk.PhotoImage(file=str(APP_DIR / "nex_vision.png")).subsample(2)
        tk.Label(root, image=logo, bg=bg).pack(pady=(28, 8))
    except tk.TclError:
        pass
    tk.Label(root, text="Nex Vision", bg=bg, fg=fg, font=("Segoe UI", 20, "bold")).pack()
    status = tk.Label(root, text="Iniciando el sistema y las camaras", bg=bg, fg=muted, font=("Segoe UI", 11))
    status.pack(pady=(6, 0))
    start = time.monotonic()

    def tick():
        if state["ready"]:
            root.destroy()
            return
        if state["done"]:
            status.config(text="No se pudo iniciar. Revisa output/logs/ o llama a soporte.", fg="#fca130")
            root.after(6000, root.destroy)
            return
        dots = "." * (int(time.monotonic() - start) % 4)
        status.config(text=f"Iniciando el sistema y las camaras{dots}")
        root.after(400, tick)

    root.after(400, tick)
    root.mainloop()
    return state["ready"]


def main():
    if not servidor.server_responding():
        servidor.start_in_background()
        if not wait_until_ready():
            return
    open_app_window(servidor.APP_URL)


if __name__ == "__main__":
    main()

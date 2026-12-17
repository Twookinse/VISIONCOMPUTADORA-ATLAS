"""
Habilita ver el panel desde el celular u otras PCs del local (lo usa el instalador).

- Crea una contrasena al azar en .env (NEX_PASSWORD; usuario NEX_USER, "nex").
  Si ya habia una, la conserva.
- Abre el puerto del panel en el firewall de Windows (red privada). Necesita
  permisos de administrador (el instalador ya los tiene).
- Muestra el usuario y la contrasena, y los deja anotados en ACCESO_REMOTO.txt.
"""

import os
import secrets
import socket
import string
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
sys.path.insert(0, str(APP_DIR))

import servidor  # noqa: E402

ENV_FILE = ROOT / ".env"
NOTE_FILE = ROOT / "ACCESO_REMOTO.txt"
TITLE = "Nex Vision - Acceso desde el celular"


def read_env_lines():
    try:
        return ENV_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def get_value(lines, key):
    for line in lines:
        if line.strip().startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return ""


def set_value(lines, key, value):
    out, done = [], False
    for line in lines:
        if line.strip().startswith(key + "="):
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    return out


def local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.1.1", 80))  # no envia nada: solo elige la tarjeta de red
            return s.getsockname()[0]
    except OSError:
        return "IP_DE_ESTA_PC"


def main():
    lines = read_env_lines()
    user = get_value(lines, "NEX_USER") or "nex"
    password = get_value(lines, "NEX_PASSWORD")
    if not password:
        alphabet = string.ascii_letters + string.digits
        password = "".join(secrets.choice(alphabet) for _ in range(10))
        lines = set_value(lines, "NEX_PASSWORD", password)
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if os.name == "nt":
        subprocess.run(
            ["netsh", "advfirewall", "firewall", "delete", "rule", "name=Nex Vision"],
            capture_output=True, **servidor.hidden_process_flags(),
        )
        subprocess.run(
            ["netsh", "advfirewall", "firewall", "add", "rule", "name=Nex Vision", "dir=in", "action=allow",
             "protocol=TCP", f"localport={servidor.PORT}", "profile=private"],
            capture_output=True, **servidor.hidden_process_flags(),
        )

    url = f"http://{local_ip()}:{servidor.PORT}"
    text = (
        "Para ver el panel desde un celular conectado al WiFi del local:\n\n"
        f"Direccion:  {url}\n"
        f"Usuario:    {user}\n"
        f"Contrasena: {password}\n\n"
        "Anotalo. Tambien quedo guardado en ACCESO_REMOTO.txt, en la carpeta de Nex Vision."
    )
    NOTE_FILE.write_text(text + "\n", encoding="utf-8")
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40)
    else:
        print(text)


if __name__ == "__main__":
    main()

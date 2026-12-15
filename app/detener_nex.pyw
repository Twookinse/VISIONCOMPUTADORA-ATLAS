"""
Acceso "Detener Nex Vision": apaga el servidor y el conteo de las camaras
(para mantenimiento o actualizaciones). Pide confirmacion antes.
"""

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import servidor  # noqa: E402

TITLE = "Nex Vision"
MB_YESNO, MB_ICONWARNING, MB_ICONINFO, MB_DEFBUTTON2, IDYES = 0x04, 0x30, 0x40, 0x100, 6


def message(text, flags):
    """Cuadro de dialogo de Windows (en otros sistemas, mensaje por consola)."""
    if servidor.IS_WINDOWS:
        import ctypes

        return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)
    print(text)
    return IDYES


def main():
    if not servidor.server_responding():
        message("Nex Vision ya esta detenido.", MB_ICONINFO)
        return
    answer = message(
        "Se detendra Nex Vision y DEJARA DE CONTAR en todas las camaras hasta que se vuelva a abrir.\n\n"
        "Continuar?",
        MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2,
    )
    if answer != IDYES:
        return
    if servidor.stop_server():
        message("Nex Vision se detuvo correctamente.\nPara volver a iniciarlo, abre el icono Nex Vision.", MB_ICONINFO)
    else:
        message("No se pudo detener Nex Vision. Reinicia la PC o revisa output/logs/supervisor.log.", MB_ICONWARNING)


if __name__ == "__main__":
    main()

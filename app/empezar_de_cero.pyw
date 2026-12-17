"""
Acceso "Empezar de cero" (solo para quien instala el sistema, no para el personal):
quita los registros y fotos de las pruebas del dia de la instalacion.

Detiene Nex Vision, MUEVE la base de datos y las fotos a
output/respaldos/antes_de_empezar_de_cero_<fecha-hora>/ (no se borran) y lo
vuelve a iniciar con todo vacio. Pide confirmacion dos veces.
"""

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import servidor  # noqa: E402
from src.utils.empezar_de_cero import archive_records, count_events, count_photos  # noqa: E402

TITLE = "Nex Vision - Empezar de cero"
MB_YESNO, MB_ICONWARNING, MB_ICONINFO, MB_ICONERROR, MB_DEFBUTTON2, IDYES = 0x04, 0x30, 0x40, 0x10, 0x100, 6


def message(text, flags):
    """Cuadro de dialogo de Windows (en otros sistemas, mensaje por consola)."""
    if servidor.IS_WINDOWS:
        import ctypes

        return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)
    print(text)
    return IDYES


def main():
    output_dir = servidor.OUTPUT_DIR
    events = count_events(output_dir / "nex_vision.db")
    photos = count_photos(output_dir / "snapshots")
    if events == 0 and photos == 0:
        message("No hay registros ni fotos: el sistema ya esta en cero.", MB_ICONINFO)
        return
    question = (
        f"Se quitaran TODOS los registros ({events} movimientos) y {photos} fotos de evidencia, "
        "para empezar a contar desde cero.\n\n"
        "Usalo solo despues de las pruebas del dia de la instalacion.\n"
        "Nex Vision se detendra unos segundos y volvera a iniciarse.\n\n"
        "Continuar?"
    )
    if message(question, MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES:
        return
    if message("Seguro? Los numeros del panel volveran a 0.", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES:
        return

    was_running = servidor.server_responding()
    if was_running and not servidor.stop_server():
        message("No se pudo detener Nex Vision. No se cambio nada.", MB_ICONERROR)
        return
    try:
        archive, _moved = archive_records(output_dir)
    except OSError as exc:
        message(f"No se pudieron mover los registros: {exc}\n\nVuelve a intentarlo.", MB_ICONERROR)
        if was_running:
            servidor.start_in_background()
        return
    if was_running:
        servidor.start_in_background()
    where = f"\n\nLos registros anteriores se guardaron (no se borraron) en:\n{archive}" if archive else ""
    message(
        "Listo: el sistema empieza a contar desde cero." + where
        + ("\n\nNex Vision se esta iniciando de nuevo." if was_running else ""),
        MB_ICONINFO,
    )


if __name__ == "__main__":
    main()

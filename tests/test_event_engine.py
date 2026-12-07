"""
Pruebas del motor de eventos (sin video ni YOLO).

Las cajas usan duraciones realistas (los estados duran 1 s o mas) y varios
casos reproducen comportamientos REALES del detector medidos con el modelo
jarras_nex_v2.pt sobre cuadros de Nex (ver los comentarios "Caso real").
Las pruebas con el modelo real estan en tests/test_modelo_real.py.

Uso:
    python -m pytest tests/test_event_engine.py -v
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.events.zones import Zone
from src.events.event_engine import ZoneEventEngine

FPS = 30
W = H = 1000
SEC = FPS  # frames en 1 segundo

# Mesa = mitad inferior izquierda; lavado = mitad inferior derecha
mesa = Zone("mesa", "general", [[0, 0.5], [0.5, 0.5], [0.5, 1], [0, 1]])
lavado = Zone("lavado", "servicio", [[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1]])
# Estante que se superpone con la mesa en x = 0.4 .. 0.5
estante = Zone("estante", "general", [[0.4, 0.5], [0.7, 0.5], [0.7, 1], [0.4, 1]])


def box(tid, x, base, h=80, cls="Jarra"):
    """Deteccion completa: centro x, base (y inferior), borde superior y altura."""
    return {"track_id": tid, "class_name": cls, "cx": x, "cy": base, "top": base - h, "h": h}


def run(frames, zones=(mesa,), size=(W, H), **options):
    """frames: lista por frame de listas de detecciones (lista vacia = nada visible)."""
    engine = ZoneEventEngine(list(zones), min_frames=3, **options)
    out = []
    for i, dets in enumerate(frames):
        out += [(e.track_id, e.zone, e.event_type) for e in engine.update(dets, i, FPS, *size)]
    return out, engine


def hold(seconds, *dets):
    return [list(dets)] * int(seconds * SEC)


def kinds(events):
    return [(zone, kind) for _, zone, kind in events]


# ---------------------------------------------------------------------
# Comportamiento basico
# ---------------------------------------------------------------------
def test_levantar_fuera_de_la_mesa_y_devolver():
    frames = hold(2, box(1, 300, 800)) + hold(1.5, box(1, 300, 300)) + hold(3, box(1, 300, 800))
    assert kinds(run(frames)[0]) == [("mesa", "salida"), ("mesa", "entrada")]


def test_parpadeo_de_un_frame_no_cuenta():
    frames = hold(2, box(1, 300, 800)) + [[box(1, 300, 300)]] + hold(2, box(1, 300, 800))
    assert run(frames)[0] == []


def test_cambio_breve_menor_al_tiempo_minimo_no_cuenta():
    # 6 frames (0.2 s) "fuera": supera min_frames pero no el tiempo minimo (0.25 s)
    frames = hold(2, box(1, 300, 800)) + hold(0.2, box(1, 300, 300)) + hold(2, box(1, 300, 800))
    assert run(frames)[0] == []


def test_aparece_fuera_no_cuenta():
    assert run(hold(3, box(1, 300, 300)))[0] == []


def test_traslado_de_mesa_a_lavado():
    frames = hold(2, box(1, 200, 800)) + hold(0.5, box(1, 500, 300)) + hold(3, box(1, 800, 800))
    assert kinds(run(frames, zones=(mesa, lavado))[0]) == [("mesa", "salida"), ("lavado", "entrada")]


def test_zonas_superpuestas_un_solo_evento():
    # En la interseccion mesa/estante sigue en la mesa; al levantarla, UNA salida
    frames = (hold(2, box(1, 300, 800)) + hold(2, box(1, 450, 800)) + hold(2, box(1, 450, 300)))
    assert kinds(run(frames, zones=(mesa, estante))[0]) == [("mesa", "salida")]


def test_temblor_en_el_borde_no_cuenta():
    # Apoyada en el borde de la mesa (y=500); la caja tiembla +-4 px en tramos de 0.2 s
    jitter = ([496] * 6 + [503] * 6 + [495] * 6 + [504] * 6) * 8
    frames = hold(1, box(1, 300, 520)) + [[box(1, 300, y)] for y in jitter]
    assert run(frames)[0] == []


# ---------------------------------------------------------------------
# Elevacion: levantar SIN que la base salga del poligono de la mesa
# ---------------------------------------------------------------------
def test_levantar_sobre_la_mesa_cuenta_aunque_no_salga_del_poligono():
    # La caja completa sube 80 px (1 altura) y vuelve, siempre dentro de la mesa
    frames = hold(2, box(1, 300, 800)) + hold(1.5, box(1, 300, 720)) + hold(3, box(1, 300, 800))
    assert kinds(run(frames)[0]) == [("mesa", "salida"), ("mesa", "entrada")]


def test_levantar_y_dejar_en_otro_lugar_de_la_mesa():
    # Se apoya mas atras (mas arriba en la imagen): "devuelto" cuando queda quieta 2 s
    frames = hold(2, box(1, 300, 800)) + hold(0.7, box(1, 300, 700)) + hold(3, box(1, 350, 680))
    assert kinds(run(frames)[0]) == [("mesa", "salida"), ("mesa", "entrada")]


def test_sostenida_en_el_aire_y_llevada_no_es_devuelta():
    frames = hold(2, box(1, 300, 800)) + hold(1, box(1, 300, 700)) + hold(1, box(1, 300, 300))
    assert kinds(run(frames)[0]) == [("mesa", "salida")]


def test_deslizar_por_la_mesa_no_cuenta():
    frames = hold(1, box(1, 300, 800)) + [[box(1, 300 + 5 * i, 800)] for i in range(40)] + hold(2, box(1, 500, 800))
    assert run(frames)[0] == []


def test_temblor_vertical_normal_no_cuenta():
    jitter = [800, 790, 806, 785, 798, 812, 788] * 20  # +-15 px, caja completa
    assert run([[box(1, 300, y)] for y in jitter])[0] == []


# ---------------------------------------------------------------------
# Casos reales del detector (medidos con jarras_nex_v2.pt en cuadros de Nex)
# ---------------------------------------------------------------------
def test_caso_real_caja_que_cambia_de_alto_no_es_levantamiento():
    # Caso real (Cocina 2, jarra quieta): el borde superior queda fijo (y=204) y la base
    # salta entre 235 y 260 cuadro a cuadro. Antes se contaba como "levantado".
    bases = [250, 246, 258, 235, 252, 260, 240, 247, 256, 236, 249, 261] * 12
    frames = [[{"track_id": 16, "class_name": "Jarra", "cx": 207, "cy": b, "top": 204, "h": b - 204}]
              for b in bases]
    zona = Zone("mesa", "general", [[0, 0.44], [1, 0.44], [1, 1], [0, 1]])  # borde en y=225 (frame 512)
    assert run(frames, zones=(zona,), size=(512, 512))[0] == []


def test_caso_real_base_cruza_el_borde_sin_que_el_objeto_se_mueva():
    # Caso real: misma jarra, caja corta (base 233, FUERA de la zona) y caja alta (base 250,
    # DENTRO), alternando en tramos. El objeto no se mueve: no hay salida ni entrada.
    zona = Zone("mesa", "general", [[0, 0.46], [1, 0.46], [1, 1], [0, 1]])  # borde en y=235.5
    tramos = ([250] * 20 + [233] * 25 + [252] * 20 + [233] * 30) * 3
    frames = [[{"track_id": 16, "class_name": "Jarra", "cx": 207, "cy": b, "top": 204, "h": b - 204}]
              for b in tramos]
    assert run(frames, zones=(zona,), size=(512, 512))[0] == []


def test_caso_real_mano_tapa_la_base():
    # La mitad inferior queda tapada 1.5 s: la base "sube" pero el borde superior no
    frames = (hold(2, box(1, 300, 800)) + hold(1.5, {**box(1, 300, 760, h=40), "top": 720})
              + hold(2, box(1, 300, 800)))
    assert run(frames)[0] == []


def test_caso_real_taper_vecino_no_hereda_el_estado():
    # Caso real (Cocina 2): un taper de la "Mesa de apoyo" deja de verse y aparece OTRO taper
    # a 98 px en la "Mesa de Centro". Antes heredaba su estado y se contaba salida + entrada.
    apoyo = Zone("apoyo", "general", [[0, 0.40], [0.2, 0.40], [0.2, 0.6], [0, 0.6]])
    centro = Zone("centro", "general", [[0.2, 0.40], [0.6, 0.40], [0.6, 0.6], [0.2, 0.6]])
    a = {"track_id": 22, "class_name": "Taper", "cx": 51, "cy": 260, "top": 224, "h": 36}
    b = {"track_id": 33, "class_name": "Taper", "cx": 148, "cy": 275, "top": 247, "h": 28}
    frames = hold(2, a) + [[]] * 10 + hold(3, b)
    assert run(frames, zones=(apoyo, centro), size=(512, 512))[0] == []


# ---------------------------------------------------------------------
# Cambios de ID del tracker
# ---------------------------------------------------------------------
def test_cambio_de_id_cerca_conserva_la_zona():
    # Una persona tapa la jarra; vuelve con otro ID casi en el mismo lugar: sin eventos
    frames = hold(2, box(1, 300, 800)) + [[]] * 15 + hold(2, box(2, 305, 802))
    events, engine = run(frames)
    assert events == [] and engine.tracked_count == 1


def test_cambio_de_id_al_levantar_cuenta_la_salida():
    # La mano tapa la jarra al tomarla; reaparece levantada con otro ID, cerca (< 1.5 alturas)
    frames = hold(2, box(1, 300, 520)) + [[]] * 10 + hold(2, box(2, 300, 430))
    assert kinds(run(frames)[0]) == [("mesa", "salida")]


def test_no_hereda_de_otra_clase():
    frames = hold(2, box(1, 300, 520)) + [[]] * 10 + hold(2, box(2, 300, 430, cls="Vaso"))
    assert run(frames)[0] == []


def test_no_hereda_de_un_objeto_que_sigue_visible():
    frames = hold(2, box(1, 300, 520)) + hold(2, box(1, 300, 520), box(2, 340, 440))
    assert run(frames)[0] == []


def test_no_hereda_despues_del_tiempo_limite():
    frames = hold(2, box(1, 300, 520)) + [[]] * 300 + hold(2, box(2, 300, 430))
    assert run(frames, lost_seconds=2.0)[0] == []


# ---------------------------------------------------------------------
# Memoria
# ---------------------------------------------------------------------
def test_memoria_acotada_en_sesiones_largas():
    frames = [[box(i, 300, 800)] for i in range(10_000)]
    _, engine = run(frames, zones=(mesa, lavado), lost_seconds=6.0)
    assert engine.tracked_count <= 6 * FPS + 1


def test_mismo_id_que_vuelve_conserva_su_estado():
    frames = hold(2, box(1, 300, 800)) + [[]] * 30 + hold(2, box(1, 300, 800))
    events, engine = run(frames)
    assert events == [] and engine.tracked_count == 1


if __name__ == "__main__":
    tests = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"OK  {test.__name__}")

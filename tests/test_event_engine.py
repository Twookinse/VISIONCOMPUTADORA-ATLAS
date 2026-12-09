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
    # El Vaso esta a 90 px de donde estaba la jarra (no ocupa su lugar): se prueba solo el cambio de ID
    frames = hold(2, box(1, 300, 520)) + [[]] * 10 + hold(2, box(2, 300, 430, cls="Vaso"))
    assert run(frames, vanish_seconds=None)[0] == []


def test_no_hereda_de_un_objeto_que_sigue_visible():
    frames = hold(2, box(1, 300, 520)) + hold(2, box(1, 300, 520), box(2, 340, 440))
    assert run(frames)[0] == []


def test_no_hereda_despues_del_tiempo_limite():
    frames = hold(2, box(1, 300, 520)) + [[]] * 300 + hold(2, box(2, 300, 430))
    assert run(frames, lost_seconds=2.0, vanish_seconds=None)[0] == []


# ---------------------------------------------------------------------
# Levantado que se pierde en el aire (regla 7)
# ---------------------------------------------------------------------
def start_lift(tid, x, base, h=80):
    """La jarra empieza a subir (30 px = 0,375 alturas: menos que lo que pide la regla 6) y se pierde."""
    return hold(0.2, box(tid, x, base - 30, h))


def test_se_pierde_subiendo_y_vuelve_cuenta_levantado_y_devuelto():
    # Caso real (COCINA 1, 353-359 s): la jarra blanca sube 0,6 s, el detector la pierde y no la
    # ve en la mano 5 s mientras la vierten; reaparece en su lugar con otro ID.
    frames = hold(3, box(1, 300, 800)) + start_lift(1, 300, 800) + [[]] * (5 * SEC) + hold(3, box(2, 302, 805))
    events, engine = run(frames)
    assert kinds(events) == [("mesa", "salida"), ("mesa", "entrada")]
    assert engine.tracked_count == 1


def test_la_salida_tiene_la_hora_en_que_dejo_de_verse():
    engine = ZoneEventEngine([mesa], min_frames=3)
    frames = hold(3, box(1, 300, 800)) + start_lift(1, 300, 800) + [[]] * (3 * SEC)
    events = [e for i, dets in enumerate(frames) for e in engine.update(dets, i, FPS, W, H)]
    last_seen = 3 * SEC + int(0.2 * SEC) - 1
    assert [(e.event_type, e.time_s) for e in events] == [("salida", round(last_seen / FPS, 2))]
    assert events[0].frame == last_seen


def test_desaparecer_sin_moverse_no_cuenta():
    # Caso real (validacion COCINA 1, 0-290 s): una persona se para delante de la mesa y tapa
    # varios objetos quietos unos segundos; o el detector deja de ver un cuchillo que sigue ahi.
    # Sin exigir movimiento daba 24 eventos falsos en ese tramo.
    frames = hold(3, box(1, 300, 800)) + [[]] * (5 * SEC) + hold(3, box(2, 302, 805))
    assert run(frames)[0] == []


def test_perdida_corta_no_cuenta():
    frames = hold(3, box(1, 300, 800)) + start_lift(1, 300, 800) + [[]] * int(1.5 * SEC) + hold(3, box(2, 302, 805))
    assert run(frames)[0] == []


def test_objeto_que_parpadea_no_cuenta_al_desaparecer():
    # Caso real (quieta_cocina_2b): una jarra con detecciones debiles se ve 1 de cada 3 cuadros
    # y luego deja de verse unos segundos sin que nadie la toque.
    blink = [[box(1, 300, 800)] if i % 3 == 0 else [box(9, 700, 700)] for i in range(3 * SEC)]
    frames = blink + hold(4, box(9, 700, 700))
    assert run(frames)[0] == []


def test_si_otro_objeto_ocupa_su_lugar_no_cuenta():
    # Caso real (levantar_jarra): un "Vaso" falso aparece sobre la jarra levantada, se mueve con
    # ella y desaparece cuando la jarra vuelve a su lugar: ahi hay un objeto, no se llevaron nada.
    vaso = hold(3, box(1, 300, 800, h=30, cls="Vaso")) + hold(0.2, box(1, 300, 788, h=30, cls="Vaso"))
    frames = vaso + hold(4, box(2, 300, 815, h=60))
    assert [e for e in run(frames)[0] if e[0] == 1] == []


def test_si_la_caja_de_otro_objeto_tapa_su_lugar_no_cuenta():
    # Un objeto grande (ej. un taper sostenido delante) tapa la jarra 4 s justo cuando se movia;
    # su centro esta lejos pero su caja cubre el lugar: no se puede saber si la jarra sigue ahi.
    big = {"track_id": 7, "class_name": "Taper", "cx": 400, "cy": 900, "top": 600, "h": 300,
           "box": (250, 600, 550, 900)}
    frames = hold(3, box(1, 300, 800)) + start_lift(1, 300, 800) + hold(4, big) + hold(3, box(1, 300, 800))
    assert [e for e in run(frames)[0] if e[0] == 1] == []


def test_desaparicion_sin_altura_no_aplica():
    # Sin top/h (motor generico) no hay posicion de reposo: la regla 7 no se usa
    frames = [[{"track_id": 1, "class_name": "Jarra", "cx": 300, "cy": 800}]] * (3 * SEC) + [[]] * (4 * SEC)
    assert run(frames)[0] == []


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

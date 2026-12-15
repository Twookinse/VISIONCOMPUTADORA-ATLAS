"""Filtro de pares casi simultaneos de KitchenAnalyzer (src/analysis/kitchen.py).

Un "levantado" y un "devuelto" del mismo tipo de objeto, en la misma zona y lugar, a menos de
1 s, se anulan (caso real: la jarra de tapa naranja quieta, COCINA 1 a los 292 s, con dos cajas
del detector y el seguimiento saltando de una a otra). El motor se reemplaza por uno guionado.
"""
import numpy as np

from src.analysis.kitchen import KitchenAnalyzer
from src.events.event_engine import ZoneEvent

FPS = 20


class _Boxes(list):
    id = True  # hay objetos seguidos


class _Results:
    def __init__(self, t):
        self.boxes = _Boxes()
        self.orig_shape = (72, 128)
        self.orig_img = np.full((72, 128, 3), int(t * 10) % 256, dtype=np.uint8)  # el cuadro "dice" su hora


def evento(t, tipo, track_id=1, clase="Jarra", zona="Mesa de Centro"):
    return ZoneEvent(frame=int(t * FPS), time_s=t, track_id=track_id, class_name=clase, zone=zona,
                     event_type=tipo)


def correr(guion, posiciones=None, hasta=6.0, **opciones):
    """guion: {segundo: [eventos]}; posiciones: {track_id: (x, base, altura)}.

    Devuelve (analyzer, [(segundo en que se devolvio, evento)])."""
    analyzer = KitchenAnalyzer([], **opciones)
    guion = {round(t * FPS): evs for t, evs in guion.items()}
    analyzer.engine.update = lambda detections, frame_idx, *a, **k: guion.get(frame_idx, [])
    pos = posiciones or {}
    analyzer.engine.track_position = lambda tid: pos.get(tid, (100.0, 200.0, 50.0))
    devueltos = []
    for f in range(1, int(hasta * FPS) + 1):
        for ev in analyzer.update(_Results(f / FPS), {}, f, FPS):
            devueltos.append((f / FPS, ev))
    devueltos += [(None, ev) for ev in analyzer.flush()]
    return analyzer, devueltos


def test_par_casi_simultaneo_se_anula():
    a, devueltos = correr({1.0: [evento(1.0, "entrada", 150)], 1.05: [evento(1.05, "salida", 153)]})
    assert devueltos == [] and a.events == []
    assert len(a.cancelled) == 1


def test_par_de_un_cuarto_de_segundo_tambien_se_anula():
    a, _ = correr({1.0: [evento(1.0, "salida", 13)], 1.25: [evento(1.25, "entrada", 26)]})
    assert a.events == [] and len(a.cancelled) == 1


def test_levantar_y_devolver_de_verdad_se_registran():
    _, devueltos = correr({1.0: [evento(1.0, "salida")], 4.0: [evento(4.0, "entrada")]})
    assert [(e.event_type, e.time_s) for _, e in devueltos] == [("salida", 1.0), ("entrada", 4.0)]
    # Cada uno se registra 1 s despues de ocurrir (la espera del filtro)
    assert [t for t, _ in devueltos] == [2.0, 5.0]


def test_en_distinto_lugar_no_se_anula():
    a, _ = correr({1.0: [evento(1.0, "salida", 1)], 1.1: [evento(1.1, "entrada", 2)]},
                  posiciones={1: (100.0, 200.0, 50.0), 2: (400.0, 200.0, 50.0)})
    assert len(a.events) == 2 and a.cancelled == []


def test_otra_clase_u_otra_zona_no_se_anula():
    a, _ = correr({1.0: [evento(1.0, "salida", 1, clase="Taper")], 1.1: [evento(1.1, "entrada", 2)]})
    assert len(a.events) == 2
    b, _ = correr({1.0: [evento(1.0, "salida", 1, zona="Zona de Lavado")], 1.1: [evento(1.1, "entrada", 2)]})
    assert len(b.events) == 2


def test_dos_eventos_del_mismo_tipo_no_se_anulan():
    a, _ = correr({1.0: [evento(1.0, "salida", 1)], 1.1: [evento(1.1, "salida", 2)]})
    assert len(a.events) == 2


def test_la_foto_es_del_momento_del_evento():
    analyzer = KitchenAnalyzer([])
    analyzer.engine.update = lambda d, frame_idx, *a, **k: [evento(1.0, "salida")] if frame_idx == 20 else []
    analyzer.engine.track_position = lambda tid: (100.0, 200.0, 50.0)
    for f in range(1, 41):
        r = _Results(f / FPS)
        for ev in analyzer.update(r, {}, f, FPS):
            foto, resultados = analyzer.take_evidence(ev, r.orig_img, r)
            assert f == 40  # se registro 1 s despues
            assert int(foto[0, 0, 0]) == 10 and resultados is not r  # pero la foto es la del segundo 1


def test_al_terminar_se_registra_lo_pendiente():
    a, devueltos = correr({5.8: [evento(5.8, "salida")]}, hasta=6.0)
    assert [(t, e.time_s) for t, e in devueltos] == [(None, 5.8)]
    assert len(a.events) == 1


def test_sin_filtro_registra_al_instante():
    a, devueltos = correr({1.0: [evento(1.0, "entrada", 150)], 1.05: [evento(1.05, "salida", 153)]},
                          pair_window_s=None)
    assert [t for t, _ in devueltos] == [1.0, 1.05]
    assert a.cancelled == []

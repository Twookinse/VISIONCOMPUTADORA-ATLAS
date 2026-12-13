"""
Pruebas con la salida REAL del detector (sin necesitar el modelo ni los videos).

tests/fixtures/detector_real/ contiene, cuadro a cuadro, las cajas que entrego
YOLO (jarras_nex_v2.pt) + ByteTrack sobre escenas armadas con cuadros reales de
Nex (con ruido de camara y recompresion JPEG):

- quieta_cocina_2 / quieta_cocina_2b: nada se mueve. Incluyen los problemas
  reales que generaban registros falsos: una jarra vista como dos cajas (una
  corta y una alta) cuyo borde inferior salta cuadro a cuadro, y tapers
  vecinos que aparecen y desaparecen.
- levantar_jarra: una jarra real se levanta sobre la Mesa de Centro (sin salir
  del poligono) y se devuelve.
- mano_tapa_base: una mano tapa la mitad inferior de una jarra quieta.
- jarra_en_la_mano_v4 / _v2: tramos del video REAL de COCINA 1 (con jarras_nex_v4 y v2) en que una
  persona agarra una jarra de la Mesa de Centro, la vierte 5-6 s sin que el detector la vea y la
  devuelve (regla 7 del motor: levantado por desaparicion).

La grabacion se reproduce a traves del mismo KitchenAnalyzer y motor de eventos
que usa el sistema. Si se cambia la logica de conteo, estas pruebas dicen si
vuelven los registros falsos o si se pierde el levantamiento.

Uso:
    python -m pytest tests/test_detector_real.py -v
"""

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.analysis.kitchen import KitchenAnalyzer
from src.events.zones import load_zones

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "detector_real"


class _Box:
    def __init__(self, cls_id, track_id, xyxy, conf):
        self.cls = [cls_id]
        self.id = [track_id]
        self.xyxy = [np.array(xyxy, dtype=float)]
        self.conf = [conf]


class _Boxes(list):
    id = True  # hay objetos seguidos


class _Results:
    def __init__(self, boxes, shape):
        self.boxes = _Boxes(boxes)
        self.orig_shape = shape


def replay(name, **analyzer_options):
    """Reproduce una grabacion y devuelve los eventos [(clase, tipo, zona, segundo)]."""
    data = json.loads(gzip.decompress((FIXTURES / f"{name}.json.gz").read_bytes()))
    names = sorted({d[1] for frame in data["frames"] for d in frame})
    class_ids = {n: i for i, n in enumerate(names)}
    analyzer = KitchenAnalyzer(load_zones(PROJECT_ROOT / data["zonas"]), jar_classes=None,
                               min_frames=4, **analyzer_options)
    shape = (data["alto"], data["ancho"])
    for i, frame in enumerate(data["frames"], start=1):
        boxes = [_Box(class_ids[d[1]], d[0], d[2:6], d[6]) for d in frame]
        if boxes:
            analyzer.update(_Results(boxes, shape), dict(enumerate(names)), i, data["fps"])
    analyzer.flush()  # como el sistema al terminar un video
    return [(e.class_name, e.event_type, e.zone, e.time_s) for e in analyzer.events]


@pytest.mark.parametrize("escena", ["quieta_cocina_2", "quieta_cocina_2b"])
def test_escena_quieta_no_genera_registros(escena):
    # Nada se mueve: cualquier evento es un registro falso como el reportado en el panel
    assert replay(escena) == []


def test_mano_que_tapa_la_base_no_es_levantamiento():
    assert replay("mano_tapa_base") == []


def test_jarra_que_se_pierde_al_agarrarla_v4_limite_conocido():
    # Video real (COCINA 1 VIDEO 1, 296-312 s): el senor agarra la jarra de tapa naranja y la vierte
    # 6 s; el detector la pierde EN EL MISMO INSTANTE en que la agarra (no llega a verse moverse).
    # Conteo manual: lev 302, dev 308. LIMITE CONOCIDO de la regla 7: sin movimiento previo no se
    # distingue de una persona que la tapa, asi que no se cuenta. Si esta prueba falla porque ahora
    # se cuenta la salida, verificar que no volvieron los falsos del tramo 0-290 s y actualizarla.
    events = replay("jarra_en_la_mano_v4")
    assert [e for e in events if e[1] == "salida"] == []
    # La unica "entrada" es la jarra blanca de al lado, cuya caja crece y cruza el borde del
    # poligono (problema anterior a la regla 7, anotado en CLAUDE.md)
    assert [(c, t) for c, t, _, _ in events] == [("Jarra", "entrada")]


def test_jarra_que_se_pierde_en_la_mano_v2():
    # Video real (COCINA 1 VIDEO 1, 348-362 s): la jarra blanca sube 0,6 s, se pierde y se vierte 5 s.
    # Conteo manual: lev 353, dev 359. Antes de la regla 7: ningun evento.
    events = replay("jarra_en_la_mano_v2")
    assert [(c, t, z) for c, t, z, _ in events] == [("Jarra", "salida", "Mesa de Centro"),
                                                    ("Jarra", "entrada", "Mesa de Centro")]
    assert 4.5 <= events[0][3] <= 6.0 and 10.5 <= events[1][3] <= 12.0


def test_levantar_jarra_sobre_la_mesa():
    events = replay("levantar_jarra")
    assert [(c, t) for c, t, _, _ in events] == [("Jarra", "salida"), ("Jarra", "entrada")]
    assert all(z == "Mesa de Centro" for _, _, z, _ in events)
    # La jarra empieza a subir a los 2.0 s y vuelve a bajar a los 5.0-6.0 s
    assert 2.0 < events[0][3] < 3.5 and 5.0 < events[1][3] < 7.5

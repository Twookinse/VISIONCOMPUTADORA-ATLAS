"""Clases que se registran ("clases_contadas" en config/cameras.json; por defecto todas).

Con jarras_nex_v5 se contaban solo jarras (8 de los 10 registros falsos eran tapers, botellas y bolsas);
con jarras_nex_v6 el usuario decidio volver a contar todo (16/12). La opcion permite limitarlo a jarras.
"""
import json

from src.analysis.kitchen import KitchenAnalyzer
from src.config import cameras as cameras_cfg
from src.events.event_engine import ZoneEvent

ROOT = cameras_cfg.PROJECT_ROOT


def config(tmp_path, **extra):
    path = tmp_path / "cameras.json"
    path.write_text(json.dumps({"modelo_default": "models/x.pt", "camaras": [], **extra}), encoding="utf-8")
    return path


def test_sin_la_opcion_se_cuentan_todas(tmp_path):
    assert cameras_cfg.get_counted_classes(config(tmp_path)) is None


def test_se_puede_elegir_las_clases_o_todas(tmp_path):
    assert cameras_cfg.get_counted_classes(config(tmp_path, clases_contadas=["Jarra", "Taper"])) == ["Jarra", "Taper"]
    assert cameras_cfg.get_counted_classes(config(tmp_path, clases_contadas="todas")) is None
    assert cameras_cfg.get_counted_classes(config(tmp_path, clases_contadas=[])) is None
    solo_jarras = config(tmp_path, clases_contadas=["Jarra", "Jarra Licuadora"])
    assert cameras_cfg.get_counted_classes(solo_jarras) == ["Jarra", "Jarra Licuadora"]


def test_la_plantilla_cuenta_todas(tmp_path):
    plantilla = ROOT / "config" / "cameras.example.json"
    assert json.loads(plantilla.read_text(encoding="utf-8"))["clases_contadas"] == "todas"
    assert cameras_cfg.get_counted_classes(plantilla) is None


class _Boxes(list):
    id = True


class _Results:
    boxes = _Boxes()
    orig_shape = (72, 128)


def evento(t, clase, tipo="salida", track_id=1):
    return ZoneEvent(frame=int(t * 20), time_s=t, track_id=track_id, class_name=clase, zone="Mesa de Centro",
                     event_type=tipo)


def correr(count_classes):
    analyzer = KitchenAnalyzer([], count_classes=count_classes)
    guion = {20: [evento(1.0, "Taper", track_id=1), evento(1.0, "Jarra", track_id=2)],
             60: [evento(3.0, "Jarra Licuadora", track_id=3), evento(3.0, "Botella", track_id=4)]}
    analyzer.engine.update = lambda d, frame_idx, *a, **k: guion.get(frame_idx, [])
    analyzer.engine.track_position = lambda tid: (100.0 * tid, 200.0, 50.0)
    for f in range(1, 121):
        analyzer.update(_Results(), {}, f, 20)
    analyzer.flush()
    return analyzer


def test_solo_se_registran_las_clases_contadas():
    a = correr(["Jarra", "Jarra Licuadora"])
    assert [e.class_name for e in a.events] == ["Jarra", "Jarra Licuadora"]
    assert sorted(e.class_name for e in a.uncounted) == ["Botella", "Taper"]
    resumen = a.summary()
    assert resumen["clases_contadas"] == ["Jarra", "Jarra Licuadora"] and resumen["eventos_otras_clases"] == 2
    assert resumen["objetos_levantados_total"] == 2


def test_sin_clases_contadas_se_registra_todo():
    a = correr(None)
    assert len(a.events) == 4 and a.uncounted == []
    assert a.summary()["clases_contadas"] == "todas"

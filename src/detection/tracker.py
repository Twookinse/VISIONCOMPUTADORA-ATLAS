"""
Wrapper de YOLO para deteccion con tracking de objetos.

A diferencia de detector.py (que analiza cada frame de forma independiente),
el tracker mantiene un ID unico por objeto entre frames consecutivos.
Internamente usa ByteTrack, que viene integrado en ultralytics.
"""

from pathlib import Path

from ultralytics import YOLO

# Confianza minima con la que ByteTrack sigue usando detecciones debiles para
# CONTINUAR objetos que ya estaba siguiendo (si su .yaml no indica otra).
DEFAULT_TRACK_LOW_THRESH = 0.1


def _track_low_thresh(tracker_type):
    """Lee track_low_thresh del .yaml del tracker (None si no se puede leer)."""
    path = Path(str(tracker_type))
    if not path.is_file():
        return None
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return float(data.get("track_low_thresh", DEFAULT_TRACK_LOW_THRESH))
    except Exception:  # noqa: BLE001 - un .yaml raro no debe impedir el conteo
        return None


class Tracker:
    """Detecta y rastrea objetos entre frames usando YOLO + ByteTrack.

    La diferencia con Detector es que aqui se usa model.track() en lugar
    de model.predict(). Esto activa el algoritmo de tracking que asigna
    un ID persistente a cada objeto.

    ByteTrack trabaja en dos etapas: las detecciones fuertes crean y continuan
    objetos, y las debiles (por ejemplo una jarra borrosa porque se esta moviendo
    o medio tapada por una mano) solo CONTINUAN objetos que ya seguia. Para que
    esa segunda etapa funcione, al detector se le pide todo desde
    track_low_thresh (0.1); los objetos nuevos siguen necesitando
    new_track_thresh (0.3 en config/trackers/bytetrack_cocina.yaml).

    Args:
        model_path: Ruta al archivo .pt del modelo YOLO.
        confidence: Confianza minima de las detecciones que se muestran cuando
            todavia no hay objetos seguidos (0.0 a 1.0).
        classes: Lista de IDs de clases COCO a detectar. None detecta todas.
        tracker_type: Algoritmo de tracking ("bytetrack.yaml" o ruta a un .yaml).
    """

    def __init__(self, model_path, confidence=0.25, classes=None,
                 tracker_type="bytetrack.yaml"):
        self.model = YOLO(str(model_path))
        self.confidence = confidence
        self.classes = classes
        self.tracker_type = tracker_type
        low = _track_low_thresh(tracker_type)
        self.detect_conf = min(confidence, low) if low is not None else confidence

        # Mapeo de IDs a nombres de clase
        self.class_names = self.model.names

    def track(self, frame):
        """Ejecuta deteccion + tracking sobre un frame.

        Debe llamarse sobre frames consecutivos del mismo video
        para que el tracking funcione correctamente.

        Args:
            frame: Imagen en formato numpy array (BGR).

        Returns:
            Objeto Results de ultralytics con las detecciones.
            Ademas de boxes.xyxy, boxes.cls y boxes.conf,
            ahora boxes.id contiene el ID de tracking de cada objeto.
            boxes.id es None si no se pudo asignar ID en ese frame.
        """
        results = self.model.track(
            source=frame,
            conf=self.detect_conf,
            classes=self.classes,
            tracker=self.tracker_type,
            persist=True,
            verbose=False,
        )
        result = results[0]
        # Sin objetos seguidos, ultralytics devuelve las detecciones crudas: no mostrar las debiles
        boxes = result.boxes
        if boxes is not None and boxes.id is None and len(boxes) and self.detect_conf < self.confidence:
            result = result[boxes.conf >= self.confidence]
        return result

    def reset(self):
        """Reinicia el tracker (para comenzar un video nuevo).

        Sin esto, los IDs del video anterior se mezclan con el nuevo.
        """
        self.model = YOLO(str(self.model.ckpt_path))

    def get_class_name(self, class_id):
        """Devuelve el nombre de una clase dado su ID numerico."""
        return self.class_names.get(int(class_id), "desconocido")

"""
Motor de eventos de zona.

Recibe la posicion de cada objeto rastreado (por su ID) y detecta cuando
entra o sale de una zona. Es generico: no sabe nada de jarras ni cocinas,
solo de objetos y zonas. La interpretacion (ej: "salida de la mesa = jarra
levantada") se hace en src/analysis/.

Reglas:

1. UNA ubicacion por objeto. Cada objeto esta en una sola zona o "fuera"
   (en la mano, en el aire). Si las zonas se superponen, el objeto se queda en
   la zona donde ya estaba; si es nuevo, se elige la zona donde queda mas adentro.

2. Confirmacion por frames Y por tiempo. Un cambio solo se confirma si se
   mantiene min_frames frames seguidos y al menos min_seconds (0.25 s; elegido
   con un banco de pruebas: 0.15 s genera registros falsos y 0.35 s pierde la
   mitad de los levantamientos en que el detector pierde el objeto). Asi una caja
   que parpadea no genera eventos, analizando 20 imagenes por segundo (video) u 8
   (camara en vivo). Ojo: con pocas imagenes por segundo el motor ve al objeto
   subiendo en 1-2 cuadros antes de que el detector lo pierda y no puede contarlo
   (banco 16:9: 4/s -> 1/8 levantamientos, 7,5/s -> 4/8); por eso en vivo se
   analizan 8 por camara (DEFAULT_MAX_FPS en src/api/main.py).

3. Margen en los bordes (margin_ratio). Para SALIR de su zona el objeto debe
   alejarse del borde un margen minimo.

4. Cambios de ID del tracker. Si un objeto deja de verse y aparece un ID nuevo
   de la misma clase MUY cerca (a no mas de reid_size_factor veces su tamano),
   el ID nuevo hereda su zona. En una mesa con varios objetos iguales, un objeto
   vecino NO hereda el estado de otro (eso generaba eventos falsos).

5. Memoria acotada: los objetos que no se ven por mas de lost_seconds se olvidan.
   Un objeto levantado que reaparece con otro ID cerca de donde estaba apoyado
   hereda su estado Y su posicion de reposo, asi la devolucion se cuenta cuando
   vuelve a su altura (antes, ~2 s tarde, al quedar quieto).

6. Elevacion (si la deteccion trae "top" y "h"). La camara ve en 2D: una jarra
   levantada SOBRE la mesa sigue "dentro" del poligono de la mesa. Se cuenta
   "salida" cuando la caja COMPLETA sube respecto de su posicion de reposo
   (mediana de los ultimos segundos): tanto el borde superior como el inferior,
   sin cambiar mucho de tamano. Si solo se mueve un borde (la caja se achica o
   se agranda porque una mano tapa la base, o el detector duda) no cuenta.
   En el aire sobre una zona, se considera apoyado cuando vuelve a su altura
   original o queda quieto rest_seconds. Del mismo modo, si la base "cruza" el
   borde de una zona pero el resto de la caja no se movio, no cuenta como salida.

7. Levantado que se pierde en el aire. El detector suele perder el objeto al
   poco de agarrarlo y no lo ve en la mano mientras lo usan (video real COCINA 1:
   jarras vertiendo 5-6 s sin una sola deteccion, ni con confianza 0.03). Si un
   objeto que estaba quieto en una zona (al menos vanish_min_rest_s) YA SE ESTABA
   MOVIENDO cuando se dejo de ver (la caja se habia corrido mas de
   vanish_move_ratio alturas de su reposo) y no se lo ve vanish_seconds, sin que
   haya en su lugar ningun objeto detectado ni la caja de otro objeto que lo
   tape, se cuenta "salida" en el momento en que se dejo de ver. Cuando
   reaparece en su lugar y se apoya, se cuenta "entrada".
   Exigir que se estuviera moviendo es lo que hace a la regla confiable: sin esa
   condicion, en un tramo real de validacion (COCINA 1, 0-290 s) daba 24 eventos
   falsos (personas que tapan objetos, objetos que el detector deja de ver sin
   que nadie los toque, un corte de la senal) por como mucho 1 real. Un objeto
   tapado o que parpadea no se mueve antes de desaparecer.
   Limite: un objeto que se pierde en el mismo instante en que lo agarran (sin
   llegar a verse moverse) no se cuenta.
   Solo aplica si las detecciones traen la altura (h) y el borde superior (top).

Un objeto que pasa directamente de una zona a otra (ej. de la mesa al lavado)
genera "salida" de la primera y "entrada" a la segunda.
"""

import math
import statistics
from collections import deque
from dataclasses import dataclass, asdict

import cv2

OUTSIDE = None  # Ubicacion "fuera de todas las zonas"
_UNKNOWN = object()  # Ubicacion todavia no confirmada


@dataclass
class ZoneEvent:
    """Un evento de entrada o salida de una zona."""
    frame: int
    time_s: float
    track_id: int
    class_name: str
    zone: str
    event_type: str  # "entrada" o "salida"
    snapshot_file: str = ""
    # Caja (x1, y1, x2, y2) donde estaba apoyado, si se conto porque dejo de verse (regla 7)
    spot: tuple = None

    def to_dict(self):
        return asdict(self)


class _TrackState:
    """Estado interno de un objeto rastreado."""

    __slots__ = ("track_id", "class_name", "confirmed", "candidate", "count", "candidate_since",
                 "last_seen_s", "last_xy", "last_h", "lift_zone", "rest", "history",
                 "last_frame", "spot_seen_s", "rest_box")

    def __init__(self, track_id, class_name, now_s, xy, h=0.0, frame=0):
        self.track_id = track_id
        self.class_name = class_name
        self.confirmed = _UNKNOWN   # Zona confirmada (nombre), OUTSIDE o _UNKNOWN
        self.candidate = _UNKNOWN   # Ubicacion observada que aun no se confirma
        self.count = 0              # Frames seguidos observando el candidato
        self.candidate_since = now_s
        self.last_seen_s = now_s
        self.last_xy = xy
        self.last_h = h
        self.lift_zone = None       # Zona de la que se levanto (para saber si volvio)
        self.rest = deque()         # (t, base, top, h, x) mientras esta apoyado en su zona
        self.history = deque()      # (t, x, base, top) recientes, para saber si quedo quieto
        self.last_frame = frame     # Ultimo frame en que se vio
        self.spot_seen_s = now_s    # Ultima vez que se vio algun objeto en su lugar
        self.rest_box = None        # Caja mientras estaba apoyado (para la foto de la regla 7)

    def reset_motion(self):
        self.rest.clear()
        self.history.clear()


class ZoneEventEngine:
    """Detecta entradas y salidas de objetos en zonas.

    Args:
        zones: Lista de Zone (ver src/events/zones.py).
        min_frames: Frames procesados seguidos que debe mantenerse un cambio.
        min_seconds: Tiempo minimo que debe mantenerse un cambio.
        margin_ratio: Margen para salir de una zona (fraccion del lado menor del frame).
        lost_seconds: Tiempo que se recuerda un objeto que dejo de verse.
        reid_max_dist_ratio: Distancia maxima para heredar el estado de un objeto
            perdido, como fraccion de la diagonal (si no se conoce el tamano del objeto).
        reid_size_factor: Distancia maxima para heredar, en tamanos del objeto (si se conoce).
        lift_ratio: Subida de la caja completa, en alturas del objeto, para contar "levantado".
        rest_seconds: Segundos quieto para considerarlo apoyado.
        still_ratio: Movimiento maximo, en alturas, para considerarlo quieto.
        vanish_seconds: Segundos sin verse para la regla 7 (None = no usar la regla 7).
        vanish_min_rest_s: Segundos que debe haber estado quieto en su zona antes de perderse.
        vanish_move_ratio: Desplazamiento minimo, en alturas, de la caja respecto de su reposo
            en el ultimo cuadro en que se vio (0.35: el mismo umbral de "se movia" que
            src/dataset/objetos_perdidos.py).
        vanish_spot_ratio: Distancia, en alturas, para considerar que algo ocupa su lugar.
    """

    def __init__(self, zones, min_frames=3, min_seconds=0.25, margin_ratio=0.01,
                 lost_seconds=6.0, reid_max_dist_ratio=0.15, reid_size_factor=1.5,
                 lift_ratio=0.5, rest_seconds=2.0, still_ratio=0.2,
                 vanish_seconds=2.0, vanish_min_rest_s=1.0, vanish_move_ratio=0.35, vanish_spot_ratio=0.5):
        self.zones = list(zones)
        self.min_frames = max(1, int(min_frames))
        self.min_seconds = max(0.0, float(min_seconds))
        self.margin_ratio = margin_ratio
        self.lost_seconds = lost_seconds
        self.reid_max_dist_ratio = reid_max_dist_ratio
        self.reid_size_factor = reid_size_factor
        self.lift_ratio = lift_ratio
        self.rest_seconds = rest_seconds
        self.still_ratio = still_ratio
        self.vanish_seconds = vanish_seconds
        self.vanish_min_rest_s = vanish_min_rest_s
        self.vanish_move_ratio = vanish_move_ratio
        self.vanish_spot_ratio = vanish_spot_ratio
        self._tracks = {}            # track_id -> _TrackState
        self._polygons = {}          # (ancho, alto) -> {zona: poligono en pixeles}

    # -----------------------------------------------------------------
    # Geometria
    # -----------------------------------------------------------------
    def _zone_polygons(self, width, height):
        key = (width, height)
        if key not in self._polygons:
            self._polygons = {key: {z.name: z.to_pixels(width, height) for z in self.zones}}
        return self._polygons[key]

    def _locate(self, x, y, previous, polygons, margin):
        """Devuelve la zona donde esta el punto (x, y), o OUTSIDE."""
        point = (float(x), float(y))
        if isinstance(previous, str) and previous in polygons:
            # Sigue en su zona mientras no se aleje del borde mas que el margen
            if cv2.pointPolygonTest(polygons[previous], point, True) >= -margin:
                return previous
        best, best_dist = OUTSIDE, -1.0
        for name, poly in polygons.items():
            dist = cv2.pointPolygonTest(poly, point, True)
            if dist >= 0 and dist > best_dist:
                best, best_dist = name, dist
        return best

    # -----------------------------------------------------------------
    # Cambios de ID
    # -----------------------------------------------------------------
    def _adopt_lost_track(self, track_id, class_name, xy, h, now_s, seen_ids, diag):
        """Busca un objeto perdido que probablemente sea este ID nuevo (muy cerca y misma clase)."""
        best, best_dist = None, None
        for state in self._tracks.values():
            if state.track_id in seen_ids or state.class_name != class_name:
                continue
            if state.confirmed is _UNKNOWN or now_s - state.last_seen_s > self.lost_seconds:
                continue
            size = max(h, state.last_h)
            max_dist = self.reid_size_factor * size if size > 0 else self.reid_max_dist_ratio * diag
            dist = math.dist(xy, state.last_xy)
            anchor = self._rest_anchor(state) if self._is_lifted(state) else None
            if anchor:
                # Un objeto levantado vuelve a SU lugar: tambien vale la distancia a donde estaba apoyado
                dist = min(dist, math.dist(xy, (anchor[3], anchor[0])))
            if dist <= max_dist and (best_dist is None or dist < best_dist):
                best, best_dist = state, dist
        if best is None:
            return None
        del self._tracks[best.track_id]
        best.track_id = track_id
        best.candidate, best.count, best.candidate_since = _UNKNOWN, 0, now_s
        if self._is_lifted(best):
            best.history.clear()  # conserva su posicion de reposo para saber cuando se apoya de nuevo
        else:
            best.reset_motion()  # la posicion de reposo del objeto anterior no sirve para este
        return best

    @staticmethod
    def _is_lifted(state):
        """True si el objeto se levanto de una zona y todavia no se apoyo."""
        return state.confirmed is OUTSIDE and state.lift_zone is not None

    def _forget_old_tracks(self, now_s):
        stale = [tid for tid, s in self._tracks.items() if now_s - s.last_seen_s > self.lost_seconds]
        for tid in stale:
            del self._tracks[tid]

    # -----------------------------------------------------------------
    # Levantado que se pierde en el aire (regla 7)
    # -----------------------------------------------------------------
    def _was_moving(self, state, anchor):
        """True si en el ultimo cuadro en que se vio, la caja ya se habia corrido de su reposo.

        Usa el centro horizontal y el borde superior (no la base: una mano que tapa la base la
        hace saltar sin que el objeto se mueva).
        """
        if not state.history:
            return False
        _, x, _, top = state.history[-1]
        _, a_top, a_h, a_x = anchor
        return top is not None and math.dist((x, top), (a_x, a_top)) > self.vanish_move_ratio * a_h

    def _spot_taken(self, state, anchor, detections):
        """True si hay algun objeto detectado (de cualquier clase) en el lugar donde estaba apoyado
        o si la caja de otro objeto lo tapa.

        De cualquier clase: el detector a veces cambia la clase de un objeto quieto (en COCINA 1 un
        "Envase Ketchup" pasa a "Envase Salsa" con la misma caja) y algunas detecciones falsas
        aparecen sobre OTRO objeto mientras se mueve (un "Vaso" sobre una jarra levantada) y
        desaparecen cuando el objeto vuelve a su lugar.
        """
        a_base, _, a_h, a_x = anchor
        center = (a_x, a_base - a_h / 2)
        for det in detections:
            h = float(det.get("h") or 0)
            if math.dist((float(det["cx"]), float(det["cy"]) - h / 2), center) <= self.vanish_spot_ratio * a_h:
                return True
            box = det.get("box")
            if box is not None and box[0] <= center[0] <= box[2] and box[1] <= center[1] <= box[3]:
                return True  # La caja de otro objeto tapa su lugar: no se ve si sigue ahi
        return False

    def _detect_vanished(self, detections, seen_ids, now_s):
        """Cuenta "salida" de los objetos que se dejaron de ver mientras los levantaban."""
        if self.vanish_seconds is None:
            return []
        events = []
        for state in self._tracks.values():
            if state.track_id in seen_ids or not isinstance(state.confirmed, str):
                continue
            anchor = self._rest_anchor(state)
            if anchor is None or state.rest[-1][0] - state.rest[0][0] < self.vanish_min_rest_s:
                continue  # No se sabe donde estaba apoyado
            if not self._was_moving(state, anchor):
                continue  # Tapado o parpadeo del detector: no se estaba moviendo
            if self._spot_taken(state, anchor, detections):
                state.spot_seen_s = now_s  # Hay algo en su lugar (otro ID, otra clase): no se lo llevaron
                continue
            if now_s - max(state.last_seen_s, state.spot_seen_s) < self.vanish_seconds:
                continue
            zone = state.confirmed
            state.confirmed, state.lift_zone = OUTSIDE, zone
            state.candidate, state.count, state.candidate_since = OUTSIDE, 0, now_s
            events.append(ZoneEvent(frame=state.last_frame, time_s=round(state.last_seen_s, 2),
                                    track_id=state.track_id, class_name=state.class_name, zone=zone,
                                    event_type="salida", spot=state.rest_box))
        return events

    # -----------------------------------------------------------------
    # Elevacion
    # -----------------------------------------------------------------
    def _rest_anchor(self, state):
        """Posicion de reposo: mediana de base, borde superior, altura y x (None si hay pocos datos)."""
        if len(state.rest) < 3:
            return None
        return tuple(statistics.median(r[i] for r in state.rest) for i in (1, 2, 3, 4))

    def _is_still(self, state, now_s, h):
        """True si el objeto casi no se movio en los ultimos rest_seconds."""
        hist = state.history
        if not hist or now_s - hist[0][0] < self.rest_seconds:
            return False
        _, x, y, _ = hist[-1]
        limit = max(4.0, self.still_ratio * h)
        return all(math.dist((x, y), (hx, hy)) <= limit
                   for t, hx, hy, _ in hist if now_s - t <= self.rest_seconds)

    def _box_moved(self, state, now_s, x, top, h):
        """True si la caja (centro y borde superior) se movio respecto de hace min_seconds."""
        older = [(hx, ht) for t, hx, _, ht in state.history if now_s - t >= self.min_seconds and ht is not None]
        if len(older) < 2:
            return True  # sin historia suficiente: no bloquear
        ref = (statistics.median(o[0] for o in older), statistics.median(o[1] for o in older))
        return math.dist((x, top), ref) > 0.3 * h

    def _apply_elevation(self, state, base_loc, x, base, top, h, now_s):
        """Ajusta la ubicacion usando la caja completa (no solo su base).

        - Levantado sobre la zona (sube toda la caja) = OUTSIDE.
        - Si la base "sale" de la zona pero el resto de la caja no se movio (solo cambio
          el borde inferior: la caja se achico o se agrando), sigue en su zona.
        """
        if self.lift_ratio is None or not h or h <= 0 or top is None:
            return base_loc
        if isinstance(state.confirmed, str):
            anchor = self._rest_anchor(state)
            if anchor and base_loc != state.confirmed:
                a_x, a_top, a_h = anchor[3], anchor[1], anchor[2]
                if math.dist((x, top), (a_x, a_top)) <= 0.3 * a_h:
                    return state.confirmed  # Solo cambio el borde inferior de la caja: no se movio
            if anchor and base_loc == state.confirmed:
                a_base, a_top, a_h, _ = anchor
                rise_base, rise_top = a_base - base, a_top - top
                same_size = 0.6 <= h / a_h <= 1.6
                if (same_size and min(rise_base, rise_top) > 0.6 * self.lift_ratio * a_h
                        and (rise_base + rise_top) / 2 > self.lift_ratio * a_h):
                    return OUTSIDE  # Subio la caja completa: esta en la mano
            if base_loc == state.confirmed:
                state.rest.append((now_s, base, top, h, x))
                while state.rest and now_s - state.rest[0][0] > self.rest_seconds * 1.5:
                    state.rest.popleft()
            return base_loc
        if state.confirmed is OUTSIDE and base_loc is not OUTSIDE and state.lift_zone is None:
            # Estaba fuera de las zonas (no levantado de una): solo "entra" si la caja se movio,
            # no si solo cambio su borde inferior
            if not self._box_moved(state, now_s, x, top, h):
                return OUTSIDE
            return base_loc
        if state.confirmed is OUTSIDE and base_loc is not OUTSIDE:
            # En el aire sobre una zona: se apoya si vuelve a su altura original o queda quieto
            anchor = self._rest_anchor(state)
            back_down = (base_loc == state.lift_zone and anchor is not None
                         and base >= anchor[0] - 0.5 * self.lift_ratio * anchor[2])
            if not (back_down or self._is_still(state, now_s, h)):
                return OUTSIDE
        return base_loc

    # -----------------------------------------------------------------
    # API publica
    # -----------------------------------------------------------------
    def track_position(self, track_id):
        """Ultima posicion conocida de un objeto: (x, base, altura), o None si no se lo recuerda."""
        state = self._tracks.get(track_id)
        if state is None:
            return None
        return float(state.last_xy[0]), float(state.last_xy[1]), float(state.last_h or 0.0)

    @property
    def tracked_count(self):
        """Cantidad de objetos en memoria (util para monitoreo y pruebas)."""
        return len(self._tracks)

    def update(self, detections, frame_idx, fps, width, height):
        """Procesa las detecciones de un frame y devuelve los eventos nuevos.

        Args:
            detections: Lista de dicts con track_id, class_name, cx, cy (punto de
                apoyo en pixeles) y opcionalmente top (borde superior) y h (altura),
                que activan la deteccion por elevacion y por desaparicion, y box
                (x1, y1, x2, y2) para marcar en la foto donde estaba el objeto.
            frame_idx: Numero de frame actual.
            fps: FPS del video, para calcular el tiempo del evento.
            width, height: Tamano del frame en pixeles.

        Returns:
            Lista de ZoneEvent generados en este frame.
        """
        fps = fps or 30.0
        now_s = frame_idx / fps
        polygons = self._zone_polygons(width, height)
        margin = self.margin_ratio * min(width, height)
        diag = math.hypot(width, height)
        seen_ids = {det["track_id"] for det in detections}

        events = []
        for det in detections:
            track_id, class_name = det["track_id"], det["class_name"]
            xy = (float(det["cx"]), float(det["cy"]))
            h = float(det.get("h") or 0)
            top = det.get("top")

            state = self._tracks.get(track_id)
            if state is None:
                state = self._adopt_lost_track(track_id, class_name, xy, h, now_s, seen_ids, diag)
                if state is None:
                    state = _TrackState(track_id, class_name, now_s, xy, h, frame_idx)
                self._tracks[track_id] = state

            # Mientras esta "en el aire" sobre su zona, sigue siendo la referencia de esa zona
            reference = state.candidate if isinstance(state.candidate, str) else state.confirmed
            base_loc = self._locate(xy[0], xy[1], reference, polygons, margin)
            state.history.append((now_s, xy[0], xy[1], top))
            while state.history and now_s - state.history[0][0] > self.rest_seconds * 1.5:
                state.history.popleft()
            location = self._apply_elevation(state, base_loc, xy[0], xy[1], top, h, now_s)
            state.last_seen_s, state.last_xy, state.last_frame = now_s, xy, frame_idx
            if h > 0:
                state.last_h = h
            if state.rest and state.rest[-1][0] == now_s and det.get("box") is not None:
                state.rest_box = tuple(round(float(v), 1) for v in det["box"])  # apoyado en su zona

            # Confirmacion: frames seguidos Y tiempo minimo con la misma ubicacion
            if location == state.candidate:
                state.count += 1
            else:
                state.candidate, state.count, state.candidate_since = location, 1, now_s
            if location == state.confirmed:
                continue
            if state.count < self.min_frames or now_s - state.candidate_since < self.min_seconds:
                continue

            previous = state.confirmed
            state.confirmed = location
            if location is OUTSIDE:
                state.lift_zone = previous if isinstance(previous, str) else None
            else:
                state.rest.clear()  # nueva posicion de reposo
            if previous is _UNKNOWN:
                continue  # Primera confirmacion: es el estado inicial, no un evento

            event_args = dict(frame=frame_idx, time_s=round(now_s, 2),
                              track_id=track_id, class_name=class_name)
            if previous is not OUTSIDE:
                events.append(ZoneEvent(zone=previous, event_type="salida", **event_args))
            if location is not OUTSIDE:
                events.append(ZoneEvent(zone=location, event_type="entrada", **event_args))

        events.extend(self._detect_vanished(detections, seen_ids, now_s))
        self._forget_old_tracks(now_s)
        return events

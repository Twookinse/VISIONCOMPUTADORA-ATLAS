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
   mitad de los levantamientos en que el detector pierde el objeto). Asi el
   comportamiento es el mismo analizando 20 imagenes por segundo (video) o 4
   (camara en vivo), y una caja que parpadea no genera eventos.

3. Margen en los bordes (margin_ratio). Para SALIR de su zona el objeto debe
   alejarse del borde un margen minimo.

4. Cambios de ID del tracker. Si un objeto deja de verse y aparece un ID nuevo
   de la misma clase MUY cerca (a no mas de reid_size_factor veces su tamano),
   el ID nuevo hereda su zona. En una mesa con varios objetos iguales, un objeto
   vecino NO hereda el estado de otro (eso generaba eventos falsos).

5. Memoria acotada: los objetos que no se ven por mas de lost_seconds se olvidan.

6. Elevacion (si la deteccion trae "top" y "h"). La camara ve en 2D: una jarra
   levantada SOBRE la mesa sigue "dentro" del poligono de la mesa. Se cuenta
   "salida" cuando la caja COMPLETA sube respecto de su posicion de reposo
   (mediana de los ultimos segundos): tanto el borde superior como el inferior,
   sin cambiar mucho de tamano. Si solo se mueve un borde (la caja se achica o
   se agranda porque una mano tapa la base, o el detector duda) no cuenta.
   En el aire sobre una zona, se considera apoyado cuando vuelve a su altura
   original o queda quieto rest_seconds. Del mismo modo, si la base "cruza" el
   borde de una zona pero el resto de la caja no se movio, no cuenta como salida.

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

    def to_dict(self):
        return asdict(self)


class _TrackState:
    """Estado interno de un objeto rastreado."""

    __slots__ = ("track_id", "class_name", "confirmed", "candidate", "count", "candidate_since",
                 "last_seen_s", "last_xy", "last_h", "lift_zone", "rest", "history")

    def __init__(self, track_id, class_name, now_s, xy, h=0.0):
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
    """

    def __init__(self, zones, min_frames=3, min_seconds=0.25, margin_ratio=0.01,
                 lost_seconds=6.0, reid_max_dist_ratio=0.15, reid_size_factor=1.5,
                 lift_ratio=0.5, rest_seconds=2.0, still_ratio=0.2):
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
            if dist <= max_dist and (best_dist is None or dist < best_dist):
                best, best_dist = state, dist
        if best is None:
            return None
        del self._tracks[best.track_id]
        best.track_id = track_id
        best.candidate, best.count, best.candidate_since = _UNKNOWN, 0, now_s
        best.reset_motion()  # la posicion de reposo del objeto anterior no sirve para este
        return best

    def _forget_old_tracks(self, now_s):
        stale = [tid for tid, s in self._tracks.items() if now_s - s.last_seen_s > self.lost_seconds]
        for tid in stale:
            del self._tracks[tid]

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
    @property
    def tracked_count(self):
        """Cantidad de objetos en memoria (util para monitoreo y pruebas)."""
        return len(self._tracks)

    def update(self, detections, frame_idx, fps, width, height):
        """Procesa las detecciones de un frame y devuelve los eventos nuevos.

        Args:
            detections: Lista de dicts con track_id, class_name, cx, cy (punto de
                apoyo en pixeles) y opcionalmente top (borde superior) y h (altura),
                que activan la deteccion por elevacion.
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
                    state = _TrackState(track_id, class_name, now_s, xy, h)
                self._tracks[track_id] = state

            # Mientras esta "en el aire" sobre su zona, sigue siendo la referencia de esa zona
            reference = state.candidate if isinstance(state.candidate, str) else state.confirmed
            base_loc = self._locate(xy[0], xy[1], reference, polygons, margin)
            state.history.append((now_s, xy[0], xy[1], top))
            while state.history and now_s - state.history[0][0] > self.rest_seconds * 1.5:
                state.history.popleft()
            location = self._apply_elevation(state, base_loc, xy[0], xy[1], top, h, now_s)
            state.last_seen_s, state.last_xy = now_s, xy
            if h > 0:
                state.last_h = h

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

        self._forget_old_tracks(now_s)
        return events

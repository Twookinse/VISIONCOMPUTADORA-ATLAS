"""
Logica especifica de cocina para Nex: contar jarras y utensilios levantados.

Regla: un objeto movible que estaba dentro de una zona ROI (mesa, estante,
lavado, etc.) y sale de ella se cuenta como "levantado" (salida). Cuando
vuelve a entrar se cuenta como "devuelto" (entrada).

Pares casi simultaneos: un "levantado" y un "devuelto" del mismo tipo de objeto, en la
misma zona y en el mismo lugar, a menos de pair_window_s segundos, no son un uso real
(nadie levanta y devuelve una jarra en menos de un segundo): pasan cuando el detector
marca el mismo objeto con dos cajas (entera y solo la tapa) y el seguimiento salta de una
a otra. Por eso cada evento espera pair_window_s antes de registrarse; si en ese tiempo
aparece su opuesto, se anulan los dos. La foto de evidencia se toma igual del cuadro en que
ocurrio el evento (ver take_evidence). Video real COCINA 1 con jarras_nex_v5: pares de
0,05 s (292 s) y 0,25 s (297 s) sobre la jarra de tapa naranja quieta.

Ademas, normaliza las etiquetas numeradas del modelo custom de Roboflow
(ej. Jarra 1, Jarra1..Jarra5 -> "Jarra"; Taper2..Taper5 -> "Taper";
olla/olla1 -> "Olla") e ignora elementos fijos y personas (Persona1..6,
Microondas, Basurero, Licuadora) para evitar falsos conteos.
"""

from src.events.event_engine import ZoneEventEngine

# Mapeo de etiquetas del modelo custom de Nex hacia nombres limpios y unificados
CLASS_ALIASES = {
    # Jarras (todas unificadas en "Jarra")
    "Jarra 1": "Jarra",
    "Jarra1": "Jarra",
    "Jarra2": "Jarra",
    "Jarra3": "Jarra",
    "Jarra4": "Jarra",
    "Jarra5": "Jarra",
    "Jarra": "Jarra",
    "jarra": "Jarra",
    # Jarra de licuadora (movible, separada para claridad)
    "JarraLicuadora": "Jarra Licuadora",
    # Tapers / contenedores
    "Taper": "Taper",
    "Taper2": "Taper",
    "Taper3": "Taper",
    "Taper4": "Taper",
    "Taper5": "Taper",
    # Ollas y tapas
    "olla": "Olla",
    "olla1": "Olla",
    "Olla": "Olla",
    "Tapa de olla": "Tapa de Olla",
    "Tapa1": "Tapa de Olla",
    # Vasos, cervezas y botellas
    "Vaso1": "Vaso",
    "Vaso": "Vaso",
    "Cerveza": "Cerveza",
    "CajaCerveza": "Caja de Cerveza",
    "botella": "Botella",
    "Botella": "Botella",
    # Utensilios y envases de cocina
    "Cuchillo1": "Cuchillo",
    "Cuchillo": "Cuchillo",
    "Cernidor": "Cernidor",
    "Balde": "Balde",
    "Envase Ketchup": "Envase Ketchup",
    "Envase Llajua": "Envase Llajua",
    "Envase salsa": "Envase Salsa",
    "Envase para platanos": "Envase Platanos",
    "Productos culinarios": "Productos Culinarios",
    # Respaldo COCO (solo si se usa un modelo preentrenado)
    "cup": "Vaso",
    "bottle": "Botella",
    "vase": "Jarra",
}

# Clases fijas o personas que NO deben contarse como objetos levantados
IGNORED_CLASSES = {
    "Persona",
    "Persona1",
    "Persona2",
    "Persona3",
    "Persona4",
    "Persona5",
    "Persona6",
    "person",
    "Microondas",
    "Basurero",
    "Licuadora",
    "Licuadora2",
    "Mesa",
    "Base",
}

# Lista limpia de clases movibles principales monitoreadas por defecto
DEFAULT_JAR_CLASSES = [
    "Jarra",
    "Jarra Licuadora",
    "Olla",
    "Tapa de Olla",
    "Vaso",
    "Taper",
    "Cerveza",
    "Caja de Cerveza",
    "Botella",
    "Cuchillo",
    "Cernidor",
    "Balde",
    "Envase Ketchup",
    "Envase Llajua",
    "Envase Salsa",
    "Envase Platanos",
    "Productos Culinarios",
]

# Superposicion (sobre la caja mas chica) a partir de la cual dos cajas de la misma
# clase se consideran el mismo objeto
DUPLICATE_OVERLAP = 0.7


def _overlap_of_smaller(a, b):
    """Interseccion dividida por el area de la caja mas chica (1.0 = una dentro de la otra)."""
    iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (iw * ih) / smaller if smaller > 0 else 0.0


# Un "levantado" y un "devuelto" opuestos a menos de esto (segundos), en la misma zona y lugar,
# se anulan (ver el docstring del modulo). None = no filtrar.
PAIR_WINDOW_S = 1.0
# Distancia maxima entre los dos eventos de un par, en alturas del objeto (como el cambio de ID)
PAIR_SIZE_FACTOR = 1.5

# Clases que suman en el indicador principal de Jarras
JAR_ONLY_CLASSES = {"Jarra", "Jarra Licuadora", "jarra"}


def normalize_class_name(raw_name):
    """Devuelve el nombre unificado de una clase o None si debe ignorarse."""
    if not raw_name:
        return None
    name = str(raw_name).strip()
    if name in IGNORED_CLASSES:
        return None
    if name in CLASS_ALIASES:
        return CLASS_ALIASES[name]
    # Ignorar automaticamente cualquier futura etiqueta "PersonaN"
    if name.lower().startswith("persona"):
        return None
    return name


class KitchenAnalyzer:
    """Cuenta jarras y objetos de cocina levantados y devueltos a partir del tracking.

    Args:
        zones: Lista de Zone cargadas del JSON de la camara correspondiente.
        jar_classes: Lista opcional de clases normalizadas a monitorear.
            Si es None, monitorea todas las clases movibles (ignorando fijos/personas).
        min_frames: Frames consecutivos para confirmar un cambio de zona.
        **engine_options: Ajustes opcionales del motor de eventos (margin_ratio,
            lost_seconds, reid_max_dist_ratio). Ver ZoneEventEngine.
    """

    def __init__(self, zones, jar_classes=None, min_frames=3, pair_window_s=PAIR_WINDOW_S, count_classes=None,
                 **engine_options):
        if jar_classes is None:
            self.monitor_all_movable = True
            self.jar_classes = set(DEFAULT_JAR_CLASSES)
        else:
            self.monitor_all_movable = False
            normalized = set()
            for c in jar_classes:
                norm = normalize_class_name(c)
                if norm:
                    normalized.add(norm)
            self.jar_classes = normalized

        # Si hay zonas de tipo "reposo" se priorizan; si no (como en cocina_1/2/almacen
        # donde son "general" y "servicio"), se utilizan todas las zonas configuradas.
        rest_zones = [z for z in zones if z.zone_type.lower() == "reposo"]
        self.zones = rest_zones if rest_zones else list(zones)

        self.engine = ZoneEventEngine(self.zones, min_frames=min_frames, **engine_options)
        self.events = []             # eventos registrados (ya pasaron la espera)
        self.cancelled = []          # pares anulados (para revisar)
        # Clases que se registran (None = todas). Los demas objetos se siguen igual (el motor los
        # usa, p. ej. para saber si algo ocupa el lugar de una jarra), pero sus eventos no se registran.
        self.count_classes = None if count_classes is None else {normalize_class_name(c) or c for c in count_classes}
        self.uncounted = []          # eventos de clases que no se registran
        self.pair_window_s = pair_window_s
        self._pending = []           # (segundo en que aparecio, evento, (x, base, altura) o None)
        self._last_released = []

    @property
    def lifted(self):
        """Cantidad de jarras levantadas."""
        return sum(
            1 for e in self.events
            if e.event_type == "salida" and e.class_name in JAR_ONLY_CLASSES
        )

    @property
    def returned(self):
        """Cantidad de jarras devueltas."""
        return sum(
            1 for e in self.events
            if e.event_type == "entrada" and e.class_name in JAR_ONLY_CLASSES
        )

    @property
    def total_lifted(self):
        """Total de todos los objetos movibles levantados."""
        return sum(1 for e in self.events if e.event_type == "salida")

    @property
    def total_returned(self):
        """Total de todos los objetos movibles devueltos."""
        return sum(1 for e in self.events if e.event_type == "entrada")

    def counts_by_class(self):
        """Desglose de objetos levantados y devueltos por cada clase unificada."""
        counts = {}
        for e in self.events:
            item = counts.setdefault(e.class_name, {"levantados": 0, "devueltos": 0})
            if e.event_type == "salida":
                item["levantados"] += 1
            else:
                item["devueltos"] += 1
        return counts

    def counts_by_zone(self):
        """Desglose de movimientos por zona ROI."""
        counts = {}
        for e in self.events:
            item = counts.setdefault(e.zone, {"levantados": 0, "devueltos": 0})
            if e.event_type == "salida":
                item["levantados"] += 1
            else:
                item["devueltos"] += 1
        return counts

    # -----------------------------------------------------------------
    # Pares casi simultaneos
    # -----------------------------------------------------------------
    def _is_pair(self, a, a_pos, b, b_pos):
        if (a.class_name != b.class_name or a.zone != b.zone or a.event_type == b.event_type
                or abs(a.time_s - b.time_s) > self.pair_window_s):
            return False
        if a_pos is None or b_pos is None:
            return True
        size = max(a_pos[2], b_pos[2])
        return size <= 0 or ((a_pos[0] - b_pos[0]) ** 2 + (a_pos[1] - b_pos[1]) ** 2) ** 0.5 <= PAIR_SIZE_FACTOR * size

    def _counted(self, raw_events):
        """Separa los eventos de clases que no se registran (quedan en self.uncounted)."""
        if self.count_classes is None:
            return raw_events
        kept = []
        for ev in raw_events:
            (kept if ev.class_name in self.count_classes else self.uncounted).append(ev)
        return kept

    def _add_pending(self, raw_events, now_s, image, results):
        for ev in raw_events:
            pos = self.engine.track_position(ev.track_id)
            if image is not None:
                ev._evidencia = (image.copy(), results)  # foto del cuadro en que ocurrio
            partner = next((p for p in self._pending if self._is_pair(p[1], p[2], ev, pos)), None)
            if partner is not None:
                self._pending.remove(partner)
                for e in (partner[1], ev):
                    e.__dict__.pop("_evidencia", None)
                self.cancelled.append((partner[1], ev))
                continue
            self._pending.append((now_s, ev, pos))

    def _release(self, now_s=None):
        """Registra los eventos que ya esperaron pair_window_s (todos si now_s es None)."""
        ready = [p for p in self._pending if now_s is None or now_s - p[0] >= self.pair_window_s]
        ready_ids = {id(p[1]) for p in ready}
        self._pending = [p for p in self._pending if id(p[1]) not in ready_ids]
        released = [p[1] for p in ready]
        self.events.extend(released)
        self._last_released = released
        return released

    def _forget_evidence(self):
        # Las fotos de los eventos devueltos en la llamada anterior ya se usaron (o no se van a usar)
        for ev in self._last_released:
            ev.__dict__.pop("_evidencia", None)
        self._last_released = []

    @staticmethod
    def take_evidence(event, frame, results):
        """Cuadro y resultado del tracker del momento del evento (para la foto de evidencia).

        Si no se guardo (pruebas sin imagen), devuelve los que se pasan (los del cuadro actual).
        """
        saved = event.__dict__.pop("_evidencia", None)
        return saved if saved is not None else (frame, results)

    def flush(self):
        """Registra los eventos que todavia esperaban (al terminar un video o detener una camara)."""
        self._forget_evidence()
        return self._release(None)

    def update(self, results, class_names, frame_idx, fps):
        """Procesa el resultado del tracker de un frame.

        Devuelve los eventos que se registran en este cuadro. Con el filtro de pares, un evento
        se devuelve pair_window_s despues de ocurrir: su foto se toma con take_evidence().
        """
        self._forget_evidence()
        now_s = frame_idx / (fps or 30.0)
        if results.boxes.id is None:
            return self._release(now_s) if self.pair_window_s is not None else []

        height, width = results.orig_shape
        candidates = []
        for box in results.boxes:
            raw_name = class_names[int(box.cls[0])]
            clean_name = normalize_class_name(raw_name)
            if not clean_name:
                continue
            if not self.monitor_all_movable and clean_name not in self.jar_classes:
                continue
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            conf = float(box.conf[0]) if getattr(box, "conf", None) is not None else 1.0
            candidates.append((conf, clean_name, int(box.id[0]), (x1, y1, x2, y2)))

        detections = []
        kept = []
        for conf, name, track_id, (x1, y1, x2, y2) in sorted(candidates, key=lambda c: -c[0]):
            # Caja duplicada del mismo objeto (una casi dentro de otra, misma clase): se descarta la
            # de menor confianza. El detector a veces marca el mismo objeto con una caja corta y una
            # alta, y el tracker las seguia como dos objetos.
            if any(k_name == name and _overlap_of_smaller((x1, y1, x2, y2), k_box) >= DUPLICATE_OVERLAP
                   for k_name, k_box in kept):
                continue
            kept.append((name, (x1, y1, x2, y2)))
            detections.append({
                "track_id": track_id,
                "class_name": name,
                "cx": (x1 + x2) / 2,
                "cy": y2,        # punto de apoyo: centro de la base
                "top": y1,       # borde superior y altura: permiten detectar que se levanto
                "h": y2 - y1,    # aunque siga sobre la mesa (ver ZoneEventEngine)
                "box": (x1, y1, x2, y2),  # para marcar en la foto donde estaba si deja de verse
            })

        new_events = self._counted(self.engine.update(detections, frame_idx, fps, width, height))
        if self.pair_window_s is None:
            self.events.extend(new_events)
            return new_events
        self._add_pending(new_events, now_s, getattr(results, "orig_img", None), results)
        return self._release(now_s)

    def summary(self):
        """Resumen del conteo para el reporte final."""
        return {
            "jarras_levantadas": self.lifted,
            "jarras_devueltas": self.returned,
            "objetos_levantados_total": self.total_lifted,
            "objetos_devueltos_total": self.total_returned,
            "conteo_por_clase": self.counts_by_class(),
            "conteo_por_zona": self.counts_by_zone(),
            "clases_monitoreadas": sorted(self.jar_classes),
            "clases_contadas": sorted(self.count_classes) if self.count_classes is not None else "todas",
            "eventos_otras_clases": len(self.uncounted),
            "zonas": [z.name for z in self.zones],
            "eventos": [e.to_dict() for e in self.events],
        }

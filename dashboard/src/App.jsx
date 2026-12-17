import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react'

const API_BASE =
  import.meta.env.VITE_API_URL ||
  (window.location.port === '5173' ? 'http://localhost:8000' : window.location.origin)

const WS_URL = API_BASE.replace(/^http/, 'ws') + '/ws/events'

const SHIFTS = {
  todos: { label: 'Todo el dia (24 horas)', check: () => true },
  dia: { label: 'Turno Manana / Mediodia (08:00 - 15:59)', check: (h) => h >= 8 && h < 16 },
  tarde: { label: 'Turno Tarde (16:00 - 20:59)', check: (h) => h >= 16 && h < 21 },
  noche: { label: 'Turno Noche Karaoke (21:00 - 04:59)', check: (h) => h >= 21 || h < 5 },
}

// Clases que entran en "Solo jarras" (igual que JAR_ONLY_CLASSES del servidor)
const JAR_CLASSES = ['Jarra', 'Jarra Licuadora']
const SOLO_JARRAS_KEY = 'nex_solo_jarras'

const CAMERA_LABELS = {
  cocina_1: 'Cocina 1',
  cocina_2: 'Cocina 2',
  almacen: 'Almacen',
}

export default function App() {
  const [events, setEvents] = useState([])
  const [eventsTotal, setEventsTotal] = useState(0)
  const [metrics, setMetrics] = useState({})
  const [hourly, setHourly] = useState([])
  const [totalsByClass, setTotalsByClass] = useState({})
  const [totalsByZone, setTotalsByZone] = useState({})
  const [cameras, setCameras] = useState([])
  const [availableClasses, setAvailableClasses] = useState([])
  const [videosDetail, setVideosDetail] = useState([])
  const [liveStatus, setLiveStatus] = useState({ activo: false })
  const [jobStatus, setJobStatus] = useState({ activo: false, progreso_pct: 0 })
  const [wsConnected, setWsConnected] = useState(false)
  const [apiOnline, setApiOnline] = useState(false)
  const [loading, setLoading] = useState(true)

  // Camara activa para filtros y operacion ("" = todas)
  const [cameraFilter, setCameraFilter] = useState('')
  const [activeCamId, setActiveCamId] = useState('cocina_1')

  // Controles de video, visualizacion limpia y RTSP
  const [selectedVideo, setSelectedVideo] = useState('')
  const [rtspDraft, setRtspDraft] = useState('')
  const [viewMode, setViewMode] = useState('limpia')
  const [showZones, setShowZones] = useState(true)
  const [modalEvent, setModalEvent] = useState(null)
  const [modalFull, setModalFull] = useState(false)
  // Registros marcados como error por el dueno: no cuentan en numeros, grafico ni Excel.
  // 'todos' los muestra tachados en la tabla; 'solo' muestra unicamente los marcados.
  const [errorView, setErrorView] = useState('todos')
  const [marcadosError, setMarcadosError] = useState(0)
  const [markingId, setMarkingId] = useState(null)
  const [uploadingVideo, setUploadingVideo] = useState(false)
  const [actionMsg, setActionMsg] = useState('')
  const [lastReport, setLastReport] = useState(null)
  const [streamKey, setStreamKey] = useState(1)
  // Monitor que se esta mirando (cocina_1, cocina_2, almacen o demo). Cerrar la vista NO detiene el conteo.
  const [viewKey, setViewKey] = useState(null)
  const [viewOpen, setViewOpen] = useState(false)
  const fileInputRef = useRef(null)

  // Filtros adicionales
  const [dateFilter, setDateFilter] = useState('')
  const [shiftFilter, setShiftFilter] = useState('todos')
  const [classFilter, setClassFilter] = useState('')
  // Se registran todos los objetos; este selector elige si se muestran todos o solo jarras
  // (lo que el modelo reconoce mejor). Se recuerda en este navegador.
  const [soloJarras, setSoloJarras] = useState(() => {
    try {
      return window.localStorage.getItem(SOLO_JARRAS_KEY) === '1'
    } catch (e) {
      return false
    }
  })
  useEffect(() => {
    try {
      window.localStorage.setItem(SOLO_JARRAS_KEY, soloJarras ? '1' : '0')
    } catch (e) {
      // sin almacenamiento local: el selector vuelve a "Todos" al recargar
    }
  }, [soloJarras])
  const handleSoloJarras = (value) => {
    setSoloJarras(value)
    // Si se elige "Solo jarras" con otro objeto seleccionado, no quedaria nada que mostrar
    if (value && classFilter && !JAR_CLASSES.includes(classFilter)) setClassFilter('')
  }
  // Incluir en el registro las reproducciones de videos grabados (modo demo/prueba).
  // Se activa solo si ninguna camara tiene RTSP (PC de pruebas o presentacion).
  const [includeDemo, setIncludeDemo] = useState(false)
  const includeDemoDecided = useRef(false)
  // Pruebas con videos grabados: la instalacion del local las apaga (NEX_PRUEBAS_CON_VIDEO=0)
  // y el dueno solo ve sus camaras. null = aun no se sabe (no se decide includeDemo).
  const [videoTests, setVideoTests] = useState(null)

  // Numero de la ultima consulta de metricas: descarta respuestas viejas que
  // lleguen tarde (ej. si se cambia un filtro mientras otra consulta esta en camino)
  const metricsRequestSeq = useRef(0)

  // Eventos y metricas (KPIs calculados en el servidor sobre TODOS los eventos del filtro)
  const fetchMetrics = useCallback(async () => {
    const seq = ++metricsRequestSeq.current
    try {
      const params = new URLSearchParams()
      if (cameraFilter) params.set('camera_id', cameraFilter)
      if (dateFilter) params.set('date', dateFilter)
      if (shiftFilter && shiftFilter !== 'todos') params.set('shift', shiftFilter)
      if (classFilter) params.set('class_name', classFilter)
      if (soloJarras) params.set('solo_jarras', 'true')
      if (includeDemo) params.set('include_demo', 'true')
      const evParams = new URLSearchParams(params)
      evParams.set('errores', errorView === 'solo' ? 'solo' : 'incluir')

      const [evRes, hrRes] = await Promise.all([
        fetch(`${API_BASE}/api/events?${evParams.toString()}`),
        fetch(`${API_BASE}/api/metrics/hourly?${params.toString()}`),
      ])
      if (seq !== metricsRequestSeq.current) return
      if (evRes.ok && hrRes.ok) {
        const [evData, hrData] = await Promise.all([evRes.json(), hrRes.json()])
        if (seq !== metricsRequestSeq.current) return
        setEvents(evData.eventos || [])
        setEventsTotal(evData.total ?? (evData.eventos || []).length)
        setMarcadosError(evData.marcados_error || 0)
        setMetrics(hrData)
        setHourly(hrData.por_hora || [])
        setTotalsByClass(hrData.totales_por_clase || {})
        setTotalsByZone(hrData.totales_por_zona || {})
        setApiOnline(true)
      }
    } catch (err) {
      setApiOnline(false)
    } finally {
      setLoading(false)
    }
  }, [cameraFilter, dateFilter, shiftFilter, classFilter, soloJarras, includeDemo, errorView])

  // Estado del monitor en vivo y del analisis en segundo plano (cambia seguido)
  const fetchStatus = useCallback(async () => {
    try {
      const [liveRes, jobRes] = await Promise.all([
        fetch(`${API_BASE}/api/live/status`),
        fetch(`${API_BASE}/api/pipeline/status`),
      ])
      if (liveRes.ok) {
        const lData = await liveRes.json()
        setLiveStatus(lData)
        if (lData.view_mode) setViewMode(lData.view_mode)
        if (typeof lData.show_zones === 'boolean') setShowZones(lData.show_zones)
      }
      if (jobRes.ok) {
        const jData = await jobRes.json()
        setJobStatus(jData)
        if (!jData.activo && jData.ultimo_reporte) {
          setLastReport(jData.ultimo_reporte)
        }
      }
      setApiOnline(liveRes.ok || jobRes.ok)
    } catch (err) {
      setApiOnline(false)
    }
  }, [])

  // Camaras, videos y clases (cambian poco)
  const fetchCatalog = useCallback(async () => {
    try {
      const [camRes, vidRes, clsRes, stRes] = await Promise.all([
        fetch(`${API_BASE}/api/cameras`),
        fetch(`${API_BASE}/api/videos`),
        fetch(`${API_BASE}/api/classes`),
        fetch(`${API_BASE}/api/status`),
      ])
      if (stRes.ok) {
        const stData = await stRes.json()
        setVideoTests(stData.pruebas_con_video !== false)
      }
      if (camRes.ok) {
        const camData = await camRes.json()
        setCameras(camData.camaras || [])
      }
      if (vidRes.ok) {
        const vidData = await vidRes.json()
        const details = vidData.detalle || []
        setVideosDetail(details)
        setSelectedVideo((prev) => prev || (details[0] ? details[0].path : ''))
      }
      if (clsRes.ok) {
        const cData = await clsRes.json()
        setAvailableClasses(cData.clases || [])
      }
    } catch (err) {
      setApiOnline(false)
    }
  }, [])

  const fetchData = useCallback(() => {
    fetchMetrics()
    fetchStatus()
    fetchCatalog()
  }, [fetchMetrics, fetchStatus, fetchCatalog])

  useEffect(() => {
    if (includeDemoDecided.current || cameras.length === 0 || videoTests === null) return
    includeDemoDecided.current = true
    if (videoTests && !cameras.some((c) => c.rtsp_url)) setIncludeDemo(true)
  }, [cameras, videoTests])

  // Sincronizar borrador RTSP y video sugerido cuando cambia la camara activa
  useEffect(() => {
    const cam = cameras.find((c) => c.id === activeCamId)
    if (cam) {
      setRtspDraft(cam.rtsp_url || '')
    }
  }, [activeCamId, cameras])

  // Metricas: al cambiar un filtro, y cada 5 s (30 s si el WebSocket avisa de los eventos nuevos)
  useEffect(() => {
    fetchMetrics()
    const timer = setInterval(fetchMetrics, wsConnected ? 30000 : 5000)
    return () => clearInterval(timer)
  }, [fetchMetrics, wsConnected])

  // Estado en vivo / analisis: rapido mientras hay algo en curso
  const monitores = liveStatus.monitores || {}
  const anyMonitorActive = Object.values(monitores).some((m) => m.activo)
  const busy = jobStatus.activo || anyMonitorActive
  useEffect(() => {
    fetchStatus()
    const timer = setInterval(fetchStatus, busy ? 1500 : 4000)
    return () => clearInterval(timer)
  }, [fetchStatus, busy])

  useEffect(() => {
    fetchCatalog()
    const timer = setInterval(fetchCatalog, 15000)
    return () => clearInterval(timer)
  }, [fetchCatalog])

  // Al terminar un analisis, refrescar metricas y lista de camaras de inmediato
  const wasJobActive = useRef(false)
  useEffect(() => {
    if (wasJobActive.current && !jobStatus.activo) {
      fetchMetrics()
      fetchCatalog()
    }
    wasJobActive.current = jobStatus.activo
  }, [jobStatus.activo, fetchMetrics, fetchCatalog])

  // El WebSocket se abre UNA vez; usa siempre la version actual de fetchMetrics
  const fetchMetricsRef = useRef(fetchMetrics)
  useEffect(() => {
    fetchMetricsRef.current = fetchMetrics
  }, [fetchMetrics])

  useEffect(() => {
    let ws
    let reconnectTimer
    let disposed = false

    const connectWs = () => {
      if (disposed) return
      try {
        ws = new WebSocket(WS_URL)
        ws.onopen = () => setWsConnected(true)
        ws.onmessage = () => fetchMetricsRef.current()
        ws.onclose = () => {
          setWsConnected(false)
          // Solo reconectar si el componente sigue montado (antes quedaban conexiones huerfanas)
          if (!disposed) reconnectTimer = setTimeout(connectWs, 4000)
        }
        ws.onerror = () => setWsConnected(false)
      } catch (e) {
        setWsConnected(false)
        if (!disposed) reconnectTimer = setTimeout(connectWs, 4000)
      }
    }

    connectWs()
    return () => {
      disposed = true
      if (reconnectTimer) clearTimeout(reconnectTimer)
      if (ws) ws.close()
    }
  }, [])

  const handleSelectCameraTab = (camId) => {
    setCameraFilter(camId)
    if (camId) {
      setActiveCamId(camId)
      const camVideo = videosDetail.find((v) => v.camera_id === camId)
      if (camVideo) {
        setSelectedVideo(camVideo.path)
      }
    }
  }

  const handleVideoDropdownChange = (vidPath) => {
    setSelectedVideo(vidPath)
    const info = videosDetail.find((v) => v.path === vidPath)
    if (info && info.camera_id) {
      setActiveCamId(info.camera_id)
    }
  }

  const handleSaveRtsp = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/cameras/${activeCamId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ rtsp_url: rtspDraft }),
      })
      if (res.ok) {
        const data = await res.json()
        setActionMsg(data.mensaje)
        fetchData()
      } else {
        const err = await res.json().catch(() => ({}))
        setActionMsg(err.detail || 'No se pudo guardar el enlace RTSP.')
      }
    } catch (e) {
      setActionMsg('Error al guardar el enlace RTSP.')
    }
  }

  // Cerrar visor de foto con tecla Escape
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setModalEvent(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  const handleDisplayChange = async (newMode, newShowZones) => {
    const targetMode = newMode !== undefined ? newMode : viewMode
    const targetZones = newShowZones !== undefined ? newShowZones : showZones
    setViewMode(targetMode)
    setShowZones(targetZones)
    try {
      const res = await fetch(`${API_BASE}/api/live/display`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ view_mode: targetMode, show_zones: targetZones }),
      })
      if (res.ok) {
        const data = await res.json()
        setLiveStatus(data.estado)
      }
    } catch (e) {
      // Silencioso si la vista no esta activa aun
    }
  }

  const camLabel = (id) => (id === 'demo' ? 'Demo (video grabado)' : CAMERA_LABELS[id] || id)

  const openView = (key) => {
    setViewKey(key)
    setViewOpen(true)
    setStreamKey(Date.now())
  }

  // Inicia el conteo en vivo de una camara (RTSP/USB) o una demo con un video grabado
  const handleStartLive = async (sourceToUse, camIdOverride = null) => {
    const targetCam = camIdOverride || activeCamId
    const src = (sourceToUse || '').trim()
    if (!src) {
      setActionMsg(
        videoTests
          ? `Aun no hay enlace RTSP configurado para ${camLabel(targetCam)}. Usa "Probar con video" o pega el enlace RTSP cuando estes en el local.`
          : `Aun no hay enlace RTSP configurado para ${camLabel(targetCam)}.`
      )
      return
    }
    setActiveCamId(targetCam)
    setActionMsg(`Iniciando ${camLabel(targetCam)}...`)
    try {
      const res = await fetch(`${API_BASE}/api/live/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source: src,
          camera_id: targetCam,
          view_mode: viewMode,
          show_zones: showZones,
        }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setActionMsg(data.detail || 'No se pudo iniciar la camara.')
        return
      }
      if (data.estado) setLiveStatus(data.estado)
      openView(data.clave || targetCam)
      setActionMsg(
        data.clave === 'demo'
          ? `Reproduciendo grabacion con marcas (no afecta el conteo en vivo): ${src.replace('videos/', '')}`
          : `${camLabel(targetCam)}: conteo en vivo iniciado.`
      )
      fetchCatalog()
    } catch (e) {
      setActionMsg('No se pudo iniciar la camara.')
    }
  }

  // Ver una camara: si ya esta contando solo se muestra; si no, se inicia con su RTSP guardado
  const handleViewCamera = (cam) => {
    setActiveCamId(cam.id)
    if (monitores[cam.id]?.activo) {
      openView(cam.id)
      return
    }
    if (cam.rtsp_url) {
      handleStartLive(cam.rtsp_url, cam.id)
    } else {
      setActionMsg(
        videoTests
          ? `${camLabel(cam.id)} no tiene enlace RTSP. Usa "Probar con video" para ver una grabacion.`
          : `${camLabel(cam.id)} no tiene enlace RTSP configurado.`
      )
    }
  }

  // Detener el conteo de una camara (o la demo)
  const handleStopCamera = async (key) => {
    try {
      const res = await fetch(`${API_BASE}/api/live/stop`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ camera_id: key }),
      })
      const data = await res.json().catch(() => ({}))
      if (data.estado) setLiveStatus(data.estado)
      if (key === viewKey) setViewOpen(false)
      setActionMsg(key === 'demo' ? 'Demo detenida.' : `${camLabel(key)}: conteo detenido.`)
      fetchCatalog()
    } catch (e) {
      setActionMsg('Error al detener la camara.')
    }
  }

  // Cerrar la vista solo oculta el video: las camaras siguen contando
  const handleCloseView = () => {
    if (viewKey === 'demo') {
      handleStopCamera('demo')
    }
    setViewOpen(false)
  }

  const startBackgroundAnalysis = async (videoPath, camIdOverride = null) => {
    if (!videoPath) return
    const info = videosDetail.find((v) => v.path === videoPath)
    const targetCam = camIdOverride || (info ? info.camera_id : activeCamId)
    setLastReport(null)
    setActionMsg(
      `Iniciando conteo de "${videoPath.replace('videos/', '')}" con las zonas de ${CAMERA_LABELS[targetCam] || targetCam}...`
    )
    try {
      const res = await fetch(`${API_BASE}/api/pipeline/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source: videoPath,
          camera_id: targetCam,
          skip_frames: 0,
        }),
      })
      if (res.ok) {
        const data = await res.json()
        setJobStatus(data.estado)
      } else {
        const err = await res.json().catch(() => ({}))
        setActionMsg(err.detail || 'No se pudo iniciar el analisis del video.')
      }
    } catch (e) {
      setActionMsg('Error de comunicacion con el servidor.')
    }
  }

  const handleCancelJob = async () => {
    try {
      await fetch(`${API_BASE}/api/pipeline/cancel`, { method: 'POST' })
      setActionMsg('Deteniendo analisis y guardando los eventos encontrados hasta ahora...')
    } catch (e) {
      setActionMsg('No se pudo cancelar el analisis.')
    }
  }

  const handleUploadAndAnalyze = async (event) => {
    const file = event.target.files?.[0]
    if (!file) return

    setUploadingVideo(true)
    setActionMsg(`Cargando archivo "${file.name}"...`)
    try {
      const formData = new FormData()
      formData.append('file', file)

      const upRes = await fetch(`${API_BASE}/api/videos/upload`, {
        method: 'POST',
        body: formData,
      })

      if (!upRes.ok) {
        const err = await upRes.json().catch(() => ({}))
        setActionMsg(err.detail || 'No se pudo subir el archivo de video.')
        setUploadingVideo(false)
        return
      }

      const upData = await upRes.json()
      const newVideoPath = upData.video_path
      const detectedCam = upData.camera_id || activeCamId
      setSelectedVideo(newVideoPath)
      setActiveCamId(detectedCam)
      setUploadingVideo(false)

      await startBackgroundAnalysis(newVideoPath, detectedCam)
    } catch (err) {
      setActionMsg('Error al subir el video desde la computadora.')
      setUploadingVideo(false)
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const shiftChecker = SHIFTS[shiftFilter]?.check || (() => true)

  const filteredHourly = useMemo(() => {
    return hourly.filter((item) => {
      const h = parseInt(item.hora.split(':')[0], 10)
      return shiftChecker(h)
    })
  }, [hourly, shiftFilter])

  // El turno ya se filtra en el servidor; los eventos llegan filtrados
  const filteredEvents = events
  const shownEvents = filteredEvents.slice(0, 150)

  // Marcar / quitar la marca de error: el registro no se borra, solo deja de contar
  const markEventError = async (ev, marcado) => {
    setMarkingId(ev.id)
    try {
      const res = await fetch(`${API_BASE}/api/events/${ev.id}/error`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ marcado }),
      })
      if (!res.ok) {
        setActionMsg('No se pudo cambiar la marca del registro. Intenta de nuevo.')
        return
      }
      const data = await res.json()
      const updated = data.evento
      // Se actualiza la fila al instante (queda tachada o vuelve a la normalidad)
      setEvents((prev) => prev.map((e) => (e.id === updated.id ? updated : e)))
      setModalEvent((cur) => (cur && cur.id === updated.id ? updated : cur))
      setActionMsg(
        marcado
          ? `Registro #${updated.id} marcado como error: ya no cuenta en los números ni en el Excel.`
          : `Registro #${updated.id} vuelve a contar.`
      )
      fetchMetrics()
    } catch (err) {
      setActionMsg('No se pudo cambiar la marca del registro (sin conexión con el servidor).')
    } finally {
      setMarkingId(null)
    }
  }

  // Visor de fotos: recorre las fotos de la tabla con Anterior / Siguiente
  const photoEvents = shownEvents.filter((e) => e.snapshot_url)
  const modalIndex = modalEvent ? photoEvents.findIndex((e) => e.id === modalEvent.id) : -1
  const openPhoto = (ev) => {
    setModalEvent(ev)
    setModalFull(false)
  }
  const closePhoto = () => {
    setModalEvent(null)
    setModalFull(false)
  }
  const goPhoto = (delta) => {
    const next = photoEvents[modalIndex + delta]
    if (modalIndex >= 0 && next) setModalEvent(next)
  }
  const goPhotoRef = useRef(goPhoto)
  goPhotoRef.current = goPhoto
  useEffect(() => {
    if (!modalEvent) return undefined
    const onKey = (e) => {
      if (e.key === 'ArrowLeft') goPhotoRef.current(-1)
      else if (e.key === 'ArrowRight') goPhotoRef.current(1)
      else if (e.key === 'Escape') {
        setModalEvent(null)
        setModalFull(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [modalEvent])

  // KPIs calculados por el servidor sobre TODOS los eventos del filtro
  // (antes se contaban en el navegador solo los ultimos 300 eventos)
  const kpis = {
    jarrasLev: metrics.jarras_levantadas_total || 0,
    jarrasDev: metrics.jarras_devueltas_total || 0,
    objLev: metrics.objetos_levantados_total || 0,
    objDev: metrics.objetos_devueltos_total || 0,
    movimientos: metrics.total_eventos ?? eventsTotal,
  }

  const maxHourlyValue = useMemo(() => {
    const vals = filteredHourly.map((h) =>
      Math.max(h.objetos_levantados || 0, h.objetos_devueltos || 0)
    )
    return Math.max(1, ...vals)
  }, [filteredHourly])

  const activeCameraObj = cameras.find((c) => c.id === activeCamId)

  return (
    <div className="dashboard">
      <header className="topbar">
        <div>
          <h1>Nex Vision — Control Multi-Camara de Cocina</h1>
          <p className="subtitle">
            Monitoreo de jarras, utensilios e insumos en Cocina 1, Cocina 2 y Almacen (La Paz)
          </p>
        </div>
        <div className="status-badges">
          <span className={`badge ${apiOnline ? 'online' : 'offline'}`}>
            API: {apiOnline ? 'EN LINEA' : 'OFFLINE'}
          </span>
          <span className={`badge ${wsConnected ? 'online' : 'warn'}`}>
            WS: {wsConnected ? 'ACTIVO' : 'ESPERA'}
          </span>
          <span
            className={`badge ${
              liveStatus.camaras_en_vivo > 0 && !liveStatus.camaras_reconectando ? 'online' : 'warn'
            }`}
            title="Camaras contando en vivo / camaras con enlace RTSP configurado"
          >
            CAMARAS EN VIVO: {liveStatus.camaras_en_vivo || 0}/{cameras.filter((c) => c.rtsp_url).length}
            {liveStatus.camaras_reconectando > 0 && ` (${liveStatus.camaras_reconectando} reconectando)`}
          </span>
        </div>
      </header>

      {/* SELECTOR RAPIDO DE CAMARAS (COCINA 1 / COCINA 2 / ALMACEN) */}
      <nav className="camera-tabs">
        <button
          className={`cam-tab ${cameraFilter === '' ? 'active' : ''}`}
          onClick={() => handleSelectCameraTab('')}
        >
          Todas las Camaras ({cameras.length})
        </button>
        {cameras.map((cam) => {
          const isLive = !!monitores[cam.id]?.activo
          return (
            <button
              key={cam.id}
              className={`cam-tab ${cameraFilter === cam.id ? 'active' : ''}`}
              onClick={() => handleSelectCameraTab(cam.id)}
            >
              <span>{cam.nombre}</span>
              <span className={`tab-dot ${isLive ? 'live' : ''}`} />
            </button>
          )
        })}
      </nav>

      {/* CENTRO DE CONTROL: GRABACIONES + CONFIGURACION RTSP POR CAMARA */}
      <section className="panel control-center">
        <div className="control-grid">
          {/* Bloque 1: Grabaciones de Nex o subir video (no aparece en la instalacion del local) */}
          {videoTests && (
          <div className="control-box">
            <h2>1. Revisar Grabacion de Camaras Nex</h2>
            <p className="helper-text">
              Selecciona una grabacion o sube un video nuevo. El sistema asigna automaticamente las zonas ROI de{' '}
              <code>{CAMERA_LABELS[activeCamId] || activeCamId}</code>.
            </p>

            <div className="upload-row">
              <input
                ref={fileInputRef}
                type="file"
                accept="video/*"
                style={{ display: 'none' }}
                onChange={handleUploadAndAnalyze}
              />
              <button
                className="btn-primary"
                disabled={uploadingVideo || jobStatus.activo}
                onClick={() => fileInputRef.current && fileInputRef.current.click()}
              >
                {uploadingVideo ? 'Subiendo video...' : 'Subir video de mi PC y Contar'}
              </button>
              <span className="or-divider">o elegir grabacion local:</span>
            </div>

            <div className="control-row">
              <select
                value={selectedVideo}
                onChange={(e) => handleVideoDropdownChange(e.target.value)}
              >
                {videosDetail.map((v) => (
                  <option key={v.path} value={v.path}>
                    [{CAMERA_LABELS[v.camera_id] || v.camera_id}] {v.name}
                  </option>
                ))}
              </select>
              <button
                className="btn-secondary"
                disabled={jobStatus.activo || uploadingVideo || !selectedVideo}
                onClick={() => startBackgroundAnalysis(selectedVideo)}
              >
                {jobStatus.activo ? 'Analizando...' : 'Contar Video'}
              </button>
              <button
                className="btn-outline"
                disabled={!selectedVideo}
                onClick={() => {
                  const info = videosDetail.find((v) => v.path === selectedVideo)
                  handleStartLive(selectedVideo, info ? info.camera_id : activeCamId)
                }}
              >
                Reproducir con Marcas
              </button>
            </div>
          </div>
          )}

          {/* Bloque 2: Cambio de camara y configuracion RTSP lista para el local */}
          <div className="control-box">
            <h2>{videoTests ? '2. Camaras en Tiempo Real (Listo para RTSP en Local)' : 'Camaras del local'}</h2>
            <p className="helper-text">
              {videoTests
                ? <>Elige la camara de Nex. Cuando instales el sistema en el local, pega su enlace <code>rtsp://...</code> y presiona Guardar RTSP.</>
                : 'Elige una camara para conectarla o detenerla. Las camaras cuentan solas al encender la PC.'}
            </p>

            <div className="control-row" style={{ marginBottom: '0.55rem' }}>
              <select
                value={activeCamId}
                onChange={(e) => setActiveCamId(e.target.value)}
              >
                {cameras.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.nombre} ({c.zona_roi})
                  </option>
                ))}
              </select>
              {videoTests && (
                <button
                  className="btn-outline"
                  onClick={() => {
                    const cam = cameras.find((c) => c.id === activeCamId)
                    const src = (cam && cam.default_video) || selectedVideo
                    handleStartLive(src, activeCamId)
                  }}
                >
                  Probar con video ({CAMERA_LABELS[activeCamId] || activeCamId})
                </button>
              )}
            </div>

            <div className="control-row">
              <input
                type="text"
                value={rtspDraft}
                onChange={(e) => setRtspDraft(e.target.value)}
                placeholder="rtsp://usuario:clave@IP_DVR:554/stream (o 0 para USB)"
              />
              <button className="btn-secondary" onClick={handleSaveRtsp}>
                Guardar RTSP
              </button>
              {!monitores[activeCamId]?.activo ? (
                <button
                  className="btn-primary"
                  onClick={() => handleStartLive(rtspDraft, activeCamId)}
                >
                  Conectar en Vivo
                </button>
              ) : (
                <button className="btn-danger" onClick={() => handleStopCamera(activeCamId)}>
                  Detener conteo
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Barra de progreso del analisis de video largo */}
        {jobStatus.activo && (
          <div className="progress-panel">
            <div className="progress-header">
              <strong>
                Analizando [{CAMERA_LABELS[jobStatus.camera_id] || jobStatus.camera_id}]{' '}
                {jobStatus.fuente.replace('videos/', '')} —{' '}
                {jobStatus.progreso_conocido === false
                  ? `${jobStatus.frames_procesados} cuadros procesados`
                  : `${jobStatus.progreso_pct}%`}
              </strong>
              <span>
                Eventos detectados: <strong>{jobStatus.eventos_encontrados}</strong> (Jarras:{' '}
                <strong>{jobStatus.jarras_encontradas}</strong>)
              </span>
              <button className="btn-danger" onClick={handleCancelJob}>
                Detener y Guardar
              </button>
            </div>
            <div className="progress-track">
              <div
                className="progress-fill"
                style={{ width: `${Math.max(3, jobStatus.progreso_pct)}%` }}
              />
            </div>
          </div>
        )}

        {actionMsg && <div className="action-banner">{actionMsg}</div>}

        {Object.entries(monitores)
          .filter(([, m]) => m.error)
          .map(([key, m]) => (
            <div key={key} className="action-banner" style={{ borderColor: '#f93e3e', color: '#b41d1d' }}>
              <strong>{camLabel(key)}:</strong>{' '}
              {m.conexion === 'reconectando' ? 'camara sin senal, reconectando... ' : 'error: '}
              {m.error}
              {m.reconexiones > 0 && ` (reconexiones: ${m.reconexiones})`}
            </div>
          ))}

        {/* Resumen inmediato al terminar un analisis */}
        {lastReport && !jobStatus.activo && (
          <div className="report-summary-box">
            <h3>
              Ultimo analisis completado [{CAMERA_LABELS[lastReport.camera_id] || lastReport.camera_id}]:{' '}
              {lastReport.fuente.replace('videos/', '')}
            </h3>
            <p>
              Duracion analizada: <strong>{lastReport.duracion_video_s}s</strong> | Jarras levantadas:{' '}
              <strong>{lastReport.jarras_levantadas}</strong> | Total salidas de zona:{' '}
              <strong>{lastReport.objetos_levantados_total}</strong>
            </p>
            {lastReport.conteo_por_clase && Object.keys(lastReport.conteo_por_clase).length > 0 && (
              <div className="report-tags">
                {Object.entries(lastReport.conteo_por_clase).map(([cls, c]) => (
                  <span key={cls} className="report-tag">
                    {cls}: {c.levantados} lev. / {c.devueltos} dev.
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Reproductor MJPEG en vivo con selector de camara y modo visual limpio */}
        {viewOpen && viewKey && (
          <div className="live-stream-box">
            <div className="live-stream-header">
              <div>
                <strong>
                  Vista en Directo [{camLabel(viewKey)}]
                  {monitores[viewKey]?.activo
                    ? ` — ${(monitores[viewKey].fuente || '').replace('videos/', '')} (${monitores[viewKey].resolucion}, ${monitores[viewKey].fps} img/s)`
                    : ' — detenida'}
                </strong>
                <div className="live-controls-bar">
                  <div className="live-quick-switch">
                    <span>Ver camara:</span>
                    {cameras.map((c) => (
                      <button
                        key={c.id}
                        className={`btn-mini ${viewKey === c.id ? 'active' : ''}`}
                        title={monitores[c.id]?.activo ? 'Contando en vivo' : 'Detenida'}
                        onClick={() => handleViewCamera(c)}
                      >
                        {CAMERA_LABELS[c.id] || c.nombre}
                        {monitores[c.id]?.activo ? ' ●' : ''}
                      </button>
                    ))}
                    {monitores.demo?.activo && (
                      <button
                        className={`btn-mini ${viewKey === 'demo' ? 'active' : ''}`}
                        onClick={() => openView('demo')}
                      >
                        Demo
                      </button>
                    )}
                  </div>
                  <div className="live-quick-switch">
                    <span>Modo visual:</span>
                    <button
                      className={`btn-mini ${viewMode === 'limpia' ? 'active-blue' : ''}`}
                      title="Oculta cajas amontonadas, resalta Jarras y eventos recientes"
                      onClick={() => handleDisplayChange('limpia', showZones)}
                    >
                      Vista Limpia
                    </button>
                    <button
                      className={`btn-mini ${viewMode === 'solo_jarras' ? 'active-blue' : ''}`}
                      title="Muestra unicamente Jarras y el objeto que acaba de moverse"
                      onClick={() => handleDisplayChange('solo_jarras', showZones)}
                    >
                      Solo Jarras
                    </button>
                    <button
                      className={`btn-mini ${viewMode === 'tecnica' ? 'active-blue' : ''}`}
                      title="Muestra todas las detecciones y porcentajes (modo tecnico)"
                      onClick={() => handleDisplayChange('tecnica', showZones)}
                    >
                      Vista Tecnica
                    </button>
                    <button
                      className={`btn-mini ${showZones ? 'active' : ''}`}
                      onClick={() => handleDisplayChange(viewMode, !showZones)}
                    >
                      Zonas ROI: {showZones ? 'SI' : 'NO'}
                    </button>
                  </div>
                </div>
              </div>
              <button
                className="btn-outline"
                onClick={handleCloseView}
                title={viewKey === 'demo' ? 'Detiene la demo' : 'Oculta el video; la camara sigue contando'}
              >
                {viewKey === 'demo' ? 'Detener demo' : 'Cerrar vista'}
              </button>
            </div>
            {monitores[viewKey]?.activo ? (
              <img
                src={`${API_BASE}/api/live/stream?camera_id=${encodeURIComponent(viewKey)}&session=${streamKey}`}
                alt={`Vista de ${camLabel(viewKey)}`}
                className="live-video-img"
              />
            ) : (
              <p className="empty-msg">
                {camLabel(viewKey)} no esta contando en este momento. Usa "Ver" en la tarjeta de la camara para iniciarla.
              </p>
            )}
          </div>
        )}
      </section>

      {/* FILTROS DE CONSULTA */}
      <section className="filters-bar">
        <div className="filter-group">
          <label>Camara</label>
          <select value={cameraFilter} onChange={(e) => handleSelectCameraTab(e.target.value)}>
            <option value="">Todas las camaras</option>
            {cameras.map((c) => (
              <option key={c.id} value={c.id}>
                {c.nombre}
              </option>
            ))}
          </select>
        </div>

        <div className="filter-group">
          <label>Fecha</label>
          <input
            type="date"
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value)}
          />
          {dateFilter && (
            <button className="btn-clear" onClick={() => setDateFilter('')}>
              Mostrar todas
            </button>
          )}
        </div>

        <div className="filter-group">
          <label>Turno</label>
          <select value={shiftFilter} onChange={(e) => setShiftFilter(e.target.value)}>
            {Object.entries(SHIFTS).map(([key, s]) => (
              <option key={key} value={key}>
                {s.label}
              </option>
            ))}
          </select>
        </div>

        <div className="filter-group">
          <label>Mostrar</label>
          <div className="scope-switch">
            <button
              className={`btn-mini ${!soloJarras ? 'active-blue' : ''}`}
              title="Todos los objetos registrados (tapers, botellas, ollas... se equivocan mas: revisa la foto)"
              onClick={() => handleSoloJarras(false)}
            >
              Todos los objetos
            </button>
            <button
              className={`btn-mini ${soloJarras ? 'active-blue' : ''}`}
              title="Solo jarras y jarras de licuadora: lo que el sistema reconoce mejor"
              onClick={() => handleSoloJarras(true)}
            >
              Solo jarras
            </button>
          </div>
        </div>

        <div className="filter-group">
          <label>Objeto</label>
          <select value={classFilter} onChange={(e) => setClassFilter(e.target.value)}>
            <option value="">{soloJarras ? 'Todas las jarras' : 'Todos los objetos'}</option>
            {availableClasses.filter((cls) => !soloJarras || JAR_CLASSES.includes(cls)).map((cls) => (
              <option key={cls} value={cls}>
                {cls}
              </option>
            ))}
          </select>
        </div>

        {videoTests && (
        <div className="filter-group">
          <label>Origen</label>
          <label
            className="checkbox-label"
            title="Muestra tambien lo detectado al reproducir videos grabados (Probar con video). No son conteos reales del local."
          >
            <input type="checkbox" checked={includeDemo} onChange={(e) => setIncludeDemo(e.target.checked)} />
            Incluir pruebas con video
          </label>
        </div>
        )}

        <div className="filter-group">
          <label>Registros</label>
          <div className="scope-switch">
            <button
              className={`btn-mini ${errorView === 'todos' ? 'active-blue' : ''}`}
              title="Todos los registros. Los marcados como error se ven tachados y no cuentan."
              onClick={() => setErrorView('todos')}
            >
              Todos
            </button>
            <button
              className={`btn-mini ${errorView === 'solo' ? 'active-red' : ''}`}
              title="Ver solo los registros que alguien marcó como error (para revisarlos o quitarles la marca)"
              onClick={() => setErrorView('solo')}
            >
              Marcados como error{errorView === 'todos' && marcadosError > 0 ? ` (${marcadosError})` : ''}
            </button>
          </div>
        </div>

        <button className="btn-secondary" onClick={fetchData}>
          Refrescar
        </button>
        <a
          className="btn-outline"
          title="Descarga los movimientos de los filtros actuales para abrirlos en Excel (sin los marcados como error)"
          href={`${API_BASE}/api/events/export.csv?${new URLSearchParams(
            Object.fromEntries(
              Object.entries({
                camera_id: cameraFilter,
                date: dateFilter,
                shift: shiftFilter !== 'todos' ? shiftFilter : '',
                class_name: classFilter,
                solo_jarras: soloJarras ? 'true' : '',
                include_demo: includeDemo ? 'true' : '',
                errores: errorView === 'solo' ? 'solo' : '',
              }).filter(([, v]) => v)
            )
          ).toString()}`}
        >
          {errorView === 'solo' ? 'Descargar marcados (CSV)' : 'Descargar Excel (CSV)'}
        </a>
        <a className="btn-outline" href="/guia.html" target="_blank" rel="noreferrer" title="Guia de uso">
          Ayuda
        </a>
      </section>

      {/* TARJETAS KPI */}
      <section className="kpi-grid">
        <div className="kpi-card highlight">
          <span className="kpi-title">Jarras Levantadas</span>
          <strong className="kpi-value">{kpis.jarrasLev}</strong>
          <span className="kpi-sub">Devueltas a zona: {kpis.jarrasDev}</span>
        </div>

        <div className="kpi-card">
          <span className="kpi-title">
            {soloJarras ? 'Total Levantados (solo jarras)' : 'Total Objetos Levantados'}
          </span>
          <strong className="kpi-value">{kpis.objLev}</strong>
          <span className="kpi-sub">Devueltos a zona: {kpis.objDev}</span>
        </div>

        <div className="kpi-card">
          <span className="kpi-title">Movimientos en Bitacora</span>
          <strong className="kpi-value">{kpis.movimientos}</strong>
          <span className="kpi-sub">
            Filtro: {cameraFilter ? CAMERA_LABELS[cameraFilter] : 'Todas las camaras'}
            {soloJarras ? ' · Solo jarras' : ''}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-title">Camaras Configuradas</span>
          <strong className="kpi-value">{cameras.length}</strong>
          <span className="kpi-sub">
            {activeCameraObj ? activeCameraObj.zona_roi : 'Cocina 1, Cocina 2, Almacen'}
          </span>
        </div>
      </section>

      <div className="main-grid">
        {/* GRAFICO POR HORA */}
        <section className="panel chart-panel">
          <div className="panel-header">
            <h2>Actividad por Hora (Salidas vs Entradas en Zonas ROI)</h2>
            <div className="legend">
              <span className="dot lifted-dot" /> Levantado (salida)
              <span className="dot returned-dot" /> Devuelto (entrada)
            </div>
          </div>

          <div className="bar-chart">
            {filteredHourly.map((item) => {
              const levPct = Math.round(((item.objetos_levantados || 0) / maxHourlyValue) * 100)
              const devPct = Math.round(((item.objetos_devueltos || 0) / maxHourlyValue) * 100)
              const hasActivity = item.objetos_levantados > 0 || item.objetos_devueltos > 0
              return (
                <div
                  key={item.hora}
                  className={`bar-col ${hasActivity ? 'active-hour' : ''}`}
                  title={`${item.hora} -> Levantados: ${item.objetos_levantados}, Devueltos: ${item.objetos_devueltos}`}
                >
                  <div className="bars-wrap">
                    <div className="bar bar-lifted" style={{ height: `${levPct}%` }}>
                      {item.objetos_levantados > 0 && <span>{item.objetos_levantados}</span>}
                    </div>
                    <div className="bar bar-returned" style={{ height: `${devPct}%` }}>
                      {item.objetos_devueltos > 0 && <span>{item.objetos_devueltos}</span>}
                    </div>
                  </div>
                  <span className="bar-label">{item.hora.slice(0, 2)}h</span>
                </div>
              )
            })}
          </div>

          {/* Resumen rapido por zona ROI debajo del grafico */}
          {Object.keys(totalsByZone).length > 0 && (
            <div className="zones-summary">
              <h3>Actividad por Zona ROI</h3>
              <div className="report-tags">
                {Object.entries(totalsByZone).map(([zName, c]) => (
                  <span key={zName} className="zone-chip">
                    {zName}: <strong>{c.levantados}</strong> sal. / <strong>{c.devueltos}</strong> ent.
                  </span>
                ))}
              </div>
            </div>
          )}
        </section>

        {/* CONTEO POR OBJETO Y FICHAS DE LAS 3 CAMARAS */}
        <aside className="side-panels">
          <section className="panel">
            <h2>Resumen por Tipo de Objeto</h2>
            {Object.keys(totalsByClass).length === 0 ? (
              <p className="empty-msg">Sin registros para los filtros actuales.</p>
            ) : (
              <ul className="class-list">
                {Object.entries(totalsByClass)
                  .sort((a, b) => b[1].levantados - a[1].levantados)
                  .map(([clsName, counts]) => (
                    <li key={clsName} className="class-item">
                      <span className="class-name">{clsName}</span>
                      <div className="class-badges">
                        <span className="pill lifted-pill">{counts.levantados} sal.</span>
                        <span className="pill returned-pill">{counts.devueltos} ent.</span>
                      </div>
                    </li>
                  ))}
              </ul>
            )}
          </section>

          <section className="panel">
            <h2>Camaras de Nex ({cameras.length})</h2>
            <div className="cameras-stack">
              {cameras.map((cam) => (
                <div
                  key={cam.id}
                  className={`camera-card ${activeCamId === cam.id ? 'selected-cam' : ''}`}
                >
                  <div className="camera-header">
                    <strong>{cam.nombre}</strong>
                    <span
                      className={`cam-status ${
                        cam.estado === 'en_vivo'
                          ? 'live'
                          : cam.estado === 'reconectando'
                          ? 'warn'
                          : cam.estado === 'rtsp_listo'
                          ? 'active'
                          : 'video'
                      }`}
                    >
                      {cam.estado === 'en_vivo'
                        ? 'CONTANDO EN VIVO'
                        : cam.estado === 'reconectando'
                        ? 'RECONECTANDO'
                        : cam.estado === 'rtsp_listo'
                        ? 'DETENIDA'
                        : 'SIN RTSP'}
                    </span>
                  </div>
                  <p>
                    <strong>Zonas:</strong> {cam.zona_roi}
                  </p>
                  <p>
                    <strong>RTSP:</strong>{' '}
                    {cam.rtsp_url ? <code>{cam.rtsp_url}</code> : <span className="muted-sm">Pendiente (se configura en local)</span>}
                  </p>
                  {monitores[cam.id]?.activo && (
                    <p>
                      <strong>Esta sesion:</strong> {monitores[cam.id].jarras_levantadas_sesion} jarras levantadas
                      {' '}| {monitores[cam.id].fps} img/s
                    </p>
                  )}
                  <p>
                    <strong>Eventos en BD:</strong> {cam.eventos_registrados}
                  </p>
                  <div className="cam-card-actions">
                    <button
                      className="btn-mini"
                      onClick={() => handleSelectCameraTab(cam.id)}
                    >
                      Filtrar
                    </button>
                    <button className="btn-mini active" onClick={() => handleViewCamera(cam)}>
                      Ver
                    </button>
                    {cam.rtsp_url &&
                      (monitores[cam.id]?.activo ? (
                        <button className="btn-mini" onClick={() => handleStopCamera(cam.id)}>
                          Detener conteo
                        </button>
                      ) : (
                        <button className="btn-mini" onClick={() => handleStartLive(cam.rtsp_url, cam.id)}>
                          Iniciar conteo
                        </button>
                      ))}
                    {videoTests && cam.default_video && (
                      <button
                        className="btn-mini"
                        title="Reproduce una grabacion con marcas sin afectar el conteo en vivo"
                        onClick={() => handleStartLive(cam.default_video, cam.id)}
                      >
                        Probar con video
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </aside>
      </div>

      {/* TABLA DE BITACORA */}
      <section className="panel table-panel">
        <h2>
          {errorView === 'solo'
            ? 'Registros marcados como error'
            : `Detalle de Movimientos Registrados${soloJarras ? ' — Solo jarras' : ''}`}{' '}
          (
          {eventsTotal > filteredEvents.length
            ? `últimos ${Math.min(150, filteredEvents.length)} de ${eventsTotal}`
            : eventsTotal}
          )
        </h2>
        <p className="table-hint">
          {errorView === 'solo'
            ? 'Estos registros no cuentan en los números, el gráfico ni el Excel. Si uno era correcto, abre su foto y usa "Quitar marca de error".'
            : 'Haz clic en una foto para verla en grande. Si la foto muestra que el sistema se equivocó, usa "Marcar como error" en la ventana de la foto: el registro no se borra, pero deja de contar.'}
          {errorView === 'todos' && marcadosError > 0 && (
            <strong className="error-count">
              {' '}
              {marcadosError === 1
                ? '1 registro marcado como error (no cuenta).'
                : `${marcadosError} registros marcados como error (no cuentan).`}
            </strong>
          )}
        </p>
        {loading ? (
          <p className="empty-msg">Cargando registros...</p>
        ) : filteredEvents.length === 0 ? (
          <p className="empty-msg">
            {errorView === 'solo'
              ? 'No hay registros marcados como error para los filtros seleccionados.'
              : 'Sin movimientos para los filtros seleccionados.'}
          </p>
        ) : (
          <div className="table-responsive">
            <table className="events-table">
              <thead>
                <tr>
                  <th>Nro</th>
                  <th>Fecha y hora</th>
                  <th>Cámara</th>
                  <th>Objeto</th>
                  <th>Movimiento</th>
                  <th>Foto</th>
                </tr>
              </thead>
              <tbody>
                {shownEvents.map((ev) => (
                  <tr key={ev.id} className={ev.marcado_error ? 'row-error' : ''}>
                    <td className="cell-text">#{ev.id}</td>
                    <td className="cell-text">
                      {ev.created_at ? new Date(ev.created_at).toLocaleString('es-BO') : '-'}
                    </td>
                    <td>
                      <span className="cam-chip">{CAMERA_LABELS[ev.camera_id] || ev.camera_id}</span>
                    </td>
                    <td>
                      <strong className="cell-text">{ev.class_name}</strong>
                      {ev.marcado_error && (
                        <span className="error-chip" title="No cuenta en los números ni en el Excel">
                          Marcado como error
                        </span>
                      )}
                      {(ev.modo === 'demo' || ev.modo === 'prueba') && (
                        <span className="demo-chip" title="Detectado en una prueba con video grabado">
                          PRUEBA
                        </span>
                      )}
                    </td>
                    <td>
                      <span className={`action-tag ${ev.event_type === 'salida' ? 'tag-lifted' : 'tag-returned'}`}>
                        {ev.event_type === 'salida' ? 'Levantado' : 'Devuelto'}
                      </span>
                    </td>
                    <td>
                      {ev.snapshot_url ? (
                        <button
                          className="thumb-btn"
                          title="Ver la foto en grande"
                          onClick={() => openPhoto(ev)}
                        >
                          <img
                            src={`${API_BASE}${ev.snapshot_url}`}
                            alt={`Foto del registro ${ev.id}`}
                            className="thumb-img"
                            loading="lazy"
                          />
                        </button>
                      ) : (
                        <span className="muted-sm">Sin foto</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* VISOR DE FOTOS: grande, anterior / siguiente, pantalla completa y marcar como error */}
      {modalEvent && (
        <div className="modal-backdrop" onClick={closePhoto}>
          <div className={`modal-card ${modalFull ? 'modal-full' : ''}`} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h3>
                  Registro #{modalEvent.id} — {modalEvent.class_name}{' '}
                  {modalEvent.event_type === 'salida' ? 'levantado' : 'devuelto'}
                  {modalEvent.marcado_error && <span className="error-chip">Marcado como error</span>}
                </h3>
                <p className="subtitle">
                  {CAMERA_LABELS[modalEvent.camera_id] || modalEvent.camera_id} ·{' '}
                  {modalEvent.created_at ? new Date(modalEvent.created_at).toLocaleString('es-BO') : ''}
                  {modalIndex >= 0 && ` · Foto ${modalIndex + 1} de ${photoEvents.length}`}
                </p>
              </div>
              <button className="btn-danger" onClick={closePhoto}>
                Cerrar
              </button>
            </div>
            <div className="modal-toolbar">
              <button
                className="btn-outline"
                disabled={modalIndex <= 0}
                title="Registro anterior de la tabla (tecla ←)"
                onClick={() => goPhoto(-1)}
              >
                ← Anterior
              </button>
              <button
                className="btn-outline"
                disabled={modalIndex < 0 || modalIndex >= photoEvents.length - 1}
                title="Registro siguiente de la tabla (tecla →)"
                onClick={() => goPhoto(1)}
              >
                Siguiente →
              </button>
              <button className="btn-outline" onClick={() => setModalFull((v) => !v)}>
                {modalFull ? 'Achicar' : 'Pantalla completa'}
              </button>
              <span className="toolbar-spacer" />
              {modalEvent.marcado_error ? (
                <button
                  className="btn-outline"
                  disabled={markingId === modalEvent.id}
                  title="El registro vuelve a contar en los números y el Excel"
                  onClick={() => markEventError(modalEvent, false)}
                >
                  Quitar marca de error
                </button>
              ) : (
                <button
                  className="btn-outline btn-mark-error"
                  disabled={markingId === modalEvent.id}
                  title="El registro no se borra: queda tachado y deja de contar en los números y el Excel"
                  onClick={() => markEventError(modalEvent, true)}
                >
                  Marcar como error
                </button>
              )}
            </div>
            <img
              src={`${API_BASE}${modalEvent.snapshot_url}`}
              alt={`Foto del registro ${modalEvent.id}`}
              className="modal-snapshot-img"
              title={modalFull ? 'Clic para achicar' : 'Clic para ver en pantalla completa'}
              onClick={() => setModalFull((v) => !v)}
            />
          </div>
        </div>
      )}
    </div>
  )
}

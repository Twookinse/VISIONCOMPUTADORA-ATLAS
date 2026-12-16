# Guía de instalación de Nex Vision en el local

Esta guía es para quien instala el sistema (una sola vez). El personal de Nex
usa la **Guía de uso**, que está dentro de la app (botón **Ayuda**) y en
`dashboard/public/guia.html`.

Al terminar, la PC del local queda así:

- El conteo de las **3 cámaras empieza solo** al encender la PC (sin abrir nada).
- En el escritorio hay un ícono **Nex Vision** que abre el panel en su propia ventana.
- Si el servidor se cae, se reinicia solo; las fotos antiguas se borran solas y
  la base de datos se respalda todos los días.

---

## 1. Antes de ir al local

### Requisitos de la PC

| | Mínimo | Recomendado |
|---|---|---|
| Sistema | Windows 10 u 11 (64 bits) | Windows 11 |
| Procesador | 4 núcleos | 6 núcleos o más |
| Memoria | 8 GB | 16 GB |
| Disco libre | 10 GB | 50 GB (fotos y respaldos de meses) |
| Red | Conectada a la misma red que el grabador de las cámaras (DVR/NVR) | Cable de red, no WiFi |

No necesita tarjeta gráfica: el sistema limita cuántas imágenes analiza por
segundo en cada cámara para que alcance la CPU (ver paso 6).

### Qué llevar

1. **La carpeta del proyecto**, rama `RamaNueva` actualizada (con `git clone` o en
   un pendrive). Ya incluye el panel compilado (`dashboard/dist`).
2. **El modelo `jarras_nex_v6.pt`** (copia de `models\custom\` de la PC de desarrollo).
   No está en el repositorio porque Git ignora los `.pt`: llévalo en el pendrive.
3. **Python 3.11** para Windows (instalador de https://www.python.org/downloads/windows/)
   por si la PC no lo tiene.
4. **Los datos del grabador (DVR/NVR):** dirección IP, usuario, contraseña y número
   de canal de cada cámara.

### Enlaces RTSP según la marca del grabador

| Marca | Enlace (canal 1) |
|---|---|
| Hikvision | `rtsp://USUARIO:CLAVE@IP:554/Streaming/Channels/101` (canal 2: `201`, canal 3: `301`) |
| Dahua | `rtsp://USUARIO:CLAVE@IP:554/cam/realmonitor?channel=1&subtype=0` |
| XMEye / genéricos | `rtsp://IP:554/user=USUARIO&password=CLAVE&channel=1&stream=0.sdp` |

**Consejo para CPU:** muchos grabadores ofrecen un **flujo secundario** de menor
resolución (Hikvision `102`, Dahua `subtype=1`). Si la imagen se ve bien, conviene
usarlo: el sistema trabaja más rápido y con menos uso de red.

Puedes probar cada enlace antes con **VLC** (Medio → Abrir ubicación de red).

---

## 2. Instalación

1. Copia la carpeta del proyecto a **`C:\NexVision`** (u otra ruta **fuera de
   OneDrive**: OneDrive bloquea y corrompe archivos mientras el sistema los usa).
2. Copia `jarras_nex_v6.pt` a `C:\NexVision\models\custom\`.
3. Si la PC no tiene Python 3.11, instálalo marcando **"Add python.exe to PATH"**.
4. Abre la carpeta `instalar` y haz doble clic en **`Instalar_Nex.bat`**.
   - La primera vez tarda 10–20 minutos (descarga las librerías).
   - Pregunta si quieres **ver el panel desde el celular**. Si respondes `s`,
     crea una contraseña y la muestra en pantalla: **anótala**. Para abrir el
     puerto en el firewall, ejecuta el instalador como administrador
     (clic derecho → Ejecutar como administrador).
   - Al final ejecuta la verificación del sistema y ofrece abrir Nex Vision.

Opciones del instalador (ejecutar desde PowerShell en la carpeta `instalar`):

```
powershell -ExecutionPolicy Bypass -File instalar.ps1 -NoSuspender
```

| Opción | Para qué |
|---|---|
| `-NoSuspender` | Evita que la PC se suspenda (si se suspende, deja de contar). **Recomendado.** |
| `-SinArranqueAutomatico` | El conteo empieza solo cuando alguien abre Nex Vision. |
| `-ReconstruirPanel` | Vuelve a compilar el panel (requiere Node.js). |

---

## 3. Configurar las cámaras

1. Abre **Nex Vision** (ícono del escritorio).
2. En **"2. Cámaras en Tiempo Real"**, elige la cámara, pega su enlace RTSP y
   presiona **Guardar RTSP**. La contraseña queda oculta (`****`) en el panel.
3. Presiona **Conectar en Vivo**. La tarjeta de la cámara debe pasar a
   **CONTANDO EN VIVO** y, con **Ver**, aparece la imagen con las zonas dibujadas.
4. Repite para las 3 cámaras. Arriba debe decir **CÁMARAS EN VIVO: 3/3**.

### Revisar que las zonas coincidan

Las zonas (mesas, lavado, estantes) se dibujaron sobre las grabaciones. Con
**Ver** comprueba que cada zona caiga sobre su mueble real. Si una cámara se movió
desde que se grabaron los videos, vuelve a dibujar sus zonas:

```
.venv\Scripts\python scripts\draw_zones.py --source "rtsp://..." --zones config\zones\cocina_1.json
```

---

## 4. Verificar todo

```
.venv\Scripts\python scripts\verificar_sistema.py --probar-camaras
```

Revisa que no haya líneas `[FALTA]`. La verificación también **mide la velocidad
de la PC** y recomienda un valor para `max_fps_por_camara`.

---

## 5. Ajustes de Windows (importantes para que cuente 24/7)

1. **Inicio de sesión automático:** el conteo arranca al iniciar sesión. Si la PC
   pide contraseña al encender, después de un corte de luz no contará hasta que
   alguien inicie sesión. Para activarlo: `Win + R` → `netplwiz` → desmarcar
   "Los usuarios deben escribir su nombre y contraseña".
2. **No suspender:** usa la opción `-NoSuspender` del instalador o, en
   Configuración → Sistema → Energía, pon "Suspender" en **Nunca**.
3. **Encender tras un corte de luz:** en la BIOS de la PC, la opción
   "Restore on AC Power Loss" en **Power On** (si existe).
4. **Windows Update:** define el "horario activo" para que no reinicie en la
   noche (aunque si reinicia, el sistema vuelve a arrancar solo).

---

## 6. Ajustar el rendimiento

En `config\cameras.json`:

| Opción | Qué hace | Valor sugerido |
|---|---|---|
| `max_fps_por_camara` | Imágenes analizadas por segundo en cada cámara | `8` (el que recomienda `verificar_sistema.py`; con menos de 6 se pierden levantamientos) |
| `monitoreo_automatico` | Contar solo al iniciar | `true` |
| `clases_contadas` | Objetos que se registran | `"todas"` (con `["Jarra", "Jarra Licuadora"]` registra solo jarras: tapers, botellas y bolsas dan más registros falsos) |
| `dias_conservar_fotos` | Días que se guardan las fotos de evidencia | `90` |
| `modelo_default` | Modelo YOLO | `models/custom/jarras_nex_v6.pt` |
| `"activa"` (en cada cámara) | `false` para no contar esa cámara | `true` |

Después de cambiar algo, reinicia el sistema: **Detener Nex Vision** (menú Inicio)
y luego abre **Nex Vision**.

---

## 7. Prueba final antes de irte

- [ ] **CÁMARAS EN VIVO: 3/3** en el panel.
- [ ] Con **Ver**, cada cámara muestra imagen y las zonas coinciden con los muebles.
- [ ] Levanta una jarra frente a una cámara: aparece un movimiento con su foto en
      el **Detalle de movimientos**.
- [ ] Reinicia la PC **sin abrir nada**: al volver, el panel muestra 3/3 (arranque automático).
- [ ] Cierra la ventana del panel y vuelve a abrirla: los conteos siguieron.
- [ ] Si se habilitó, entra desde el celular con usuario `nex` y la contraseña.
- [ ] Muestra a los encargados la **Guía de uso** (botón **Ayuda**).

---

## 8. Mantenimiento y actualizaciones

### Dónde están los datos (carpeta `output\`)

| Ruta | Contenido |
|---|---|
| `output\nex_vision.db` | Base de datos con todos los movimientos |
| `output\snapshots\` | Fotos de evidencia |
| `output\respaldos\` | Respaldo diario de la base de datos (últimos 14 días) |
| `output\logs\` | Registro de actividad y errores |

### Actualizar a una versión nueva

1. **Detener Nex Vision** (menú Inicio).
2. Actualiza el código (`git pull` en la carpeta, o reemplaza los archivos **sin
   borrar** `output\`, `config\cameras.json`, `.env` ni `models\`).
3. Ejecuta de nuevo `instalar\Instalar_Nex.bat` (conserva la configuración).

### Desinstalar

`instalar\Desinstalar_Nex.bat` quita los íconos y el arranque automático. No
borra los datos ni la configuración.

---

## 9. Solución de problemas

| Problema | Qué revisar |
|---|---|
| El ícono no abre nada | `output\logs\supervisor.log` y `errores_servidor.log`. Prueba `Iniciar_Nex.bat` (modo diagnóstico con consola) para ver el error. |
| "El puerto 8000 está ocupado" | Otro programa usa el puerto. Ciérralo o define `NEX_PORT=8001` en `.env`. |
| Una cámara siempre RECONECTANDO | Prueba el enlace en VLC; revisa IP, usuario, clave, canal y que la PC esté en la red del DVR. |
| La PC va muy lenta | Nex Vision usa casi todo el procesador a propósito (analizar menos imágenes hace que se pierdan levantamientos). Si molesta, baja `max_fps_por_camara` a 6, no menos, o usa la PC solo para Nex Vision. |
| Conteos raros en una cámara | Revisa las fotos de evidencia y que las zonas sigan alineadas (sección 3). |
| Recuperar datos | Copia un archivo de `output\respaldos\` sobre `output\nex_vision.db` con el sistema detenido. |

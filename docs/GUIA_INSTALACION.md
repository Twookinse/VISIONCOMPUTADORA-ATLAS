# Guía de instalación de Nex Vision en el local

Esta guía es para quien instala el sistema. El personal de Nex usa la **Guía de
uso**, que está dentro de la app (botón **Ayuda**).

En el local se instala con **un solo archivo**, `NexVision_Setup_<versión>.exe`:

- **No necesita Python ni internet** en la PC del local (trae todo adentro).
- **No deja el código fuente**: el programa va compilado (no hay archivos `.py`
  del sistema de conteo para leer o copiar).
- **Empieza sin registros**: la base de datos nace vacía en la PC del local.
- Es la **versión del local**: el panel no tiene "Probar con video" ni las pruebas
  con videos grabados; solo las cámaras del local.

Al terminar, la PC del local queda así:

- El conteo de las **3 cámaras empieza solo** al encender la PC (sin abrir nada).
- En el escritorio hay un ícono **Nex Vision** que abre el panel en su propia ventana.
- Los enlaces RTSP se escriben **una sola vez** (botón **Guardar RTSP**) y quedan
  guardados: no hay que volver a ponerlos al encender la PC ni al actualizar.
- Si el servidor se cae, se reinicia solo; las fotos antiguas se borran solas y
  la base de datos se respalda todos los días.

---

## 1. Armar el instalador (en tu PC de desarrollo)

Una vez por versión, desde la carpeta del proyecto:

```
powershell -ExecutionPolicy Bypass -File empaquetar\construir.ps1 -Version 1.0.0
```

- Deja `NexVision_Setup_1.0.0.exe` en `D:\VISIONCOMPUTADORA ATLAS\` (carpeta de
  trabajo: `D:\NexVision_construccion`, sin espacios porque el compilador falla con ellos).
- La primera vez tarda mucho (descarga el compilador y las librerías, y el antivirus
  revisa cada archivo: más de una hora); las siguientes, ~1 hora, casi todo copiando
  archivos. Si se corta a medias la descompresión del compilador, borrar
  `D:\NexVision_construccion\nuitka_cache\downloads\gcc\...\mingw64` y volver a correr.
- Usa el modelo `models\custom\jarras_nex_v6.pt` y el panel compilado (`dashboard\dist`).
- Antes de armarlo: tests (`.venv\Scripts\python -m pytest tests -v`) y, si se tocó el
  panel, `npm run build`.
- El script prueba la carpeta armada antes de crear el instalador (el servidor
  compilado arranca y responde) y frena si se cuela algún `.py` de `src\`.

**Pruébalo primero en tu PC**: instálalo (va a `C:\NexVision`, aparte de la carpeta
del proyecto). Si el panel de desarrollo está abierto, detenlo antes (los dos usan
el puerto 8000).

---

## 2. Antes de ir al local (por mensaje)

Para no improvisar frente al dueño, pide esto antes:

1. **Una foto de la etiqueta del grabador de las cámaras (DVR/NVR)**: marca y modelo.
   Con eso sabes el formato del enlace RTSP (tabla de abajo).
2. **Quién tiene la contraseña del grabador**: el dueño o el técnico que instaló las
   cámaras. Los videos que te pasaron salieron de ese grabador: alguien la tiene.
3. **La propuesta que quita el miedo**: que en el grabador se cree un **usuario aparte
   solo para ver en vivo** (por ejemplo `nexvision`). El dueño no te da su contraseña
   de administrador, la escribe él (o su técnico), y puede quitarle el acceso cuando
   quiera. Nex Vision solo necesita *ver* las cámaras.
4. **Datos de la PC donde va a quedar**: *Configuración → Sistema → Información*
   (procesador y memoria RAM). Es una PC sencilla: hay que medir si llega a analizar
   8 imágenes por segundo por cámara (paso 4.3).
5. Que esa PC pueda conectarse **con cable de red** al mismo router o switch que el
   grabador (no por WiFi, y en la misma red).

### Enlaces RTSP según la marca del grabador

| Marca | Enlace (canal 1) |
|---|---|
| Hikvision | `rtsp://USUARIO:CLAVE@IP:554/Streaming/Channels/101` (canal 2: `201`, canal 3: `301`) |
| Dahua | `rtsp://USUARIO:CLAVE@IP:554/cam/realmonitor?channel=1&subtype=0` |
| XMEye / genéricos | `rtsp://IP:554/user=USUARIO&password=CLAVE&channel=1&stream=0.sdp` |

**Flujo secundario (recomendado para una PC sencilla):** muchos grabadores ofrecen
una versión de menor resolución de cada cámara (Hikvision `102`, `202`, `302`; Dahua
`subtype=1`). Gasta menos procesador y red. Si en el panel se ve bien, úsalo.

La **IP del grabador** aparece en su menú (Configuración → Red) o en la app del celular
con la que el dueño mira las cámaras.

### Si no consigues la contraseña

No intentes "saltarte" el grabador. Opciones, en orden:

1. Que el técnico de las cámaras cree el usuario de solo vista (punto 3).
2. Que el dueño escriba él mismo la contraseña en el panel: el campo RTSP la guarda
   y la muestra tapada (`rtsp://nexvision:****@...`).
3. Plan B (requiere programar algo nuevo, avisar antes): salida **HDMI** del grabador →
   capturadora USB → la PC ve el mosaico de cámaras. No necesita contraseña, pero
   con menos resolución por cámara.

### Ensayo en casa (muy recomendado)

Instala el `.exe` en tu PC (o en otra) y conecta una "cámara" de prueba: una app de
cámara IP en el celular que dé un enlace `rtsp://...`. Practica Guardar RTSP,
Conectar en Vivo, **Dibujar zonas** y **Empezar de cero** antes del día.

---

## 3. Qué llevar

- [ ] **Pendrive** con `NexVision_Setup_<versión>.exe` (y una copia en tu laptop).
- [ ] **Esta guía** (impresa o en el celular).
- [ ] **Cable de red** (2–3 m) por si la PC no está cableada.
- [ ] Tu **laptop** con VLC instalado (para probar un enlace RTSP si algo falla).
- [ ] Los datos del grabador del punto 2 (marca, IP, usuario de solo vista).

---

## 4. El día de la instalación

### 4.1 Instalar

1. Conecta la PC por cable a la red del grabador.
2. Doble clic en `NexVision_Setup_<versión>.exe` → **Sí** (pide permisos de administrador).
3. Deja la carpeta `C:\NexVision` y marca:
   - **Empezar a contar solo al encender la PC** (recomendado).
   - **Evitar que la PC se suspenda** (si se suspende, deja de contar).
   - **Ver el panel desde el celular** (opcional): muestra usuario y contraseña y los
     deja en `C:\NexVision\ACCESO_REMOTO.txt`.
   La instalación copia unos 12.500 archivos: **puede tardar 10–20 minutos** en una PC
   sencilla (el antivirus de Windows revisa cada archivo). No la canceles.
4. Al terminar, deja marcado **Abrir Nex Vision ahora**. La primera vez tarda en abrir
   (carga el modelo).

### 4.2 Conectar las cámaras

1. En el panel, bloque **Cámaras del local**: elige **Cocina 1**, pega su enlace RTSP y
   presiona **Guardar RTSP**; luego **Conectar en Vivo**.
2. Repite con **Cocina 2** y **Almacén**. Arriba debe decir **CÁMARAS EN VIVO: 3/3**.
3. Si una no conecta: prueba el mismo enlace en VLC (Medio → Abrir ubicación de red).
   Si en VLC tampoco anda, el problema es el enlace (IP, usuario, canal), no Nex Vision.

Los enlaces quedan guardados en `C:\NexVision\config\cameras.json`: al encender la PC
las cámaras se conectan solas.

### 4.3 Medir la PC

Doble clic en **`C:\NexVision\Verificar el sistema.bat`**. Revisa que no haya líneas
`[FALTA]`, prueba las cámaras y **mide la velocidad**:

- Si recomienda **8 imágenes por segundo** (o más): perfecto.
- Si da **menos de 6**: el conteo va a perder levantamientos. Opciones: usar el
  **flujo secundario** de las cámaras, cerrar otros programas o pedir una PC mejor.
  Si hay que bajar el valor, se cambia `max_fps_por_camara` en
  `C:\NexVision\config\cameras.json` (no menos de 6) y se reinicia Nex Vision
  (menú Inicio → **Detener Nex Vision**, luego el ícono).

### 4.4 Revisar las zonas sobre la imagen real (importante)

Las zonas (Mesa de Centro, Zona de Lavado, estantes...) se dibujaron sobre las
grabaciones. En el panel, **Ver** cada cámara con **Zonas: SÍ** y comprueba que cada
zona caiga sobre su mueble real.

Si una cámara está movida respecto de los videos: **`C:\NexVision\Dibujar zonas.bat`**,
escribe la cámara (`cocina_1`, `cocina_2` o `almacen`) y redibuja (las instrucciones
están en la ventana; se guarda solo). Luego reinicia Nex Vision. Las zonas
redibujadas no se pierden al actualizar.

### 4.5 Prueba de conteo y "Empezar de cero"

1. Levanta una jarra de una mesa frente a una cámara, aléjala y devuélvela: en
   **Detalle de movimientos** aparece "Levantado" y "Devuelto" con su foto.
2. Cuando todo funcione, borra las pruebas: **`C:\NexVision\Empezar de cero (borrar
   registros de prueba)`**. Pide confirmar dos veces, deja los números en 0 y guarda
   lo anterior en `output\respaldos\antes_de_empezar_de_cero_<fecha>` (no se borra).

### 4.6 Ajustes de Windows

1. **Inicio de sesión automático:** el conteo arranca al iniciar sesión. Si la PC pide
   contraseña al encender, tras un corte de luz no contará hasta que alguien entre.
   `Win + R` → `netplwiz` → desmarcar "Los usuarios deben escribir su nombre y contraseña".
2. **Encender tras un corte de luz:** en la BIOS, "Restore on AC Power Loss" → **Power On**
   (si existe).
3. **Windows Update:** horario activo para que no reinicie en horario de trabajo (si
   reinicia, el sistema vuelve a arrancar solo).

### 4.7 Prueba final antes de irte

- [ ] **CÁMARAS EN VIVO: 3/3**.
- [ ] Las zonas coinciden con los muebles en las 3 cámaras.
- [ ] Un levantamiento de prueba apareció con su foto, y luego **Empezar de cero**.
- [ ] Reinicia la PC **sin abrir nada**: al volver, el panel muestra 3/3.
- [ ] Cierra la ventana del panel y vuelve a abrirla: los conteos siguieron.
- [ ] Si se habilitó, entra desde el celular con usuario `nex` y la contraseña.
- [ ] Muestra al dueño: la tabla con fotos, **Solo jarras**, el visor de fotos,
      **Marcar como error** y el botón **Ayuda**.

---

## 5. El primer día y las semanas 1–2

**Primer día (al final de la jornada o al día siguiente):**

- **CÁMARAS EN VIVO: 3/3** todo el día (si alguna dice "reconectando" seguido, revisar
  cable/red del grabador).
- Que haya movimientos con foto en las horas de trabajo y **ninguno** con la cocina vacía.
- Abrir 10–20 fotos al azar: ¿el objeto y el movimiento son correctos?

**Semanas 1–2 (una revisión por semana, 20–30 minutos):**

- **Registros marcados como error** (filtro *Registros → Marcados como error*): cuántos
  marcó el dueño y de qué tipo (objeto equivocado, persona tapando, jarra servida en
  el aire). Es la medida real de errores con las cámaras del local.
- Comparar un rato del día con lo que pasó de verdad (preguntar al personal o mirar
  la grabación del DVR de ese rato) para estimar cuántos movimientos se escapan.
- Si una clase da muchos falsos (por ejemplo tapers), recomendar **Solo jarras** o
  quitarla de `clases_contadas`.
- Espacio en disco (fotos) y que `output\respaldos\` tenga un respaldo por día.
- Errores en `C:\NexVision\output\logs\` (`nex_vision.log`, `supervisor.log`).
- Fotos útiles para un próximo entrenamiento: las de los errores marcados.

---

## 6. Actualizar, desinstalar y datos

### Actualizar a una versión nueva

Ejecuta el `NexVision_Setup_<versión nueva>.exe` en la PC del local. Detiene Nex Vision,
reemplaza el programa y **conserva** registros y fotos (`output\`), enlaces RTSP
(`config\cameras.json`), zonas (`config\zones\`) y ajustes (`.env`).

### Desinstalar

Panel de control → Programas → **Nex Vision** → Desinstalar. Quita el programa, los
íconos y el arranque automático; **no** borra `C:\NexVision\output` (registros y fotos)
ni la configuración.

### Dónde están los datos (`C:\NexVision\output\`)

| Ruta | Contenido |
|---|---|
| `output\nex_vision.db` | Base de datos con todos los movimientos |
| `output\snapshots\` | Fotos de evidencia |
| `output\respaldos\` | Respaldo diario de la base de datos (últimos 14 días) |
| `output\logs\` | Registro de actividad y errores |

### Ajustes (`C:\NexVision\config\cameras.json`)

| Opción | Qué hace | Valor sugerido |
|---|---|---|
| `max_fps_por_camara` | Imágenes analizadas por segundo en cada cámara | `8` (con menos de 6 se pierden levantamientos) |
| `monitoreo_automatico` | Contar solo al iniciar | `true` |
| `clases_contadas` | Objetos que se registran | `"todas"` (o `["Jarra", "Jarra Licuadora"]`) |
| `dias_conservar_fotos` | Días que se guardan las fotos de evidencia | `90` |
| `"activa"` (en cada cámara) | `false` para no contar esa cámara | `true` |

Después de cambiar algo: **Detener Nex Vision** (menú Inicio) y abrir **Nex Vision**.

---

## 7. Solución de problemas

| Problema | Qué revisar |
|---|---|
| El ícono no abre nada | `output\logs\supervisor.log` y `errores_servidor.log`. |
| "El puerto 8000 está ocupado" | Otro programa usa el puerto (¿el panel de desarrollo?). Ciérralo o pon `NEX_PORT=8001` en `C:\NexVision\.env`. |
| Una cámara siempre RECONECTANDO | Prueba el enlace en VLC; revisa IP, usuario, clave, canal y que la PC esté en la red del grabador. |
| La PC va muy lenta | Nex Vision usa casi todo el procesador a propósito. Usa el flujo secundario de las cámaras, o baja `max_fps_por_camara` a 6 (no menos). |
| Conteos raros en una cámara | Revisa las fotos y que las zonas sigan alineadas (4.4). |
| Recuperar datos | Con el sistema detenido, copia un archivo de `output\respaldos\` sobre `output\nex_vision.db`. |

---

## Anexo: instalar desde el código (solo PCs de desarrollo)

En una PC de desarrollo se puede seguir instalando desde la carpeta del proyecto con
`instalar\Instalar_Nex.bat` (necesita Python 3.11 e internet, y deja el código). **No
usar en el local.**

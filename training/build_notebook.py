"""
Genera training/entrenar_modelo_nex.ipynb (notebook de Google Colab).

El notebook incluye una copia de scripts/merge_dataset_classes.py y de
config/class_mapping.json para funcionar solo, sin clonar el repositorio.
Si se modifica alguno de esos archivos, volver a generar el notebook:

    python training/build_notebook.py

(tests/test_class_mapping.py verifica que el notebook este al dia)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTEBOOK = ROOT / "training" / "entrenar_modelo_nex.ipynb"
MERGE_SCRIPT = ROOT / "scripts" / "merge_dataset_classes.py"
MAPPING = ROOT / "config" / "class_mapping.json"

# Version del dataset en Roboflow y nombre del modelo que se entrena con ella.
# v1 del dataset -> jarras_nex_v2.pt (clases fusionadas, en uso).
# v2 del dataset (+ 58 fotos de objetos perdidos, scripts/extraer_perdidos.py) -> jarras_nex_v3.pt:
#    igual a v2 (banco 4/8, test mAP50 0.742 vs 0.740) y 50% mas parpadeos en el video real. Descartado.
# v3 del dataset: las mismas imagenes con "Fit (black edges) 640x640" en vez de "Stretch 512x512"
#    (sin deformar, como se ve en la inferencia) -> jarras_nex_v4.pt (en uso desde el 9/12)
# v4 del dataset: v3 + 200 fotos de manipulacion (scripts/extraer_manipulacion.py: jarras en la mano,
#    jarra de licuadora, bolsas sin caja), mismo "Fit (black edges) 640x640" -> jarras_nex_v5.pt (en uso
#    desde el 12/12: mas eventos reales, banco 4/8 sin eventos de mas).
# jarras_nex_v5s: el MISMO dataset v4 con yolo11s (modelo base mas grande) en vez de yolo11n, para medir
#    si un modelo mas grande ve mejor las jarras en la mano. En esta PC (Ryzen 5 5500U, CPU) tarda 218 ms
#    por cuadro contra 45-63 ms de yolo11n: no da para 3 camaras en vivo. Descartado.
# v5 del dataset: v4 + 139 fotos de jarras (scripts/extraer_jarras_en_mano.py: jarras en la mano, zona de la
#    licuadora, confusiones), mismo "Fit (black edges) 640x640" -> jarras_nex_v6.pt, con yolo11n como v5.
VERSION_ROBOFLOW = 5
MODELO_NUEVO = "jarras_nex_v6"
MODELO_ACTUAL = "jarras_nex_v5"
PESOS_BASE = "yolo11n.pt"  # yolo11s.pt (v5s) es ~4 veces mas lento en la PC del local


PARAMETROS = {"version": VERSION_ROBOFLOW, "nuevo": MODELO_NUEVO, "actual": MODELO_ACTUAL, "pesos": PESOS_BASE}


def _texto(text, plantilla):
    # Las celdas son plantillas: {nuevo}, {actual} y {version} se reemplazan ({{ y }} son llaves literales)
    return (text.format(**PARAMETROS) if plantilla else text).strip("\n").splitlines(keepends=True)


def md(text, plantilla=True):
    return {"cell_type": "markdown", "metadata": {}, "source": _texto(text, plantilla)}


def code(text, plantilla=True):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": _texto(text, plantilla)}


def build():
    cells = [
        md("""
# Entrenamiento del modelo Nex ({nuevo})

Este notebook:
1. Descarga el dataset de Roboflow (`nex-cocina-oficial` version {version}, formato YOLOv11).
2. **Fusiona las clases en 21** (`Jarra1..Jarra5` -> `Jarra`, `Persona1..6` -> `Persona`, etc.) sin volver a
   etiquetar. Las fotos nuevas ya vienen con los nombres generales (`Jarra`, `Persona`) y se conservan.
3. Entrena YOLO11 partiendo de `{pesos}` (los modelos anteriores usaban `yolo11n.pt`, el mas chico), con el
   resto de la receta igual que `{actual}.pt`.
4. Lo compara con el modelo actual (`{actual}.pt`) sobre las **mismas** imagenes de validacion y prueba.
5. Descarga el modelo nuevo como `{nuevo}.pt`.

**Antes de empezar:** menu *Entorno de ejecucion -> Cambiar tipo de entorno de ejecucion -> GPU T4*.

> Generado por `training/build_notebook.py` del repositorio VISIONCOMPUTADORA-ATLAS. No editar a mano.
"""),
        code("""
# Misma version de Ultralytics que la PC del proyecto (requirements.txt)
!pip install -q ultralytics==8.4.176 roboflow
import torch
print("GPU disponible:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
"""),
        md("""
## 1. Descargar el dataset

**Opcion A (recomendada): directo desde Roboflow.** Guarda tu clave de API en los *Secretos* de Colab
(icono de llave a la izquierda) con el nombre `ROBOFLOW_API_KEY` y activa el acceso para este notebook.
Asi la clave **no queda escrita en el notebook**.

**Opcion B:** cambia `USAR_ROBOFLOW = False` y sube el zip exportado de Roboflow.
"""),
        code("""
USAR_ROBOFLOW = True

if USAR_ROBOFLOW:
    from google.colab import userdata
    from roboflow import Roboflow
    rf = Roboflow(api_key=userdata.get("ROBOFLOW_API_KEY"))
    dataset = rf.workspace("alans-workspace-2f18i").project("nex-cocina-oficial").version({version}).download("yolov11")
    ORIGEN = dataset.location
else:
    import zipfile
    from google.colab import files
    subido = files.upload()
    ORIGEN = "/content/dataset_roboflow"
    zipfile.ZipFile(next(iter(subido))).extractall(ORIGEN)

print("Dataset en:", ORIGEN)
"""),
        md("""
## 2. Fusionar las clases (-> 21)

Las dos celdas siguientes crean los archivos del repositorio (`config/class_mapping.json` y
`scripts/merge_dataset_classes.py`). Si quieres cambiar como se agrupan las clases, edita la seccion
`"fusion"` del JSON.

Las clases del proyecto que no estan en el mapeo (por ejemplo una clase vacia llamada ".") se descartan y
la celda las muestra por nombre: revisa que no sea una clase con etiquetas reales.
"""),
        code("%%writefile class_mapping.json\n" + MAPPING.read_text(encoding="utf-8"), plantilla=False),
        code("%%writefile merge_dataset_classes.py\n" + MERGE_SCRIPT.read_text(encoding="utf-8"), plantilla=False),
        code("""
!rm -rf /content/dataset
!python merge_dataset_classes.py --src "{{ORIGEN}}" --dst /content/dataset --mapping class_mapping.json --drop-unmapped
"""),
        md("""
## 3. Entrenar

- `PESOS_INICIALES = "{pesos}"` entrena desde ese modelo base de Ultralytics (`yolo11n.pt` es el mas chico y
  rapido; `yolo11s.pt` es unas 3 veces mas grande). El resto de la receta es igual a la de `{actual}.pt`.
- Con GPU T4 tarda aproximadamente 15-30 minutos con yolo11n y 30-60 minutos con yolo11s. Si Colab avisa que
  se quedo sin memoria, cambia `batch=16` por `batch=8`.
"""),
        code("""
from ultralytics import YOLO

PESOS_INICIALES = "{pesos}"
EPOCAS = 150
TAMANO_IMAGEN = 640

modelo = YOLO(PESOS_INICIALES)
modelo.train(
    data="/content/dataset/data.yaml",
    epochs=EPOCAS,
    imgsz=TAMANO_IMAGEN,
    batch=16,
    patience=40,
    seed=0,
    project="/content/runs",
    name="{nuevo}",
    exist_ok=True,
)
"""),
        md("""
## 4. Comparar con el modelo actual

Sube `{actual}.pt` (esta en `C:\\PROYECTOSIA\\VISIONCOMPUTADORA-ATLAS\\models\\custom\\`) cuando la celda lo pida.
Los dos modelos se evaluan sobre las **mismas** imagenes de validacion y de prueba.

Ojo: estas metricas miden fotos sueltas, casi todas con objetos quietos. La prueba que importa es si el
modelo deja de perder las jarras en la mano: eso se mide despues en la PC con el banco de pruebas y el tramo
del conteo manual, al mismo ritmo que el monitoreo en vivo (8 imagenes por segundo).
"""),
        code("""
from google.colab import files

print("Elige el archivo {actual}.pt")
subido = files.upload()
ACTUAL = "/content/" + next(iter(subido))
nuevo = YOLO("/content/runs/{nuevo}/weights/best.pt")
actual = YOLO(ACTUAL)


def metricas(modelo, split):
    r = modelo.val(data="/content/dataset/data.yaml", split=split, plots=False, verbose=False)
    ap50 = dict(zip(r.box.ap_class_index.tolist(), r.box.ap50.tolist()))
    nombres = list(modelo.names.values())
    fila = {{"mAP50": r.box.map50, "mAP50-95": r.box.map}}
    for clase in ("Jarra", "Taper", "Jarra Licuadora", "Persona"):
        fila[clase + " mAP50"] = ap50.get(nombres.index(clase), float("nan")) if clase in nombres else float("nan")
    return fila


for split, titulo in (("val", "VALIDACION"), ("test", "PRUEBA (imagenes que ningun modelo vio)")):
    a, n = metricas(actual, split), metricas(nuevo, split)
    print(f"\\n{{titulo}}")
    print(f"{{'Metrica':<22}}{{'{actual}':>14}}{{'{nuevo}':>14}}")
    for k in a:
        print(f"{{k:<22}}{{a[k]:>14.3f}}{{n[k]:>14.3f}}")
"""),
        md("""
## 5. Descargar el modelo nuevo
"""),
        code("""
import shutil

shutil.copy("/content/runs/{nuevo}/weights/best.pt", "/content/{nuevo}.pt")
files.download("/content/{nuevo}.pt")
"""),
        md("""
## 6. Usarlo en la PC del proyecto

1. Copia `{nuevo}.pt` a `C:\\PROYECTOSIA\\VISIONCOMPUTADORA-ATLAS\\models\\custom\\`.
2. Antes de usarlo hay que medirlo con el banco de pruebas y el tramo del conteo manual (lo hace Claude con
   `tools/banco_pruebas.py`, `tools/grabar_detector.py` y `tools/reproducir_grabacion.py`).
3. Si mejora, en `config\\cameras.json` cambia `"modelo_default"` a `"models/custom/{nuevo}.pt"` y reinicia
   Nex Vision (menu Inicio -> Detener Nex Vision y abrir el icono). Para volver atras, deshaz ese cambio.

Los nombres de las clases son los mismos que el sistema ya usa: no hay que cambiar codigo.
"""),
    ]
    notebook = {
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "colab": {"provenance": [], "gpuType": "T4"},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 0,
    }
    return json.dumps(notebook, indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    NOTEBOOK.write_text(build(), encoding="utf-8")
    print(f"Notebook generado: {NOTEBOOK}")

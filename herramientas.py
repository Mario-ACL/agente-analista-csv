"""
Las 3 herramientas del agente, de naturaleza distinta:

  inspeccionar_csv  -> LECTURA    (mira estructura y valores reales del archivo)
  ejecutar_python   -> CÁLCULO    (corre código pandas en un subproceso aislado)
  guardar_reporte   -> ESCRITURA  (acción crítica: el agente pide confirmación humana)

Cada herramienta es una función normal de Python que devuelve texto.
ESQUEMAS describe esas funciones al LLM (formato JSON Schema de tool calling).
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).parent.resolve()
DIR_DATOS = RAIZ / "datos"
DIR_SALIDAS = RAIZ / "salidas"

MAX_CARACTERES_SALIDA = 3000  # no inundar el contexto del modelo
TIMEOUT_CODIGO_SEG = 20
PROHIBIDO_EN_CODIGO = ["os.remove", "os.rmdir", "shutil.rmtree", "subprocess", "unlink(", "os.system"]


def _recortar(texto: str) -> str:
    if len(texto) <= MAX_CARACTERES_SALIDA:
        return texto
    return texto[:MAX_CARACTERES_SALIDA] + f"\n... [salida recortada, {len(texto)} caracteres en total]"


# --------------------------------------------------------------------------- #
# 1. LECTURA
# --------------------------------------------------------------------------- #
def inspeccionar_csv(ruta: str) -> str:
    """Resumen de un CSV: columnas, tipos, nulos, valores distintos y filas de ejemplo."""
    archivo = (RAIZ / ruta).resolve()
    if DIR_DATOS not in archivo.parents:
        raise PermissionError(f"Solo se pueden leer archivos dentro de 'datos/'. Recibido: {ruta}")
    if not archivo.exists():
        disponibles = [p.name for p in DIR_DATOS.glob("*.csv")]
        raise FileNotFoundError(f"No existe {ruta}. Archivos disponibles en datos/: {disponibles}")

    df = pd.read_csv(archivo)
    lineas = [f"Archivo: {ruta}", f"Filas: {len(df)}  |  Columnas: {len(df.columns)}", "", "Columnas:"]
    for col in df.columns:
        serie = df[col]
        n_unicos = serie.nunique(dropna=True)
        linea = f"  - {col}: tipo={serie.dtype}, nulos={serie.isna().sum()}, valores_distintos={n_unicos}"
        if n_unicos <= 30:  # columnas categóricas: mostrar todos los valores tal cual (con repr)
            linea += f"\n      valores: {serie.dropna().unique().tolist()}"
        else:
            linea += f"\n      ejemplos: {serie.dropna().sample(6, random_state=0).tolist()}"
        lineas.append(linea)
    lineas += ["", "Primeras 5 filas:", df.head().to_string()]
    return _recortar("\n".join(lineas))


# --------------------------------------------------------------------------- #
# 2. CÁLCULO
# --------------------------------------------------------------------------- #
def ejecutar_python(codigo: str) -> str:
    """Ejecuta código Python en un subproceso con timeout y devuelve stdout/stderr."""
    for patron in PROHIBIDO_EN_CODIGO:
        if patron in codigo:
            raise PermissionError(f"Código bloqueado por seguridad: contiene '{patron}'.")

    preambulo = (
        "import pandas as pd\nimport numpy as np\n"
        "pd.set_option('display.width', 200)\npd.set_option('display.max_columns', 20)\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(preambulo + codigo)
        script = f.name
    try:
        r = subprocess.run(
            [sys.executable, script],
            cwd=RAIZ,  # rutas relativas como 'datos/ventas.csv' funcionan
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT_CODIGO_SEG,
            env={"PYTHONIOENCODING": "utf-8", **_env_minimo()},
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"El código superó el límite de {TIMEOUT_CODIGO_SEG} s.")
    finally:
        Path(script).unlink(missing_ok=True)

    if r.returncode != 0:
        # Solo las últimas líneas del traceback: suficiente para que el modelo corrija
        error = "\n".join(r.stderr.strip().splitlines()[-6:])
        # Rutas locales fuera del traceback: más corto para el modelo y sin datos del equipo en las trazas
        error = error.replace(script, "<codigo>").replace(str(RAIZ) + "\\", "").replace(str(RAIZ) + "/", "")
        raise RuntimeError(f"El código falló:\n{error}")
    salida = r.stdout.strip()
    return _recortar(salida) if salida else "(El código corrió pero no imprimió nada. Usa print().)"


def _env_minimo() -> dict:
    import os

    claves = ["PATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "VIRTUAL_ENV"]
    return {k: os.environ[k] for k in claves if k in os.environ}


# --------------------------------------------------------------------------- #
# 3. ESCRITURA (crítica)
# --------------------------------------------------------------------------- #
def guardar_reporte(nombre_archivo: str, contenido: str) -> str:
    """Escribe un reporte Markdown en salidas/. El agente pide confirmación antes de llamarla."""
    nombre = Path(nombre_archivo).name  # evita rutas tipo ../../algo
    if not nombre.endswith(".md"):
        nombre += ".md"
    DIR_SALIDAS.mkdir(exist_ok=True)
    destino = DIR_SALIDAS / nombre
    destino.write_text(contenido, encoding="utf-8")
    return f"Reporte guardado en salidas/{nombre} ({len(contenido)} caracteres)."


# --------------------------------------------------------------------------- #
# Registro de herramientas y esquemas para el LLM
# --------------------------------------------------------------------------- #
HERRAMIENTAS = {
    "inspeccionar_csv": inspeccionar_csv,
    "ejecutar_python": ejecutar_python,
    "guardar_reporte": guardar_reporte,
}

CRITICAS = {"guardar_reporte"}  # requieren aprobación humana (Human-in-the-Loop)

ESQUEMAS = [
    {
        "type": "function",
        "function": {
            "name": "inspeccionar_csv",
            "description": (
                "Lee un CSV de la carpeta datos/ y devuelve su estructura: columnas, tipos, nulos, "
                "valores distintos (tal cual aparecen) y las primeras filas. Úsala ANTES de calcular."
            ),
            "parameters": {
                "type": "object",
                "properties": {"ruta": {"type": "string", "description": "Ej: 'datos/ventas.csv'"}},
                "required": ["ruta"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ejecutar_python",
            "description": (
                "Ejecuta código Python (pandas y numpy ya importados como pd y np) y devuelve lo que "
                "se imprima con print(). Cada ejecución es independiente: no recuerda variables "
                "anteriores, así que vuelve a cargar el CSV con pd.read_csv('datos/ventas.csv') "
                "y repite la limpieza en cada llamada."
            ),
            "parameters": {
                "type": "object",
                "properties": {"codigo": {"type": "string", "description": "Código Python a ejecutar."}},
                "required": ["codigo"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "guardar_reporte",
            "description": (
                "Guarda un reporte en formato Markdown en la carpeta salidas/. Requiere aprobación "
                "del usuario; si la rechaza, no insistas."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nombre_archivo": {"type": "string", "description": "Ej: 'reporte.md'"},
                    "contenido": {"type": "string", "description": "Texto Markdown del reporte."},
                },
                "required": ["nombre_archivo", "contenido"],
            },
        },
    },
]

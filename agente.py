"""
Agente mínimo: analista de datos sobre un CSV, con Ollama local.

Arquitectura ReAct con tool calling nativo, en un bucle de Python puro:

    pregunta -> [LLM decide] -> ¿llama herramienta? -> ejecutar -> observar -> [LLM decide] ...
                                  └── no: respuesta final

Guardrails:
  1. Límite máximo de pasos (MAX_PASOS).
  2. Manejo de errores: si una herramienta falla (o el modelo la llama mal), el error
     vuelve al modelo como observación para que se corrija; tras MAX_ERRORES_SEGUIDOS se aborta.
  3. Human-in-the-Loop: las herramientas críticas (escribir archivos) piden confirmación.

Uso:
    python agente.py "tu pregunta"
    python agente.py --sin-herramientas "tu pregunta"   # contraste: un solo prompt, sin agencia
    python agente.py --auto-aprobar "..."               # aprueba solo las acciones críticas (pruebas)
"""

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path

import ollama

from herramientas import CRITICAS, ESQUEMAS, HERRAMIENTAS, RAIZ

MODELO = "qwen3.5-9b-16k"
MAX_PASOS = 12
MAX_ERRORES_SEGUIDOS = 3
OPCIONES_MODELO = {"temperature": 0.2, "num_ctx": 16384}

PREGUNTA_DEMO = (
    "¿Qué región tuvo el mayor crecimiento porcentual de ingresos entre el primer y el segundo "
    "trimestre de 2026, y cuál fue su producto con más ingresos en el segundo trimestre? "
    "Guarda un resumen breve en reporte.md."
)

SYSTEM_PROMPT = """Eres un analista de datos cuidadoso. Respondes preguntas sobre el archivo datos/ventas.csv.

Reglas:
- NUNCA inventes cifras: todo número de tu respuesta debe salir de una herramienta.
- Primero inspecciona el archivo con inspeccionar_csv para conocer columnas y formatos reales.
- Los datos pueden estar sucios (formatos mezclados, texto donde esperas números, mayúsculas o
  espacios inconsistentes, nulos). Revisa los valores que muestra la inspección y límpialos antes
  de calcular. Verifica tus supuestos con código si tienes dudas.
- Después de convertir columnas, comprueba que no perdiste filas: imprime cuántos nulos/NaT
  quedaron en cada columna convertida. Si aparecen nuevos, tu limpieza está mal: corrígela antes de seguir.
- El ingreso de una venta es cantidad * precio_unitario * (1 - descuento). Un descuento nulo significa 0.
- Usa ejecutar_python para todo cálculo. Cada ejecución es independiente: vuelve a cargar y limpiar.
- Si te piden guardar un reporte, usa guardar_reporte con Markdown breve.
- Cuando tengas la respuesta, responde en español, con las cifras clave, sin llamar más herramientas."""


# --------------------------------------------------------------------------- #
# Traza visible (consola con colores + archivo JSONL)
# --------------------------------------------------------------------------- #
os.system("")  # habilita colores ANSI en la consola de Windows
C = {"reset": "\033[0m", "gris": "\033[90m", "cian": "\033[96m", "magenta": "\033[95m",
     "amarillo": "\033[93m", "verde": "\033[92m", "rojo": "\033[91m", "negrita": "\033[1m"}


class Traza:
    """Registra cada evento en un JSONL y, opcionalmente, lo pasa a un 'oyente'
    (por ejemplo, el servidor de la presentación que lo transmite al navegador)."""

    def __init__(self, oyente=None) -> None:
        carpeta = RAIZ / "trazas"
        carpeta.mkdir(exist_ok=True)
        self.archivo = carpeta / f"traza_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
        self.inicio = time.time()
        self.oyente = oyente

    def registrar(self, tipo: str, **datos) -> None:
        evento = {"t": round(time.time() - self.inicio, 2), "tipo": tipo, **datos}
        linea = json.dumps(evento, ensure_ascii=False, default=str)
        with self.archivo.open("a", encoding="utf-8") as f:
            f.write(linea + "\n")
        if self.oyente:
            self.oyente(json.loads(linea))  # copia serializable del evento

    @staticmethod
    def imprimir(color: str, icono: str, etiqueta: str, texto: str = "", max_lineas: int = 15) -> None:
        lineas = str(texto).strip().splitlines()
        if len(lineas) > max_lineas:
            lineas = lineas[:max_lineas] + [f"... ({len(lineas) - max_lineas} líneas más)"]
        cuerpo = ("\n" + "\n".join("     " + l for l in lineas)) if lineas else ""
        print(f"{C[color]}{icono} {etiqueta}{C['reset']}{C['gris']}{cuerpo}{C['reset']}")


def encabezado_paso(n: int) -> None:
    print(f"\n{C['cian']}{C['negrita']}── Paso {n}/{MAX_PASOS} {'─' * 50}{C['reset']}")


# --------------------------------------------------------------------------- #
# Ejecución de herramientas con guardrails
# --------------------------------------------------------------------------- #
def aprobador_consola(auto_aprobar: bool):
    """Devuelve la función que decide si se aprueba una acción crítica (pregunta en la terminal)."""

    def aprobar(nombre: str, args: dict) -> bool:
        print(f"{C['rojo']}{C['negrita']}⚠  Acción crítica: {nombre}{C['reset']}")
        for k, v in args.items():
            Traza.imprimir("gris", "  ", f"{k}:", v, max_lineas=20)
        if auto_aprobar:
            print(f"{C['amarillo']}   (--auto-aprobar activo: aprobada automáticamente){C['reset']}")
            return True
        respuesta = input(f"{C['rojo']}   ¿Aprobar esta acción? [s/n]: {C['reset']}").strip().lower()
        return respuesta in {"s", "si", "sí", "y", "yes"}

    return aprobar


def ejecutar_herramienta(nombre: str, args: dict, aprobada: bool = True) -> tuple[str, bool]:
    """Devuelve (texto_observacion, hubo_error)."""
    if nombre not in HERRAMIENTAS:
        return f"ERROR: la herramienta '{nombre}' no existe. Disponibles: {list(HERRAMIENTAS)}", True
    if nombre in CRITICAS and not aprobada:
        return "El usuario RECHAZÓ esta acción. No la repitas; continúa sin ella.", False
    try:
        return HERRAMIENTAS[nombre](**args), False
    except TypeError as e:  # argumentos mal formados por el modelo
        return f"ERROR: argumentos inválidos para {nombre}: {e}", True
    except Exception as e:  # la herramienta falló: el modelo ve el error y puede corregir
        return f"ERROR ({type(e).__name__}): {e}", True


# --------------------------------------------------------------------------- #
# El bucle del agente
# --------------------------------------------------------------------------- #
def llamar_modelo(mensajes: list, herramientas: list | None, pensar: bool):
    return ollama.chat(model=MODELO, messages=mensajes, tools=herramientas,
                       think=pensar, options=OPCIONES_MODELO)


def ejecutar_agente(pregunta: str, auto_aprobar: bool = False, pensar: bool = True,
                    oyente=None, aprobador=None, detener=None) -> str | None:
    """oyente(evento): recibe cada evento de la traza (lo usa servidor_demo.py).
    aprobador(nombre, args) -> bool: decide las acciones críticas (por defecto, pregunta en la terminal).
    detener: threading.Event opcional para cancelar la ejecución entre pasos."""
    traza = Traza(oyente)
    aprobador = aprobador or aprobador_consola(auto_aprobar)
    mensajes = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": pregunta}]
    traza.registrar("inicio", modelo=MODELO, pregunta=pregunta, max_pasos=MAX_PASOS,
                    max_errores=MAX_ERRORES_SEGUIDOS)
    print(f"{C['negrita']}🧑 Pregunta:{C['reset']} {pregunta}")
    print(f"{C['gris']}   modelo={MODELO} | max_pasos={MAX_PASOS} | traza={traza.archivo.name}{C['reset']}")

    errores_seguidos = 0
    contador_herramientas: dict[str, int] = {}

    for paso in range(1, MAX_PASOS + 1):                       # GUARDRAIL 1: límite de pasos
        if detener is not None and detener.is_set():
            traza.registrar("abortado", motivo="cancelado", paso=paso)
            return None
        encabezado_paso(paso)
        traza.registrar("paso", paso=paso)
        t0 = time.time()
        respuesta = llamar_modelo(mensajes, ESQUEMAS, pensar)
        msg = respuesta.message
        mensajes.append(msg)
        traza.registrar("modelo", paso=paso, seg=round(time.time() - t0, 1), pensamiento=msg.thinking,
                        contenido=msg.content,
                        tool_calls=[{"nombre": tc.function.name, "args": tc.function.arguments}
                                    for tc in (msg.tool_calls or [])])

        if msg.thinking:
            Traza.imprimir("magenta", "💭", f"Razonamiento ({time.time() - t0:.1f} s)", msg.thinking, max_lineas=6)

        # Sin llamadas a herramientas => el modelo decidió que ya terminó
        if not msg.tool_calls:
            Traza.imprimir("verde", "✅", "Respuesta final")
            print(f"\n{msg.content}\n")
            traza.registrar("fin", paso=paso, herramientas=contador_herramientas)
            resumen(paso, traza, contador_herramientas)
            return msg.content

        if msg.content:
            Traza.imprimir("magenta", "💬", "Modelo", msg.content, max_lineas=6)

        for tc in msg.tool_calls:
            nombre, args = tc.function.name, dict(tc.function.arguments or {})
            contador_herramientas[nombre] = contador_herramientas.get(nombre, 0) + 1
            Traza.imprimir("amarillo", "🔧", f"Llamada: {nombre}", _formatear_args(args), max_lineas=25)

            aprobada = True
            if nombre in CRITICAS:                                  # GUARDRAIL 3: Human-in-the-Loop
                traza.registrar("aprobacion_pendiente", paso=paso, nombre=nombre, args=args)
                aprobada = aprobador(nombre, args)
                traza.registrar("aprobacion", paso=paso, nombre=nombre, aprobada=aprobada)
            observacion, hubo_error = ejecutar_herramienta(nombre, args, aprobada)  # GUARDRAIL 2
            traza.registrar("herramienta", paso=paso, nombre=nombre, args=args,
                            error=hubo_error, resultado=observacion)
            if hubo_error:
                errores_seguidos += 1
                Traza.imprimir("rojo", "❌", f"Error ({errores_seguidos}/{MAX_ERRORES_SEGUIDOS} seguidos) "
                               "→ se le devuelve al modelo para que corrija", observacion)
            else:
                errores_seguidos = 0
                Traza.imprimir("verde", "📤", "Resultado", observacion)
            mensajes.append({"role": "tool", "content": observacion, "tool_name": nombre})

        if errores_seguidos >= MAX_ERRORES_SEGUIDOS:
            print(f"\n{C['rojo']}⛔ Abortado: {errores_seguidos} errores seguidos de herramientas.{C['reset']}")
            traza.registrar("abortado", motivo="errores_seguidos", paso=paso)
            return None

    print(f"\n{C['rojo']}⛔ Límite de {MAX_PASOS} pasos alcanzado sin respuesta final.{C['reset']}")
    traza.registrar("abortado", motivo="max_pasos")
    return None


def _formatear_args(args: dict) -> str:
    if set(args) == {"codigo"}:
        return args["codigo"]
    return "\n".join(f"{k} = {v}" for k, v in args.items())


def resumen(pasos: int, traza: Traza, contador: dict) -> None:
    usadas = ", ".join(f"{k}×{v}" for k, v in contador.items()) or "ninguna"
    print(f"{C['gris']}── {pasos} pasos | {time.time() - traza.inicio:.0f} s | herramientas: {usadas}"
          f" | traza en trazas/{traza.archivo.name}{C['reset']}")


# --------------------------------------------------------------------------- #
# Contraste: el mismo modelo con UN solo prompt, sin herramientas
# --------------------------------------------------------------------------- #
FILAS_MUESTRA = 30


def responder_sin_herramientas(pregunta: str, pensar: bool) -> dict:
    """Lo que haría alguien pegando un pedazo del CSV en un chat: el modelo no ve el resto."""
    lineas = (RAIZ / "datos" / "ventas.csv").read_text(encoding="utf-8").splitlines()
    muestra = "\n".join(lineas[: FILAS_MUESTRA + 1])
    prompt = (f"Te paso mi archivo de ventas (primeras {FILAS_MUESTRA} de {len(lineas) - 1} filas):"
              f"\n\n{muestra}\n\n{pregunta}")
    t0 = time.time()
    r = llamar_modelo([{"role": "user", "content": prompt}], None, pensar)
    return {"respuesta": r.message.content, "segundos": round(time.time() - t0, 1),
            "filas_vistas": FILAS_MUESTRA, "filas_totales": len(lineas) - 1}


def sin_herramientas(pregunta: str, pensar: bool) -> None:
    print(f"{C['negrita']}🧑 Prompt directo (sin herramientas, solo {FILAS_MUESTRA} filas):{C['reset']}")
    print(f"{C['gris']}{pregunta}{C['reset']}\n")
    r = responder_sin_herramientas(pregunta, pensar)
    print(f"{C['amarillo']}🤖 Respuesta ({r['segundos']:.0f} s):{C['reset']}\n{r['respuesta']}\n")
    print(f"{C['gris']}Compárala con datos/respuestas_correctas.json{C['reset']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Agente analista de CSV con Ollama")
    parser.add_argument("pregunta", nargs="?", default=PREGUNTA_DEMO)
    parser.add_argument("--sin-herramientas", action="store_true", help="un solo prompt, sin agencia")
    parser.add_argument("--auto-aprobar", action="store_true", help="aprueba acciones críticas sin preguntar")
    parser.add_argument("--sin-pensar", action="store_true", help="desactiva el modo 'thinking' del modelo")
    args = parser.parse_args()

    try:
        if args.sin_herramientas:
            sin_herramientas(args.pregunta, not args.sin_pensar)
        else:
            ejecutar_agente(args.pregunta, args.auto_aprobar, not args.sin_pensar)
    except ConnectionError:
        print(f"{C['rojo']}No hay conexión con Ollama. Ábrelo o ejecuta 'ollama serve'.{C['reset']}")
    except ollama.ResponseError as e:
        print(f"{C['rojo']}Error de Ollama: {e.error}{C['reset']}")


if __name__ == "__main__":
    main()

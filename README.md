# Agente mínimo: analista de datos sobre un CSV

Agente ReAct en **Python puro** (sin frameworks) que responde preguntas de negocio sobre un CSV
sucio de 5.000 ventas, usando un modelo local con **Ollama** (`qwen3.5-9b-16k`).

## El problema

> "¿Qué región tuvo el mayor crecimiento de ingresos entre Q1 y Q2 de 2026, cuál fue su producto
> estrella y guárdame un resumen en reporte.md?"

Con un solo prompt el modelo **no puede** responder esto:

- No ve el archivo. Si le pegas un pedazo (30 de 5.000 filas), se queda corto o inventa cifras.
- Aunque lo viera, no puede sumar miles de filas de cabeza con exactitud.
- Los datos están sucios a propósito, así que un cálculo ingenuo da cifras equivocadas:
  - fechas en dos formatos (`2026-03-05` y `05/03/2026`);
  - regiones con mayúsculas y espacios inconsistentes (`"Norte"`, `"norte "`, `"NORTE"`);
  - precios guardados como texto (`"$1.250.000"`);
  - descuentos nulos.

## Arquitectura

```
            ┌──────────────────────────────────────────────┐
 pregunta → │  LLM (Ollama)  decide: ¿responder o actuar?  │ ← historial de mensajes
            └───────────────┬──────────────────────────────┘
                            │ tool_call
              ┌─────────────▼─────────────┐
              │  Guardrails               │  · máx. 12 pasos
              │                           │  · error → vuelve al modelo (máx. 3 seguidos)
              │                           │  · acción crítica → confirmación humana [s/n]
              └─────────────┬─────────────┘
       ┌────────────────────┼─────────────────────┐
 inspeccionar_csv     ejecutar_python        guardar_reporte
   (LECTURA)        (CÁLCULO, subproceso)   (ESCRITURA, crítica)
       └────────────────────┴─────────────────────┘
                            │ observación → se agrega al historial y vuelve al LLM
```

| Herramienta | Tipo | Qué hace | Protección |
|---|---|---|---|
| `inspeccionar_csv` | Lectura | Columnas, tipos, nulos, valores reales y filas de ejemplo | Solo lee dentro de `datos/` |
| `ejecutar_python` | Cálculo | Corre código pandas generado por el modelo | Subproceso, timeout de 20 s, salida recortada, patrones peligrosos bloqueados |
| `guardar_reporte` | Escritura | Escribe un `.md` en `salidas/` | **Human-in-the-Loop**: pide confirmación |

## Instalación

Requisitos: Python 3.10+ y [Ollama](https://ollama.com) con el modelo descargado.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
ollama pull qwen3.5:9b          # o ajusta MODELO en agente.py
python generar_datos.py         # regenera datos/ventas.csv y las respuestas correctas
```

## Uso

```powershell
.venv\Scripts\python agente.py                       # pregunta de demo
.venv\Scripts\python agente.py "tu pregunta"
.venv\Scripts\python agente.py --sin-herramientas    # contraste: un solo prompt
.venv\Scripts\python agente.py --auto-aprobar        # no pregunta antes de escribir (pruebas)
.venv\Scripts\python agente.py --sin-pensar          # más rápido: oculta el razonamiento
```

Cada ejecución deja su traza completa en `trazas/traza_*.jsonl`.

## Guion de la demo (~5 min)

1. **El fallo:** `agente.py --sin-herramientas`. El modelo admite que no puede responder o inventa cifras.
2. **El agente:** `agente.py`. En la traza se ve:
   - 🔧 `inspeccionar_csv`: descubre los formatos sucios;
   - 💭 razonamiento: decide cómo limpiar cada columna;
   - 🔧 `ejecutar_python`: limpia, verifica que no perdió filas y calcula;
   - ❌ a veces su código falla → el error vuelve al modelo y lo corrige solo;
   - ⚠ `guardar_reporte`: **pausa humana**, respondes `s` o `n`.
3. **Verificación:** comparar con `datos/respuestas_correctas.json` (Oriente, +32,3%, Monitor con $461.510.000).
4. **Respaldo:** si algo falla en vivo, `ejemplos/traza_demo.jsonl` es una ejecución completa y correcta.

Otras preguntas que funcionan:
- "¿Quiénes son los 3 vendedores con más ingresos en el semestre?"
- "¿En qué mes se vendieron más unidades de la categoría Electrónica?"

## Lección aprendida durante el desarrollo

En la primera versión el agente acertó la región y el producto, **pero con cifras equivocadas**:
convirtió mal las fechas `DD/MM/YYYY` (quedaron `NaT`) y perdió el 30% de las filas sin darse cuenta.
Bastó una regla de verificación en el prompt de sistema ("comprueba que no perdiste filas después de
convertir") para que llegara a las cifras exactas. Un agente es tan fiable como lo que verifica.

## Limitaciones

- `ejecutar_python` corre código generado por un LLM. El subproceso con timeout y la lista de
  patrones bloqueados sirven para una demo, pero **no son un sandbox real** (para eso: Docker o similar).
- Un modelo de 9B a veces necesita más pasos o se equivoca de herramienta. Los guardrails lo contienen.

## Estructura

```
agente.py            bucle ReAct, guardrails y traza
herramientas.py      las 3 herramientas + sus esquemas JSON
generar_datos.py     dataset sintético con suciedad plantada y respuestas correctas
datos/               ventas.csv y respuestas_correctas.json
ejemplos/            traza y reporte de una ejecución correcta (respaldo para la demo)
```

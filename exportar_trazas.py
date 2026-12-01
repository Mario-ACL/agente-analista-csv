"""
Empaqueta las trazas grabadas de ejemplos/ en docs/trazas.js para que la presentación
pueda reproducirlas sin servidor (en GitHub Pages o abriendo docs/index.html directamente).

    python exportar_trazas.py

Para añadir otra ejecución: cópiala de trazas/ a ejemplos/ y agrégala a la lista TRAZAS.
"""

import json
from pathlib import Path

RAIZ = Path(__file__).parent
SALIDA = RAIZ / "docs" / "trazas.js"

TRAZAS = [
    {
        "id": "demo",
        "archivo": "ejemplos/traza_demo.jsonl",
        "titulo": "Crecimiento por región (versión final)",
        "descripcion": "Limpia los 4 problemas, conserva las 5.000 filas, se equivoca una vez y se corrige solo.",
        "resultado": "correcto",
    },
    {
        "id": "v1",
        "archivo": "ejemplos/traza_v1_cifras_erroneas.jsonl",
        "titulo": "Primera versión: respuesta correcta, cifras falsas",
        "descripcion": "Las fechas DD/MM/YYYY quedan como NaT y se pierde el 30% de las filas sin que el agente lo note.",
        "resultado": "incorrecto",
    },
    {
        "id": "rechazo",
        "archivo": "ejemplos/traza_rechazo_humano.jsonl",
        "titulo": "Grabada en vivo: dos errores seguidos y rechazo humano",
        "descripcion": "Llega a 2 de 3 errores seguidos y se recupera; el humano rechaza guardar el reporte y el agente responde igual.",
        "resultado": "correcto",
    },
    {
        "id": "vendedores",
        "archivo": "ejemplos/traza_vendedores.jsonl",
        "titulo": "Top 3 vendedores del semestre",
        "descripcion": "Pregunta sin acción crítica: 5 pasos, sin pausa humana.",
        "resultado": "correcto",
    },
]


def main() -> None:
    paquete = []
    for t in TRAZAS:
        lineas = (RAIZ / t["archivo"]).read_text(encoding="utf-8").splitlines()
        eventos = [json.loads(l) for l in lineas if l.strip()]
        paquete.append({k: v for k, v in t.items() if k != "archivo"} | {"eventos": eventos})
        print(f"✔ {t['id']}: {len(eventos)} eventos")
    SALIDA.write_text(
        "// Generado por exportar_trazas.py, no editar a mano.\n"
        f"window.TRAZAS = {json.dumps(paquete, ensure_ascii=False, indent=1)};\n",
        encoding="utf-8",
    )
    print(f"→ {SALIDA.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()

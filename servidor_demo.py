"""
Servidor local para presentar con demo EN VIVO.

    python servidor_demo.py        ->  abre http://localhost:8765

Sirve la presentación (carpeta docs/, la misma que publica GitHub Pages) y añade una API
para que la diapositiva de demo ejecute el agente real con Ollama y vea su traza paso a paso:

    GET  /api/estado            -> ¿hay servidor? ¿responde Ollama?
    POST /api/ejecutar          -> corre el agente; responde con un evento JSON por línea (streaming)
    POST /api/aprobar           -> decisión humana para la acción crítica pendiente
    POST /api/sin-herramientas  -> el mismo modelo con un solo prompt (contraste)

En GitHub Pages esta API no existe: la página lo detecta y ofrece solo las trazas grabadas.
Solo escucha en 127.0.0.1 (tu equipo).
"""

import json
import queue
import threading
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import ollama

import agente
from herramientas import RAIZ

PUERTO = 8765
TIEMPO_MAX_APROBACION_SEG = 300  # si nadie responde, se rechaza


class EstadoDemo:
    """Una sola ejecución a la vez, con su aprobación pendiente."""

    def __init__(self) -> None:
        self.ocupado = threading.Lock()
        self.decision_lista = threading.Event()
        self.decision = False
        self.detener = threading.Event()

    def aprobador_web(self, nombre: str, args: dict) -> bool:
        print(f"⚠  Acción crítica '{nombre}': esperando aprobación en la presentación...")
        self.decision_lista.clear()
        if not self.decision_lista.wait(TIEMPO_MAX_APROBACION_SEG) or self.detener.is_set():
            return False
        print(f"   → {'APROBADA' if self.decision else 'RECHAZADA'} desde la presentación")
        return self.decision


ESTADO = EstadoDemo()


class Manejador(SimpleHTTPRequestHandler):
    def log_message(self, formato, *args):  # silenciar el log de archivos estáticos
        if "/api/" in self.path:
            super().log_message(formato, *args)

    # ------------------------------------------------------------------ utilidades
    def _json(self, datos: dict, codigo: int = 200) -> None:
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _leer_json(self) -> dict:
        largo = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(largo) or b"{}")

    # ------------------------------------------------------------------ rutas
    def do_GET(self):
        if self.path.startswith("/api/estado"):
            try:
                ollama.show(agente.MODELO)
                ollama_ok = True
            except Exception:
                ollama_ok = False
            return self._json({"en_vivo": True, "modelo": agente.MODELO, "ollama": ollama_ok,
                               "ocupado": ESTADO.ocupado.locked(), "pregunta_demo": agente.PREGUNTA_DEMO})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/api/ejecutar":
            return self._ejecutar()
        if self.path == "/api/aprobar":
            ESTADO.decision = bool(self._leer_json().get("aprobar"))
            ESTADO.decision_lista.set()
            return self._json({"ok": True})
        if self.path == "/api/sin-herramientas":
            datos = self._leer_json()
            try:
                return self._json(agente.responder_sin_herramientas(
                    datos.get("pregunta") or agente.PREGUNTA_DEMO, bool(datos.get("pensar", True))))
            except Exception as e:
                return self._json({"error": str(e)}, 500)
        self.send_error(404)

    def _ejecutar(self) -> None:
        datos = self._leer_json()
        if not ESTADO.ocupado.acquire(blocking=False):
            return self._json({"error": "Ya hay una ejecución en curso."}, 409)
        try:
            eventos: queue.Queue = queue.Queue()
            ESTADO.detener.clear()

            def correr():
                try:
                    agente.ejecutar_agente(
                        datos.get("pregunta") or agente.PREGUNTA_DEMO,
                        pensar=bool(datos.get("pensar", True)),
                        oyente=eventos.put,
                        aprobador=ESTADO.aprobador_web,
                        detener=ESTADO.detener,
                    )
                except Exception as e:  # p. ej. Ollama apagado: avisar a la página
                    eventos.put({"tipo": "error", "mensaje": f"{type(e).__name__}: {e}"})
                finally:
                    eventos.put(None)  # fin del stream

            hilo = threading.Thread(target=correr, daemon=True)
            hilo.start()

            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            while (evento := eventos.get()) is not None:
                try:
                    self.wfile.write((json.dumps(evento, ensure_ascii=False) + "\n").encode("utf-8"))
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    # La página se cerró o se recargó: cancelar entre pasos y liberar la aprobación
                    ESTADO.detener.set()
                    ESTADO.decision_lista.set()
                    hilo.join()
                    break
        finally:
            ESTADO.ocupado.release()


def main() -> None:
    import sys

    servidor = ThreadingHTTPServer(("127.0.0.1", PUERTO), partial(Manejador, directory=str(RAIZ / "docs")))
    url = f"http://localhost:{PUERTO}/"
    print(f"Presentación con demo en vivo en {url}  (Ctrl+C para salir)")
    if "--sin-navegador" not in sys.argv:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")


if __name__ == "__main__":
    main()

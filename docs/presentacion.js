/* Presentación + reproductor de trazas del agente.
 *
 * Fuentes de eventos para la diapositiva de demo:
 *   - grabada: window.TRAZAS (docs/trazas.js, generado por exportar_trazas.py)
 *   - archivo: cualquier trazas/*.jsonl que cargues desde tu equipo
 *   - en vivo: servidor_demo.py transmite los eventos del agente real (una línea JSON por evento)
 * Las tres pasan por el mismo Visor, así que se ven idénticas.
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const CRITICAS = new Set(["guardar_reporte"]);

  // ======================================================================== utilidades
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  function el(tag, clase, html) {
    const e = document.createElement(tag);
    if (clase) e.className = clase;
    if (html !== undefined) e.innerHTML = html;
    return e;
  }

  const PALABRAS_CLAVE = new Set(
    "import from as def return if elif else for in while try except finally with lambda not and or is None True False class raise pass break continue".split(" ")
  );

  function resaltarPython(codigo) {
    const re = /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|[rfbuRFBU]{0,2}"(?:\\.|[^"\\\n])*"|[rfbuRFBU]{0,2}'(?:\\.|[^'\\\n])*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)(?=\s*\()|([A-Za-z_]\w*)/g;
    let salida = "", ultimo = 0, m;
    while ((m = re.exec(codigo))) {
      salida += esc(codigo.slice(ultimo, m.index));
      if (m[1]) salida += `<span class="cm">${esc(m[1])}</span>`;
      else if (m[2]) salida += `<span class="st">${esc(m[2])}</span>`;
      else if (m[3]) salida += `<span class="nu">${esc(m[3])}</span>`;
      else if (m[4]) salida += `<span class="${PALABRAS_CLAVE.has(m[4]) ? "kw" : "fn"}">${esc(m[4])}</span>`;
      else salida += PALABRAS_CLAVE.has(m[5]) ? `<span class="kw">${esc(m[5])}</span>` : esc(m[5]);
      ultimo = re.lastIndex;
    }
    return salida + esc(codigo.slice(ultimo));
  }

  // Markdown mínimo para las respuestas del modelo (el texto se escapa primero)
  function enLinea(t) {
    return t
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  }
  function markdown(fuente) {
    const lineas = esc(fuente).replace(/\r/g, "").split("\n");
    let html = "", i = 0;
    const especial = (l) => /^\s*(#{1,6}\s|[-*]\s|\d+[.)]\s|\||-{3,}\s*$|\*{3,}\s*$)/.test(l);
    while (i < lineas.length) {
      const l = lineas[i];
      let m;
      if (/^\s*$/.test(l)) { i++; continue; }
      if ((m = l.match(/^\s*(#{1,6})\s+(.*)$/))) { html += `<h4>${enLinea(m[2])}</h4>`; i++; continue; }
      if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) { html += "<hr>"; i++; continue; }
      if (/^\s*\|/.test(l)) {
        const filas = [];
        while (i < lineas.length && /^\s*\|/.test(lineas[i])) filas.push(lineas[i++]);
        const celdas = (f) => f.trim().replace(/^\||\|$/g, "").split("|").map((c) => enLinea(c.trim()));
        const datos = filas.filter((f) => !/^\s*\|?\s*:?-{2,}/.test(f));
        html += "<table>" + datos.map((f, k) => "<tr>" + celdas(f).map((c) => (k === 0 ? `<th>${c}</th>` : `<td>${c}</td>`)).join("") + "</tr>").join("") + "</table>";
        continue;
      }
      if (/^\s*[-*]\s+/.test(l) || /^\s*\d+[.)]\s+/.test(l)) {
        const ordenada = /^\s*\d/.test(l);
        const items = [];
        while (i < lineas.length && (ordenada ? /^\s*\d+[.)]\s+/ : /^\s*[-*]\s+/).test(lineas[i])) {
          items.push(lineas[i++].replace(/^\s*([-*]|\d+[.)])\s+/, ""));
        }
        const tag = ordenada ? "ol" : "ul";
        html += `<${tag}>` + items.map((x) => `<li>${enLinea(x)}</li>`).join("") + `</${tag}>`;
        continue;
      }
      const parrafo = [];
      while (i < lineas.length && !/^\s*$/.test(lineas[i]) && (parrafo.length === 0 || !especial(lineas[i]))) parrafo.push(lineas[i++]);
      html += `<p>${parrafo.map(enLinea).join("<br>")}</p>`;
    }
    return html;
  }

  // Bloque <pre> que se pliega si es largo
  function bloque(htmlPre, textoPlano, maxLineas, clasePre = "") {
    const n = String(textoPlano ?? "").split("\n").length;
    const caja = el("div", "plegable");
    const pre = el("pre", clasePre, htmlPre);
    caja.appendChild(pre);
    if (n > maxLineas + 2) {
      caja.classList.add("cerrado");
      caja.style.setProperty("--lineas", maxLineas);
      const boton = el("button", "ver-mas", `ver ${n - maxLineas} líneas más`);
      boton.addEventListener("click", () => {
        const cerrado = caja.classList.toggle("cerrado");
        boton.textContent = cerrado ? `ver ${n - maxLineas} líneas más` : "ver menos";
      });
      caja.appendChild(boton);
    }
    return caja;
  }

  // ======================================================================== visor de eventos
  const consola = $("consola");

  const Visor = {
    ctx: null,
    cronometro: null,

    reiniciar(mensajeVacio) {
      clearInterval(this.cronometro);
      this.ctx = {
        paso: 0, maxPasos: 12, maxErrores: 3, errores: 0, contadores: {}, t: 0,
        pendientes: [], aprobacion: null, pensando: null, inicioLocal: null,
      };
      consola.innerHTML = "";
      if (mensajeVacio) consola.appendChild(el("div", "vacio", mensajeVacio));
      this.fase("", "En espera");
      this.pintarEstado();
    },

    agregar(nodo) {
      const vacio = consola.querySelector(".vacio");
      if (vacio) vacio.remove();
      consola.appendChild(nodo);
      consola.scrollTop = consola.scrollHeight;
      return nodo;
    },

    fase(clase, texto) {
      const f = $("fase");
      f.className = "fase " + clase;
      f.textContent = texto;
    },

    pintarEstado() {
      const c = this.ctx;
      $("paso-actual").innerHTML = `${c.paso} <small>/ ${c.maxPasos}</small>`;
      $("barra-pasos").innerHTML = Array.from({ length: c.maxPasos }, (_, k) => `<i class="${k < c.paso ? "lleno" : ""}"></i>`).join("");
      $("errores").innerHTML = `${c.errores} <small>/ ${c.maxErrores}</small>`;
      $("barra-errores").innerHTML = Array.from({ length: c.maxErrores }, (_, k) => `<i class="${k < c.errores ? "lleno" : ""}"></i>`).join("");
      const usadas = Object.entries(c.contadores);
      $("contadores").innerHTML = usadas.length
        ? usadas.map(([n, v]) => `<li><span>${esc(n)}</span><b>×${v}</b></li>`).join("")
        : `<li><span>—</span></li>`;
      this.pintarTiempo(c.t);
    },

    pintarTiempo(t) {
      $("tiempo").innerHTML = `${Math.round(t)} <small>s</small>`;
    },

    quitarPensando() {
      if (this.ctx.pensando) { this.ctx.pensando.remove(); this.ctx.pensando = null; }
    },

    encabezadoPaso(n) {
      this.ctx.paso = n;
      this.agregar(el("div", "ev ev-paso", `Paso ${n}/${this.ctx.maxPasos}`));
      this.ctx.pensando = this.agregar(el("div", "ev ev-pensando", `💭 pensando<span class="puntos"></span>`));
      this.fase("pensando", "El modelo está pensando");
    },

    grupoPara(nombre) {
      const i = this.ctx.pendientes.findIndex((g) => g.dataset.nombre === nombre);
      if (i >= 0) return this.ctx.pendientes.splice(i, 1)[0];
      const g = this.agregar(el("div", "grupo"));
      g.dataset.nombre = nombre;
      return g;
    },

    procesar(ev, modo, alDecidir) {
      const c = this.ctx;
      if (typeof ev.t === "number") c.t = ev.t;

      switch (ev.tipo) {
        case "inicio": {
          c.maxPasos = ev.max_pasos || 12;
          c.maxErrores = ev.max_errores || 3;
          const caja = el("div", "ev ev-pregunta");
          caja.appendChild(el("div", "cab", "🧑 Pregunta"));
          caja.appendChild(el("div", "cuerpo", esc(ev.pregunta)));
          this.agregar(caja);
          this.agregar(el("div", "ev-meta", `modelo ${esc(ev.modelo)} · máximo ${c.maxPasos} pasos · ${modo === "vivo" ? "EN VIVO" : "grabación"}`));
          if (modo === "vivo") {
            c.inicioLocal = performance.now();
            this.cronometro = setInterval(() => this.pintarTiempo((performance.now() - c.inicioLocal) / 1000), 500);
          }
          break;
        }

        case "paso":
          this.quitarPensando();
          this.encabezadoPaso(ev.paso);
          break;

        case "modelo": {
          this.quitarPensando();
          if (ev.paso !== c.paso) {
            this.encabezadoPaso(ev.paso);
            this.quitarPensando();
          }
          if (ev.pensamiento) {
            const caja = el("div", "ev ev-razon");
            caja.appendChild(el("div", "cab", `💭 Razonamiento${ev.seg ? ` <span style="opacity:.6">(${ev.seg} s)</span>` : ""}`));
            caja.appendChild(bloque(esc(ev.pensamiento.trim()), ev.pensamiento.trim(), 6));
            this.agregar(caja);
          }
          const llamadas = ev.tool_calls || [];
          if (!llamadas.length) {
            const caja = el("div", "ev ev-final");
            caja.appendChild(el("div", "cab", "✅ Respuesta final"));
            caja.appendChild(el("div", "cuerpo md", markdown(ev.contenido || "")));
            this.agregar(caja);
            this.fase("terminado", "Respuesta final");
            break;
          }
          if (ev.contenido) {
            const caja = el("div", "ev ev-razon");
            caja.appendChild(el("div", "cab", "💬 Modelo"));
            caja.appendChild(bloque(esc(ev.contenido.trim()), ev.contenido, 6));
            this.agregar(caja);
          }
          for (const llamada of llamadas) {
            const grupo = el("div", "grupo");
            grupo.dataset.nombre = llamada.nombre;
            const caja = el("div", "ev ev-llamada");
            caja.appendChild(el("div", "cab", `🔧 Llamada: ${esc(llamada.nombre)}`));
            const args = llamada.args || {};
            if (typeof args.codigo === "string") {
              caja.appendChild(bloque(resaltarPython(args.codigo), args.codigo, 14, "py"));
            } else {
              const texto = Object.entries(args).map(([k, v]) => `${k} = ${typeof v === "string" ? v : JSON.stringify(v)}`).join("\n");
              caja.appendChild(bloque(esc(texto), texto, 8));
            }
            grupo.appendChild(caja);
            this.agregar(grupo);
            c.pendientes.push(grupo);
          }
          this.fase("herramienta", "Ejecutando herramienta");
          break;
        }

        case "aprobacion_pendiente": {
          const grupo = c.pendientes.find((g) => g.dataset.nombre === ev.nombre) || this.grupoPara(ev.nombre);
          const caja = el("div", "ev-aprobacion pendiente");
          const destino = ev.args && ev.args.nombre_archivo ? ` → escribirá <code>salidas/${esc(ev.args.nombre_archivo)}</code>` : "";
          caja.appendChild(el("div", "cab", `⚠ Acción crítica: ${esc(ev.nombre)}`));
          caja.appendChild(el("div", "", `El agente quiere escribir un archivo${destino}. ¿Lo apruebas?`));
          const botones = el("div", "botones");
          const si = el("button", "btn aprobar", "✔ Aprobar");
          const no = el("button", "btn peligro", "✖ Rechazar");
          botones.append(si, no);
          if (modo !== "vivo") botones.appendChild(el("span", "nota", "grabación: continúa con la decisión original"));
          caja.appendChild(botones);
          const decidir = (valor) => {
            si.disabled = no.disabled = true;
            caja.classList.remove("pendiente");
            if (alDecidir) alDecidir(valor);
          };
          si.addEventListener("click", () => decidir(true));
          no.addEventListener("click", () => decidir(false));
          caja._botones = [si, no];
          grupo.appendChild(caja);
          consola.scrollTop = consola.scrollHeight;
          c.aprobacion = caja;
          this.fase("esperando", "Esperando aprobación humana");
          break;
        }

        case "aprobacion": {
          const caja = c.aprobacion;
          if (caja) {
            caja.classList.remove("pendiente");
            caja._botones.forEach((b) => (b.disabled = true));
            caja.appendChild(el("div", `decision ${ev.aprobada ? "si" : "no"}`, ev.aprobada ? "✔ Aprobada por el humano" : "✖ Rechazada por el humano"));
          }
          c.aprobacion = null;
          this.fase("herramienta", "Ejecutando herramienta");
          break;
        }

        case "herramienta": {
          const grupo = this.grupoPara(ev.nombre);
          c.contadores[ev.nombre] = (c.contadores[ev.nombre] || 0) + 1;
          const caja = el("div", `ev ${ev.error ? "ev-error" : "ev-resultado"}`);
          if (ev.error) {
            c.errores += 1;
            caja.appendChild(el("div", "cab", `❌ Error (${c.errores}/${c.maxErrores} seguidos) → se le devuelve al modelo para que corrija`));
          } else {
            c.errores = 0;
            caja.appendChild(el("div", "cab", "📤 Resultado"));
          }
          caja.appendChild(bloque(esc(ev.resultado), ev.resultado, ev.error ? 8 : 12));
          grupo.appendChild(caja);
          consola.scrollTop = consola.scrollHeight;
          break;
        }

        case "fin": {
          this.quitarPensando();
          const usadas = Object.entries(ev.herramientas || c.contadores).map(([n, v]) => `${n}×${v}`).join(", ") || "ninguna";
          this.agregar(el("div", "ev ev-resumen", `── ${ev.paso} pasos · ${Math.round(ev.t ?? c.t)} s · herramientas: ${esc(usadas)}`));
          this.fase("terminado", "Terminado");
          this.detenerCronometro();
          break;
        }

        case "abortado": {
          this.quitarPensando();
          const motivos = { max_pasos: `límite de ${c.maxPasos} pasos alcanzado`, errores_seguidos: `${c.maxErrores} errores seguidos`, cancelado: "cancelado por el usuario" };
          this.agregar(el("div", "ev ev-abortado", `⛔ Abortado: ${esc(motivos[ev.motivo] || ev.motivo)}`));
          this.fase("abortado", "Abortado");
          this.detenerCronometro();
          break;
        }

        case "error":
          this.quitarPensando();
          this.agregar(el("div", "ev ev-abortado", `⛔ ${esc(ev.mensaje)}`));
          this.fase("abortado", "Error");
          this.detenerCronometro();
          break;
      }
      this.pintarEstado();
      if (modo === "vivo" && c.inicioLocal && this.cronometro) this.pintarTiempo((performance.now() - c.inicioLocal) / 1000);
    },

    detenerCronometro() {
      clearInterval(this.cronometro);
      this.cronometro = null;
    },
  };

  // Las trazas antiguas no traen eventos "paso" ni "aprobacion": se completan para que todas se vean igual
  function normalizar(eventos) {
    const salida = [];
    let pasoVisto = 0, aprobacionVista = false;
    for (const ev of eventos) {
      if (ev.tipo === "paso") pasoVisto = ev.paso;
      if (ev.tipo === "modelo" && ev.paso !== pasoVisto) {
        salida.push({ tipo: "paso", paso: ev.paso, t: salida.length ? salida[salida.length - 1].t : 0 });
        pasoVisto = ev.paso;
      }
      if (ev.tipo === "aprobacion_pendiente") aprobacionVista = true;
      if (ev.tipo === "herramienta" && CRITICAS.has(ev.nombre) && !aprobacionVista) {
        salida.push({ tipo: "aprobacion_pendiente", paso: ev.paso, nombre: ev.nombre, args: ev.args, t: ev.t });
        salida.push({ tipo: "aprobacion", paso: ev.paso, nombre: ev.nombre, aprobada: !String(ev.resultado).includes("RECHAZÓ"), t: ev.t });
      }
      if (ev.tipo === "herramienta") aprobacionVista = false;
      salida.push(ev);
    }
    return salida;
  }

  // ======================================================================== reproductor de grabaciones
  const Reproductor = {
    eventos: [], i: 0, timer: null, reproduciendo: false, esperandoHumano: false,
    velocidades: [1, 2, 4], velocidad: 0,

    cargar(eventos) {
      this.pausar();
      this.eventos = normalizar(eventos);
      this.i = 0;
      this.esperandoHumano = false;
      Visor.reiniciar("Pulsa ▶ Reproducir (o la barra espaciadora) para ver la traza, o N para avanzar evento por evento.");
      this.pintar();
    },

    siguiente() {
      if (this.esperandoHumano || this.i >= this.eventos.length) return;
      const ev = this.eventos[this.i++];
      if (ev.tipo === "aprobacion_pendiente") {
        this.esperandoHumano = true;
        Visor.procesar(ev, "grabada", (valor) => {
          this.esperandoHumano = false;
          const sigue = this.eventos[this.i];
          if (!valor && sigue && sigue.tipo === "aprobacion" && sigue.aprobada) {
            Visor.ctx.aprobacion.appendChild(el("div", "nota", "En la grabación se aprobó; para rechazar de verdad usa el modo en vivo."));
          }
          if (this.reproduciendo) this.programar(); else this.siguiente();
        });
      } else {
        Visor.procesar(ev, "grabada");
      }
      if (this.i >= this.eventos.length) this.reproduciendo = false;
      this.pintar();
    },

    // Tiempo entre eventos: el real comprimido, pero con tiempo mínimo para leer lo que apareció
    demora() {
      const previo = this.eventos[this.i - 1], proximo = this.eventos[this.i];
      if (!previo) return 300;
      const real = Math.max(0, (proximo.t ?? 0) - (previo.t ?? 0)) * 1000 / 5;
      let visible = "";
      if (previo.tipo === "modelo") visible = (previo.pensamiento || "").slice(0, 450) + (previo.contenido || "").slice(0, 400);
      if (previo.tipo === "herramienta") visible = String(previo.resultado || "").slice(0, 600);
      if (previo.tipo === "inicio") visible = previo.pregunta || "";
      const lectura = Math.min(4200, 500 + visible.length * 7);
      return Math.min(5000, Math.max(450, real, lectura)) / this.velocidades[this.velocidad];
    },

    programar() {
      clearTimeout(this.timer);
      if (!this.reproduciendo || this.esperandoHumano) return;
      if (this.i >= this.eventos.length) { this.reproduciendo = false; this.pintar(); return; }
      this.timer = setTimeout(() => { this.siguiente(); this.programar(); }, this.demora());
    },

    alternar() {
      if (this.reproduciendo) return this.pausar();
      if (this.i >= this.eventos.length) this.cargar(fuenteActual.eventos);
      this.reproduciendo = true;
      if (this.i === 0) this.siguiente();
      this.programar();
      this.pintar();
    },

    pausar() {
      this.reproduciendo = false;
      clearTimeout(this.timer);
      this.pintar();
    },

    pintar() {
      $("btn-play").textContent = this.reproduciendo ? "⏸ Pausa" : this.i >= this.eventos.length && this.i > 0 ? "↺ Repetir" : "▶ Reproducir";
      $("btn-siguiente").disabled = this.i >= this.eventos.length;
      $("btn-velocidad").textContent = this.velocidades[this.velocidad] + "×";
      $("progreso").textContent = this.eventos.length ? `evento ${this.i} de ${this.eventos.length}` : "";
    },
  };

  // ======================================================================== modo en vivo
  const Vivo = {
    disponible: false,
    estado: null,
    control: null,

    async detectar() {
      const etiqueta = $("estado-vivo");
      try {
        const corte = new AbortController();
        setTimeout(() => corte.abort(), 2500);
        const r = await fetch("api/estado", { signal: corte.signal, cache: "no-store" });
        if (!r.ok) throw new Error();
        this.estado = await r.json();
        if (!this.estado.en_vivo) throw new Error();
        this.disponible = true;
        etiqueta.className = "estado-vivo " + (this.estado.ollama ? "ok" : "mal");
        etiqueta.textContent = this.estado.ollama
          ? `● Servidor local conectado · Ollama listo (${this.estado.modelo})`
          : `● Servidor local conectado · Ollama no responde: ábrelo antes de ejecutar`;
        $("pregunta-vivo").value = this.estado.pregunta_demo || "";
        $("acciones-sin-agencia").hidden = false;
      } catch {
        this.disponible = false;
        etiqueta.className = "estado-vivo";
        etiqueta.textContent = "Reproduciendo trazas grabadas · demo en vivo: python servidor_demo.py";
      }
      pintarFuentes();
    },

    async ejecutar() {
      const pregunta = $("pregunta-vivo").value.trim();
      if (!pregunta) return;
      Visor.reiniciar();
      this.control = new AbortController();
      this.pintar(true);
      try {
        const r = await fetch("api/ejecutar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pregunta, pensar: $("pensar-vivo").checked }),
          signal: this.control.signal,
        });
        if (!r.ok) {
          const datos = await r.json().catch(() => ({}));
          throw new Error(datos.error || `HTTP ${r.status}`);
        }
        const lector = r.body.getReader();
        const decodificador = new TextDecoder();
        let pendiente = "";
        for (;;) {
          const { value, done } = await lector.read();
          if (done) break;
          pendiente += decodificador.decode(value, { stream: true });
          let corte;
          while ((corte = pendiente.indexOf("\n")) >= 0) {
            const linea = pendiente.slice(0, corte).trim();
            pendiente = pendiente.slice(corte + 1);
            if (linea) Visor.procesar(JSON.parse(linea), "vivo", (valor) => this.aprobar(valor));
          }
        }
      } catch (e) {
        if (e.name === "AbortError") Visor.procesar({ tipo: "abortado", motivo: "cancelado" }, "vivo");
        else Visor.procesar({ tipo: "error", mensaje: `No se pudo ejecutar: ${e.message}` }, "vivo");
      } finally {
        Visor.detenerCronometro();
        this.control = null;
        this.pintar(false);
      }
    },

    aprobar(valor) {
      fetch("api/aprobar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ aprobar: valor }) });
    },

    detener() {
      if (this.control) this.control.abort();
    },

    pintar(corriendo) {
      $("btn-ejecutar").disabled = corriendo;
      $("btn-detener").disabled = !corriendo;
      $("pregunta-vivo").disabled = corriendo;
      $("progreso").textContent = corriendo ? "transmitiendo desde servidor_demo.py" : "";
    },
  };

  // ======================================================================== selector de fuente
  const grabadas = Array.isArray(window.TRAZAS) ? window.TRAZAS : [];
  let fuenteActual = null;

  function pintarFuentes() {
    const contenedor = $("fuentes");
    contenedor.innerHTML = "";
    const boton = (id, html, alClic) => {
      const b = el("button", fuenteActual && fuenteActual.id === id ? "activa" : "", html);
      b.setAttribute("role", "tab");
      b.addEventListener("click", alClic);
      contenedor.appendChild(b);
    };
    const cortos = { demo: "Región · final", v1: "Región · v1", rechazo: "Errores + rechazo", vendedores: "Top vendedores" };
    for (const t of grabadas) {
      boton(t.id, `<span class="punto ${t.resultado === "correcto" ? "ok" : "mal"}"></span>${esc(cortos[t.id] || t.titulo)}`, () => elegir(t));
    }
    boton("archivo", "📂 Archivo", () => $("archivo-traza").click());
    if (Vivo.disponible) boton("vivo", `<span class="punto vivo"></span>En vivo`, () => elegir({ id: "vivo" }));
  }

  function elegir(fuente) {
    if (Vivo.control) return; // no cambiar mientras corre en vivo
    Reproductor.pausar();
    fuenteActual = fuente;
    const enVivo = fuente.id === "vivo";
    $("barra-vivo").classList.toggle("visible", enVivo);
    $("controles-replay").style.display = enVivo ? "none" : "flex";
    if (enVivo) {
      $("descripcion-traza").textContent = "El agente real corre en tu equipo; cada evento llega aquí en cuanto ocurre. La pausa humana aparece como botones.";
      Visor.reiniciar("Escribe una pregunta y pulsa ● Ejecutar en vivo.");
      $("progreso").textContent = "";
    } else {
      $("descripcion-traza").innerHTML = `<b>${esc(fuente.titulo)}.</b> ${esc(fuente.descripcion || "")}`;
      Reproductor.cargar(fuente.eventos);
    }
    pintarFuentes();
  }

  $("archivo-traza").addEventListener("change", async (e) => {
    const archivo = e.target.files[0];
    e.target.value = "";
    if (!archivo) return;
    try {
      const eventos = (await archivo.text()).split(/\r?\n/).filter((l) => l.trim()).map((l) => JSON.parse(l));
      if (!eventos.length || !eventos[0].tipo) throw new Error("no parece una traza del agente");
      elegir({ id: "archivo", titulo: archivo.name, descripcion: `${eventos.length} eventos cargados desde tu equipo.`, eventos });
    } catch (err) {
      alert(`No se pudo leer ${archivo.name}: ${err.message}`);
    }
  });

  $("btn-play").addEventListener("click", () => Reproductor.alternar());
  $("btn-siguiente").addEventListener("click", () => { Reproductor.pausar(); Reproductor.siguiente(); });
  $("btn-reiniciar").addEventListener("click", () => fuenteActual && fuenteActual.eventos && Reproductor.cargar(fuenteActual.eventos));
  $("btn-velocidad").addEventListener("click", () => {
    Reproductor.velocidad = (Reproductor.velocidad + 1) % Reproductor.velocidades.length;
    Reproductor.pintar();
    if (Reproductor.reproduciendo) Reproductor.programar();
  });
  let tamConsola = 14;
  const ajustarTam = (d) => {
    tamConsola = Math.min(20, Math.max(11, tamConsola + d));
    consola.style.setProperty("--tam-consola", tamConsola + "px");
  };
  $("btn-menos").addEventListener("click", () => ajustarTam(-1));
  $("btn-mas").addEventListener("click", () => ajustarTam(1));
  $("btn-ejecutar").addEventListener("click", () => Vivo.ejecutar());
  $("btn-detener").addEventListener("click", () => Vivo.detener());
  $("pregunta-vivo").addEventListener("keydown", (e) => { if (e.key === "Enter") Vivo.ejecutar(); });

  // Contraste en vivo en la diapositiva del problema
  $("btn-sin-agencia").addEventListener("click", async () => {
    const boton = $("btn-sin-agencia"), estado = $("estado-sin-agencia"), salida = $("respuesta-sin-agencia");
    boton.disabled = true;
    estado.textContent = "preguntándole al modelo con 30 filas pegadas…";
    try {
      const pregunta = (Vivo.estado && Vivo.estado.pregunta_demo || "").replace(/\s*Guarda[^.]*\.\s*$/, "");
      const r = await fetch("api/sin-herramientas", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pregunta, pensar: false }),
      });
      const datos = await r.json();
      if (datos.error) throw new Error(datos.error);
      $("cita-sin-agencia").hidden = true;
      salida.hidden = false;
      salida.innerHTML = markdown(datos.respuesta);
      estado.textContent = `respuesta en vivo · ${datos.segundos} s · vio ${datos.filas_vistas} de ${datos.filas_totales} filas`;
    } catch (e) {
      estado.textContent = `no se pudo: ${e.message}`;
    } finally {
      boton.disabled = false;
    }
  });

  // ======================================================================== diapositivas
  const escenario = $("escenario");
  const slides = [...document.querySelectorAll(".slide")];
  const indiceDemo = slides.findIndex((s) => s.classList.contains("demo"));
  let actual = 0;

  function escalar() {
    const s = Math.min(innerWidth / 1280, innerHeight / 720);
    escenario.style.transform = `translate(-50%, -50%) scale(${s})`;
  }

  function ir(n) {
    actual = Math.max(0, Math.min(slides.length - 1, n));
    slides.forEach((s, i) => s.classList.toggle("activa", i === actual));
    $("contador").textContent = `${actual + 1} / ${slides.length}`;
    history.replaceState(null, "", `#${actual + 1}`);
    document.title = `${slides[actual].dataset.titulo} · Agente analista de CSV`;
  }

  function pantallaCompleta() {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => {});
  }

  document.addEventListener("keydown", (e) => {
    if (e.target.matches("input, textarea") || e.altKey || e.ctrlKey || e.metaKey) return;
    const enDemo = actual === indiceDemo;
    switch (e.key) {
      case "ArrowRight": case "PageDown": ir(actual + 1); break;
      case "ArrowLeft": case "PageUp": ir(actual - 1); break;
      case "Home": ir(0); break;
      case "End": ir(slides.length - 1); break;
      case "f": case "F": pantallaCompleta(); break;
      case " ":
        if (enDemo && fuenteActual && fuenteActual.id !== "vivo") Reproductor.alternar();
        else if (!enDemo) ir(actual + 1);
        break;
      case "n": case "N":
        if (enDemo && fuenteActual && fuenteActual.id !== "vivo") { Reproductor.pausar(); Reproductor.siguiente(); }
        break;
      default: return;
    }
    e.preventDefault();
  });

  $("btn-anterior").addEventListener("click", () => ir(actual - 1));
  $("btn-posterior").addEventListener("click", () => ir(actual + 1));
  $("btn-pantalla").addEventListener("click", pantallaCompleta);
  addEventListener("resize", escalar);
  addEventListener("hashchange", () => {
    const n = (parseInt(location.hash.slice(1), 10) || 1) - 1;
    if (n !== actual) ir(n);
  });

  // ======================================================================== arranque
  escalar();
  ir((parseInt(location.hash.slice(1), 10) || 1) - 1);
  if (grabadas.length) elegir(grabadas[0]);
  else Visor.reiniciar("No se encontró docs/trazas.js: ejecuta python exportar_trazas.py.");
  Vivo.detectar();
})();

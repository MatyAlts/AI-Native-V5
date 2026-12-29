/**
 * Interprete Python (Pyodide) aislado por origen.
 *
 * Pyodide vive en un
 * `<iframe sandbox="allow-scripts">` SIN `allow-same-origin` (origen opaco, el
 * mismo patron que `HtmlAislado`): el navegador le corta el acceso al DOM, al
 * storage y a las cookies de la app. Dentro del recuadro, un Worker `blob:`
 * saca el computo del hilo de la UI; si el navegador no lo permite, Pyodide
 * corre en el hilo del recuadro con el MISMO protocolo.
 *
 * Canal unico `postMessage` con strings/JSON, sin funciones ni referencias. El
 * origen del recuadro es "null": no se valida por origin sino por `source`
 * (la ventana de SU iframe), tipo conocido e `id` pendiente.
 *
 * Pagina a recuadro: `init` (bootstrap + url), `llamar` (id, fn, args).
 * Recuadro a pagina: `montado`, `cargando`, `listo`, `resultado`, `error`.
 * Un plazo duro vencido destruye el recuadro y devuelve error de
 * infraestructura, nunca un veredicto: el siguiente `llamar` crea uno nuevo.
 */

import { RUTA_MARCO, mandarAlMarco, usaMarco } from "./marcoAislado"

export const PYODIDE_VERSION = "0.26.3"

/**
 * URL base de Pyodide. En los builds la sirve la propia app (`/pyodide/`, ver
 * nginx-frontends.conf); el dev server de Vite no la tiene y usa el CDN.
 * Tiene que ser absoluta: el recuadro tiene origen opaco.
 */
export function urlPyodide(servidaPorLaApp: boolean): string {
  return servidaPorLaApp
    ? `${window.location.origin}/pyodide/v${PYODIDE_VERSION}/`
    : `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`
}

/** CSP del recuadro: solo puede cargar y pedir lo que cuelga de `pyodideUrl`. */
function csp(pyodideUrl: string): string {
  const { origin, pathname } = new URL(pyodideUrl)
  const fuente = `${origin}${pathname}`
  return (
    `default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval' ${fuente} blob:; ` +
    `worker-src blob:; connect-src ${fuente}`
  )
}

const IDENTIFICADOR = /^[A-Za-z_][A-Za-z0-9_]*$/
const PLAZO_CARGA_MS = 120_000

/** Falla de infraestructura (carga, plazo, destruccion): no es un veredicto. */
export class ErrorInterpreteAislado extends Error {
  constructor(mensaje: string) {
    super(mensaje)
    this.name = "ErrorInterpreteAislado"
  }
}

// Motor: se escribe como TEXTO porque corre dentro del recuadro (en un Worker
// blob o en su hilo), no en la app. `cargar(url)` trae un script; `emit(m)`
// manda un mensaje a la pagina. Devuelve el manejador de mensajes de la pagina.
const MOTOR = `function(emit, cargar){
  var py = null;
  var IDENT = /^[A-Za-z_][A-Za-z0-9_]*$/;
  function msg(e){ return String((e && e.message) || e) }
  async function iniciar(url, bootstrap){
    try {
      emit({tipo:"cargando", fase:"descargando"});
      await cargar(url + "pyodide.js");
      py = await loadPyodide({indexURL: url});
      emit({tipo:"cargando", fase:"preparando"});
      for (var i = 0; i < bootstrap.length; i++) { await py.runPythonAsync(bootstrap[i]) }
      emit({tipo:"listo"});
    } catch (e) { emit({tipo:"error", mensaje: msg(e)}) }
  }
  async function llamar(d){
    try {
      if (!py) { throw new Error("El interprete no esta listo") }
      if (!IDENT.test(d.fn)) { throw new Error("Funcion invalida") }
      var nombres = [];
      for (var i = 0; i < d.args.length; i++) {
        py.globals.set("__ia_a" + i, String(d.args[i]));
        nombres.push("__ia_a" + i);
      }
      var raw = await py.runPythonAsync(d.fn + "(" + nombres.join(", ") + ")");
      emit({tipo:"resultado", id:d.id, json:String(raw)});
    } catch (e) { emit({tipo:"error", id:d.id, mensaje: msg(e)}) }
  }
  return function(d){
    if (!d || typeof d !== "object") { return }
    if (d.tipo === "init") { iniciar(String(d.url), d.bootstrap) }
    else if (d.tipo === "llamar") { llamar(d) }
  }
}`

// Puente del recuadro: acepta solo mensajes de su padre, lanza el Worker blob y,
// si el navegador no lo permite, cae al hilo del recuadro con el mismo motor.
const PUENTE = `(function(){
  var motor = ${MOTOR};
  function aPagina(m){ parent.postMessage(m, "*") }
  var recibir = null, worker = null, listo = false, ultimoInit = null;
  function sinWorker(){
    recibir = motor(aPagina, function(u){
      return new Promise(function(ok, ko){
        var s = document.createElement("script");
        s.src = u; s.onload = ok;
        s.onerror = function(){ ko(new Error("No se pudo cargar " + u)) };
        document.head.appendChild(s);
      });
    });
  }
  function conWorker(){
    var src = "var recibir=(" + motor + ")(function(m){postMessage(m)},function(u){importScripts(u)});" +
      "onmessage=function(e){recibir(e.data)};";
    worker = new Worker(URL.createObjectURL(new Blob([src], {type:"text/javascript"})));
    worker.onmessage = function(e){
      if (e.data && e.data.tipo === "listo") { listo = true }
      aPagina(e.data);
    };
    worker.onerror = function(){
      if (listo || !worker) { return }
      worker.terminate(); worker = null;
      sinWorker();
      if (ultimoInit) { recibir(ultimoInit) }
    };
    recibir = function(d){ worker.postMessage(d) };
  }
  try { conWorker() } catch (e) { worker = null; sinWorker() }
  addEventListener("message", function(e){
    if (e.source !== parent) { return }
    if (e.data && e.data.tipo === "init") { ultimoInit = e.data }
    recibir(e.data);
  });
  aPagina({tipo:"montado"});
})();`

/** Documento del recuadro: CSP primero, despues el puente. */
export function documentoInterprete(pyodideUrl: string): string {
  return (
    `<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="${csp(pyodideUrl)}">` +
    `<meta charset="utf-8"></head><body><script>${PUENTE.replace(/<\/script/gi, "<\\/script")}</script></body></html>`
  )
}

export interface InterpreteAisladoOpciones {
  /** Bloques Python que se ejecutan una vez al cargar (el harness). */
  bootstrap: string[]
  /** URL base de Pyodide, con barra final. */
  pyodideUrl: string
}

export interface InterpreteAislado {
  /** Ejecuta `fn(...args)` en el interprete y devuelve el string que retorna. */
  llamar(fn: string, args: string[], opciones?: { timeoutMs?: number }): Promise<string>
  /** Destruye el recuadro; la proxima llamada crea uno nuevo. */
  destruir(): void
  /** True si el interprete ya cargo (para no mostrar "cargando" de mas). */
  estaListo(): boolean
}

type Pendiente = { ok: (json: string) => void; ko: (e: Error) => void }

const TIPOS_DEL_RECUADRO = new Set(["montado", "cargando", "listo", "resultado", "error"])

export function crearInterpreteAislado(opciones: InterpreteAisladoOpciones): InterpreteAislado {
  let iframe: HTMLIFrameElement | null = null
  let listo = false
  let carga: Promise<void> | null = null
  let cargaOk: (() => void) | null = null
  let cargaKo: ((e: Error) => void) | null = null
  const pendientes = new Map<string, Pendiente>()
  let contador = 0

  function destruir(motivo = "El interprete se destruyo") {
    window.removeEventListener("message", alRecibir)
    iframe?.remove()
    iframe = null
    listo = false
    const error = new ErrorInterpreteAislado(motivo)
    cargaKo?.(error)
    carga = null
    cargaOk = null
    cargaKo = null
    for (const p of pendientes.values()) p.ko(error)
    pendientes.clear()
  }

  function alRecibir(event: MessageEvent) {
    const propia = iframe?.contentWindow
    if (!propia || event.source !== propia) return
    const data = event.data as { tipo?: unknown; id?: unknown; json?: unknown; mensaje?: unknown }
    if (typeof data !== "object" || data === null) return
    if (typeof data.tipo !== "string" || !TIPOS_DEL_RECUADRO.has(data.tipo)) return
    if (data.tipo === "montado") {
      propia.postMessage(
        { tipo: "init", bootstrap: opciones.bootstrap, url: opciones.pyodideUrl },
        "*",
      )
    } else if (data.tipo === "listo") {
      listo = true
      cargaOk?.()
    } else if (data.tipo === "resultado" || data.tipo === "error") {
      if (typeof data.id !== "string") {
        // Error sin id: falla de carga del recuadro.
        if (data.tipo === "error" && !listo) {
          destruir(`No se pudo cargar el interprete: ${String(data.mensaje ?? "error")}`)
        }
        return
      }
      const p = pendientes.get(data.id)
      if (!p) return
      pendientes.delete(data.id)
      if (data.tipo === "resultado" && typeof data.json === "string") p.ok(data.json)
      else p.ko(new Error(String(data.mensaje ?? "Fallo el runtime")))
    }
  }

  function asegurar(): Promise<void> {
    if (listo) return Promise.resolve()
    if (carga) return carga
    window.addEventListener("message", alRecibir)
    const f = document.createElement("iframe")
    f.setAttribute("sandbox", "allow-scripts")
    f.setAttribute("referrerpolicy", "no-referrer")
    f.setAttribute("aria-hidden", "true")
    f.title = "Interprete de Python aislado"
    f.style.cssText = "position:absolute;width:0;height:0;border:0;visibility:hidden"
    const documento = documentoInterprete(opciones.pyodideUrl)
    if (usaMarco()) {
      f.addEventListener("load", () => mandarAlMarco(f, documento), { once: true })
      f.src = RUTA_MARCO
    } else {
      f.srcdoc = documento
    }
    iframe = f
    carga = new Promise<void>((ok, ko) => {
      cargaOk = ok
      cargaKo = ko
    })
    const espera = carga
    const reloj = setTimeout(() => {
      if (iframe === f && !listo) destruir("El interprete tardo demasiado en cargar")
    }, PLAZO_CARGA_MS)
    espera.then(
      () => clearTimeout(reloj),
      () => clearTimeout(reloj),
    )
    document.body.appendChild(f)
    return espera
  }

  async function llamar(fn: string, args: string[], op: { timeoutMs?: number } = {}) {
    if (!IDENTIFICADOR.test(fn)) throw new ErrorInterpreteAislado("Nombre de funcion invalido")
    await asegurar()
    const ventana = iframe?.contentWindow
    if (!ventana) throw new ErrorInterpreteAislado("El interprete se destruyo")
    const id = `ia-${++contador}`
    return new Promise<string>((ok, ko) => {
      const reloj = setTimeout(() => {
        // Plazo duro: el corte es destruir. No hay veredicto, hay falla de infraestructura.
        destruir("La ejecucion supero el plazo y el interprete se reinicio")
      }, op.timeoutMs ?? 30_000)
      pendientes.set(id, {
        ok: (json) => {
          clearTimeout(reloj)
          ok(json)
        },
        ko: (e) => {
          clearTimeout(reloj)
          ko(e)
        },
      })
      ventana.postMessage({ tipo: "llamar", id, fn, args: args.map(String) }, "*")
    })
  }

  return { llamar, destruir: () => destruir(), estaListo: () => listo }
}

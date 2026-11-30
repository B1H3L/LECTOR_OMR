"use strict";

const $ = (id) => document.getElementById(id);
const visor = $("visor");
const capa = $("capa");
const LADO_MINIMO = 20;
const MB = 1048576;
const EXTENSIONES = /\.(png|jpe?g|bmp|tiff?|webp|pdf)$/i;
const LETRAS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
const NOMBRES = { ok: "Correcta", revisar: "Revisar", rechazada: "No leída", error: "Error" };
const ASPECTO = { ok: ["bien", "✓"], revisar: ["atencion", "⚠"] };
const SIMBOLOS = { en_blanco: "—", multiple: "Múlt.", dudosa: "¿?" };
const AVISOS = { en_blanco: "en blanco", multiple: "marca múltiple", dudosa: "marca dudosa" };
const ICONO_OJO = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" ' +
  'stroke-width="2" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z"/>' +
  '<circle cx="12" cy="12" r="3"/></svg>';

const estado = {
  hoja: null,          // { id, nombre, ancho, alto }
  etapa: "inicio",     // inicio | zonas | escanear
  zonas: [],           // { n, caja, tipo?, primera?, opciones? }
  sel: null,
  zoom: 1,
  ajustado: true,
  arrastre: null,
  siguiente: 1,
  pasado: [],
  futuro: [],
  plantilla: null,     // nombre con el que se guardó
  guardado: "",        // zonas tal como están en disco
  archivos: [],        // escaneos subidos, para volver a leerlos
  lecturas: [],
  activa: 0,
  soloRevisar: false,  // filtro de la lista de respuestas
  firmaLeida: "",
  ocupado: false,      // la ventana de progreso está abierta
  detener: false,      // se pidió detener la lectura
  trabajo: null,       // lectura en curso en el programa
};
// Resultados por hoja y caja: deshacer no vuelve a pedir lo ya calculado
const cache = new Map();

const clave = (zona) => `${estado.hoja.id}:${zona.caja.join(",")}`;
const buscar = (n) => estado.zonas.find((z) => z.n === n);
const copia = () => ({ zonas: structuredClone(estado.zonas), sel: estado.sel });
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

function decir(texto) { $("estado").textContent = texto; }

function avisar(texto) {
  $("aviso-texto").textContent = texto;
  $("aviso").hidden = false;
}

async function pedir(url, opciones) {
  let respuesta;
  try {
    respuesta = await fetch(url, opciones);
  } catch {
    throw new Error("No hay conexión con el programa. Comprueba que la terminal siga abierta y reintenta.");
  }
  const datos = await respuesta.json().catch(() => null);
  if (!datos || !datos.ok) {
    const error = new Error((datos && datos.error) || `El programa respondió con el error ${respuesta.status}.`);
    error.codigo = respuesta.status;
    throw error;
  }
  return datos;
}

function elemento(etiqueta, clase, texto) {
  const nodo = document.createElement(etiqueta);
  if (clase) nodo.className = clase;
  if (texto !== undefined) nodo.textContent = texto;
  return nodo;
}

function boton(texto, accion, clase) {
  const nodo = elemento("button", clase, texto);
  nodo.addEventListener("click", (e) => { e.stopPropagation(); accion(); });
  return nodo;
}

function confirmar(titulo, texto, si, no) {
  const dialogo = $("dlg-confirmar");
  $("titulo-confirmar").textContent = titulo;
  $("texto-confirmar").textContent = texto;
  $("boton-si").textContent = si;
  $("boton-no").textContent = no;
  dialogo.returnValue = "no";
  dialogo.showModal();
  return new Promise((resolver) => {
    dialogo.addEventListener("close", () => resolver(dialogo.returnValue === "si"), { once: true });
  });
}

/* ---------- ventana de progreso (bloquea la pantalla) ---------- */

const progreso = {
  abrir(titulo, pasos, { detener = false } = {}) {
    estado.ocupado = true;
    estado.detener = false;
    $("titulo-progreso").textContent = titulo;
    $("progreso-archivo").textContent = "";
    $("progreso-resumen").textContent = "";
    $("progreso-pasos").replaceChildren(...pasos.map(([id, texto]) => {
      const li = elemento("li");
      li.dataset.paso = id;
      li.append(elemento("span", "", texto), elemento("small"));
      return li;
    }));
    $("progreso-total").hidden = !detener;
    $("btn-detener").hidden = !detener;
    $("btn-detener").disabled = false;
    $("btn-detener").textContent = "Detener lectura";
    if (!$("dlg-progreso").open) $("dlg-progreso").showModal();
  },
  // Marca el paso actual; los anteriores quedan completados
  paso(id, detalle = "") {
    const pasos = [...$("progreso-pasos").children];
    const actual = pasos.findIndex((li) => li.dataset.paso === id);
    if (actual < 0) return;
    pasos.forEach((li, i) => {
      li.className = i < actual ? "hecho" : i === actual ? "actual" : "";
      li.querySelector("small").textContent = i === actual ? detalle : "";
    });
  },
  // Deja ver el resultado un momento: una hoja suelta se lee en menos de un segundo
  async terminar(titulo) {
    [...$("progreso-pasos").children].forEach((li) => {
      li.className = "hecho";
      li.querySelector("small").textContent = "";
    });
    $("titulo-progreso").textContent = titulo;
    $("btn-detener").disabled = true;
    await esperar(800);
  },
  cerrar() {
    estado.ocupado = false;
    $("dlg-progreso").close();
  },
};

// La ventana solo se cierra cuando termina el proceso
$("dlg-progreso").addEventListener("cancel", (e) => e.preventDefault());
$("dlg-progreso").addEventListener("close", () => {
  if (estado.ocupado && !$("dlg-progreso").open) $("dlg-progreso").showModal();
});

const esperar = (ms) => new Promise((resolver) => setTimeout(resolver, ms));

/* ---------- configuración de las zonas ---------- */

function configuraciones() {
  let siguiente = 1;
  const usadas = new Map();
  return estado.zonas.map((zona) => {
    const d = cache.get(clave(zona))?.datos;
    if (!d || d.vacia) return { zona, error: d ? "No tiene burbujas." : "Aún se está analizando." };
    const columnas = [...new Set(d.columnas)];
    const total = d.columnas.reduce((a, b) => a + b, 0);
    const tipo = zona.tipo ?? (d.columnas.length === 1 && d.filas === 10 && total > 1 ? "digitos" : "respuestas");
    if (tipo === "digitos") {
      const error = d.filas > 10 ? "Un código admite como máximo 10 filas (del 0 al 9)." : "";
      return { zona, tipo, digitos: total, filas: d.filas, error };
    }
    const opciones = zona.opciones ?? [...LETRAS.slice(0, columnas[0])];
    const primera = zona.primera ?? siguiente;
    const ultima = primera + d.columnas.length * d.filas - 1;
    siguiente = ultima + 1;
    let error = "";
    if (columnas.length > 1) error = "Los bloques tienen distinta cantidad de columnas.";
    else if (opciones.length !== columnas[0]) {
      error = `Hay ${columnas[0]} columnas y ${plural(opciones.length, "opción", "opciones")}.`;
    } else if (new Set(opciones).size !== opciones.length) error = "Hay opciones repetidas.";
    else if (opciones.some((o) => o.length > 5)) error = "Cada opción admite 5 caracteres como máximo.";
    else if (!Number.isInteger(primera) || primera < 1) error = "La primera pregunta debe ser 1 o mayor.";
    if (!error) {
      for (let q = primera; q <= ultima; q += 1) {
        if (usadas.has(q)) { error = `Las preguntas se repiten con la zona ${usadas.get(q)}.`; break; }
        usadas.set(q, zona.n);
      }
    }
    return { zona, tipo, opciones, primera, ultima, error };
  });
}

const paraEnviar = () => configuraciones().map((c) => (c.tipo === "digitos"
  ? { caja: c.zona.caja, tipo: c.tipo }
  : { caja: c.zona.caja, tipo: c.tipo, primera: c.primera, opciones: c.opciones }));

function pendiente() {
  if (!estado.zonas.length) return "Marca al menos una zona para continuar.";
  const mala = configuraciones().find((c) => c.error);
  return mala ? `Zona ${mala.zona.n}: ${mala.error}` : "";
}

const sinGuardar = () => estado.zonas.length > 0 && JSON.stringify(estado.zonas.map((z) => z.caja)) !== estado.guardado;
const marcarGuardado = () => { estado.guardado = JSON.stringify(estado.zonas.map((z) => z.caja)); };

/* ---------- carga de la hoja base ---------- */

function archivoValido(archivo) {
  if (!EXTENSIONES.test(archivo.name)) return "Formato no admitido. Usa PNG, JPG, BMP, TIFF, WEBP o PDF.";
  const maximo = /\.pdf$/i.test(archivo.name) ? 150 : 20;
  if (archivo.size > maximo * MB) {
    return `"${archivo.name}" pesa ${(archivo.size / MB).toFixed(1)} MB y el máximo es ${maximo} MB.`;
  }
  return "";
}

async function cargar(campo, valor) {
  if (estado.ocupado) return;
  if (campo === "archivo") {
    const problema = archivoValido(valor);
    if (problema) { avisar(problema); return; }
  }
  if (sinGuardar() || estado.lecturas.length) {
    const seguir = await confirmar("¿Cambiar de hoja base?",
      `Perderás las zonas sin guardar y los resultados de "${estado.hoja.nombre}".`,
      "Cambiar de hoja", "Seguir con esta hoja");
    if (!seguir) return;
  }

  const formulario = new FormData();
  formulario.append(campo, valor);
  $("aviso").hidden = true;
  decir("Cargando la hoja base…");
  const pasos = [["subir", "Abriendo la hoja"], ["imagen", "Preparando la imagen"]];
  if (campo === "plantilla") pasos.push(["zonas", "Buscando las burbujas de cada zona"]);
  progreso.abrir("Preparando la hoja base", pasos);
  progreso.paso("subir");
  try {
    const hoja = await pedir("hoja", { method: "POST", body: formulario });
    const zonas = hoja.zonas.map((z, i) => ({ ...z, n: i + 1 }));
    Object.assign(estado, {
      hoja, zonas, etapa: "zonas", sel: null, pasado: [], futuro: [], siguiente: zonas.length + 1,
      plantilla: hoja.plantilla, archivos: [], lecturas: [], firmaLeida: "", ajustado: true,
    });
    cache.clear();
    marcarGuardado();
    capa.setAttribute("viewBox", `0 0 ${hoja.ancho} ${hoja.alto}`);
    progreso.paso("imagen");
    await mostrarImagen(`hoja/${hoja.id}.png`);
    let listas = 0;
    progreso.paso("zonas", `0 de ${zonas.length}`);
    await Promise.all(estado.zonas.map(async (z) => {
      await analizar(z);
      listas += 1;
      progreso.paso("zonas", `${listas} de ${zonas.length}`);
    }));
    actualizar();
    ajustar();
    decir(zonas.length
      ? `Plantilla "${hoja.nombre}" cargada. Continúa para subir los escaneos.`
      : `"${hoja.nombre}" cargada. Arrastra sobre un grupo de burbujas.`);
  } catch (error) {
    avisar(error.message);
    decir("No se cargó la hoja.");
  } finally {
    progreso.cerrar();
    render();
  }
}

async function mostrarImagen(src) {
  const imagen = $("imagen");
  if (imagen.getAttribute("src") === src) return;
  imagen.src = src;
  await imagen.decode().catch(() => avisar("No se pudo mostrar la imagen. Vuelve a cargar la hoja."));
}

/* ---------- análisis de zonas ---------- */

async function analizar(zona) {
  const k = clave(zona);
  if (cache.has(k)) return;
  const id = estado.hoja.id;
  cache.set(k, { fase: "cargando" });
  decir(`Buscando burbujas en la zona ${zona.n}…`);
  try {
    const datos = await pedir("analizar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, zona: zona.caja }),
    });
    if (estado.hoja.id !== id) return;
    cache.set(k, { fase: "listo", datos });
    decir(datos.vacia
      ? `Zona ${zona.n}: no se encontraron burbujas.`
      : `Zona ${zona.n}: ${datos.circulos.length} burbujas detectadas.`);
  } catch (error) {
    if (estado.hoja.id !== id) return;
    cache.set(k, { fase: "error", mensaje: error.message });
    decir(`Zona ${zona.n}: no se pudo analizar.`);
  }
  render();
}

function actualizar() {
  estado.zonas.forEach(analizar);
  render();
}

/* ---------- cambios e historial ---------- */

function guardarPaso() {
  estado.pasado.push(copia());
  estado.futuro = [];
}

function recorrer(origen, destino, texto) {
  if (!origen.length || estado.arrastre) return;
  destino.push(copia());
  Object.assign(estado, origen.pop());
  actualizar();
  decir(texto);
}

const deshacer = () => recorrer(estado.pasado, estado.futuro, "Cambio deshecho.");
const rehacer = () => recorrer(estado.futuro, estado.pasado, "Cambio rehecho.");

function eliminar(n) {
  if (!buscar(n)) return;
  guardarPaso();
  estado.zonas = estado.zonas.filter((z) => z.n !== n);
  if (estado.sel === n) estado.sel = null;
  render();
  decir(`Zona ${n} eliminada. Puedes recuperarla con Ctrl+Z.`);
}

function borrarTodas() {
  if (!estado.zonas.length) return;
  guardarPaso();
  estado.zonas = [];
  estado.sel = null;
  render();
  decir("Zonas eliminadas. Puedes recuperarlas con Ctrl+Z.");
}

function cambiarZona(n, campo, valor) {
  guardarPaso();
  const zona = buscar(n);
  if (valor === undefined) delete zona[campo];
  else zona[campo] = valor;
  estado.guardado = "";
  // Se espera a que el foco pase al siguiente campo antes de volver a pintar
  setTimeout(render, 0);
}

let ultimoEmpujon = { n: null, t: 0 };
let temporizador;

function empujar(dx, dy) {
  const zona = buscar(estado.sel);
  if (!zona) return;
  const [x0, y0, x1, y1] = zona.caja;
  dx = Math.max(-x0, Math.min(estado.hoja.ancho - x1, dx));
  dy = Math.max(-y0, Math.min(estado.hoja.alto - y1, dy));
  if (!dx && !dy) return;
  // Las pulsaciones seguidas cuentan como un solo paso del historial
  if (ultimoEmpujon.n !== zona.n || Date.now() - ultimoEmpujon.t > 600) guardarPaso();
  ultimoEmpujon = { n: zona.n, t: Date.now() };
  zona.caja = [x0 + dx, y0 + dy, x1 + dx, y1 + dy];
  render();
  clearTimeout(temporizador);
  temporizador = setTimeout(actualizar, 300);
}

/* ---------- plantillas ---------- */

async function guardarPlantilla() {
  const dialogo = $("dlg-guardar");
  $("nombre-plantilla").value = estado.plantilla ?? "";
  dialogo.returnValue = "no";
  dialogo.showModal();
  await new Promise((r) => dialogo.addEventListener("close", r, { once: true }));
  if (dialogo.returnValue !== "si") return;
  const nombre = $("nombre-plantilla").value.trim();
  const enviar = (sobrescribir) => pedir("plantillas", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: estado.hoja.id, nombre, zonas: paraEnviar(), sobrescribir }),
  });
  try {
    try {
      await enviar(false);
    } catch (error) {
      if (error.codigo !== 409) throw error;
      const reemplazar = await confirmar("¿Reemplazar la plantilla?",
        `Ya existe una plantilla llamada "${nombre}".`, "Reemplazar", "Cancelar");
      if (!reemplazar) return;
      await enviar(true);
    }
    estado.plantilla = nombre;
    marcarGuardado();
    listarInicio();
    decir(`Plantilla "${nombre}" guardada. La encontrarás en la pantalla inicial.`);
  } catch (error) {
    avisar(error.message);
  }
}

/* ---------- lectura de escaneos ---------- */

function irAEscanear() {
  const falta = pendiente();
  if (falta) { avisar(falta); return; }
  $("aviso").hidden = true;
  estado.etapa = "escanear";
  estado.sel = null;
  const firma = estado.hoja.id + JSON.stringify(paraEnviar());
  if (estado.archivos.length && firma !== estado.firmaLeida) {
    decir("Cambiaste las zonas: se vuelven a leer las hojas.");
    estado.lecturas = [];
    leer(estado.archivos.splice(0));
  } else {
    decir(estado.lecturas.length ? "Resultados de las hojas leídas." : "Sube las hojas llenas.");
  }
  render();
}

function volverAZonas() {
  estado.etapa = "zonas";
  render();
  decir("De vuelta en las zonas.");
}

async function leer(lista) {
  if (estado.ocupado) return;
  const problemas = lista.map(archivoValido).filter(Boolean);
  const archivos = lista.filter((a) => !archivoValido(a));
  if (problemas.length) avisar(problemas.join(" "));
  if (!archivos.length) return;

  const zonas = paraEnviar();
  const id = estado.hoja.id;
  const primera = estado.lecturas.length;
  const inicio = Date.now();
  estado.firmaLeida = id + JSON.stringify(zonas);

  const pasos = [["subiendo", "Enviando el archivo"], ["abriendo", "Abriendo la página"],
                 ["alineando", "Ubicando la hoja sobre la base"]];
  if (zonas.some((z) => z.tipo === "respuestas")) pasos.push(["respuestas", "Leyendo las respuestas"]);
  if (zonas.some((z) => z.tipo === "digitos")) pasos.push(["codigo", "Leyendo el código"]);
  progreso.abrir("Leyendo tus hojas", pasos, { detener: true });

  const resumir = () => {
    const nuevas = estado.lecturas.slice(primera);
    const revisar = nuevas.filter((l) => l.estado !== "ok").length;
    $("progreso-resumen").textContent =
      `${plural(nuevas.length, "hoja lista", "hojas listas")} · ${revisar} por revisar · ` +
      `${Math.round((Date.now() - inicio) / 1000)} s`;
  };

  try {
    for (const [i, archivo] of archivos.entries()) {
      if (estado.detener) break;
      const rotulo = archivos.length > 1 ? `Archivo ${i + 1} de ${archivos.length}: ` : "";
      $("progreso-archivo").textContent = `${rotulo}${archivo.name}`;
      Object.assign($("barra-progreso"), { max: archivos.length, value: i });
      progreso.paso("subiendo");
      resumir();
      const antes = estado.lecturas.length;
      try {
        await leerArchivo(archivo, id, zonas, { i, rotulo, resumir });
      } catch (error) {
        estado.lecturas.push({ archivo: archivo.name, pagina: 1, estado: "error", motivo: error.message });
      }
      if (estado.lecturas.length > antes) estado.archivos.push(archivo);
    }
    if (!estado.detener && !estado.lecturas.slice(primera).some((l) => l.estado === "error")) {
      Object.assign($("barra-progreso"), { max: 1, value: 1 });
      resumir();
      await progreso.terminar("Lectura terminada");
    }
  } finally {
    progreso.cerrar();
  }
  if (estado.lecturas.length > primera) estado.activa = primera;
  const revisar = estado.lecturas.filter((l) => l.estado !== "ok").length;
  decir((estado.detener ? "Lectura detenida. " : "") +
    `${plural(estado.lecturas.length, "hoja leída", "hojas leídas")}. ` +
    (revisar ? `${revisar} por revisar.` : "Sin observaciones."));
  render();
  // La primera hoja nueva queda elegida y a la vista
  mostrarElegida();
}

// Envía un archivo y sigue su avance hasta que el programa termina de leerlo
async function leerArchivo(archivo, id, zonas, { i, rotulo, resumir }) {
  const formulario = new FormData();
  formulario.append("id", id);
  formulario.append("zonas", JSON.stringify(zonas));
  formulario.append("archivo", archivo);
  const { trabajo } = await pedir("leer", { method: "POST", body: formulario });
  estado.trabajo = trabajo;

  let desde = 0;
  let cancelado = false;
  try {
    for (;;) {
      if (estado.detener && !cancelado) {
        await pedir(`leer/${trabajo}`, { method: "DELETE" });
        cancelado = true;
      }
      const a = await pedir(`leer/${trabajo}?desde=${desde}`);
      const varias = a.total > 1;
      estado.lecturas.push(...a.paginas.map((p) => ({ ...p, archivo: archivo.name, varias })));
      desde += a.paginas.length;
      $("progreso-archivo").textContent = `${rotulo}${archivo.name}` +
        (varias ? ` · página ${a.pagina} de ${a.total}` : "");
      $("barra-progreso").value = i + (a.total ? desde / a.total : 0);
      resumir();
      if (a.estado === "error") throw new Error(a.error);
      if (a.estado !== "procesando") {
        if (a.recortado) avisar(`"${archivo.name}": solo se leyeron las primeras ${a.maximo} páginas.`);
        return;
      }
      progreso.paso(a.paso, a.detalle);
      await esperar(150);
    }
  } finally {
    estado.trabajo = null;
  }
}

async function limpiar() {
  const seguir = await confirmar("¿Quitar los resultados?",
    "Podrás volver a subir las hojas. Descarga antes el CSV si lo necesitas.", "Quitar", "Conservar");
  if (!seguir) return;
  Object.assign(estado, { archivos: [], lecturas: [], activa: 0, firmaLeida: "" });
  render();
  decir("Resultados eliminados.");
}

function descargarCsv() {
  const numeros = [...new Set(estado.lecturas.flatMap((l) => Object.keys(l.respuestas ?? {})))]
    .map(Number).sort((a, b) => a - b);
  // El apóstrofo impide que Excel interprete un nombre de archivo como fórmula
  const celda = (v) => {
    let texto = String(v ?? "");
    if (/^[=+\-@]/.test(texto)) texto = `'${texto}`;
    return `"${texto.replaceAll('"', '""')}"`;
  };
  const filas = [["archivo", "pagina", "estado", "observacion", "codigo", ...numeros]];
  for (const l of estado.lecturas) {
    filas.push([l.archivo, l.pagina, NOMBRES[l.estado], l.motivo, l.codigo, ...numeros.map((n) => {
      const d = l.detalle?.[n];
      return d && d !== "en_blanco" ? d.toUpperCase() : l.respuestas?.[n];
    })]);
  }
  const texto = "﻿" + filas.map((f) => f.map(celda).join(",")).join("\r\n");
  const enlace = document.createElement("a");
  enlace.href = URL.createObjectURL(new Blob([texto], { type: "text/csv;charset=utf-8" }));
  enlace.download = "resultados.csv";
  enlace.click();
  URL.revokeObjectURL(enlace.href);
  decir("Se descargó resultados.csv.");
}

const mostrarElegida = () => $("lista-lecturas").querySelector(".sel")?.scrollIntoView({ block: "nearest" });

function elegirLectura(i) {
  const lista = $("lista-lecturas");
  const conFoco = lista.contains(document.activeElement);
  estado.activa = Math.max(0, Math.min(estado.lecturas.length - 1, i));
  render();
  mostrarElegida();
  if (conFoco) lista.querySelector(".sel .lectura")?.focus();
}

/* ---------- dibujo con el ratón ---------- */

function punto(evento) {
  const marco = capa.getBoundingClientRect();
  const limitar = (v, max) => Math.round(Math.max(0, Math.min(max, v)));
  return [
    limitar((evento.clientX - marco.left) / estado.zoom, estado.hoja.ancho),
    limitar((evento.clientY - marco.top) / estado.zoom, estado.hoja.alto),
  ];
}

function zonaEn([x, y]) {
  const dentro = estado.zonas.filter(({ caja: [a, b, c, d] }) => x >= a && x <= c && y >= b && y <= d);
  const area = ({ caja: [a, b, c, d] }) => (c - a) * (d - b);
  return dentro.find((z) => z.n === estado.sel) || dentro.sort((p, q) => area(p) - area(q))[0];
}

capa.addEventListener("pointerdown", (evento) => {
  if (evento.button !== 0 || estado.etapa !== "zonas") return;
  evento.preventDefault();
  document.activeElement?.blur();
  const inicio = punto(evento);
  const asa = evento.target.dataset.asa;
  const zona = asa ? buscar(estado.sel) : zonaEn(inicio);
  const modo = asa ? "tamano" : zona ? "mover" : "nueva";
  estado.sel = zona ? zona.n : null;
  estado.arrastre = {
    modo, asa, inicio,
    n: zona ? zona.n : estado.siguiente,
    original: zona ? [...zona.caja] : null,
    caja: zona ? [...zona.caja] : [...inicio, ...inicio],
  };
  capa.setPointerCapture(evento.pointerId);
  render();
});

capa.addEventListener("pointermove", (evento) => {
  if (!estado.hoja) return;
  const p = punto(evento);
  $("posicion").textContent = `x ${p[0]} · y ${p[1]}`;
  if (estado.etapa !== "zonas") { capa.style.cursor = "default"; return; }
  const a = estado.arrastre;
  if (!a) {
    const asa = evento.target.dataset.asa;
    capa.style.cursor = asa ? `${asa}-resize` : zonaEn(p) ? "move" : "crosshair";
    return;
  }
  const dx = p[0] - a.inicio[0];
  const dy = p[1] - a.inicio[1];
  if (a.modo === "nueva") {
    a.caja = [Math.min(a.inicio[0], p[0]), Math.min(a.inicio[1], p[1]),
              Math.max(a.inicio[0], p[0]), Math.max(a.inicio[1], p[1])];
  } else if (a.modo === "mover") {
    const [x0, y0, x1, y1] = a.original;
    const mx = Math.max(-x0, Math.min(estado.hoja.ancho - x1, dx));
    const my = Math.max(-y0, Math.min(estado.hoja.alto - y1, dy));
    a.caja = [x0 + mx, y0 + my, x1 + mx, y1 + my];
  } else {
    let [x0, y0, x1, y1] = a.original;
    if (a.asa.includes("w")) x0 = p[0];
    if (a.asa.includes("e")) x1 = p[0];
    if (a.asa.includes("n")) y0 = p[1];
    if (a.asa.includes("s")) y1 = p[1];
    a.caja = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
  }
  decir(`Zona ${a.n}: ${a.caja[2] - a.caja[0]} × ${a.caja[3] - a.caja[1]} px. Esc para cancelar.`);
  renderZonas();
  renderResultados();
});

capa.addEventListener("pointerup", () => {
  const a = estado.arrastre;
  if (!a) return;
  estado.arrastre = null;
  const [x0, y0, x1, y1] = a.caja;
  const pequena = x1 - x0 < LADO_MINIMO || y1 - y0 < LADO_MINIMO;
  const igual = a.original && a.original.join() === a.caja.join();
  if (pequena) {
    render();
    if (a.modo !== "nueva" || x1 - x0 > 3 || y1 - y0 > 3) {
      decir("La zona era demasiado pequeña y no se guardó.");
    }
  } else if (igual) {
    render();
    decir(`Zona ${a.n} seleccionada.`);
  } else {
    guardarPaso();
    if (a.modo === "nueva") {
      estado.zonas.push({ n: a.n, caja: a.caja });
      estado.siguiente += 1;
    } else {
      buscar(a.n).caja = a.caja;
    }
    estado.sel = a.n;
    actualizar();
  }
});

function cancelarArrastre() {
  estado.arrastre = null;
  render();
  decir("Dibujo cancelado.");
}

capa.addEventListener("pointercancel", cancelarArrastre);
capa.addEventListener("pointerleave", () => { $("posicion").textContent = ""; });

/* ---------- zoom ---------- */

const limitarZoom = (zoom) => Math.max(0.2, Math.min(5, zoom));

// Cambia el tamaño sin mover el punto que está bajo el ancla (o en el centro)
function anclar(contenedor, lienzo, ancla, anterior, nuevo, redimensionar) {
  const marco = contenedor.getBoundingClientRect();
  const a = ancla || [marco.left + marco.width / 2, marco.top + marco.height / 2];
  const antes = lienzo.getBoundingClientRect();
  const x = (a[0] - antes.left) / anterior;
  const y = (a[1] - antes.top) / anterior;
  redimensionar();
  const despues = lienzo.getBoundingClientRect();
  contenedor.scrollLeft += despues.left + x * nuevo - a[0];
  contenedor.scrollTop += despues.top + y * nuevo - a[1];
}

function aplicarZoom(zoom, ancla) {
  if (!estado.hoja) return;
  zoom = limitarZoom(zoom);
  anclar(visor, capa, ancla, estado.zoom, zoom, () => {
    estado.zoom = zoom;
    $("imagen").style.width = `${estado.hoja.ancho * zoom}px`;
    $("imagen").style.height = `${estado.hoja.alto * zoom}px`;
    $("zoom").textContent = `${Math.round(zoom * 100)} %`;
  });
  renderZonas();
}

function acercar(factor, ancla) {
  estado.ajustado = false;
  aplicarZoom(estado.zoom * factor, ancla);
}

function ajustar() {
  if (!estado.hoja || !visor.clientWidth) return;
  estado.ajustado = true;
  aplicarZoom(Math.min((visor.clientWidth - 40) / estado.hoja.ancho,
                       (visor.clientHeight - 40) / estado.hoja.alto));
}

visor.addEventListener("wheel", (evento) => {
  if (!evento.ctrlKey || $("lienzo").hidden) return;
  evento.preventDefault();
  acercar(evento.deltaY < 0 ? 1.15 : 1 / 1.15, [evento.clientX, evento.clientY]);
}, { passive: false });

new ResizeObserver(() => { if (estado.ajustado && estado.etapa !== "inicio") ajustar(); }).observe(visor);

/* ---------- pintado ---------- */

function renderZonas() {
  if (estado.etapa !== "zonas") { $("zonas").innerHTML = ""; return; }
  const a = estado.arrastre;
  const lista = estado.zonas.map((z) => (a && z.n === a.n ? { n: z.n, caja: a.caja } : z));
  if (a && a.modo === "nueva") lista.push({ n: a.n, caja: a.caja });
  const lado = 10 / estado.zoom;
  const letra = 14 / estado.zoom;

  $("zonas").innerHTML = lista.map((z) => {
    const [x0, y0, x1, y1] = z.caja;
    const sel = z.n === (a ? a.n : estado.sel);
    const cargando = !a && cache.get(clave(z))?.fase === "cargando";
    let html = `<rect class="zona${sel ? " sel" : ""}${cargando ? " cargando" : ""}" x="${x0}" y="${y0}"
      width="${x1 - x0}" height="${y1 - y0}" vector-effect="non-scaling-stroke"/>
      <text class="etiqueta" x="${x0}" y="${Math.max(letra, y0 - 4 / estado.zoom)}"
      font-size="${letra}" stroke-width="${4 / estado.zoom}">Zona ${z.n}</text>`;
    if (sel && (!a || a.modo !== "nueva")) {
      const xm = (x0 + x1) / 2;
      const ym = (y0 + y1) / 2;
      const asas = { nw: [x0, y0], n: [xm, y0], ne: [x1, y0], e: [x1, ym],
                     se: [x1, y1], s: [xm, y1], sw: [x0, y1], w: [x0, ym] };
      html += Object.entries(asas).map(([nombre, [x, y]]) =>
        `<rect class="asa" data-asa="${nombre}" x="${x - lado / 2}" y="${y - lado / 2}"
         width="${lado}" height="${lado}" style="cursor:${nombre}-resize" vector-effect="non-scaling-stroke"/>`).join("");
    }
    return html;
  }).join("");
}

let pintado = "";

function circulo(clase, x, y, r) {
  return `<circle class="${clase}" cx="${x}" cy="${y}" r="${r}" vector-effect="non-scaling-stroke"/>`;
}

function renderResultados() {
  const a = estado.arrastre;
  const visibles = estado.zonas
    .filter((z) => !(a && z.n === a.n && a.caja.join() !== z.caja.join()))
    .map((z) => [clave(z), cache.get(clave(z))])
    .filter(([, r]) => r?.fase === "listo" && !r.datos.vacia);
  const firma = visibles.map(([k]) => k).join("|");
  if (firma === pintado) return;
  pintado = firma;
  $("resultados").innerHTML = visibles.map(([, { datos }]) =>
    datos.circulos.map(([x, y]) => circulo("circulo", x, y, datos.radio)).join("") +
    datos.ignorados.map(([x, y]) => circulo("ignorado", x, y, datos.radio)).join("") +
    datos.grilla.map(([x, y]) => circulo("punto", x, y, Math.max(2, datos.radio / 3))).join("")).join("");
}

function campo(etiqueta, control, nombre) {
  const marco = elemento("label", "campo");
  control.dataset.campo = nombre;
  marco.append(elemento("span", "", etiqueta), control);
  return marco;
}

function formulario(c) {
  const { zona } = c;
  const tipo = elemento("select");
  for (const [valor, texto] of [["respuestas", "Respuestas"], ["digitos", "Código numérico"]]) {
    tipo.append(new Option(texto, valor, false, c.tipo === valor));
  }
  tipo.addEventListener("change", () => cambiarZona(zona.n, "tipo", tipo.value));
  const partes = [campo("Contiene", tipo, `tipo-${zona.n}`)];

  if (c.tipo === "respuestas") {
    const primera = elemento("input");
    Object.assign(primera, { type: "number", min: 1, value: c.primera });
    primera.addEventListener("change", () =>
      cambiarZona(zona.n, "primera", primera.value === "" ? undefined : Number(primera.value)));
    const opciones = elemento("input");
    opciones.value = c.opciones.join(", ");
    opciones.addEventListener("change", () => {
      const lista = opciones.value.split(/[,\s]+/).filter(Boolean);
      cambiarZona(zona.n, "opciones", lista.length ? lista : undefined);
    });
    partes.push(campo("Primera pregunta", primera, `primera-${zona.n}`),
                campo("Opciones", opciones, `opciones-${zona.n}`));
    if (!c.error) partes.push(elemento("p", "detalle", `Preguntas ${c.primera} a ${c.ultima}, de arriba abajo en cada bloque.`));
  } else if (!c.error) {
    partes.push(elemento("p", "detalle",
      `Código de ${plural(c.digitos, "dígito", "dígitos")}: una columna por dígito, del 0 (arriba) al ${c.filas - 1}.`));
  }
  if (c.error) partes.push(elemento("p", "mal", `✕ ${c.error}`));
  return partes;
}

function contenido(c) {
  const r = cache.get(clave(c.zona));
  if (!r || r.fase === "cargando") {
    const p = elemento("p", "detalle", " Buscando burbujas…");
    p.prepend(elemento("span", "giro"));
    return [p];
  }
  if (r.fase === "error") {
    return [elemento("p", "mal", `✕ ${r.mensaje}`),
            boton("Reintentar", () => { cache.delete(clave(c.zona)); actualizar(); })];
  }
  const d = r.datos;
  if (d.vacia) {
    return [elemento("p", "mal",
      "✕ No se encontraron burbujas. Haz la zona más grande e incluye los círculos completos.")];
  }
  const columnas = [...new Set(d.columnas)];
  const partes = [
    elemento("p", "dato", `${plural(d.columnas.length, "bloque", "bloques")} · ` +
      `${plural(d.filas, "fila", "filas")} · ${columnas.join(" o ")} ` +
      `${columnas.length === 1 && columnas[0] === 1 ? "columna" : "columnas"}`),
    elemento("p", "detalle", `${plural(d.circulos.length, "burbuja", "burbujas")} · ` +
      `diámetro ${Math.round(d.radio * 2)} px · inclinación ${d.angulo.toLocaleString("es")}°`),
  ];
  const problemas = [];
  if (d.circulos.length < 6) {
    problemas.push("Hay muy pocas burbujas. Amplía la zona para incluir más filas.");
  }
  if (d.sin_circulo) {
    problemas.push(`${plural(d.sin_circulo, "posición no tiene", "posiciones no tienen")} una burbuja. ` +
      "Revisa que la zona no corte burbujas ni mezcle grupos distintos.");
  }
  if (problemas.length) {
    partes.push(...problemas.map((t) => elemento("p", "atencion", `⚠ ${t}`)));
  } else {
    partes.push(elemento("p", "bien", "✓ Cuadrícula completa. Compárala con tu hoja."));
  }
  if (d.ignorados.length) {
    partes.push(elemento("p", "detalle",
      `${plural(d.ignorados.length, "círculo ignorado", "círculos ignorados")} fuera de la cuadrícula.`));
  }
  return [...partes, ...formulario(c)];
}

function renderPanelZonas() {
  const lista = $("lista-zonas");
  const foco = document.activeElement?.dataset?.campo;
  $("titulo-zonas").textContent = estado.zonas.length ? `Zonas (${estado.zonas.length})` : "Zonas";
  if (!estado.zonas.length) {
    lista.replaceChildren(elemento("p", "detalle",
      "Arrastra el ratón sobre un grupo de burbujas para crear la primera zona. " +
      "Crea una por cada grupo: respuestas, código, etc."));
  } else {
    lista.replaceChildren(...configuraciones().map((c) => {
      const { zona } = c;
      const tarjeta = elemento("article", `tarjeta${zona.n === estado.sel ? " sel" : ""}`);
      tarjeta.tabIndex = 0;
      const cabecera = elemento("div", "cabecera");
      cabecera.append(elemento("strong", "", `Zona ${zona.n}`), boton("Eliminar", () => eliminar(zona.n)));
      tarjeta.append(cabecera, ...contenido(c));
      tarjeta.addEventListener("click", (e) => {
        if (e.target.closest("input, select, label, button") || estado.sel === zona.n) return;
        estado.sel = zona.n;
        render();
      });
      tarjeta.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" || e.target !== tarjeta) return;
        estado.sel = zona.n;
        render();
        lista.querySelector(".tarjeta.sel")?.focus();
      });
      return tarjeta;
    }));
  }
  if (foco) lista.querySelector(`[data-campo="${foco}"]`)?.focus();
  const falta = pendiente();
  $("btn-escanear").disabled = Boolean(falta);
  $("btn-guardar").disabled = Boolean(falta);
  $("falta").textContent = falta;
}

const nombreLectura = (l) => (l.varias ? `${l.archivo} · pág. ${l.pagina}` : l.archivo);

function resumen(l) {
  if (!l.respuestas) return l.motivo;
  const valores = Object.keys(l.respuestas);
  const cuenta = (tipo) => Object.values(l.detalle).filter((d) => d === tipo).length;
  const partes = [`${valores.filter((n) => l.respuestas[n] !== null).length} de ${valores.length} leídas`];
  for (const [tipo, texto] of [["en_blanco", "en blanco"], ["multiple", "múltiples"], ["dudosa", "dudosas"]]) {
    if (cuenta(tipo)) partes.push(`${cuenta(tipo)} ${texto}`);
  }
  return partes.join(" · ");
}

const porRevisar = (l) => Object.keys(l.respuestas)
  .filter((n) => ["multiple", "dudosa"].includes(l.detalle[n]));

function insignia(l) {
  const [clase, icono] = ASPECTO[l.estado] ?? ["mal", "✕"];
  return elemento("span", clase, `${icono} ${NOMBRES[l.estado]}`);
}

function botonOjo(texto, i, clase) {
  const nodo = boton(texto, () => verHojaLeida(i), clase);
  nodo.insertAdjacentHTML("afterbegin", ICONO_OJO);
  return nodo;
}

function filaHoja(l, i) {
  const fila = elemento("div", `fila${i === estado.activa ? " sel" : ""}`);
  const elegir = boton("", () => elegirLectura(i), "lectura");
  if (i === estado.activa) elegir.setAttribute("aria-current", "true");
  elegir.append(elemento("strong", "", nombreLectura(l)), insignia(l),
                elemento("span", "detalle", resumen(l)));
  fila.append(elegir);
  if (l.imagen) {
    const ver = botonOjo("", i, "ojo");
    ver.title = "Ver la imagen";
    ver.setAttribute("aria-label", `Ver la imagen de ${nombreLectura(l)}`);
    fila.append(ver);
  }
  return fila;
}

function detalleLectura(l) {
  const i = estado.activa;
  const cabecera = elemento("div", "cabecera-hoja");
  const rotulo = elemento("div", "rotulo");
  const linea = elemento("p");
  linea.append(insignia(l));
  if (l.respuestas) linea.append(elemento("span", "detalle", resumen(l)));
  rotulo.append(elemento("h2", "", nombreLectura(l)), linea);
  cabecera.append(rotulo);
  if (l.codigo) cabecera.append(elemento("p", "codigo", `Código: ${l.codigo}`));
  if (l.imagen) cabecera.append(botonOjo("Ver hoja", i, "principal con-icono"));

  if (!l.respuestas) {
    return [cabecera, elemento("p", "mal", `✕ ${l.motivo}`), elemento("p", "",
      "Comprueba que sea el mismo formato que la hoja base, que se vea completa y que esté " +
      "bien enfocada. Luego súbela otra vez.")];
  }

  const partes = [cabecera];
  if (l.motivo) partes.push(elemento("p", "atencion", `⚠ ${l.motivo}`));
  if (l.codigo?.includes("?")) {
    partes.push(elemento("p", "atencion", "⚠ «?» en el código indica un dígito sin una marca clara."));
  }

  const todas = Object.keys(l.respuestas);
  if (!todas.length) return partes;
  const dudas = porRevisar(l);
  const filtros = elemento("div", "filtros");
  for (const [valor, texto] of [[false, `Todas (${todas.length})`],
                                [true, `Solo por revisar (${dudas.length})`]]) {
    const opcion = boton(texto, () => {
      estado.soloRevisar = valor;
      render();
      $("detalle-lectura").querySelector('[aria-pressed="true"]')?.focus();
    });
    opcion.setAttribute("aria-pressed", estado.soloRevisar === valor);
    filtros.append(opcion);
  }
  filtros.append(elemento("span", "detalle", "Pulsa una respuesta para verla en la hoja."));
  partes.push(filtros);

  const numeros = estado.soloRevisar ? dudas : todas;
  if (!numeros.length) {
    return [...partes, elemento("p", "bien", "✓ Ninguna respuesta múltiple ni dudosa en esta hoja.")];
  }
  const rejilla = elemento("ol", "respuestas");
  for (const n of numeros) {
    const d = l.detalle[n];
    const celda = boton("", () => verHojaLeida(i, n), `respuesta ${d ?? ""}`);
    celda.dataset.pregunta = n;
    celda.title = `Pregunta ${n}: ${d ? AVISOS[d] : l.respuestas[n]}. Ver en la hoja`;
    celda.setAttribute("aria-label", celda.title);
    celda.append(elemento("span", "", n), elemento("strong", "", d ? SIMBOLOS[d] : l.respuestas[n]));
    const punto = elemento("li");
    punto.append(celda);
    rejilla.append(punto);
  }
  return [...partes, rejilla];
}

function renderLecturas() {
  const n = estado.lecturas.length;
  $("titulo-lecturas").textContent = `Hojas leídas (${n})`;
  $("lista-lecturas").replaceChildren(...estado.lecturas.map(filaHoja));
  $("detalle-lectura").replaceChildren(...detalleLectura(estado.lecturas[estado.activa]));
}

function render() {
  const { etapa } = estado;
  const hayLecturas = etapa === "escanear" && estado.lecturas.length > 0;
  const verHoja = etapa === "zonas";
  $("visor").hidden = hayLecturas;
  $("vista-lecturas").hidden = !hayLecturas;
  $("inicio").hidden = etapa !== "inicio";
  $("pedir-escaneos").hidden = !(etapa === "escanear" && !hayLecturas);
  const estabaOculta = $("lienzo").hidden;
  $("lienzo").hidden = !verHoja;
  $("panel").hidden = !verHoja;
  $("btn-volver").hidden = !estado.hoja;
  if (!verHoja) $("posicion").textContent = "";
  document.body.dataset.etapa = etapa;

  $("btn-deshacer").disabled = !estado.pasado.length;
  $("btn-rehacer").disabled = !estado.futuro.length;
  $("btn-eliminar").disabled = !buscar(estado.sel);
  $("btn-borrar").disabled = !estado.zonas.length;
  $("btn-csv").disabled = !estado.lecturas.some((l) => l.respuestas);
  $("btn-limpiar").disabled = !estado.lecturas.length;
  for (const id of ["btn-menos", "btn-mas", "btn-ajustar"]) $(id).disabled = !verHoja;

  const actual = etapa === "inicio" ? 0 : etapa === "zonas" ? 1 : estado.lecturas.length ? 3 : 2;
  [...$("pasos").children].forEach((li, i) => {
    li.className = i < actual ? "hecho" : i === actual ? "actual" : "";
    li.toggleAttribute("aria-current", i === actual);
  });

  const analizando = etapa === "zonas"
    ? estado.zonas.filter((z) => cache.get(clave(z))?.fase === "cargando") : [];
  $("aviso-zona").hidden = !analizando.length;
  if (analizando.length) {
    $("aviso-zona").lastElementChild.textContent =
      `Buscando burbujas en ${analizando.map((z) => `la zona ${z.n}`).join(" y ")}…`;
  }

  if (hayLecturas) renderLecturas();
  if (!verHoja) return;
  if (estabaOculta && estado.ajustado) ajustar();
  renderZonas();
  renderResultados();
  renderPanelZonas();
}

/* ---------- imagen de una hoja leída ---------- */

const marcoHoja = $("hoja-marco");
const hojaVista = { zoom: 1, ajustado: true, pregunta: null };

function verHojaLeida(i, pregunta = null) {
  if (!estado.lecturas[i]?.imagen) return;
  estado.activa = i;
  Object.assign(hojaVista, { pregunta, ajustado: true });
  $("dlg-hoja").showModal();
  pintarHoja();
  if (pregunta === null) ajustarHoja();
  else enfocarPregunta();
}

// Hoja con imagen más cercana hacia un lado (-1 o 1)
function hojaVecina(paso) {
  for (let i = estado.activa + paso; i >= 0 && i < estado.lecturas.length; i += paso) {
    if (estado.lecturas[i].imagen) return i;
  }
  return null;
}

function pasarHoja(paso) {
  const i = hojaVecina(paso);
  if (i === null) return;
  // Se conservan el zoom y la posición para comparar la misma parte de cada hoja
  estado.activa = i;
  pintarHoja();
}

function pintarHoja() {
  const l = estado.lecturas[estado.activa];
  const { ancho, alto } = estado.hoja;
  const { pregunta } = hojaVista;
  const clases = { ok: "circulo", multiple: "ignorado", dudosa: "duda" };
  const caja = l.cajas?.[pregunta];
  const dibujo = $("hoja-svg");
  dibujo.setAttribute("viewBox", `0 0 ${ancho} ${alto}`);
  let html = `<image href="alineada/${l.imagen}.jpg" width="${ancho}" height="${alto}"/>`;
  if (caja) {
    const [x0, y0, x1, y1] = caja;
    html += `<rect class="elegida" x="${x0 - 4}" y="${y0 - 3}" width="${x1 - x0 + 8}"
      height="${y1 - y0 + 6}" rx="4" vector-effect="non-scaling-stroke"/>`;
  }
  html += (l.marcas ?? []).map(([x, y, r, tipo]) => circulo(clases[tipo], x, y, r + 1)).join("");
  dibujo.innerHTML = html;
  dibujo.querySelector("image").addEventListener("error", () => {
    $("subtitulo-hoja").textContent = "No se pudo mostrar la imagen. Vuelve a leer la hoja.";
  });

  const conImagen = estado.lecturas.filter((x) => x.imagen);
  const partes = [`Hoja ${conImagen.indexOf(l) + 1} de ${conImagen.length}`];
  if (l.codigo) partes.push(`Código ${l.codigo}`);
  if (caja) {
    const d = l.detalle[pregunta];
    partes.push(`Pregunta ${pregunta}: ${d ? AVISOS[d] : l.respuestas[pregunta]}`);
  }
  $("titulo-hoja").textContent = nombreLectura(l);
  $("subtitulo-hoja").textContent = partes.join(" · ");
  $("hoja-anterior").disabled = hojaVecina(-1) === null;
  $("hoja-siguiente").disabled = hojaVecina(1) === null;
}

function zoomHoja(zoom, ancla) {
  zoom = limitarZoom(zoom);
  const dibujo = $("hoja-svg");
  anclar(marcoHoja, dibujo, ancla, hojaVista.zoom, zoom, () => {
    hojaVista.zoom = zoom;
    dibujo.setAttribute("width", estado.hoja.ancho * zoom);
    dibujo.setAttribute("height", estado.hoja.alto * zoom);
    $("hoja-zoom").textContent = `${Math.round(zoom * 100)} %`;
  });
}

const zoomCompleto = () => Math.min((marcoHoja.clientWidth - 24) / estado.hoja.ancho,
                                    (marcoHoja.clientHeight - 24) / estado.hoja.alto);

function ajustarHoja() {
  hojaVista.ajustado = true;
  zoomHoja(zoomCompleto());
}

function acercarHoja(factor, ancla) {
  hojaVista.ajustado = false;
  zoomHoja(hojaVista.zoom * factor, ancla);
}

// Acerca la imagen a la pregunta elegida y la centra
function enfocarPregunta() {
  const caja = estado.lecturas[estado.activa].cajas?.[hojaVista.pregunta];
  if (!caja) { ajustarHoja(); return; }
  const [x0, y0, x1, y1] = caja;
  hojaVista.ajustado = false;
  zoomHoja(Math.min(2.5, Math.max(zoomCompleto(), marcoHoja.clientWidth * 0.3 / (x1 - x0))));
  const marco = marcoHoja.getBoundingClientRect();
  const dibujo = $("hoja-svg").getBoundingClientRect();
  marcoHoja.scrollLeft += dibujo.left + ((x0 + x1) / 2) * hojaVista.zoom - (marco.left + marco.width / 2);
  marcoHoja.scrollTop += dibujo.top + ((y0 + y1) / 2) * hojaVista.zoom - (marco.top + marco.height / 2);
}

function teclasHoja(e) {
  if (e.ctrlKey || e.metaKey) return;
  const accion = {
    ArrowLeft: () => pasarHoja(-1), ArrowRight: () => pasarHoja(1),
    "+": () => acercarHoja(1.25), "=": () => acercarHoja(1.25),
    "-": () => acercarHoja(1 / 1.25), 0: ajustarHoja,
  }[e.key];
  if (accion) { e.preventDefault(); accion(); }
}

$("dlg-hoja").addEventListener("close", () => {
  const { pregunta } = hojaVista;
  render();
  mostrarElegida();
  // El foco vuelve a la respuesta consultada o a la hoja elegida
  const celda = pregunta !== null && $("detalle-lectura").querySelector(`[data-pregunta="${pregunta}"]`);
  (celda || $("lista-lecturas").querySelector(".sel .lectura"))?.focus();
});

marcoHoja.addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;
  e.preventDefault();
  acercarHoja(e.deltaY < 0 ? 1.15 : 1 / 1.15, [e.clientX, e.clientY]);
}, { passive: false });

// Arrastrar la imagen para moverla
let agarre = null;
marcoHoja.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || e.pointerType !== "mouse" || !$("hoja-svg").contains(e.target)) return;
  e.preventDefault();
  agarre = [e.clientX + marcoHoja.scrollLeft, e.clientY + marcoHoja.scrollTop];
  marcoHoja.setPointerCapture(e.pointerId);
});
marcoHoja.addEventListener("pointermove", (e) => {
  if (!agarre) return;
  marcoHoja.scrollLeft = agarre[0] - e.clientX;
  marcoHoja.scrollTop = agarre[1] - e.clientY;
});
for (const tipo of ["pointerup", "pointercancel"]) {
  marcoHoja.addEventListener(tipo, () => { agarre = null; });
}

new ResizeObserver(() => { if ($("dlg-hoja").open && hojaVista.ajustado) ajustarHoja(); }).observe(marcoHoja);

/* ---------- eventos ---------- */

function listarInicio() {
  pedir("ejemplos").then(({ ejemplos, plantillas }) => {
    $("lista-ejemplos").replaceChildren(...ejemplos.map((n) => boton(n, () => cargar("ejemplo", n))));
    $("lista-plantillas").replaceChildren(...plantillas.map((n) => boton(n, () => cargar("plantilla", n))));
    $("ejemplos").hidden = !ejemplos.length;
    $("guardadas").hidden = !plantillas.length;
  }).catch((error) => avisar(error.message));
}

function selector(entrada, alElegir) {
  $(entrada).addEventListener("change", (e) => {
    if (e.target.files.length) alElegir([...e.target.files]);
    e.target.value = "";
  });
}

selector("archivo", ([primero]) => cargar("archivo", primero));
selector("escaneos", leer);

const acciones = {
  "btn-elegir": () => $("archivo").click(),
  "btn-escaneos": () => $("escaneos").click(),
  "btn-agregar": () => $("escaneos").click(),
  "btn-otra": () => { estado.etapa = "inicio"; render(); decir("Elige otra hoja base o vuelve a la actual."); },
  "btn-volver": () => { estado.etapa = "zonas"; render(); ajustar(); },
  "btn-zonas": volverAZonas,
  "btn-escanear": irAEscanear,
  "btn-guardar": guardarPlantilla,
  "btn-detener": () => {
    estado.detener = true;
    $("btn-detener").disabled = true;
    $("btn-detener").textContent = "Deteniendo…";
  },
  "btn-csv": descargarCsv,
  "btn-limpiar": limpiar,
  "btn-deshacer": deshacer,
  "btn-rehacer": rehacer,
  "btn-eliminar": () => eliminar(estado.sel),
  "btn-borrar": borrarTodas,
  "btn-menos": () => acercar(1 / 1.25),
  "btn-mas": () => acercar(1.25),
  "btn-ajustar": ajustar,
  "btn-ayuda": () => $("dlg-ayuda").showModal(),
  "aviso-cerrar": () => { $("aviso").hidden = true; },
  "hoja-anterior": () => pasarHoja(-1),
  "hoja-siguiente": () => pasarHoja(1),
  "hoja-menos": () => acercarHoja(1 / 1.25),
  "hoja-mas": () => acercarHoja(1.25),
  "hoja-ajustar": ajustarHoja,
  "hoja-cerrar": () => $("dlg-hoja").close(),
};
for (const [id, accion] of Object.entries(acciones)) $(id).addEventListener("click", accion);

$("ver-circulos").addEventListener("change", (e) => capa.classList.toggle("sin-circulos", !e.target.checked));
$("ver-grilla").addEventListener("change", (e) => capa.classList.toggle("sin-grilla", !e.target.checked));

// Soltar un archivo fuera del recuadro no debe sacar al usuario de la página
for (const tipo of ["dragover", "drop"]) {
  window.addEventListener(tipo, (e) => e.preventDefault());
}
const principal = document.querySelector("main");
principal.addEventListener("dragover", () => principal.classList.add("encima"));
principal.addEventListener("dragleave", (e) => {
  if (!principal.contains(e.relatedTarget)) principal.classList.remove("encima");
});
principal.addEventListener("drop", (e) => {
  principal.classList.remove("encima");
  const archivos = [...e.dataTransfer.files];
  if (!archivos.length || estado.ocupado) return;
  if (estado.etapa === "escanear") leer(archivos);
  else cargar("archivo", archivos[0]);
});

window.addEventListener("keydown", (e) => {
  if ($("dlg-hoja").open) { teclasHoja(e); return; }
  if (document.querySelector("dialog[open]")) return;
  // Al escribir en un campo, las teclas son texto y no atajos
  if (e.target.matches("input:not([type=checkbox]), select")) return;
  if (e.key === "?") { $("dlg-ayuda").showModal(); return; }
  if (estado.etapa === "inicio") return;
  const tecla = e.key.toLowerCase();
  const enZonas = estado.etapa === "zonas";
  if (e.ctrlKey || e.metaKey) {
    if (!enZonas) return;
    if (tecla === "z" && !e.shiftKey) { e.preventDefault(); deshacer(); }
    else if (tecla === "y" || (tecla === "z" && e.shiftKey)) { e.preventDefault(); rehacer(); }
    return;
  }
  if (!enZonas) {
    if (tecla === "arrowup" || tecla === "arrowdown") {
      e.preventDefault();
      elegirLectura(estado.activa + (tecla === "arrowup" ? -1 : 1));
    }
    return;
  }
  const flechas = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] };
  if (tecla === "+" || tecla === "=") acercar(1.25);
  else if (tecla === "-") acercar(1 / 1.25);
  else if (tecla === "0") ajustar();
  else if (flechas[tecla] && estado.sel && !estado.arrastre) {
    e.preventDefault();
    const paso = e.shiftKey ? 10 : 1;
    empujar(flechas[tecla][0] * paso, flechas[tecla][1] * paso);
  } else if (tecla === "delete" || tecla === "backspace") {
    eliminar(estado.sel);
  } else if (tecla === "escape") {
    if (estado.arrastre) cancelarArrastre();
    else { estado.sel = null; render(); }
  } else if (tecla === "c") $("ver-circulos").click();
  else if (tecla === "g") $("ver-grilla").click();
});

window.addEventListener("beforeunload", (e) => {
  if (estado.ocupado || sinGuardar() || estado.lecturas.length) e.preventDefault();
});

// Si la página se cierra a media lectura, el programa deja de leer
window.addEventListener("pagehide", () => {
  if (estado.trabajo) fetch(`leer/${estado.trabajo}`, { method: "DELETE", keepalive: true });
});

listarInicio();
render();

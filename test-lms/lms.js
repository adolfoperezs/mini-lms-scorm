/* Mini-LMS SCORM 1.2 para pruebas locales: valida el manifiesto, expone window.API y registra cada llamada. */
(function () {
  'use strict';

  const DIST = '../dist/';
  const ERRORES = {
    0: 'No error',
    101: 'General exception',
    201: 'Invalid argument error',
    202: 'Element cannot have children',
    203: 'Element not an array - cannot have count',
    301: 'Not initialized',
    401: 'Not implemented error',
    402: 'Invalid set value, element is a keyword',
    403: 'Element is read only',
    404: 'Element is write only',
    405: 'Incorrect data type',
  };
  const ESTADOS = ['passed', 'completed', 'failed', 'incomplete', 'browsed'];
  const SALIDAS = ['time-out', 'suspend', 'logout', ''];
  const TIPOS = ['true-false', 'choice', 'fill-in', 'matching', 'performance', 'sequencing', 'likert', 'numeric'];
  const RESULTADOS = ['correct', 'wrong', 'unanticipated', 'neutral'];
  const TIMESPAN = /^\d{2,4}:\d{2}:\d{2}(\.\d{1,2})?$/;
  const HORA = /^\d{2}:\d{2}:\d{2}(\.\d{1,2})?$/;
  const DECIMAL = /^-?\d+(\.\d+)?$/;
  const IDENTIFICADOR = /^\S{1,255}$/;

  const $ = (id) => document.getElementById(id);
  const ui = {
    paquete: $('paquete'), lanzar: $('btn-lanzar'), cerrar: $('btn-cerrar'), reiniciar: $('btn-reiniciar'),
    zip: $('enlace-zip'), verificaciones: $('verificaciones'), cmi: $('tabla-cmi'),
    interacciones: $('tabla-interacciones'), numInteracciones: $('num-interacciones'), suspend: $('suspend'),
    sco: $('sco'), vacio: $('vacio'), log: $('log'), verErrores: $('ver-errores'), limpiar: $('btn-limpiar'),
    verLog: $('btn-ver-log'), verCmi: $('btn-ver-cmi'), verManifiesto: $('btn-ver-manifiesto'),
    erroresOcultos: $('errores-ocultos'), fallosManifiesto: $('fallos-manifiesto'),
  };
  // Cada clave es una parte de la interfaz que se puede ocultar (clase sin-<clave> en <body>).
  const vista = { manifiesto: false, cmi: true, log: false };
  const botonesVista = { manifiesto: ui.verManifiesto, cmi: ui.verCmi, log: ui.verLog };
  let erroresOcultos = 0; // fallos registrados mientras la consola está oculta

  let paquetes = [];
  let paquete = null;     // paquete seleccionado
  let lanzamiento = null; // { launch, masteryscore } del manifiesto verificado
  let datos = null;       // modelo de datos CMI del paquete
  let sesion = 'cerrada'; // cerrada | lanzada | iniciada | terminada
  let ultimoError = 0;

  // ---------- Persistencia (simula la base de datos del LMS) ----------

  function claveAlmacen() {
    return `mini-lms-scorm12:${paquete.id}`;
  }

  function datosNuevos() {
    return {
      core: {
        student_id: 'prueba-001',
        student_name: 'Prueba, Participante',
        lesson_location: '',
        credit: 'credit',
        lesson_status: 'not attempted',
        entry: 'ab-initio',
        score: { raw: '', min: '', max: '' },
        total_time: '0000:00:00.00',
        lesson_mode: 'normal',
        exit: '',
        session_time: '',
      },
      suspend_data: '',
      launch_data: '',
      comments: '',
      comments_from_lms: '',
      mastery_score: '',
      interactions: [],
      lanzamientos: 0,
      ultimaSalida: null,
    };
  }

  function cargarDatos() {
    try {
      const guardado = localStorage.getItem(claveAlmacen());
      if (guardado) return JSON.parse(guardado);
    } catch (e) { /* almacenamiento no disponible: se empieza de cero */ }
    return datosNuevos();
  }

  function persistir() {
    try {
      localStorage.setItem(claveAlmacen(), JSON.stringify(datos));
    } catch (e) {
      nota('No se pudo guardar en localStorage; los datos se perderán al recargar.');
    }
    pintarDatos();
  }

  // ---------- Modelo de datos SCORM 1.2 ----------

  const fijarTexto = (ruta, max) => (d, v) => (v.length > max ? 405 : (asignar(d, ruta, v), 0));
  const leer = (ruta) => (d) => ruta.split('.').reduce((o, k) => o[k], d);
  function asignar(d, ruta, v) {
    const partes = ruta.split('.');
    const ultimo = partes.pop();
    partes.reduce((o, k) => o[k], d)[ultimo] = v;
  }
  const puntaje = (campo) => ({
    r: leer(`core.score.${campo}`),
    w: (d, v) => {
      if (v !== '' && (!DECIMAL.test(v) || Number(v) < 0 || Number(v) > 100)) return 405;
      d.core.score[campo] = v;
      return 0;
    },
  });

  const ELEMENTOS = {
    'cmi.core._children': { r: () => 'student_id,student_name,lesson_location,credit,lesson_status,entry,score,total_time,lesson_mode,exit,session_time', clave: true },
    'cmi.core.student_id': { r: leer('core.student_id') },
    'cmi.core.student_name': { r: leer('core.student_name') },
    'cmi.core.lesson_location': { r: leer('core.lesson_location'), w: fijarTexto('core.lesson_location', 255) },
    'cmi.core.credit': { r: leer('core.credit') },
    'cmi.core.lesson_status': {
      r: leer('core.lesson_status'),
      w: (d, v) => (ESTADOS.includes(v) ? (d.core.lesson_status = v, 0) : 405),
    },
    'cmi.core.entry': { r: leer('core.entry') },
    'cmi.core.score._children': { r: () => 'raw,min,max', clave: true },
    'cmi.core.score.raw': puntaje('raw'),
    'cmi.core.score.min': puntaje('min'),
    'cmi.core.score.max': puntaje('max'),
    'cmi.core.total_time': { r: leer('core.total_time') },
    'cmi.core.lesson_mode': { r: leer('core.lesson_mode') },
    'cmi.core.exit': { w: (d, v) => (SALIDAS.includes(v) ? (d.core.exit = v, 0) : 405) },
    'cmi.core.session_time': { w: (d, v) => (TIMESPAN.test(v) ? (d.core.session_time = v, 0) : 405) },
    'cmi.suspend_data': { r: leer('suspend_data'), w: fijarTexto('suspend_data', 4096) },
    'cmi.launch_data': { r: leer('launch_data') },
    'cmi.comments': {
      r: leer('comments'),
      w: (d, v) => ((d.comments + v).length > 4096 ? 405 : (d.comments += v, 0)), // en 1.2 los comentarios se acumulan
    },
    'cmi.comments_from_lms': { r: leer('comments_from_lms') },
    'cmi.student_data._children': { r: () => 'mastery_score', clave: true },
    'cmi.student_data.mastery_score': { r: leer('mastery_score') },
    'cmi.interactions._children': { r: () => 'id,objectives,time,type,correct_responses,weighting,student_response,result,latency', clave: true },
    'cmi.interactions._count': { r: (d) => String(d.interactions.length), clave: true },
  };

  const CAMPOS_INTERACCION = {
    id: (v) => IDENTIFICADOR.test(v),
    time: (v) => HORA.test(v),
    type: (v) => TIPOS.includes(v),
    weighting: (v) => DECIMAL.test(v),
    student_response: (v) => v.length <= 255,
    result: (v) => RESULTADOS.includes(v) || DECIMAL.test(v),
    latency: (v) => TIMESPAN.test(v),
  };

  function obtenerValor(el) {
    const def = ELEMENTOS[el];
    if (def) return def.r ? [def.r(datos), 0] : ['', 404];
    const m = /^cmi\.interactions\.(\d+)\.(.+)$/.exec(el);
    if (m) {
      const it = datos.interactions[Number(m[1])];
      if (!it) return ['', 201];
      if (m[2] === 'objectives._count') return [String(it.objectives.length), 0];
      if (m[2] === 'correct_responses._count') return [String(it.correct_responses.length), 0];
      return ['', 404]; // el resto de las interacciones es solo de escritura en 1.2
    }
    return ['', /^cmi\./.test(el) ? 401 : 201];
  }

  function fijarValor(el, v) {
    const def = ELEMENTOS[el];
    if (def) {
      if (def.clave) return 402;
      if (!def.w) return 403;
      return def.w(datos, v);
    }
    const m = /^cmi\.interactions\.(\d+)\.(.+)$/.exec(el);
    if (m) {
      const n = Number(m[1]);
      if (n > datos.interactions.length) return 201; // los índices deben ser consecutivos
      const it = datos.interactions[n] || { objectives: [], correct_responses: [] };
      const sub = m[2];
      const lista = /^(objectives|correct_responses)\.(\d+)\.(id|pattern)$/.exec(sub);
      if (lista) {
        const arr = it[lista[1]];
        const k = Number(lista[2]);
        if (k > arr.length) return 201;
        if ((lista[1] === 'objectives') !== (lista[3] === 'id')) return 401;
        if (lista[3] === 'id' && !IDENTIFICADOR.test(v)) return 405;
        arr[k] = v;
      } else if (CAMPOS_INTERACCION[sub]) {
        if (!CAMPOS_INTERACCION[sub](v)) return 405;
        it[sub] = v;
      } else if (/_count$|_children$/.test(sub)) {
        return 402;
      } else {
        return 401;
      }
      datos.interactions[n] = it;
      return 0;
    }
    return /^cmi\./.test(el) ? 401 : 201;
  }

  // ---------- API expuesta al SCO ----------

  function llamada(nombre, args, cuerpo, secundaria) {
    const [resultado, error] = cuerpo();
    if (!secundaria) ultimoError = error;
    if (!secundaria || ui.verErrores.checked) registrar(nombre, args, resultado, error, secundaria);
    pintarDatos();
    return resultado;
  }

  const vivo = () => sesion === 'iniciada';

  window.API = {
    LMSInitialize: (arg) => llamada('LMSInitialize', [arg], () => {
      if (String(arg) !== '') return ['false', 201];
      if (sesion === 'iniciada' || sesion === 'terminada') return ['false', 101];
      sesion = 'iniciada';
      return ['true', 0];
    }),

    LMSFinish: (arg) => llamada('LMSFinish', [arg], () => {
      if (String(arg) !== '') return ['false', 201];
      if (!vivo()) return ['false', 301];
      cerrarSesion();
      return ['true', 0];
    }),

    LMSGetValue: (el) => llamada('LMSGetValue', [el], () => {
      if (!vivo()) return ['', 301];
      return obtenerValor(String(el));
    }),

    LMSSetValue: (el, valor) => llamada('LMSSetValue', [el, valor], () => {
      if (!vivo()) return ['false', 301];
      const error = fijarValor(String(el), String(valor));
      return [error ? 'false' : 'true', error];
    }),

    LMSCommit: (arg) => llamada('LMSCommit', [arg], () => {
      if (String(arg) !== '') return ['false', 201];
      if (!vivo()) return ['false', 301];
      persistir();
      return ['true', 0];
    }),

    LMSGetLastError: () => llamada('LMSGetLastError', [], () => [String(ultimoError), 0], true),
    LMSGetErrorString: (c) => llamada('LMSGetErrorString', [c], () => [ERRORES[c] || '', 0], true),
    LMSGetDiagnostic: (c) => llamada('LMSGetDiagnostic', [c], () => [ERRORES[c === '' ? ultimoError : c] || '', 0], true),
  };

  // Lo que hace el LMS al terminar la sesión: acumular tiempo y resolver el estado.
  function cerrarSesion() {
    sesion = 'terminada';
    const c = datos.core;
    if (c.session_time) c.total_time = sumarTiempos(c.total_time, c.session_time);
    if (c.lesson_status === 'not attempted') {
      c.lesson_status = 'completed';
      nota('El SCO no fijó lesson_status; el LMS lo marca como completed (comportamiento de SCORM 1.2).');
    }
    if (c.credit === 'credit' && datos.mastery_score !== '' && c.score.raw !== '') {
      const st = Number(c.score.raw) >= Number(datos.mastery_score) ? 'passed' : 'failed';
      if (st !== c.lesson_status) nota(`masteryscore ${datos.mastery_score}: el LMS cambia lesson_status a ${st}.`);
      c.lesson_status = st;
    }
    datos.ultimaSalida = c.exit;
    nota(`Sesión terminada · exit="${c.exit}" · session_time=${c.session_time || '(no informado)'} · total_time=${c.total_time}`);
    persistir();
  }

  // ---------- Paquetes y manifiesto ----------

  async function cargarPaquetes() {
    try {
      const r = await fetch(DIST + 'packages.json', { cache: 'no-store' });
      if (!r.ok) throw new Error(r.status);
      paquetes = await r.json();
    } catch (e) {
      paquetes = [];
    }
    if (!paquetes.length) {
      ui.vacio.textContent = 'No hay paquetes cargados. Agregue uno con: python agregar_paquete.py ruta/al/paquete.zip';
      ui.lanzar.disabled = true;
      return;
    }
    paquetes.forEach((p) => ui.paquete.append(new Option(p.variante ? `${p.variante} · ${p.id}` : p.id, p.id)));
    ui.paquete.addEventListener('change', () => seleccionar(ui.paquete.value));
    seleccionar(paquetes[0].id);
  }

  async function seleccionar(id) {
    ui.lanzar.disabled = true; // hasta que el manifiesto del nuevo paquete esté verificado
    lanzamiento = null;
    if (sesion !== 'cerrada') await cerrarSCO();
    paquete = paquetes.find((p) => p.id === id);
    datos = cargarDatos();
    ui.zip.href = DIST + paquete.zip;
    ui.zip.textContent = `Descargar ${paquete.zip}`;
    pintarDatos();
    lanzamiento = await verificarManifiesto(paquete);
    ui.lanzar.disabled = !lanzamiento;
  }

  async function verificarManifiesto(p) {
    const base = DIST + p.carpeta + '/';
    const NS_CP = 'http://www.imsproject.org/xsd/imscp_rootv1p1p2';
    const NS_ADL = 'http://www.adlnet.org/xsd/adlcp_rootv1p2';
    ui.verificaciones.replaceChildren();
    let fallos = 0;
    pintarFallosManifiesto(0);
    const marca = (ok, texto, tipo) => {
      const li = document.createElement('li');
      li.className = tipo || (ok ? 'ok' : 'error');
      li.textContent = texto;
      ui.verificaciones.append(li);
      if (!ok && !tipo) pintarFallosManifiesto(++fallos);
      return ok;
    };

    const r = await fetch(base + 'imsmanifest.xml', { cache: 'no-store' });
    if (!marca(r.ok, 'imsmanifest.xml en la raíz del paquete')) return null;
    const xml = new DOMParser().parseFromString(await r.text(), 'application/xml');
    if (!marca(!xml.querySelector('parsererror'), 'XML bien formado')) return null;

    const raiz = xml.documentElement;
    marca(raiz.localName === 'manifest' && raiz.namespaceURI === NS_CP, 'Raíz <manifest> con espacio de nombres IMS CP 1.1.2');
    const version = xml.getElementsByTagNameNS(NS_CP, 'schemaversion')[0];
    marca(version && version.textContent.trim() === '1.2', `schemaversion = ${version ? version.textContent.trim() : '(falta)'}`);

    const orgs = xml.getElementsByTagNameNS(NS_CP, 'organizations')[0];
    const porDefecto = orgs && orgs.getAttribute('default');
    const org = Array.from(xml.getElementsByTagNameNS(NS_CP, 'organization')).find((o) => o.getAttribute('identifier') === porDefecto);
    if (!marca(Boolean(org), `Organización por defecto «${porDefecto || '?'}» existe`)) return null;

    const item = Array.from(org.getElementsByTagNameNS(NS_CP, 'item')).find((i) => i.hasAttribute('identifierref'));
    const recurso = item && Array.from(xml.getElementsByTagNameNS(NS_CP, 'resource'))
      .find((res) => res.getAttribute('identifier') === item.getAttribute('identifierref'));
    if (!marca(Boolean(recurso), 'El item apunta a un recurso existente')) return null;
    marca(recurso.getAttributeNS(NS_ADL, 'scormtype') === 'sco', 'Recurso con adlcp:scormtype="sco"');
    const href = recurso.getAttribute('href');
    if (!marca(Boolean(href), `Página de inicio: ${href || '(falta)'}`)) return null;

    const ficheros = Array.from(recurso.getElementsByTagNameNS(NS_CP, 'file')).map((f) => f.getAttribute('href'));
    const faltan = [];
    await Promise.all(ficheros.map(async (f) => {
      const res = await fetch(base + f, { method: 'HEAD', cache: 'no-store' });
      if (!res.ok) faltan.push(f);
    }));
    marca(!faltan.length, faltan.length
      ? `Faltan ${faltan.length} de ${ficheros.length} archivos: ${faltan.join(', ')}`
      : `Los ${ficheros.length} archivos declarados existen`);
    marca(ficheros.includes(href), 'La página de inicio está declarada como <file>');

    const mastery = item.getElementsByTagNameNS(NS_ADL, 'masteryscore')[0];
    const masteryscore = mastery ? mastery.textContent.trim() : '';
    marca(true, masteryscore ? `masteryscore = ${masteryscore}` : 'Sin masteryscore (unidad formativa)', 'info');

    return { url: base + href, masteryscore };
  }

  // ---------- Ciclo de lanzamiento ----------

  async function lanzar() {
    if (!lanzamiento) return; // manifiesto aún sin verificar o con errores
    const objetivo = lanzamiento;
    if (sesion !== 'cerrada') await cerrarSCO();
    if (lanzamiento !== objetivo) return; // se cambió de paquete mientras se cerraba el anterior
    datos = cargarDatos();
    datos.lanzamientos += 1;
    datos.mastery_score = lanzamiento.masteryscore;
    if (datos.lanzamientos === 1) datos.core.entry = 'ab-initio';
    else datos.core.entry = datos.ultimaSalida === 'suspend' ? 'resume' : '';
    datos.core.exit = '';
    datos.core.session_time = '';
    persistir();

    sesion = 'lanzada';
    ultimoError = 0;
    nota(`Lanzamiento #${datos.lanzamientos} · entry="${datos.core.entry}" · ${lanzamiento.url}`);
    ui.vacio.hidden = true;
    ui.sco.hidden = false;
    ui.sco.src = lanzamiento.url;
    ui.cerrar.disabled = false;
  }

  // Descarga el SCO (que debería llamar a LMSFinish en pagehide) y espera a que lo haga.
  function cerrarSCO() {
    ui.sco.src = 'about:blank';
    ui.cerrar.disabled = true;
    return new Promise((listo) => setTimeout(() => {
      if (sesion === 'iniciada') {
        nota('El SCO se cerró sin llamar a LMSFinish. Un LMS real podría perder los datos no confirmados.', true);
      }
      sesion = 'cerrada';
      ui.sco.hidden = true;
      ui.vacio.hidden = false;
      ui.vacio.textContent = 'SCO cerrado. Pulse «Lanzar» para retomar el intento.';
      pintarDatos();
      listo();
    }, 300));
  }

  async function reiniciar() {
    if (sesion !== 'cerrada') await cerrarSCO();
    try { localStorage.removeItem(claveAlmacen()); } catch (e) { /* nada que borrar */ }
    datos = datosNuevos();
    pintarDatos();
    nota(`Datos del intento de ${paquete.id} borrados.`);
  }

  // ---------- Presentación ----------

  function pintarDatos() {
    if (!datos) return;
    const c = datos.core;
    const filas = [
      ['lesson_status', c.lesson_status],
      ['entry', c.entry],
      ['lesson_location', c.lesson_location],
      ['score.raw', c.score.raw],
      ['score.min / max', `${c.score.min} / ${c.score.max}`],
      ['session_time', c.session_time],
      ['total_time', c.total_time],
      ['exit', c.exit],
      ['suspend_data', `${datos.suspend_data.length} / 4096 caracteres`],
      ['lanzamientos', String(datos.lanzamientos)],
      ['sesión', sesion],
    ];
    ui.cmi.replaceChildren(...filas.map(([k, v]) => fila('th', k, 'td', v)));

    ui.numInteracciones.textContent = String(datos.interactions.length);
    ui.interacciones.replaceChildren(...datos.interactions.map((it, i) => {
      const tr = document.createElement('tr');
      [String(i), it.id, it.type, it.student_response, it.result].forEach((v) => {
        const td = document.createElement('td');
        td.textContent = v === undefined ? '' : v;
        tr.append(td);
      });
      return tr;
    }));

    let texto = datos.suspend_data;
    try { texto = JSON.stringify(JSON.parse(texto), null, 2); } catch (e) { /* no es JSON: se muestra tal cual */ }
    ui.suspend.textContent = texto || '(vacío)';
  }

  function fila(t1, v1, t2, v2) {
    const tr = document.createElement('tr');
    const a = document.createElement(t1);
    a.textContent = v1;
    const b = document.createElement(t2);
    b.textContent = v2 === '' ? '""' : v2;
    tr.append(a, b);
    return tr;
  }

  function registrar(nombre, args, resultado, error, secundaria) {
    const li = document.createElement('li');
    const hora = document.createElement('span');
    hora.className = 'hora';
    hora.textContent = new Date().toLocaleTimeString('es', { hour12: false }) + '  ';
    const recortar = (s) => (String(s).length > 120 ? String(s).slice(0, 120) + '…' : String(s));
    const texto = `${nombre}(${args.map((a) => JSON.stringify(recortar(a))).join(', ')}) → ${JSON.stringify(recortar(resultado))}`;
    li.append(hora, document.createTextNode(texto));
    if (error) {
      li.className = 'fallo';
      li.append(document.createTextNode(`   [${error} ${ERRORES[error]}]`));
    } else if (secundaria) {
      li.className = 'secundaria';
    }
    agregarAlLog(li);
  }

  function nota(texto, esFallo) {
    const li = document.createElement('li');
    li.className = esFallo ? 'fallo' : 'nota-lms';
    li.textContent = `LMS · ${texto}`;
    agregarAlLog(li);
  }

  function agregarAlLog(li) {
    ui.log.append(li);
    while (ui.log.children.length > 800) ui.log.firstChild.remove();
    ui.log.scrollTop = ui.log.scrollHeight;
    if (!vista.log && li.classList.contains('fallo')) {
      erroresOcultos += 1;
      pintarErroresOcultos();
    }
  }

  // ---------- Vista (preferencia local del navegador) ----------

  function cargarVista() {
    try {
      const guardada = JSON.parse(localStorage.getItem('mini-lms-vista')) || {};
      Object.keys(vista).forEach((k) => {
        if (typeof guardada[k] === 'boolean') vista[k] = guardada[k];
      });
    } catch (e) { /* se usan los valores por defecto */ }
    aplicarVista();
  }

  function alternarVista(clave) {
    vista[clave] = !vista[clave];
    try {
      localStorage.setItem('mini-lms-vista', JSON.stringify(vista));
    } catch (e) { /* la preferencia no se recordará */ }
    aplicarVista();
  }

  function aplicarVista() {
    Object.keys(vista).forEach((k) => {
      document.body.classList.toggle(`sin-${k}`, !vista[k]);
      botonesVista[k].setAttribute('aria-pressed', String(vista[k]));
    });
    if (vista.log) {
      erroresOcultos = 0;
      ui.log.scrollTop = ui.log.scrollHeight;
    }
    pintarErroresOcultos();
  }

  function pintarErroresOcultos() {
    ui.erroresOcultos.hidden = !erroresOcultos;
    ui.erroresOcultos.textContent = String(erroresOcultos);
    ui.verLog.title = erroresOcultos === 1 ? '1 error de API sin revisar'
      : erroresOcultos ? `${erroresOcultos} errores de API sin revisar` : '';
  }

  function pintarFallosManifiesto(n) {
    ui.fallosManifiesto.hidden = !n;
    ui.fallosManifiesto.textContent = String(n);
    ui.verManifiesto.title = n === 1 ? '1 comprobación del manifiesto falló'
      : n ? `${n} comprobaciones del manifiesto fallaron` : '';
  }

  function sumarTiempos(a, b) {
    const seg = (t) => {
      const [h, m, s] = t.split(':');
      return Number(h) * 3600 + Number(m) * 60 + Number(s);
    };
    const total = seg(a) + seg(b);
    const h = Math.min(Math.floor(total / 3600), 9999);
    const m = Math.floor((total % 3600) / 60);
    const s = (total % 60).toFixed(2).padStart(5, '0');
    return `${String(h).padStart(4, '0')}:${String(m).padStart(2, '0')}:${s}`;
  }

  ui.lanzar.addEventListener('click', lanzar);
  ui.cerrar.addEventListener('click', cerrarSCO);
  ui.reiniciar.addEventListener('click', reiniciar);
  ui.limpiar.addEventListener('click', () => ui.log.replaceChildren());
  Object.keys(botonesVista).forEach((k) => botonesVista[k].addEventListener('click', () => alternarVista(k)));
  cargarVista();
  cargarPaquetes();
})();

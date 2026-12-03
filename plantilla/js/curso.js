/* Lógica del SCO: navegación, respuestas abiertas, preguntas formativas y registro en SCORM 1.2. */
(function () {
  'use strict';

  const LIMITE_SUSPEND = 4096; // máximo de cmi.suspend_data en SCORM 1.2
  const LIMITE_RESPUESTA = 255; // máximo de cmi.interactions.n.student_response

  const quiz = JSON.parse(document.getElementById('datos-quiz').textContent);
  const config = JSON.parse(document.getElementById('datos-config').textContent);
  const secciones = Array.from(document.querySelectorAll('.seccion'));
  const requeridas = secciones.filter((s) => !s.hasAttribute('data-final')).map((s) => s.dataset.clave);

  // s: secciones vistas, r: textos, c: casillas, q: respuestas del quiz, p: práctica registrada, vid: video visto
  let estado = { v: 1, s: [], r: {}, c: {}, q: {}, p: 0, vid: 0 };
  let actual = 0;
  let interacciones = 0;
  let temporizador = null;
  let finalizado = false;
  const inicioSesion = Date.now();

  const conLMS = SCORM.iniciar();
  cargarEstado();
  mostrarConexion();
  prepararCampos();
  prepararChecklists();
  prepararPreguntas();
  prepararVideo();
  prepararNavegacion();
  ir(actual, false);

  window.addEventListener('pagehide', finalizar);
  window.addEventListener('beforeunload', finalizar);

  // ---------- Estado y LMS ----------

  function cargarEstado() {
    if (!conLMS) return;
    const datos = SCORM.obtener('cmi.suspend_data');
    if (datos) {
      try {
        const previo = JSON.parse(datos);
        if (previo && previo.v === 1) estado = Object.assign(estado, previo);
      } catch (e) {
        console.warn('cmi.suspend_data no es legible; la unidad comienza de nuevo.');
      }
    }
    const ubicacion = SCORM.obtener('cmi.core.lesson_location');
    const indice = secciones.findIndex((s) => s.id === ubicacion);
    if (indice >= 0) actual = indice;

    interacciones = parseInt(SCORM.obtener('cmi.interactions._count'), 10) || 0;

    const st = SCORM.obtener('cmi.core.lesson_status');
    if (st === 'not attempted' || st === '') SCORM.fijar('cmi.core.lesson_status', 'incomplete');
  }

  function mostrarConexion() {
    const el = document.getElementById('estado-lms');
    if (conLMS) {
      el.textContent = 'Conectado al LMS · SCORM 1.2';
    } else {
      el.textContent = 'Vista previa sin LMS: el avance no se guarda';
      el.classList.add('sin-lms');
    }
  }

  function serializar() {
    let texto = JSON.stringify(estado);
    if (texto.length <= LIMITE_SUSPEND) return texto;
    // Los maxlength de los campos lo evitan casi siempre; si aun así se excede, se descartan los textos más largos.
    const copia = JSON.parse(texto);
    const claves = Object.keys(copia.r).sort((a, b) => copia.r[b].length - copia.r[a].length);
    while (texto.length > LIMITE_SUSPEND && claves.length) {
      delete copia.r[claves.shift()];
      texto = JSON.stringify(copia);
    }
    avisar('Algunas respuestas superan el espacio de guardado del LMS y no se conservarán al salir.');
    return texto;
  }

  function guardar(inmediato) {
    clearTimeout(temporizador);
    if (!inmediato) {
      temporizador = setTimeout(() => guardar(true), 1500);
      return;
    }
    if (!conLMS || finalizado) return;
    SCORM.fijar('cmi.suspend_data', serializar());
    SCORM.fijar('cmi.core.lesson_location', secciones[actual].id);
    SCORM.confirmar();
  }

  function completo() {
    return requeridas.every((c) => estado.s.includes(c)) && quiz.items.every((it) => estado.q[it.id] !== undefined);
  }

  function resultado() {
    let total = 0;
    let logrado = 0;
    quiz.items.forEach((it) => {
      total += it.points;
      if (estado.q[it.id] === it.correct) logrado += it.points;
    });
    return { logrado, total, porcentaje: total ? Math.round((logrado / total) * 100) : 0 };
  }

  function actualizarEstado() {
    if (!conLMS || !completo()) return;
    let st = 'completed';
    if (config.notaAprobacion !== null) st = resultado().porcentaje >= config.notaAprobacion ? 'passed' : 'failed';
    if (SCORM.obtener('cmi.core.lesson_status') !== st) SCORM.fijar('cmi.core.lesson_status', st);
  }

  function registrarInteraccion(datos) {
    if (!conLMS) return;
    const base = `cmi.interactions.${interacciones}.`;
    interacciones += 1;
    SCORM.fijar(base + 'id', datos.id);
    SCORM.fijar(base + 'type', datos.tipo);
    if (datos.correcta !== undefined) SCORM.fijar(base + 'correct_responses.0.pattern', datos.correcta);
    if (datos.peso !== undefined) SCORM.fijar(base + 'weighting', datos.peso);
    SCORM.fijar(base + 'student_response', datos.respuesta);
    SCORM.fijar(base + 'result', datos.resultado);
    SCORM.fijar(base + 'time', horaActual());
  }

  function finalizar() {
    if (finalizado) return;
    clearTimeout(temporizador);
    if (conLMS) {
      SCORM.fijar('cmi.suspend_data', serializar());
      SCORM.fijar('cmi.core.lesson_location', secciones[actual].id);
      SCORM.fijar('cmi.core.session_time', duracion(Date.now() - inicioSesion));
      SCORM.fijar('cmi.core.exit', completo() ? '' : 'suspend');
      SCORM.confirmar();
      SCORM.terminar();
    }
    finalizado = true;
  }

  // ---------- Navegación ----------

  function prepararNavegacion() {
    const lista = document.getElementById('lista-pasos');
    secciones.forEach((s, i) => {
      const li = document.createElement('li');
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = `${i + 1}. ${s.dataset.titulo}`;
      b.addEventListener('click', () => ir(i, true));
      li.append(b);
      lista.append(li);
    });
    document.getElementById('btn-anterior').addEventListener('click', () => ir(actual - 1, true));
    document.getElementById('btn-siguiente').addEventListener('click', () => ir(actual + 1, true));
    document.getElementById('btn-entregar').addEventListener('click', entregarPractica);
    document.getElementById('btn-salir').addEventListener('click', salir);
  }

  function ir(i, enfocar) {
    if (i < 0 || i >= secciones.length) return;
    actual = i;
    const seccion = secciones[i];
    secciones.forEach((s, j) => { s.hidden = j !== i; });
    if (!estado.s.includes(seccion.dataset.clave)) estado.s.push(seccion.dataset.clave);

    document.querySelectorAll('#lista-pasos button').forEach((b, j) => {
      if (j === i) {
        b.setAttribute('aria-current', 'step');
        // En pantallas angostas la barra de pasos se desplaza en horizontal.
        document.querySelector('.pasos').scrollLeft = b.offsetLeft - 16;
      } else {
        b.removeAttribute('aria-current');
      }
      b.classList.toggle('visto', estado.s.includes(secciones[j].dataset.clave));
    });
    document.getElementById('btn-anterior').disabled = i === 0;
    document.getElementById('btn-siguiente').disabled = i === secciones.length - 1;
    document.getElementById('indicador').textContent = `${i + 1} de ${secciones.length}`;

    const video = document.getElementById('video');
    if (video && seccion.id !== 'sec-video' && !video.paused) video.pause();
    if (seccion.id === 'sec-cierre') pintarResumen();

    actualizarEstado();
    guardar(true);

    if (enfocar) {
      const titulo = seccion.querySelector('h2');
      titulo.tabIndex = -1;
      titulo.focus();
      window.scrollTo(0, 0);
    }
  }

  // ---------- Campos de respuesta y checklists ----------

  // Convierte cada grupo de líneas de respuesta del material impreso en un campo de texto.
  function prepararCampos() {
    document.querySelectorAll('.doc').forEach((seccion) => {
      const clave = seccion.dataset.clave;
      const max = parseInt(seccion.dataset.max, 10) || 300;
      let n = 0;
      seccion.querySelectorAll('p.response-line').forEach((linea) => {
        if (!linea.isConnected) return; // ya incorporada a un grupo anterior
        const grupo = [linea];
        let sig = linea.nextElementSibling;
        while (sig && sig.matches('p.response-line')) {
          grupo.push(sig);
          sig = sig.nextElementSibling;
        }
        n += 1;
        const id = `${clave}-${n}`;

        const campo = document.createElement('textarea');
        campo.id = id;
        campo.dataset.clave = id;
        campo.rows = grupo.length + 1;
        campo.maxLength = max;
        campo.value = estado.r[id] || '';
        etiquetar(campo, grupo[0]);

        const contador = document.createElement('p');
        contador.className = 'contador';
        const contar = () => { contador.textContent = `${campo.value.length} / ${max}`; };
        contar();

        campo.addEventListener('input', () => {
          if (campo.value) estado.r[id] = campo.value;
          else delete estado.r[id];
          contar();
          guardar(false);
        });

        const envoltorio = document.createElement('div');
        envoltorio.className = 'campo';
        envoltorio.append(campo, contador);
        linea.replaceWith(envoltorio);
        grupo.slice(1).forEach((g) => g.remove());
      });
    });
  }

  // Usa como etiqueta el párrafo en negrita previo o, si no lo hay, el encabezado más cercano.
  function etiquetar(campo, primeraLinea) {
    const previo = primeraLinea.previousElementSibling;
    if (previo && previo.tagName === 'P' && previo.children.length === 1 &&
        previo.firstElementChild.tagName === 'STRONG' &&
        previo.textContent.trim() === previo.firstElementChild.textContent.trim()) {
      previo.id = `${campo.id}-etiqueta`;
      campo.setAttribute('aria-labelledby', previo.id);
      return;
    }
    for (let el = primeraLinea.previousElementSibling; el; el = el.previousElementSibling) {
      if (/^H[2-6]$/.test(el.tagName) && el.id) {
        campo.setAttribute('aria-labelledby', el.id);
        return;
      }
    }
    campo.setAttribute('aria-label', 'Respuesta');
  }

  function prepararChecklists() {
    document.querySelectorAll('.doc').forEach((seccion) => {
      const clave = seccion.dataset.clave;
      let n = 0;
      seccion.querySelectorAll('li').forEach((li) => {
        const texto = li.textContent.trim();
        if (!texto.startsWith('□')) return;
        n += 1;
        const id = `${clave}-c${n}`;
        const casilla = document.createElement('input');
        casilla.type = 'checkbox';
        casilla.checked = Boolean(estado.c[id]);
        casilla.addEventListener('change', () => {
          if (casilla.checked) estado.c[id] = 1;
          else delete estado.c[id];
          guardar(false);
        });
        const etiqueta = document.createElement('label');
        etiqueta.append(casilla, document.createTextNode(texto.slice(1).trim()));
        li.replaceChildren(etiqueta);
        li.parentElement.classList.add('lista-check');
      });
    });
  }

  function entregarPractica() {
    const mensaje = document.getElementById('msg-entrega');
    const campos = Array.from(document.querySelectorAll('#sec-practica textarea'));
    const llenos = campos.filter((c) => c.value.trim());
    if (!llenos.length) {
      mensaje.textContent = 'Escriba al menos una respuesta antes de registrar la entrega.';
      return;
    }
    llenos.forEach((c) => registrarInteraccion({
      id: c.dataset.clave,
      tipo: 'fill-in',
      respuesta: c.value.replace(/\s+/g, ' ').trim().slice(0, LIMITE_RESPUESTA),
      resultado: 'neutral',
    }));
    estado.p = 1;
    guardar(true);
    const vacios = campos.length - llenos.length;
    mensaje.textContent = (conLMS
      ? `Entrega registrada en el LMS (${llenos.length} campos, hasta ${LIMITE_RESPUESTA} caracteres cada uno).`
      : 'Vista previa sin LMS: la entrega no se envió.') +
      (vacios ? ` Quedaron ${vacios} campos vacíos.` : '') +
      ' La plataforma no califica el texto; requiere revisión con la rúbrica.';
  }

  // ---------- Preguntas formativas ----------

  function prepararPreguntas() {
    const contenedor = document.getElementById('preguntas');
    quiz.items.forEach((item, i) => {
      const fs = document.createElement('fieldset');
      fs.className = 'pregunta';
      const leyenda = document.createElement('legend');
      leyenda.textContent = `${i + 1}. ${item.question}`;
      fs.append(leyenda);

      item.options.forEach((op, j) => {
        const etiqueta = document.createElement('label');
        etiqueta.className = 'opcion';
        const radio = document.createElement('input');
        radio.type = 'radio';
        radio.name = item.id;
        radio.value = String(j);
        const texto = document.createElement('span');
        texto.textContent = op.text;
        etiqueta.append(radio, texto);
        fs.append(etiqueta);
      });

      const boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'boton';
      boton.textContent = 'Comprobar';
      const retro = document.createElement('div');
      retro.className = 'retro';
      retro.setAttribute('aria-live', 'polite');
      boton.addEventListener('click', () => responder(item, fs, retro));
      fs.append(boton, retro);
      contenedor.append(fs);

      if (estado.q[item.id] !== undefined) mostrarRetro(item, fs, retro, estado.q[item.id]);
    });
  }

  function responder(item, fs, retro) {
    const elegido = fs.querySelector('input:checked');
    if (!elegido) {
      retro.textContent = 'Seleccione una opción.';
      return;
    }
    const indice = Number(elegido.value);
    estado.q[item.id] = indice;
    mostrarRetro(item, fs, retro, indice);
    registrarInteraccion({
      id: item.id,
      tipo: 'choice',
      correcta: letra(item.correct),
      respuesta: letra(indice),
      resultado: indice === item.correct ? 'correct' : 'wrong',
      peso: item.points,
    });
    if (conLMS) {
      SCORM.fijar('cmi.core.score.min', '0');
      SCORM.fijar('cmi.core.score.max', '100');
      SCORM.fijar('cmi.core.score.raw', resultado().porcentaje);
    }
    actualizarEstado();
    guardar(true);
  }

  function mostrarRetro(item, fs, retro, indice) {
    const acierto = indice === item.correct;
    fs.querySelectorAll('input').forEach((r) => {
      r.disabled = true;
      if (Number(r.value) === indice) {
        r.checked = true;
        r.parentElement.classList.add('elegida', acierto ? 'correcta' : 'incorrecta');
      }
    });
    fs.querySelector('button').hidden = true;

    retro.replaceChildren();
    const insignia = document.createElement('p');
    insignia.className = `insignia ${acierto ? 'ok' : 'error'}`;
    insignia.textContent = acierto ? 'Respuesta correcta' : 'Respuesta incorrecta';
    const explicacion = document.createElement('p');
    explicacion.textContent = item.options[indice].feedback;
    retro.append(insignia, explicacion);

    const otras = document.createElement('details');
    const resumen = document.createElement('summary');
    resumen.textContent = 'Ver la explicación de las otras opciones';
    otras.append(resumen);
    item.options.forEach((op, j) => {
      if (j === indice) return;
      const p = document.createElement('p');
      const t = document.createElement('strong');
      t.textContent = `${op.text} `;
      p.append(t, document.createTextNode(op.feedback));
      otras.append(p);
    });
    retro.append(otras);
  }

  // ---------- Video y cierre ----------

  function prepararVideo() {
    const video = document.getElementById('video');
    if (!video) return; // unidad empaquetada sin video
    const marcar = () => {
      if (estado.vid) return;
      estado.vid = 1;
      guardar(false);
    };
    video.addEventListener('ended', marcar);
    video.addEventListener('timeupdate', () => {
      if (video.duration && video.currentTime / video.duration >= 0.9) marcar();
    });
    video.addEventListener('error', () => avisar('No se pudo cargar el video de la unidad.'));
  }

  function pintarResumen() {
    const r = resultado();
    const respondidas = quiz.items.filter((it) => estado.q[it.id] !== undefined).length;
    const vistas = requeridas.filter((c) => estado.s.includes(c)).length;
    const filas = [
      ['Secciones revisadas', `${vistas} de ${requeridas.length}`],
      ...(document.getElementById('video') ? [['Video', estado.vid ? 'Visto completo' : 'Sin terminar']] : []),
      ['Práctica', estado.p ? 'Entrega registrada' : 'Sin registrar'],
      ['Preguntas respondidas', `${respondidas} de ${quiz.items.length}`],
      ['Puntaje formativo', `${r.porcentaje} % (${r.logrado} de ${r.total})`],
      ['Estado en el LMS', conLMS ? SCORM.obtener('cmi.core.lesson_status') : 'Sin LMS'],
    ];
    const dl = document.getElementById('resumen');
    dl.replaceChildren();
    filas.forEach(([t, d]) => {
      const dt = document.createElement('dt');
      dt.textContent = t;
      const dd = document.createElement('dd');
      dd.textContent = d;
      dl.append(dt, dd);
    });

    const faltan = [];
    secciones.forEach((s) => {
      if (requeridas.includes(s.dataset.clave) && !estado.s.includes(s.dataset.clave)) faltan.push(s.dataset.titulo);
    });
    if (respondidas < quiz.items.length) faltan.push(`${quiz.items.length - respondidas} preguntas`);
    document.getElementById('pendiente').textContent = faltan.length
      ? `Para completar la unidad falta: ${faltan.join(', ')}.`
      : 'La unidad está completa.';
  }

  function salir() {
    finalizar();
    document.getElementById('btn-salir').disabled = true;
    document.getElementById('msg-salir').textContent = conLMS
      ? 'Su avance quedó guardado. Puede cerrar esta ventana o volver al LMS.'
      : 'Vista previa sin LMS: no hay avance que guardar.';
  }

  // ---------- Utilidades ----------

  function avisar(texto) {
    const aviso = document.getElementById('aviso');
    aviso.textContent = texto;
    aviso.hidden = false;
  }

  function letra(indice) {
    return 'abcdefghij'.charAt(indice);
  }

  function dos(n) {
    return String(n).padStart(2, '0');
  }

  function horaActual() {
    const d = new Date();
    return `${dos(d.getHours())}:${dos(d.getMinutes())}:${dos(d.getSeconds())}`;
  }

  // CMITimespan de SCORM 1.2: HHHH:MM:SS.SS
  function duracion(ms) {
    const s = Math.floor(ms / 1000);
    const horas = Math.min(Math.floor(s / 3600), 9999);
    const cent = Math.floor((ms % 1000) / 10);
    return `${String(horas).padStart(4, '0')}:${dos(Math.floor((s % 3600) / 60))}:${dos(s % 60)}.${dos(cent)}`;
  }
})();

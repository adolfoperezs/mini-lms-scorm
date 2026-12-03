/* Envoltorio mínimo de la API SCORM 1.2: localiza window.API en la cadena de ventanas del LMS. */
(function (global) {
  'use strict';

  let api = null;
  let activo = false;

  function buscarEn(ventana) {
    for (let saltos = 0; ventana && saltos < 10; saltos += 1) {
      try {
        if (ventana.API) return ventana.API;
      } catch (e) {
        return null; // ventana de otro origen: no se puede inspeccionar
      }
      if (!ventana.parent || ventana.parent === ventana) break;
      ventana = ventana.parent;
    }
    return null;
  }

  function informar(funcion, elemento) {
    const codigo = String(api.LMSGetLastError());
    console.warn(`SCORM ${funcion}(${elemento || ''}) falló: ${codigo} ${api.LMSGetErrorString(codigo)}`);
  }

  global.SCORM = {
    iniciar() {
      api = buscarEn(global) || (global.opener ? buscarEn(global.opener) : null);
      if (!api) return false;
      activo = String(api.LMSInitialize('')) === 'true';
      if (!activo) informar('LMSInitialize');
      return activo;
    },

    activo: () => activo,

    obtener(elemento) {
      if (!activo) return '';
      const valor = String(api.LMSGetValue(elemento));
      if (valor === '' && String(api.LMSGetLastError()) !== '0') informar('LMSGetValue', elemento);
      return valor;
    },

    fijar(elemento, valor) {
      if (!activo) return false;
      const ok = String(api.LMSSetValue(elemento, String(valor))) === 'true';
      if (!ok) informar('LMSSetValue', elemento);
      return ok;
    },

    confirmar() {
      if (!activo) return false;
      const ok = String(api.LMSCommit('')) === 'true';
      if (!ok) informar('LMSCommit');
      return ok;
    },

    terminar() {
      if (!activo) return false;
      activo = false;
      return String(api.LMSFinish('')) === 'true';
    },
  };
})(window);

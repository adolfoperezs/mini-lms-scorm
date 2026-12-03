# Mini-LMS SCORM 1.2

Un LMS mínimo que corre en tu computador para probar paquetes SCORM 1.2 antes de subirlos a un LMS real (Moodle, SCORM Cloud, etc.). Lanza el curso, expone la API SCORM 1.2 (`window.API`), valida el `imsmanifest.xml`, muestra cada llamada a la API con sus errores y guarda el avance para probar la reanudación.

No necesita instalar dependencias: solo **Python 3.10 o superior**.

## Inicio rápido

```
git clone https://github.com/adolfoperezs/mini-lms-scorm.git
cd mini-lms-scorm
python agregar_paquete.py ruta\a\mi-curso-scorm12.zip
python serve.py --abrir
```

En Windows también puedes hacer doble clic en **`iniciar-mini-lms.bat`**. El mini-LMS queda en http://localhost:8000/test-lms/; para detenerlo, cierra la ventana o presiona Ctrl+C.

## Cargar paquetes

```
python agregar_paquete.py curso.zip otro-curso.zip     # uno o varios .zip
python agregar_paquete.py carpeta\con\paquetes\         # todos los .zip de una carpeta
python agregar_paquete.py --listar
python agregar_paquete.py --quitar curso
```

Cada paquete se extrae en `dist/` y se registra en `dist/packages.json`. Si el zip trae el contenido dentro de una carpeta, se detecta solo. Esa carpeta es local: no se sube al repositorio.

## Probar un paquete

1. Elige el paquete en **Paquete** y pulsa **Lanzar**.
2. Recorre el curso como lo haría un participante.
3. Para probar la reanudación, pulsa **Cerrar SCO** y luego **Lanzar** otra vez: `entry` debe pasar a `resume` y el avance debe conservarse.
4. **Borrar datos del intento** reinicia el intento desde cero.

Los botones de la derecha muestran u ocultan tres paneles:

- **Manifiesto**: verificación del `imsmanifest.xml` y de que existan los archivos declarados. Un número rojo indica comprobaciones fallidas.
- **Datos CMI**: estado guardado (`lesson_status`, `score`, `suspend_data`, interacciones…).
- **Llamadas API**: cada llamada del curso a la API SCORM. Un número rojo indica errores que aún no se han revisado.

Los datos se guardan en el `localStorage` del navegador, que hace las veces de base de datos del LMS. El mini-LMS sirve para depurar, pero no certifica conformidad: antes de publicar, prueba el paquete en SCORM Cloud o en el LMS de destino.

## Prueba automática (opcional)

`probar_paquetes.py` recorre todos los paquetes cargados con un navegador sin interfaz: lanza, relanza para probar la reanudación, completa la práctica y el quiz, y revisa el estado final y los errores de la API.

```
pip install playwright
python probar_paquetes.py
```

Usa Edge o Chrome si están instalados (o la ruta indicada en `NAVEGADOR_PRUEBA`) y termina con código 1 si algún paquete falla.

## Otras herramientas del repositorio

Sirven para producir paquetes con la estructura de las unidades XeraX. No hacen falta para usar el mini-LMS; la guía completa está en [docs/herramientas.md](docs/herramientas.md).

- **`build_scorm.py`**: convierte un zip de materiales de unidad (guía, práctica, prompts, preguntas y videos, con su `manifest.json`) en paquetes SCORM 1.2, uno por video, usando la plantilla de `plantilla/`. Ejemplo: `python build_scorm.py --zip materiales.zip --video video.mp4`. Los paquetes quedan en `dist/` y aparecen en el mini-LMS.
- **`generador/`**: genera los materiales de una unidad nueva con la API de Claude a partir de un brief JSON. Requiere `pip install -r generador/requirements.txt`, la variable `ANTHROPIC_API_KEY` y el zip de la unidad de referencia C01, que no está en este repositorio. Detalles en `python generador/generar_unidad.py --help`.

## Qué registra la plantilla de curso

Los paquetes creados con `build_scorm.py` registran:

| Elemento | Uso |
|---|---|
| `cmi.core.lesson_status` | `incomplete` al entrar; `completed` (o `passed`/`failed` si hay nota de aprobación) al visitar todas las secciones y responder todas las preguntas |
| `cmi.core.score.raw` | Porcentaje de aciertos de las preguntas (cuenta la primera respuesta) |
| `cmi.core.lesson_location` | Última sección vista |
| `cmi.suspend_data` | Secciones vistas, textos de práctica, casillas y respuestas (máx. 4096 caracteres) |
| `cmi.interactions.n` | Cada pregunta (`choice`) y cada campo de la práctica al registrar la entrega (`fill-in`, hasta 255 caracteres) |
| `cmi.core.session_time` / `cmi.core.exit` | Al salir: `suspend` si la unidad quedó incompleta, vacío si está completa |

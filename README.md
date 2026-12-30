# 🖤 Infinitum Tattoo Studio

Sitio web oficial de **Infinitum Tattoo Studio**, un estudio enfocado en la creación de piezas únicas con identidad, técnica y criterio artístico.

---

##  Concepto

Este proyecto no busca ser solo una web informativa, sino una **experiencia visual** que represente el proceso artístico del tatuaje:

* Minimalismo oscuro
* Estética editorial
* Narrativa visual
* Enfoque en identidad

---

##  Tecnologías utilizadas

* HTML5
* CSS3 (custom + responsive design)
* JavaScript (interacciones y animaciones)
* Python / Flask y Google Sheets
* Git & GitHub

---

##  Características

*  Diseño responsive (desktop + mobile optimizado)
*  Animaciones suaves y performance-friendly
*  Dirección artística personalizada
*  Timeline narrativa del estudio
*  Sección de equipo con enfoque premium
*  Integración directa con WhatsApp

---

##  Objetivo del proyecto

Crear una presencia digital que refleje:

> “Cada tatuaje es una obra única, y cada cliente una historia distinta.”

---

##  Estado

🟢 En desarrollo activo — mejoras continuas en diseño, performance y experiencia.

---
## Autor

Desarrollado por **Iván Martínez**
📍 Montevideo, Uruguay

---

## ✦ Contacto

* Email ivanmartinezdiaz9@gmail.com
* WhatsApp +598 95 371 493
---

Este proyecto forma parte de la construcción de una marca visual sólida, donde el diseño web acompaña el concepto artístico del estudio.


## Ejecutar, configurar y probar

La aplicación usa Flask y Google Sheets para la lista de espera de Merch. La rama de producción es `master`; el directorio de trabajo y Root Directory
del servicio de Render son la raíz de esta rama.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

La página local es http://127.0.0.1:5000. En producción usar Gunicorn
(`gunicorn app:app`, como indica el Procfile).

### Configuración privada

Configurar las siguientes variables en el panel de hosting o exportarlas
desde la terminal; **no subir credenciales, archivos .env ni datos de clientes
a GitHub**. Ver `.env.example`.

- `GOOGLE_SHEET_ID`: identificador de la hoja.
- `GOOGLE_CREDENTIALS_JSON`: JSON completo de la cuenta de servicio. Compartir
  la hoja con esa cuenta con acceso de edición. La aplicación no necesita
  credenciales para mostrar el sitio, pero sí para registrar o consultar accesos.
- `DROP_ID`: identificador del lanzamiento (por defecto
  `infinitum_merch_drop_001`). Cambiarlo para iniciar un drop independiente.
- `LEGACY_DROP_ID`: identificador al que pertenecen las filas antiguas sin
  Drop ID (por defecto, el drop original).
- `WAITLIST_RATE_LIMIT` y `ACCESS_RATE_LIMIT`: máximos por IP en un minuto
  (10 y 60 respectivamente).
- `TRUST_PROXY_HOPS`: número exacto de proxies confiables que agregan la
  cabecera de IP; por defecto 1 en Render y 0 en otros hosts. Configurarlo según la infraestructura para
  obtener límites individuales, sin confiar directamente en cabeceras de clientes. Render usa por defecto un salto confiable; otros hosts, cero.
- `WAITLIST_STATE_DIR`: directorio local escribible para los locks y límites
  de frecuencia. Por defecto, el directorio temporal del sistema.

Los registros existentes permanecen en Sheets. Las columnas nuevas se agregan
sin reordenar las anteriores. Se filtra por drop; las olas para nuevos registros
tienen cupos de 50, 200 y 250, y las aprobaciones anteriores no se recalculan
retroactivamente. Los tokens nuevos tienen 128 bits aleatorios; también se
validan tokens anteriores de 12 caracteres hasta su vencimiento.

**Recuperación de acceso:** el token se entrega una sola vez. Un correo
repetido no devuelve el token, posición o estado. Quien pierda su código debe
contactar al estudio; no hay verificación de propiedad del email ni recuperación
automática hasta integrar un servicio de correo. Los tokens con fecha vencida,
inválida o ausente no autorizan acceso.

**Infraestructura:** SQLite serializa el registro y comparte los límites entre
workers del mismo servidor. Mantener una sola instancia de la aplicación
mientras Sheets sea el almacenamiento principal. Con varias réplicas se necesita
un mecanismo transaccional compartido; SQLite local no es un lock distribuido.
Las ediciones manuales de Sheets tampoco participan en ese lock.

### Pruebas de regresión

Desde la raíz de la rama `master`, con dependencias instaladas:

```bash
python -m unittest discover -s tests -v
```

Las pruebas usan exclusivamente una hoja simulada y registros ficticios.
Para probar también la interacción del navegador:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
python tests/browser_smoke.py
```

Estas pruebas levantan la aplicación local y bloquean servicios externos. La ruta `/health` devuelve el commit de Render cuando está disponible.
No envían solicitudes reales a Google Sheets, Spotify ni WhatsApp.

# Internship Hunter — qué es y cómo debe funcionar

> Aprobado el 30/11/2026. Las decisiones están en la sección 11. Cualquier cambio de rumbo se apunta aquí antes de tocar el código.

## 1. Para qué sirve

Conseguir **prácticas curriculares** escribiendo a empresas de software de **Valencia** (o en remoto desde España)
que estén contratando, aunque no ofrezcan prácticas.

El recorrido es siempre el mismo:

> **encontrar empresa → comprobar que encaja → conseguir un contacto → mensaje personal pidiendo prácticas → aprobarlo → enviarlo → seguimiento → respuesta**

**La unidad de trabajo es la empresa, no la oferta.** Una oferta de empleo solo sirve como prueba de que la empresa
contrata y como contexto para personalizar el mensaje.

## 2. Lo que NO hace (se quita)

- Postular a ofertas concretas, ni por correo ni por portales de empleo (Workday, Greenhouse, formularios de las webs…).
- Rellenar formularios automáticamente.
- Adaptar el CV a cada oferta: se usa siempre **tu CV general** en PDF.
- Visitar LinkedIn, InfoJobs o cualquier portal: tú copias el anuncio y lo pegas.
- Escribir a agencias de selección.
- Inventar correos (rrhh@…) o datos tuyos que no estén en tu CV.

## 3. Estados de una empresa

Cada empresa está en **un único estado**, visible en todas partes:

| Estado | Qué significa | Quién la mueve al siguiente |
|---|---|---|
| **Nueva** | Recién añadida, sin revisar | La app (verificación automática) |
| **Descartada** | No encaja: no es de software, es agencia, fuera de Valencia/remoto, o la descartas tú | Tú puedes recuperarla |
| **Sin contacto** | Encaja, pero no hay correo público | Tú añades un correo, o se pasa a «Contacto manual» |
| **Contacto manual** | Solo formulario o LinkedIn | Tú, al marcar «enviado a mano» |
| **Lista** | Encaja y tiene correo | La app redacta el mensaje |
| **Por aprobar** | Mensaje redactado, esperando tu revisión | Tú: aprobar, editar o rechazar |
| **Enviada** | Correo enviado (o mensaje enviado a mano) | La app: seguimiento a los N días si no responden |
| **Respondió** | Hay respuesta (entrevista, no, más info…) | Tú |
| **Cerrada** | Fin: rechazo, sin respuesta tras el seguimiento, o «no contactar» | — |

Reglas de prioridad: **★ favoritas primero** (las que pegas o marcas tú), después por puntuación.

## 4. De dónde salen las empresas

1. **Pegar anuncio** (LinkedIn, InfoJobs…): la empresa entra como ★ favorita. Si el anuncio es de una agencia,
   se descarta la agencia y, si el anuncio nombra al cliente final, se añade ese cliente.
2. **Añadir a mano**: nombre y web.
3. **Empresas semilla**: empresas que te gustan, para buscar otras parecidas.
4. **Búsqueda automática diaria**: búsqueda web, Google Maps y directorios de startups de Valencia.

Después de añadirla, la app siempre hace lo mismo: verificar la web oficial, clasificar el tipo de empresa,
comprobar si está en Valencia o trabaja en remoto, buscar un correo público y puntuarla.

## 5. Canales de contacto

| Canal | Cuándo | Qué hace la app |
|---|---|---|
| **Correo** | Hay un correo público válido (rrhh@, empleo@, info@…; nunca ventas, soporte ni correos personales) | Redacta el correo con tu CV adjunto → tú lo apruebas → se envía desde tu Gmail respetando los límites |
| **Formulario** | Solo hay formulario de contacto | Te da el texto ajustado al límite de caracteres, **sin «adjunto CV»**, con enlace a tu web. Tú lo pegas y marcas «enviado a mano» |
| **LinkedIn** | Ni correo ni formulario | Igual, con un mensaje de 750 caracteres como máximo |

Todo queda registrado en la ficha de la empresa, también lo que envías a mano.

## 6. Pantallas (de 12 a 5)

1. **Inicio — «Qué hacer hoy»**: cuántos mensajes hay por aprobar, cuántas empresas sin contacto, las respuestas
   nuevas y los envíos pendientes por el límite diario. Cada número lleva a su lista.
2. **Añadir empresas**: pegar anuncio, añadir a mano, semillas, y el botón de búsqueda automática.
3. **Empresas**: una sola tabla con filtro por estado (pestañas: Por aprobar · Listas · Sin contacto ·
   Contacto manual · Enviadas · Respondieron · Descartadas). Al abrir una empresa se ve todo junto:
   qué hace, por qué encaja, sus anuncios, sus contactos (con «añadir correo»), el mensaje y su historial.
4. **Bandeja**: respuestas recibidas y borradores de respuesta.
5. **Ajustes**: tu perfil y CV, zonas (Valencia / remoto), idioma, límites de envío, horarios y actividad (registro).

Se quitan: Jobs, Opportunities, Applications, Approvals, Documents y Discovery como pantallas separadas
(su contenido pasa a «Empresas» y a «Añadir empresas»). Toda la interfaz, en **español**.

## 7. Automatización diaria (simplificada)

| Hora | Qué hace |
|---|---|
| 07:30 | Busca anuncios públicos (solo como señal de que contratan) |
| 08:00 | Busca empresas nuevas y verifica las pendientes |
| 08:30 | Busca contactos de las que no tienen |
| 08:45 | Puntúa las empresas |
| 09:00 | Redacta mensajes (favoritas primero, como máximo los que caben en el límite diario) y los deja **por aprobar** |
| cada 5 min | Envía los que has aprobado, respetando los límites (15/día, 5/hora) |
| cada 30 min | Revisa Gmail: respuestas (también a correos de prácticas que escribiste tú desde Gmail), rebotes y «no me contactes» |
| 17:00 | Prepara los seguimientos que tocan (también pasan por aprobación) |

Si el PC estuvo apagado, al arrancar se hace lo que faltó del día.

## 8. Reglas que no cambian

- Nada sale sin tu aprobación, salvo (solo si lo activas; viene desactivado) el primer correo a tus ★ favoritas, que se programa 60 minutos y puedes cancelarlo (ver §11).
- Nunca se inventan correos, experiencia ni habilidades: el texto se revisa contra tu CV verificado.
- Límites de envío; si hay 2 rebotes (o 3 errores de envío) en 24 h, se pausan los envíos.
- «No contactar» es definitivo para esa empresa.
- Agencias de selección: nunca.
- Las claves y tokens solo en `.env` y `secrets/`, fuera de git.

## 9. Qué pasa con lo que ya hay

- **Se conserva**: las empresas, contactos, correos enviados, respuestas, favoritos, tu perfil, tu CV y la conexión con Gmail.
- **Se convierte**: los borradores y aprobaciones pendientes pasan al estado «Por aprobar» de su empresa, y los enviados a «Enviada».
- **Se borra**: los borradores de candidaturas por portal, que no se enviaron nunca.
- Antes de migrar se hace una copia de la base de datos (`scripts/backup.ps1`).

## 10. Fases de trabajo

> Estado (01/12/2026): las 4 fases están hechas y guardadas en git.

Cada fase termina con los tests en verde, un commit en git y tu comprobación en la app.

1. **Modelo**: el estado de la empresa como dato único, y la migración de los datos actuales.
   *Hecho cuando* cada empresa tiene exactamente un estado y los números cuadran con lo que hay hoy.
2. **Flujo**: unificar la redacción, la aprobación y el envío por empresa; registrar los envíos manuales; quitar el código de portales y CV adaptado.
   *Hecho cuando* una empresa pegada recorre todos los estados en un test, de «Nueva» a «Enviada».
3. **Pantallas**: las 5 pantallas nuevas en español; borrar las antiguas.
   *Hecho cuando* puedes hacer el recorrido completo sin salir de «Inicio» y «Empresas».
4. **Limpieza**: horarios nuevos, Gmail cada 30 min y la guía ([GUIDE.md](GUIDE.md)) reescrita.

## 11. Decisiones (30/11/2026)

1. **Seguimiento**: uno solo, a los 7 días sin respuesta. Si sigue sin contestar, la empresa pasa a «Cerrada».
2. **Límite diario**: 15 correos al día y 5 por hora.
3. **Remoto**: solo empresas con sede en España (más fácil firmar el convenio de prácticas con la universidad).
4. **Empresas grandes**: se incluyen, sin distinción de tamaño.
5. **Envío automático para ★ favoritas** (opcional, desactivado por defecto): su primer correo sale sin aprobación si pasa todos los controles
   (correo público verificado, texto revisado contra tu CV, límites). Antes de salir queda **programado 60 minutos**,
   y en ese tiempo puedes verlo y cancelarlo. El resto de empresas, y todos los seguimientos y respuestas, los apruebas tú.

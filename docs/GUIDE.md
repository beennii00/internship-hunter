# Internship Hunter — guía de uso

La app busca empresas de software en Valencia (o en remoto desde España), consigue un correo público y les
escribe un correo personal pidiendo **prácticas curriculares**. Tú apruebas lo que sale. Qué hace y qué no hace:
[SPEC.md](SPEC.md).

Los comandos se ejecutan desde la carpeta del proyecto (los scripts de `scripts\` son de PowerShell, para Windows).
La instalación paso a paso para cualquier sistema está en el [README](../README.md#quick-start).

---

## 0. Instalación (una vez)

1. `.env`: copia `.env.example` a `.env`. Genera `SECRET_KEY` (cifra el permiso de Gmail guardado) con
   `uv run --directory backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
2. Base de datos: PostgreSQL con `docker compose up -d db`, o SQLite con
   `DATABASE_URL=sqlite:///../data/internship_hunter.db`.
3. IA: Ollama en local (gratis, `ollama pull qwen3:4b`) o una clave de Anthropic / Gemini (sección 7).
4. **Gmail, con tu propio cliente OAuth** (nunca uno compartido):
   - En https://console.cloud.google.com crea un proyecto y activa la **Gmail API**.
   - **Google Auth Platform → Público (Audience)**: tipo **Externo**, estado **Testing (Prueba)**, y añade solo tu
     propia dirección como usuario de prueba. **No publiques la aplicación.**
   - **Clientes → Crear cliente → Aplicación de escritorio**. Descarga el JSON y guárdalo como
     `secrets/google_client.json` (está en `.gitignore`).
   - En la app: **Ajustes → Gmail y servicios → Conectar Gmail**, y acepta en la ventana de Google. Permisos que
     pide: enviar correos y leerlos (`gmail.send`, `gmail.readonly`); el permiso se guarda cifrado en tu PC.
5. **Ajustes → CV**: sube tu CV y pulsa «Leer CV y pasarlo al perfil». Revisa el perfil: solo lo verificado se usa.
6. Opcional en Windows: `powershell -ExecutionPolicy Bypass -File scripts\create-shortcuts.ps1` crea los iconos y
   `scripts\install-autostart.ps1` hace que arranque con Windows.

## 1. Arrancar y parar

- **Arranca sola al encender Windows** (acceso directo «Internship Hunter (auto)» en `Win+R → shell:startup`;
  bórralo para desactivarlo).
- **Abrir la app:** icono **Internship Hunter** del escritorio, o http://localhost:3000 si ya está en marcha.
- **Parar:** icono **Stop Internship Hunter**.
- Si el PC estuvo apagado o suspendido, al volver hace sola las tareas del día que faltaron (lo comprueba cada 30 minutos).
- Si faltan los iconos: `powershell -ExecutionPolicy Bypass -File scripts\create-shortcuts.ps1`.

## 2. El día a día

1. **Inicio («Qué hacer hoy»).** Te dice qué necesita tu atención. Cada número lleva a su lista.
2. **Empresas → Por aprobar.** Abre cada empresa, lee el correo, edítalo si quieres y pulsa **Aprobar y enviar**
   (o **Rechazar**). Sale desde tu Gmail con tu CV adjunto, respetando el límite de 15 al día y 5 por hora.
3. **★ Favoritas.** Si activas **Envío automático a ★ favoritas** (Ajustes → Envío y zonas; viene desactivado), su
   primer correo queda **programado 60 minutos** y en ese tiempo puedes leerlo y pulsar **Cancelar envío**.
   Si no lo activas, también pasan por tu aprobación.
4. **Empresas → Sin contacto / Contacto manual.** Si encuentras su correo (web, LinkedIn…), pégalo en
   **Añadir** dentro de su ficha y pasa a «Lista». Si solo tienen formulario o LinkedIn, usa **Escribirles a mano**:
   genera el texto con el límite de caracteres, cópialo, pégalo en su web y pulsa **Ya lo he enviado**.
5. **Bandeja.** Respuestas recibidas, y los borradores de respuesta y de seguimiento, que siempre apruebas tú.

## 3. Cómo entran empresas nuevas (Añadir empresas)

- **Pegar un anuncio** de LinkedIn, InfoJobs…: en el anuncio Ctrl+A, Ctrl+C; en la app, Ctrl+V. La empresa entra
  como ★ y se le escribe primero. El anuncio solo demuestra que contrata: el correo pide prácticas, no ese puesto.
  Las agencias de selección se detectan y no se contactan. La app no visita esas webs.
- **Añadir a mano:** una empresa por línea («Nombre» o «Nombre, web»).
- **Semillas:** empresas que te gustan; la búsqueda automática busca otras parecidas.
- **Búsqueda automática:** se hace sola cada mañana; también tienes los botones para lanzarla ahora.

Después, todas pasan por lo mismo: se verifica su web, se clasifica el tipo de empresa, se comprueba si está en
Valencia o trabaja en remoto desde España, se busca un correo público y se puntúa.

## 4. Estados de una empresa

| Estado | Significa |
|---|---|
| Nueva | Aún no se ha leído su web |
| Descartada | No encaja (el motivo aparece al lado). Puedes recuperarla desde su ficha |
| Sin contacto | Encaja, pero no tiene correo público |
| Contacto manual | Solo tiene formulario |
| Lista | Encaja y tiene correo: se le redacta el correo la próxima mañana (o pulsa «Redactar correo ahora») |
| Por aprobar | Correo redactado: espera tu aprobación, o está ★ programado |
| Enviada | Esperando respuesta. A los 7 días se prepara **un** seguimiento, que apruebas tú |
| Respondió | Ha contestado: mira la Bandeja |
| Cerrada | Dijo que no, pidió no ser contactada o no respondió en 14 días |

## 5. Horario automático (Ajustes → Envío y zonas)

| Hora | Tarea |
|---|---|
| 07:30 | Buscar anuncios públicos (solo como señal de que contratan) |
| 08:00 | Buscar empresas nuevas y verificar 50 |
| 08:30 | Verificar otras 50 webs y buscar correos (unas 100 al día; primero ★, semillas, Valencia y las que ya tienen web) |
| 08:45 | Puntuar empresas |
| 09:00 | Redactar correos (★ primero, sin pasar del límite diario) y dejarlos por aprobar |
| 17:00 | Preparar seguimientos |
| cada 5 min | Enviar lo aprobado y los ★ cuyo plazo de 60 min terminó |
| cada 30 min | Revisar Gmail: respuestas (también a correos de prácticas que escribiste tú desde Gmail), rebotes y «no me contactes» |

## 6. Ajustes importantes

- **Pausar todo:** botón de emergencia. No sale nada hasta que lo quites.
- **Envíos en pausa por rebotes:** se activa solo si rebotan 2 correos o fallan 3 envíos en 24 h. Revisa las direcciones y desactívalo.
- **Envío automático a ★ favoritas:** desactivado por defecto. Actívalo solo si quieres que el primer correo a una ★
  con correo verificado salga solo tras 60 minutos (puedes cancelarlo).
- **Dominios de confianza:** los correos a esos dominios salen sin pedirte aprobación. Vacío por defecto.
- **Perfil y CV:** los correos solo usan lo que está verificado en tu perfil. Si cambias de CV: Ajustes → CV →
  Subir → «Leer CV y pasarlo al perfil».

## 7. Servicios (archivo `.env`, nunca en git)

| Servicio | Para qué | Ajuste |
|---|---|---|
| Claude (Anthropic) | Leer webs y anuncios, redactar | `LLM_PROVIDER=anthropic`, `LLM_MODEL`, `ANTHROPIC_API_KEY` |
| Gemini (Google, capa gratuita) | Lo mismo, gratis con límites diarios | `LLM_PROVIDER=gemini`, `GEMINI_API_KEY` (aistudio.google.com/apikey), opcional `LLM_MODEL`, `LLM_MODEL_BULK=gemini-3.5-flash-lite` |
| Tavily | Buscar empresas y correos en internet (1.000 gratis/mes) | `SEARCH_PROVIDER=tavily`, `SEARCH_API_KEY` |
| Google Maps | Más empresas de Valencia (opcional, con tope mensual) | `GOOGLE_MAPS_API_KEY`, `GOOGLE_MAPS_MONTHLY_CAP=900` |
| Gmail | Enviar y leer respuestas | `secrets/google_client.json` + `SECRET_KEY` (sección 0) |

**Topes mensuales:** las búsquedas web (Tavily, `TAVILY_MONTHLY_CAP=950`) y las de Google Maps
(`GOOGLE_MAPS_MONTHLY_CAP=900`) llevan un contador mensual en la carpeta `data`. Al llegar al tope se paran hasta el
mes siguiente; nunca se pasa del plan gratuito.

**Si Gmail se desconecta:** Inicio se pone en rojo y te llega un aviso de Windows. Los correos aprobados no se pierden:
esperan. Pulsa **Reconectar Gmail** (en Inicio o en Ajustes → Gmail y servicios), acepta en la ventana de Google que
se abre y salen solos.

**Caduca cada ~7 días:** mientras tu cliente OAuth esté en modo «Testing» (lo recomendado: solo tú tienes acceso),
Google retira el permiso aproximadamente cada 7 días. No pasa nada: los correos aprobados esperan y basta con pulsar
**Reconectar Gmail**. No publiques la aplicación de Google para evitarlo.

**Avisos de Windows:** cuando una empresa responde, cuando hay correos nuevos por aprobar, cuando un ★ queda programado
y si Gmail se desconecta. Al pulsarlos se abre la app en la página adecuada. Se desactivan en Ajustes → Envío y zonas.

**Respuestas:** la app lee las respuestas en el mismo hilo y también los correos nuevos que lleguen de cualquier
empresa a la que hayas escrito (por correo o a mano), aunque te escriba otra persona o un sistema de candidaturas.

## 8. Problemas frecuentes

| Problema | Solución |
|---|---|
| El menú dice «servidor apagado» | Pulsa el icono **Internship Hunter**. Los registros están en `data\logs\` |
| Inicio dice que Gmail está desconectado | Pulsa **Reconectar Gmail** (sección 7) |
| No sale ningún correo | Mira Inicio: ¿envíos en pausa?, ¿límite diario alcanzado (15)?, ¿correos esperando tu aprobación? |
| Una empresa está mal clasificada | Ábrela → «Volver a verificar», o «Descartar» |
| Puerto 8000 o 3000 ocupado | Pulsa **Stop Internship Hunter** y vuelve a arrancar |

## 9. Copias de seguridad y versiones

- **Datos:** copia la carpeta `data` (base de datos y documentos). Haz una copia antes de cada cambio grande.
- **PostgreSQL:** `scripts\backup.ps1` guarda una copia en `data\backups\`; `scripts\restore.ps1 -Dump <archivo>` la restaura.

## 10. Para desarrollar

```powershell
cd backend; uv run pytest -q
```

```powershell
cd frontend; npm run build
```

| Ruta | Qué hay |
|---|---|
| `backend\app\stage.py` | El estado de cada empresa (un único sitio lo decide) |
| `backend\app\pipeline.py` | Redactar, enviar a aprobación, seguimientos |
| `backend\app\services\policy.py` | Reglas de envío (aprobación, ★ programado, límites) |
| `backend\app\companies.py`, `intel.py` | Verificar webs, puntuar, buscar correos |
| `frontend\src\app\` | Las 5 pantallas |
| `docs\SPEC.md` | Qué es la app y las decisiones tomadas |

# Arquitectura

Un solo proceso de Python mantiene una conexión permanente (_gateway_) con Discord y reacciona a eventos. No hay servidor HTTP ni base de datos. Cada módulo de `rakim/events/` atiende un evento; la lógica con reglas vive en módulos que se prueban sin Discord.

```text
Discord gateway ── RakimBot (bot.py) ── events/
                                         ├─ ready          → lee invitaciones, comprueba permisos (health.py), retoma el aviso de bump
                                         ├─ member_join    → log de entrada (invites.py) y saludo (welcome.py)
                                         ├─ member_update  → saludo cuando termina la pantalla de reglas
                                         ├─ member_remove  → log de salida
                                         ├─ stats          → `/invitaciones`: entradas por invitación
                                         ├─ members        → `/miembros`: cuántos eligieron cada opción del Onboarding (members.py)
                                         ├─ status         → `/estado`: permisos, canales e invitaciones
                                         ├─ roulette       → `/ruleta`: un tema al azar (roulette.py)
                                         ├─ daily_topic    → el tema del día en general y `/tema` (daily_topic.py) ── state.py
                                         ├─ greet          → `/saludar`: el saludo a mano (welcome.py)
                                         ├─ profile        → `/perfil`: la tarjeta de miembro (profile.py)
                                         ├─ announcements  → `/anuncio` y la cola de anuncios (announcements.py)
                                         ├─ command_error  → registra los fallos de comandos
                                         └─ message        → detecta el bump (bump.py) ── state.py
                                                            y el mensaje nativo de entrada (welcome.py)
```

## Intents

Un intent le dice a Discord qué eventos enviar. Se piden solo los que las tres funciones necesitan:

| Intent            | Privilegiado | Para qué                                                    | Sin él                                                                              |
| :---------------- | :----------- | :---------------------------------------------------------- | :---------------------------------------------------------------------------------- |
| `guilds`          | No           | Conocer el servidor, sus canales y roles                    | Todo falla                                                                          |
| `members`         | **Sí**       | Entradas, salidas y fin de la pantalla de reglas (`pending`) | No hay log ni saludo                                                                |
| `guild_messages`  | No           | Ver los mensajes de los canales                             | No ve la respuesta de Disboard                                                      |
| `message_content` | **Sí**       | Leer el texto y los embeds de mensajes de otros bots        | Discord los entrega vacíos: no se distingue un bump exitoso del aviso de «espera»   |

Los dos privilegiados se activan en el portal de desarrolladores (Bot > Privileged Gateway Intents) y no exigen verificación con menos de 100 servidores.

**Descartados**: `guild_invites` (solo avisa cuando se crea una invitación; Rakim lee las invitaciones por la API en cada entrada), mensajes directos, presencias y voz.

## Permisos en el servidor

Se invita con `permissions=19488`:

| Permiso            | Para qué                                                                                 |
| :----------------- | :--------------------------------------------------------------------------------------- |
| Ver canales        | Llegar a los canales de bienvenida, logs y bump, y recibir los mensajes de Disboard      |
| Enviar mensajes    | Saludar, registrar y recordar                                                            |
| Insertar enlaces   | Los embeds del log                                                                       |
| Gestionar servidor | Leer las invitaciones y sus usos (no hay otra forma). Sensible: solo para el rol de Rakim |

**Adjuntar archivos** solo hace falta en los canales donde se publiquen anuncios con adjunto (`/anuncio`); no va en `19488`.

**Mencionar @everyone, @here y todos los roles**, solo como permiso del canal general y solo si el tema del día menciona un rol (`DAILY_TOPIC_ROLE_ID`): Discord no tiene un permiso para mencionar un rol concreto. No va en `19488` ni a nivel de servidor. El código igual limita cada envío con `AllowedMentions` al rol configurado, así que el tema del día nunca notifica a `@everyone`. El mismo permiso hace falta en el canal de anuncios para notificar desde `/anuncio` a un rol que no sea mencionable, o a `@everyone`.

El canal de logs es privado: el rol de Rakim necesita acceso explícito. Si hay `BUMP_ROLE_ID` (o `BUMP_USER_ID`, para mencionar a una persona), ese rol debe ser mencionable (así no hace falta el permiso de mencionar todos los roles). No se pide «Leer el historial» porque el bot solo reacciona a eventos nuevos (a confirmar en un servidor de pruebas).

## Bienvenida

`welcome.py`, desde `member_join` y `member_update`. Mientras la persona no acepta las reglas, Discord la marca `pending`; al aceptarlas llega un `member_update` con `pending` pasando de `True` a `False`, y ese es el momento del saludo. Si el servidor no exige reglas, se saluda al entrar. Se ignoran los bots, y un conjunto en memoria evita el saludo doble. El mensaje menciona solo a la persona.

**Orden con el mensaje nativo.** Discord publica su mensaje de entrada («X ha entrado») unos segundos después de `member_update`; si el bot saludara al instante, su saludo saldría antes y la mención podría no resolverse en el cliente de quien entra. Con `WELCOME_WAIT_SYSTEM_MESSAGE=true` (por defecto), `greet_in_order` espera ese mensaje (`MessageType.new_member` en el canal de `WELCOME_CHANNEL_ID`, que debe ser también el canal de mensajes del sistema del servidor) hasta 10 s y, tras él (o al vencer el plazo), deja una pausa de 2,5 s antes de saludar: así quien entra termina de cargar el servidor y la notificación le llega bien. Con `false` (mensajes nativos desactivados) no hay nada que esperar y se aplica una pausa fija de 5 s. El saludo es un mensaje normal, no una respuesta.

**A mano con `/saludar`** (o `@Rakim saludar @persona …`): si Rakim estaba apagado cuando alguien aceptó las reglas, ese saludo no sale después (Discord no repite el `member_update`). El equipo nombra a quién saludar, hasta cinco personas (los comandos híbridos no admiten un número variable de argumentos), y sale un solo mensaje en el general que las menciona a todas; solo cambia la primera línea («¡Bienvenid@s, @a y @b!»). Se omiten los bots, a quien aún está `pending` (el saludo automático le llegará al aceptar) y a quien ya está en el conjunto de saludados; la confirmación dice a quién se saludó y por qué se omitió al resto, sin notificar a nadie. Mismas restricciones que `/estado`. Sin espera ni pausa: la persona ya está dentro y el mensaje nativo salió hace rato.

## Log de entradas y salidas

Un embed en el canal de logs. La entrada muestra miembro, ID, antigüedad de la cuenta e **invitación usada**; la salida, desde cuándo estaba y sus roles.

Discord no informa la invitación usada, así que `invites.py` la deduce: en cada entrada Rakim vuelve a leer los usos y compara con la lectura anterior. Si el contador de una subió (también una creada y usada entre las dos lecturas), esa es; si una desapareció y estaba a un uso de su límite (Discord borra las que se agotan), también. Con varias candidatas o ninguna, el log dice «no se pudo determinar» en vez de adivinar. Las entradas se procesan de una en una. `INVITE_LABELS` da nombres legibles a los códigos.

**Entradas por invitación.** `@Rakim invitaciones` o `/invitaciones` (un comando híbrido, módulo `stats`) lee los usos de las invitaciones en ese momento y los suma por nombre de `INVITE_LABELS` (varios códigos con el mismo nombre se agrupan). La respuesta es un embed con una tabla de barras (conteo y porcentaje por fuente, total y alcance). Por defecto cuenta solo las registradas en `INVITE_LABELS`; con `todas` (o `all`) cuenta también las demás, por su código. Solo responde en `LOG_CHANNEL_ID` o `BUMP_CHANNEL_ID` (así no ensucia el canal de logs) y solo a quien tiene Gestionar servidor, en las dos formas; en otro canal o sin el permiso, con `/` avisa solo a quien lo usó y con mención no responde. El contador es el de Discord: acumulado, incluye a quienes ya salieron, y no guarda historial propio. La forma con mención usa el prefijo y el intent `message_content` ya existentes. La forma `/` exige el alcance `applications.commands` al invitar al bot (no pide permisos nuevos en el servidor) y se publica solo en `GUILD_ID` al arrancar; si falla, se registra y la mención sigue funcionando.

**Límites**: con la invitación vanity, flujos de OAuth o dos entradas casi simultáneas puede no determinarse; las entradas con el bot apagado no se registran; el log no distingue salida voluntaria, expulsión y ban.

## Miembros según el Onboarding

`@Rakim miembros` o `/miembros` (módulo `members`) muestra cuántos miembros actuales eligieron cada opción de cada pregunta del Onboarding. Rakim lee las preguntas de Discord en cada uso (`Guild.onboarding()`, que pide Gestionar servidor, el permiso que ya usa para las invitaciones): no hay IDs que configurar, y si cambian las preguntas, las opciones o sus roles, la tabla lo refleja sola.

- **Una tabla de barras por pregunta que da roles**, titulada con la pregunta, de mayor a menor (a igual cantidad, en el orden del Onboarding) y con las opciones en 0. Las preguntas u opciones que solo llevan a canales no se cuentan.
- **Cada opción se cuenta por su rol propio.** Un rol que dan todas las opciones de la pregunta (como Member en la de etapa) no dice qué se eligió, así que se ignora. El nombre de la fila es el de ese rol («Early Career»), más corto que el texto de la opción, con el emoji de la opción.
- **Quien no tiene ninguna opción** sale como «Sin responder» (quien saltó la pregunta o entró antes de que existiera) o, en las de selección múltiple, «Ninguna». En esas, el título lo aclara: las filas pueden sumar más que el total.
- El porcentaje es sobre el total de miembros contados. No cuenta bots ni a quien aún no acepta las reglas (`pending`).
- **`todos`** (`/miembros alcance:todos`) agrega una tabla con cuántos miembros tiene cada rol del servidor, sin @everyone ni los roles de bots.

Además de leer el Onboarding, usa la lista de miembros que el intent `members` ya mantiene en memoria; no guarda historial. Solo para quien tiene Gestionar servidor, en las dos formas, pero en cualquier canal y con respuesta pública: así se le muestran los números a quien pregunta («¿cuántos de Perú somos?») sin pasar capturas. Es un comando aparte de `/invitaciones` porque cuentan cosas distintas: miembros actuales frente al acumulado de Discord. El cálculo (`members.py`) se prueba sin Discord.

## Perfil

`profile.py` y el comando `/perfil [persona]` (o `@Rakim perfil @persona`). Muestra la tarjeta de miembro de quien lo pide o de la persona nombrada: un embed con su nombre, su avatar y el color de su rol más alto (sin color, el amarillo de la marca).

- **Miembro #N de T**: el puesto por fecha de entrada entre las personas del servidor, sin bots y con quienes aún no aceptan las reglas (así el número no cambia cuando las aceptan). Discord no recuerda a quien salió: si sale alguien que entró antes, el número baja, y quien sale y vuelve pasa al final. T es el total con el que se cuenta, en la misma línea; no hay pie que lo repita.
- **En Chamba desde** y **Cuenta de Discord**: fecha y tiempo transcurrido con las marcas de tiempo de Discord, que cada quien ve en su hora.
- **Respuestas al Onboarding**: un campo por pregunta respondida, titulado con la pregunta y con el rol propio de cada opción elegida, como en `/miembros` (se reutiliza su lectura del Onboarding, con el emoji de cada opción: «🌱 Early Career»). Si no se puede leer el Onboarding, la tarjeta sale sin ellas.
- **Roles**: los demás, de mayor a menor, como menciones (se ven con su color y en un embed no notifican), hasta 12. Sin @everyone, los roles del Onboarding (tampoco Member) ni los de bots o integraciones; el de Booster sí.
- **Fuera, a propósito**: la invitación usada (solo va en el log privado), el ID, la actividad o los mensajes (pedirían leer el historial o guardar contadores) y la presencia (otro intent privilegiado).

Es pública, en cualquier canal y para cualquiera, con un enfriamiento de 30 s por persona (basta para ver cómo cambia la tarjeta tras cambiar un rol). Cada sección lleva su emoji (🏠, 🎂, 🏷️) y los tres primeros en llegar, una medalla en vez de 🏅: es la excepción a «un emoji por mensaje», porque la tarjeta no le habla a nadie, es una ficha para mirar. A un bot o a quien aún no acepta las reglas responde que no hay tarjeta, sin gastar el enfriamiento. Usa la lista de miembros que el intent `members` ya mantiene y `Guild.onboarding()`, que pide Gestionar servidor (el permiso que ya usa): sin intents ni permisos nuevos, sin estado. El cálculo se prueba sin Discord.

## Estado y comprobación inicial

`health.py` revisa, sin hablar con Discord, lo que Rakim necesita: el permiso Gestionar servidor; en cada canal configurado, ver el canal y, donde escribe, enviar mensajes e insertar enlaces, y que cada código de `INVITE_LABELS` coincida con una invitación existente (un código mal escrito es el fallo más fácil de pasar por alto). Se usa en dos sitios:

- **Al arrancar** (`ready`): si algo falla, lo registra en el log y publica el resultado en el canal de logs. Si todo está en orden, solo una línea en el log.
- **`/estado`** (o `@Rakim estado`): la misma comprobación con datos frescos, más la latencia, desde cuándo está activo y el próximo bump. Mismas restricciones que `/invitaciones`; con `/` la respuesta es efímera.

## Ruleta

`roulette.py` y el comando `/ruleta [tema]`. Los temas están en `rakim/roulette.json`, una copia de los `presets` de `src/content/roulette.json` de `Chamba-Lab/home` (8 grupos, 108 temas). Sin `tema` sale uno de todos; con `tema`, del grupo elegido (con `/` el menú ofrece los grupos; con mención se acepta el id o parte del nombre). No repite el último tema que salió en ese canal. Funciona en cualquier canal y para cualquiera, con un enfriamiento de 15 s por canal. No usa permisos ni intents nuevos.

## Tema del día

`daily_topic.py` y el módulo `events/daily_topic`. A las horas de `DAILY_TOPIC_TIMES` (de Lima, UTC-5 fijo: Perú no tiene horario de verano; en la comunidad, una vez al día a las 12:00), Rakim publica en el canal general (`WELCOME_CHANNEL_ID`) una línea con la mención al rol de `DAILY_TOPIC_ROLE_ID` (si existe) y el tema como título de un embed amarillo, con el grupo en el pie (el título no repite «Tema del día», que ya dice la línea). Los temas salen de los grupos de `DAILY_TOPIC_PRESETS` (por defecto Empleabilidad, Rompehielos y Día a día: 36 temas).

- **Ciclo propio**: no repite un tema hasta haber usado todos, y al empezar otra vuelta no repite el último. Es independiente de `/ruleta`. Los temas usados se guardan por texto en el estado, así que sobreviven a un reinicio; al copiar un `roulette.json` nuevo, los temas nuevos entran al ciclo y los borrados se olvidan.
- **A mano con `/tema`** (o `@Rakim tema`): publica ya el siguiente tema del mismo ciclo. Mismas restricciones que `/estado` (canal de logs o de bump, Gestionar servidor); el tema sale en el general y, con `/`, la confirmación es efímera. No reemplaza ni mueve el automático: solo gasta un tema, y el de la hora programada trae otro. Un candado evita que, si coinciden, los dos elijan el mismo tema. Funciona aunque `DAILY_TOPIC_TIMES` esté vacío.
- **Sale siempre a su hora**: no se mira si hubo conversación. Si el bot está apagado a esa hora, ese día no hay tema (no se envía tarde). Un envío fallido se registra y no gasta el tema.
- Con `DAILY_TOPIC_TIMES` vacío la función está apagada. Una hora o un grupo mal escritos hacen fallar el arranque, como el resto de la configuración.
- La comprobación inicial y `/estado` revisan, si la función está activa, que Rakim pueda insertar enlaces en general y que el rol exista y se pueda mencionar ahí.
- Usa `discord.ext.tasks` (el loop atrapa sus errores: uno sin capturar lo detendría hasta el próximo reinicio). Sin intents nuevos.

## Anuncios

`announcements.py`, el módulo `events/announcements` y la consola `announce.py`. `/anuncio crear canal hora adjunto mencion` abre un cuadro para el texto (hasta 2000 caracteres) y lo deja en cola; `pendientes` y `cancelar` la gestionan. La hora es de Lima: vacía es ahora, `00:00` es la próxima vez que sea esa hora, y `2026-12-31 18:00` ese momento. Al crearlo comprueba los permisos en el canal y el tamaño del adjunto.

- **La cola** es la carpeta `announcements/` junto al estado: un JSON por anuncio y su adjunto al lado. Sobrevive a un reinicio. El bot la revisa cada 10 segundos.
- **Una sola vez**: sale de la cola antes de enviarse. Si el envío falla, no se reintenta: avisa en el canal de logs con el texto.
- **Tarde no sale**: si el bot estuvo apagado y pasó más de una hora, avisa en logs en vez de publicar.
- **Menciones**: `mencion` acepta un rol o @everyone, y solo se notifica eso; lo demás que se escriba en el texto no notifica. Al crearlo comprueba que Rakim pueda hacerlo en ese canal.
- **Desde la consola**, el adjunto entra por la entrada estándar (el contenedor es de solo lectura). `--mention` acepta el ID de un rol o `everyone`. No comprueba los permisos del canal:

```bash
docker exec -i rakim-bot python -m rakim.announce add --channel <ID> --at 00:00 --mention everyone --file-name video.mp4 "Texto" < video.mp4
docker exec rakim-bot python -m rakim.announce list
docker exec rakim-bot python -m rakim.announce cancel <código>
```

## Recordatorio de bump

`bump.py`. Llega un mensaje del bot de Disboard (`DISBOARD_BOT_ID`) cuyo texto o embed coincide con `BUMP_SUCCESS_PATTERN`; la respuesta de «espera X minutos» no coincide, así que no reinicia nada. `BumpReminder` guarda `bump_due_at` en el estado y arma una tarea que, al vencer, borra el estado y publica el aviso en el canal de bump (mencionando `BUMP_ROLE_ID`, si existe). Un bump nuevo reemplaza al pendiente. Al arrancar retoma un aviso pendiente; si venció con el bot apagado, avisa al instante, una sola vez. Si el envío falla, no se reintenta (se registra el error).

## Estado y configuración

- **Estado** (`state.py`): un JSON con `bump_due_at` y `used_topics` (los temas del día del ciclo actual), escrito a un archivo aparte y renombrado para que un corte no lo deje a medias. `data/` no se sube al repo; en producción es un volumen.
- **Configuración** (`config.py`): variables de entorno (o `.env`) validadas al arrancar; si falta algo, el proceso termina listando todos los problemas. `.env.example` explica cada una.
- **Textos** (`messages.py`): bienvenida, aviso de bump, tema del día, embeds del log y de los comandos.

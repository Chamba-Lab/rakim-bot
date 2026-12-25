"""Todo lo que Rakim escribe en Discord, para ajustar el tono sin tocar la lógica.

Voz de Rakim: directa, cálida y expresiva (un ¡! cuando toca); a veces gruñona, no siempre.
Español neutro, tuteo y un solo emoji como máximo.
"""

from datetime import UTC, datetime

import discord

from .announcements import Announcement
from .config import Settings
from .health import Check
from .invites import InviteInfo
from .roulette import Preset

GREEN = 0x57F287
RED = 0xED4245
YELLOW = 0xFACC15  # amarillo de la marca

# Tabla de entradas por invitación
MAX_ROWS = 15
NAME_WIDTH = 16
BAR_WIDTH = 10


def mention_list(user_ids: list[int]) -> str:
    """Menciones en una frase: «@a», «@a y @b», «@a, @b y @c»."""
    mentions = [f"<@{i}>" for i in user_ids]
    if len(mentions) == 1:
        return mentions[0]
    return ", ".join(mentions[:-1]) + " y " + mentions[-1]


def welcome(user_ids: list[int], s: Settings) -> str:
    """Borrador del mensaje de bienvenida (el texto final lo define el equipo).

    Con varias personas (saludo a mano con `/saludar`) solo cambia la primera línea:
    el resto sigue en tuteo, como si hablara a cada una.
    """
    greeting = "Bienvenid@" if len(user_ids) == 1 else "Bienvenid@s"
    return (
        f"¡{greeting}, {mention_list(user_ids)}! Soy Rakim, la mascota de esta comunidad: un espacio "
        "chill para conectar, inspirarte y crecer en el mundo tech.\n"
        "\n"
        f"- Cuéntanos de ti en <#{s.intro_channel_id}>: tu nombre, de dónde eres, en qué "
        "trabajas o qué estudias, y tus hobbies e intereses. Lo que quieras compartir.\n"
        "- ¿Quieres que la comunidad le eche un ojo a tu portafolio, GitHub, LinkedIn o "
        f"CV? Pide feedback en <#{s.ask_feedback_channel_id}>.\n"
        f"- Nuestras redes y el blog los encuentras en <#{s.links_channel_id}>.\n"
        "\n"
        "Sírvete un café y ponte a gusto. ☕"
    )


def bump_reminder(role_id: int | None, user_id: int | None, minutes: int) -> str:
    mention = f"<@&{role_id}> " if role_id else ""
    mention += f"<@{user_id}> " if user_id else ""
    return f"{mention}Pasaron {minutes} minutos. Toca hacer `/bump`."


def describe_invites(candidates: list[InviteInfo], labels: dict[str, str]) -> str:
    """Texto del log para la invitación usada (o por qué no se pudo determinar)."""
    if not candidates:
        return (
            "No se pudo determinar (invitación vanity, enlace de otro tipo "
            "o permisos insuficientes)"
        )
    if len(candidates) > 1:
        names = ", ".join(labels.get(i.code, f"`{i.code}`") for i in candidates)
        return f"No se pudo determinar. Posibles: {names}"

    invite = candidates[0]
    name = labels.get(invite.code)
    text = f"{name} (`{invite.code}`)" if name else f"`{invite.code}`"
    if invite.inviter_id:
        text += f" · creada por <@{invite.inviter_id}>"
    return text + f" · {invite.uses} {'uso' if invite.uses == 1 else 'usos'}"


def invite_totals(
    invites: dict[str, InviteInfo], labels: dict[str, str], include_all: bool = False
) -> list[tuple[str, int]]:
    """Entradas por fuente, de mayor a menor: suma los usos de las invitaciones con el mismo nombre.

    Por defecto solo cuenta las registradas en `INVITE_LABELS`; con `include_all`, todas
    (las sin nombre salen con su código).
    """
    totals: dict[str, int] = {}
    for code, label in labels.items():  # las nombradas salen aunque tengan 0 usos
        if code in invites:
            totals.setdefault(label, 0)
    for i in invites.values():
        if i.code not in labels and not include_all:
            continue
        key = labels.get(i.code, i.code)
        totals[key] = totals.get(key, 0) + i.uses
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))


def bar_table(rows: list[tuple[str, int]], total: int) -> str:
    """Tabla de barras en un bloque de código: nombre, barra (relativa a la fila mayor),
    cantidad y porcentaje sobre `total`. Muestra hasta `MAX_ROWS` filas."""
    top = max((n for _, n in rows), default=0)
    shown = rows[:MAX_ROWS]
    width = min(max((len(name) for name, _ in shown), default=0), NAME_WIDTH)
    lines = []
    for name, n in shown:
        filled = round(BAR_WIDTH * n / top) if top else 0
        bar = "█" * filled + "░" * (BAR_WIDTH - filled)
        pct = f"{round(100 * n / total)}%" if total else "0%"
        lines.append(f"{name[:NAME_WIDTH]:<{width}}  {bar}  {n:>4}  {pct:>4}")
    if len(rows) > len(shown):
        lines.append(f"…y {len(rows) - len(shown)} más")
    return "```\n" + "\n".join(lines) + "\n```"


def members_embed(
    sections: list[tuple[str, list[tuple[str, int]]]], total: int
) -> discord.Embed:
    """Cuántos miembros eligieron cada opción del Onboarding: una tabla de barras por
    pregunta (y por roles, si se pidieron)."""
    embed = discord.Embed(title="Miembros", color=YELLOW)
    if not sections:
        embed.description = "El Onboarding no tiene preguntas que den roles."
    for title, rows in sections:
        embed.add_field(name=title[:256], value=bar_table(rows, total), inline=False)
    embed.add_field(name="Total", value=str(total))
    embed.set_footer(text="Sin bots ni quienes aún no aceptan las reglas")
    embed.timestamp = discord.utils.utcnow()
    return embed


def onboarding_unreadable() -> str:
    return "No pude leer el Onboarding. Revisa mis permisos con `/estado`."


def invites_embed(
    invites: dict[str, InviteInfo], labels: dict[str, str], include_all: bool = False
) -> discord.Embed:
    """Tabla con barras de las entradas por invitación, en un embed con el amarillo de la marca."""
    rows = invite_totals(invites, labels, include_all)
    embed = discord.Embed(title="Entradas por invitación", color=YELLOW)
    if not rows:
        embed.description = (
            "No hay invitaciones registradas que contar. "
            "Usa `todas` para ver también las demás."
        )
        return embed

    total = sum(n for _, n in rows)
    embed.description = bar_table(rows, total)
    embed.add_field(name="Total", value=str(total))
    embed.add_field(name="Mostrando", value="todas" if include_all else "registradas")
    embed.set_footer(text="Acumulado de Discord · incluye a quienes ya salieron")
    embed.timestamp = discord.utils.utcnow()
    return embed


def roulette_embed(preset_name: str, topic: str) -> discord.Embed:
    """El tema de la ruleta. El emoji del grupo (viene en su nombre) es el único del mensaje."""
    embed = discord.Embed(
        title="La ruleta dice…", description=f"**{topic}**", color=YELLOW
    )
    embed.set_footer(text=f"{preset_name} · otra vuelta con /ruleta")
    return embed


def daily_topic(role_id: int | None) -> str:
    mention = f"<@&{role_id}> " if role_id else ""
    return f"{mention}¡Tema del día! Responde aquí, aunque sea en una línea."


def daily_topic_embed(preset_name: str, topic: str) -> discord.Embed:
    """El tema del día: la pregunta es el título del embed. «Tema del día» ya lo dice la
    línea de arriba, así que no se repite. El emoji del grupo es el único del mensaje."""
    embed = discord.Embed(title=topic, color=YELLOW)
    embed.set_footer(text=f"{preset_name} · mañana hay otro")
    return embed


def daily_topic_posted(topic: str, channel_id: int) -> str:
    return f"Listo, lo publiqué en <#{channel_id}>: **{topic}**"


def daily_topic_failed() -> str:
    return "No pude publicar el tema. Revisa mis permisos con `/estado`."


def manual_welcome_result(
    greeted: list[int], pending: list[int], already: list[int], channel_id: int
) -> str:
    """Confirmación de `/saludar` para el equipo: a quién saludó y a quién no, y por qué."""
    if greeted:
        lines = [f"Listo, saludé a {mention_list(greeted)} en <#{channel_id}>."]
    else:
        lines = ["No saludé a nadie."]
    if pending:
        lines.append(
            f"Sin aceptar las reglas (el saludo sale solo al aceptarlas): "
            f"{mention_list(pending)}."
        )
    if already:
        lines.append(f"Con saludo ya enviado: {mention_list(already)}.")
    return "\n".join(lines)


def manual_welcome_failed() -> str:
    return "No pude enviar el saludo. Revisa mis permisos con `/estado`."


def announcement_scheduled(item: Announcement, now: bool) -> str:
    if now:
        return f"Listo, sale en <#{item.channel_id}> en unos segundos."
    due = int(item.due_at)
    return (
        f"Listo, sale en <#{item.channel_id}> <t:{due}:R> (<t:{due}:f>, en tu hora).\n"
        f"Para cancelarlo: `/anuncio cancelar {item.id}`"
    )


def announcement_rejected(problem: str) -> str:
    return f"No lo programé: {problem}."


def announcement_list(items: list[Announcement]) -> str:
    """Los pendientes, con el comienzo de cada texto. Muestra los diez más próximos."""
    if not items:
        return "No hay anuncios pendientes."
    lines = []
    for a in items[:10]:
        start = " ".join(a.text.split())
        start = start if len(start) <= 80 else start[:79] + "…"
        extra = " · con adjunto" if a.file_name else ""
        lines.append(
            f"`{a.id}` · <t:{int(a.due_at)}:f> · <#{a.channel_id}>{extra}\n{start}"
        )
    if len(items) > 10:
        lines.append(f"Y {len(items) - 10} más.")
    return "\n".join(lines)


def announcement_cancelled(done: bool) -> str:
    return "Cancelado." if done else "No hay un anuncio pendiente con ese código."


def announcement_failed(item: Announcement, late: bool) -> discord.Embed:
    reason = (
        "Estuve apagado y su hora pasó hace más de una hora."
        if late
        else "Falló el envío. Revisa mis permisos en ese canal."
    )
    embed = discord.Embed(title="Un anuncio no salió", description=item.text, color=RED)
    embed.add_field(name="Canal", value=f"<#{item.channel_id}>")
    embed.add_field(name="Motivo", value=reason)
    return embed


def roulette_unknown(presets: list[Preset]) -> str:
    names = ", ".join(f"`{p.id}`" for p in presets)
    return f"No conozco ese grupo. Prueba con: {names}."


# Roles en la tarjeta de `/perfil`: más que esto ya no se lee de un vistazo.
MAX_PROFILE_ROLES = 12
# Los tres primeros en llegar (entre los actuales) llevan medalla.
PODIUM = {1: "🥇", 2: "🥈", 3: "🥉"}


def profile_embed(
    member: discord.Member,
    rank: int,
    total: int,
    answers: list[tuple[str, list[str]]],
    other_roles: list[discord.Role],
) -> discord.Embed:
    """La tarjeta de miembro. Es la excepción a «un emoji por mensaje»: no le habla a
    nadie, es una ficha para mirar, y un emoji por sección la hace legible de un vistazo."""
    # El color de su rol más alto; sin rol con color, el amarillo de la marca.
    color = member.color.value or YELLOW
    embed = discord.Embed(
        title=member.display_name,
        description=f"{PODIUM.get(rank, '🏅')} Miembro **#{rank}** de {total}",
        color=color,
    )
    embed.set_author(name="Tarjeta de miembro · Chamba Lab")
    embed.set_thumbnail(url=member.display_avatar.url)
    if member.joined_at:
        embed.add_field(name="🏠 En Chamba desde", value=_date(member.joined_at))
    embed.add_field(name="🎂 En Discord desde", value=_date(member.created_at))
    # Las respuestas ya traen el emoji de cada opción del Onboarding (🌱 Early Career).
    for title, labels in answers:
        embed.add_field(name=title[:256], value=" · ".join(labels)[:1024])
    if other_roles:
        # Las menciones de rol en un embed se ven con su color y no notifican a nadie.
        shown = " ".join(r.mention for r in other_roles[:MAX_PROFILE_ROLES])
        if len(other_roles) > MAX_PROFILE_ROLES:
            shown += f" y {len(other_roles) - MAX_PROFILE_ROLES} más"
        embed.add_field(name="🏷️ Roles", value=shown, inline=False)
    return embed


def _date(dt: datetime) -> str:
    """Fecha y tiempo transcurrido; Discord los muestra en la hora de quien mira."""
    return f"{discord.utils.format_dt(dt, 'D')}\n{discord.utils.format_dt(dt, 'R')}"


def profile_bot() -> str:
    return "Los bots no tenemos tarjeta. Ni falta que nos hace."


def profile_pending(user_id: int) -> str:
    return f"<@{user_id}> aún no acepta las reglas: su tarjeta sale después."


def status_embed(
    checks: list[Check],
    latency: float,
    started_at: datetime | None,
    bump_due_at: float | None,
) -> discord.Embed:
    """Estado de Rakim: una línea por comprobación, y los datos del proceso."""
    ok = all(c.ok for c in checks)
    embed = discord.Embed(
        title="Estado de Rakim" if ok else "Rakim tiene pendientes",
        color=GREEN if ok else RED,
    )
    embed.description = "\n".join(
        f"{'✔' if c.ok else '✘'} **{c.name}**" + (f": {c.detail}" if c.detail else "")
        for c in checks
    )
    embed.add_field(name="Latencia", value=f"{latency * 1000:.0f} ms")
    if started_at:
        embed.add_field(name="Activo desde", value=_when(started_at))
    due = (
        _when(datetime.fromtimestamp(bump_due_at, tz=UTC))
        if bump_due_at
        else "sin aviso pendiente"
    )
    embed.add_field(name="Próximo bump", value=due)
    embed.timestamp = discord.utils.utcnow()
    return embed


def _when(dt: datetime) -> str:
    """Marca de tiempo de Discord: cada persona la ve en su hora local."""
    return discord.utils.format_dt(dt, "R")


def join_embed(member: discord.Member, invite_text: str) -> discord.Embed:
    embed = discord.Embed(
        title="Entró un bot" if member.bot else "Entró un miembro", color=GREEN
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="Miembro", value=f"{member.mention} ({member})", inline=False)
    embed.add_field(name="ID", value=str(member.id))
    embed.add_field(name="Cuenta creada", value=_when(member.created_at))
    embed.add_field(name="Invitación", value=invite_text, inline=False)
    embed.timestamp = discord.utils.utcnow()
    return embed


def leave_embed(member: discord.Member) -> discord.Embed:
    roles = [r.name for r in member.roles if not r.is_default()]
    embed = discord.Embed(
        title="Salió un bot" if member.bot else "Salió un miembro", color=RED
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="Miembro", value=f"{member.mention} ({member})", inline=False)
    embed.add_field(name="ID", value=str(member.id))
    embed.add_field(
        name="Se unió",
        value=_when(member.joined_at) if member.joined_at else "Desconocido",
    )
    embed.add_field(name="Roles", value=", ".join(roles) or "Ninguno", inline=False)
    embed.timestamp = discord.utils.utcnow()
    return embed

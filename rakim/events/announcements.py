import logging
from datetime import UTC, datetime
from typing import Any

import discord
from discord import app_commands
from discord.ext import tasks

from .. import messages
from ..announcements import MAX_DELAY, MAX_TEXT, Announcement, parse_when
from ..bot import RakimBot
from ..health import PERMISSION_NAMES

log = logging.getLogger("rakim")


async def setup(bot: RakimBot) -> None:
    # Solo con `/`: el cuadro para escribir el texto no se puede abrir desde una mención.
    group = app_commands.Group(
        name="anuncio",
        description="Publica o programa un mensaje de Rakim",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    @group.command(name="crear", description="Escribe un anuncio para ahora o después")
    @app_commands.describe(
        canal="Dónde se publica",
        hora="Hora de Lima: 00:00 o 2026-12-31 18:00. Vacío: ahora",
        adjunto="Un video o una imagen (opcional)",
        mencion="A quién notificar: un rol o @everyone (opcional)",
    )
    async def crear(
        interaction: discord.Interaction,
        canal: discord.TextChannel,
        hora: str = "",
        adjunto: discord.Attachment | None = None,
        mencion: discord.Role | None = None,
    ) -> None:
        if not await allowed(bot, interaction):
            return
        problem = channel_problem(canal, adjunto, mencion)
        try:
            parse_when(hora, datetime.now(UTC))
        except ValueError as e:
            problem = str(e)
        if problem:
            await interaction.response.send_message(
                messages.announcement_rejected(problem), ephemeral=True
            )
            return
        await interaction.response.send_modal(
            TextModal(bot, canal, hora, adjunto, mencion)
        )

    @group.command(name="pendientes", description="Los anuncios que faltan por salir")
    async def pendientes(interaction: discord.Interaction) -> None:
        if await allowed(bot, interaction):
            await interaction.response.send_message(
                messages.announcement_list(bot.announcements.pending()), ephemeral=True
            )

    @group.command(name="cancelar", description="Cancela un anuncio pendiente")
    @app_commands.describe(id="El código que muestra /anuncio pendientes")
    async def cancelar(interaction: discord.Interaction, id: str) -> None:
        if await allowed(bot, interaction):
            done = bot.announcements.cancel(id.strip())
            await interaction.response.send_message(
                messages.announcement_cancelled(done), ephemeral=True
            )

    bot.tree.add_command(group)

    # Se mira la cola cada pocos segundos, en vez de armar una tarea por anuncio, porque la
    # consola también escribe en ella desde otro proceso.
    @tasks.loop(seconds=10)
    async def publish() -> None:
        try:
            await publish_due(bot, datetime.now(UTC).timestamp())
        except Exception:
            # Una excepción sin capturar detendría el loop hasta el próximo reinicio.
            log.exception("Falló la revisión de anuncios")

    @publish.before_loop
    async def wait_until_ready() -> None:
        await bot.wait_until_ready()

    publish.start()


class TextModal(discord.ui.Modal, title="Anuncio"):
    text: discord.ui.TextInput[TextModal] = discord.ui.TextInput(
        label="Texto del anuncio",
        style=discord.TextStyle.paragraph,
        max_length=MAX_TEXT,
    )

    def __init__(
        self,
        bot: RakimBot,
        channel: discord.TextChannel,
        when: str,
        attachment: discord.Attachment | None,
        mention: discord.Role | None,
    ):
        super().__init__()
        self.bot = bot
        self.channel = channel
        self.when = when
        self.attachment = attachment
        self.mention = mention

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Descargar un video puede pasar de los 3 s que da Discord para responder.
        await interaction.response.defer(ephemeral=True)
        file = self.attachment
        try:
            # La hora se calcula de nuevo: pudo pasar mientras se escribía el texto.
            due = parse_when(self.when, datetime.now(UTC)).timestamp()
            item = self.bot.announcements.add(
                self.channel.id,
                self.text.value,
                due,
                file.filename if file else None,
                await file.read() if file else b"",
                self.mention.id if self.mention else None,
            )
        except ValueError as e:
            await interaction.followup.send(
                messages.announcement_rejected(str(e)), ephemeral=True
            )
            return
        await interaction.followup.send(
            messages.announcement_scheduled(item, now=not self.when.strip()),
            ephemeral=True,
        )

    async def on_error(  # type: ignore[override]  # un Modal no recibe el tercer argumento
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        log.error("No se pudo programar el anuncio", exc_info=error)
        await interaction.followup.send(
            messages.announcement_rejected("algo falló, mira el log"), ephemeral=True
        )


async def allowed(bot: RakimBot, interaction: discord.Interaction) -> bool:
    """Las mismas restricciones que `/estado`. El permiso se comprueba también aquí: el del
    comando se puede cambiar desde los ajustes del servidor."""
    if interaction.guild_id != bot.settings.guild_id:
        return False
    if not interaction.permissions.manage_guild:
        problem = "Necesitas el permiso Gestionar servidor."
    elif not bot.in_staff_channel(interaction.channel_id or 0):
        problem = "Este comando solo funciona en el canal de logs o en el de bump."
    else:
        return True
    await interaction.response.send_message(problem, ephemeral=True)
    return False


def channel_problem(
    channel: discord.TextChannel,
    attachment: discord.Attachment | None,
    mention: discord.Role | None,
) -> str | None:
    """Lo que impediría publicar, para saberlo al programar y no a la hora de salir."""
    perms = channel.permissions_for(channel.guild.me)
    needed = ["view_channel", "send_messages"] + (
        ["attach_files"] if attachment else []
    )
    missing = [PERMISSION_NAMES[p] for p in needed if not getattr(perms, p)]
    if missing:
        return f"en ese canal me falta {', '.join(missing)}"
    # Sin esto el anuncio sale igual, pero la mención no notifica a nadie.
    if mention and not (mention.mentionable or perms.mention_everyone):
        return (
            "ahí no puedo notificar a ese rol: me falta «Mencionar @everyone, @here y "
            "todos los roles»"
        )
    if attachment and attachment.size > channel.guild.filesize_limit:
        limit = channel.guild.filesize_limit // 1024**2
        return f"el adjunto pasa de {limit} MB, el límite del servidor"
    return None


async def publish_due(bot: RakimBot, now: float) -> None:
    """Publica los anuncios cuya hora llegó, cada uno una sola vez."""
    for item in bot.announcements.pending():
        # Se saca de la cola antes de enviar: un fallo a medias no lo publica dos veces.
        if item.due_at > now or not bot.announcements.take(item):
            continue
        try:
            if now - item.due_at > MAX_DELAY:
                log.warning("Anuncio %s vencido, no se publica", item.id)
                await report_failure(bot, item, late=True)
            else:
                await send(bot, item)
                log.info("Anuncio %s publicado", item.id)
        except Exception:
            log.exception("No se pudo publicar el anuncio %s", item.id)
            await report_failure(bot, item, late=False)
        finally:
            bot.announcements.discard_attachment(item)


async def send(bot: RakimBot, item: Announcement) -> None:
    guild_id = bot.settings.guild_id
    mention = item.mention_id
    # Solo se notifica lo elegido al programar. Una mención escrita dentro del texto no
    # notifica, salvo que sea la misma.
    allowed = discord.AllowedMentions(
        everyone=mention == guild_id,
        roles=[discord.Object(mention)] if mention and mention != guild_id else False,
        users=False,
    )
    kwargs: dict[str, Any] = {
        "content": item.content(guild_id),
        "allowed_mentions": allowed,
    }
    if item.file_name:
        path = bot.announcements.attachment(item)
        kwargs["file"] = discord.File(path, item.file_name)
    await bot.send(item.channel_id, **kwargs)


async def report_failure(bot: RakimBot, item: Announcement, late: bool) -> None:
    """Avisa en el canal de logs, con el texto, para poder publicarlo a mano."""
    try:
        await bot.send(
            bot.settings.log_channel_id, embed=messages.announcement_failed(item, late)
        )
    except Exception:
        log.exception("No se pudo avisar del anuncio %s", item.id)

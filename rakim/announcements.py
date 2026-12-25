"""Los anuncios programados: qué se publica, dónde y a qué hora. No depende de Discord.

La cola es una carpeta junto al estado, con un JSON por anuncio (y su adjunto al lado). Va
aparte de `state.json` porque la escriben dos procesos: el bot (`/anuncio`) y la consola
(`python -m rakim.announce`). Con un archivo por anuncio ninguno pisa lo del otro.
"""

import json
import logging
import os
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from .daily_topic import LIMA

log = logging.getLogger("rakim")

MAX_TEXT = 2000  # límite de Discord por mensaje
# Un saludo de medianoche no tiene sentido a la mañana siguiente: si el bot estuvo apagado
# más que esto, el anuncio no sale y se avisa en el canal de logs.
MAX_DELAY = 3600.0


@dataclass(frozen=True)
class Announcement:
    id: str
    channel_id: int
    text: str
    due_at: float
    file_name: str | None = None
    # El rol que se notifica. El ID del propio servidor es el rol @everyone (así lo trata
    # Discord), y no hace falta otro campo para ese caso.
    mention_id: int | None = None

    def content(self, guild_id: int) -> str:
        """El mensaje tal como se publica, con la mención delante."""
        if self.mention_id is None:
            return self.text
        everyone = self.mention_id == guild_id
        mention = "@everyone" if everyone else f"<@&{self.mention_id}>"
        return f"{mention} {self.text}".strip()


def parse_when(text: str, now: datetime) -> datetime:
    """Hora de Lima: vacío es ahora; «00:00», la próxima vez que sea esa hora;
    «2026-12-31 18:00», ese momento."""
    text = text.strip()
    now = now.astimezone(LIMA)
    if not text:
        return now
    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        try:
            hour, minute = map(int, text.split(":"))
            when = datetime.combine(now.date(), time(hour, minute), LIMA)
        except ValueError as e:
            raise ValueError(f"hora no válida: {text!r}") from e
        return when if when > now else when + timedelta(days=1)
    try:
        when = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=LIMA)
    except ValueError as e:
        raise ValueError(
            f"hora no válida: {text!r} (usa HH:MM o AAAA-MM-DD HH:MM)"
        ) from e
    if when <= now:
        raise ValueError(f"{text} ya pasó en Lima")
    return when


class AnnouncementQueue:
    def __init__(self, folder: Path):
        self.folder = folder

    def add(
        self,
        channel_id: int,
        text: str,
        due_at: float,
        file_name: str | None = None,
        data: bytes = b"",
        mention_id: int | None = None,
    ) -> Announcement:
        text = text.strip()
        if not text and not file_name:
            raise ValueError("hace falta un texto o un adjunto")
        if file_name and not data:
            raise ValueError("el adjunto está vacío")
        item = Announcement(
            secrets.token_hex(3), channel_id, text, due_at, file_name, mention_id
        )
        # La mención también cuenta para el límite.
        if len(item.content(guild_id=0)) > MAX_TEXT:
            raise ValueError(f"el texto y la mención pasan de {MAX_TEXT} caracteres")
        self.folder.mkdir(parents=True, exist_ok=True)
        # El adjunto primero y el JSON al final, con un cambio de nombre: el bot nunca ve
        # un anuncio a medio escribir.
        if file_name:
            self.attachment(item).write_bytes(data)
        temp = self.folder / f"{item.id}.tmp"
        temp.write_text(json.dumps(asdict(item)), encoding="utf-8")
        os.replace(temp, self._entry(item.id))
        return item

    def pending(self) -> list[Announcement]:
        """Los que faltan por salir, del más próximo al más lejano."""
        items = []
        for path in self.folder.glob("*.json"):
            try:
                items.append(Announcement(**json.loads(path.read_text("utf-8"))))
            except FileNotFoundError:
                continue  # se canceló entre el listado y la lectura
            except OSError, ValueError, TypeError:
                log.exception("Anuncio ilegible, se aparta: %s", path.name)
                path.rename(path.with_suffix(".bad"))
        return sorted(items, key=lambda a: a.due_at)

    def take(self, item: Announcement) -> bool:
        """Lo saca de la cola. False si ya no estaba (se canceló o ya salió)."""
        try:
            self._entry(item.id).unlink()
        except FileNotFoundError:
            return False
        return True

    def cancel(self, item_id: str) -> bool:
        for item in self.pending():
            if item.id == item_id and self.take(item):
                self.discard_attachment(item)
                return True
        return False

    def attachment(self, item: Announcement) -> Path:
        return self.folder / f"{item.id}.bin"

    def discard_attachment(self, item: Announcement) -> None:
        self.attachment(item).unlink(missing_ok=True)

    def _entry(self, item_id: str) -> Path:
        return self.folder / f"{item_id}.json"

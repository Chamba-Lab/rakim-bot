"""Programa anuncios desde la consola, con la misma cola que `/anuncio`. El bot los publica.

El adjunto entra por la entrada estándar: el contenedor es de solo lectura y `docker cp`
no puede copiarle archivos.

    docker exec -i rakim-bot python -m rakim.announce add --channel ID --at 00:00 \\
        --mention everyone --file-name video.mp4 "Texto" < video.mp4
"""

import argparse
import sys
from datetime import UTC, datetime

from .announcements import AnnouncementQueue, parse_when
from .config import Settings
from .daily_topic import LIMA


def run(queue: AnnouncementQueue, guild_id: int, argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m rakim.announce")
    actions = parser.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="programa un anuncio")
    add.add_argument("text")
    add.add_argument("--channel", type=int, required=True, help="ID del canal")
    add.add_argument("--at", default="", help="hora de Lima; sin ella, ahora")
    add.add_argument("--file-name", help="nombre del adjunto (llega por stdin)")
    add.add_argument("--mention", help="ID del rol a notificar, o «everyone»")
    actions.add_parser("list", help="muestra los pendientes")
    cancel = actions.add_parser("cancel", help="cancela uno")
    cancel.add_argument("id")
    args = parser.parse_args(argv)

    if args.action == "add":
        try:
            due = parse_when(args.at, datetime.now(UTC))
            data = sys.stdin.buffer.read() if args.file_name else b""
            mention = guild_id if args.mention == "everyone" else args.mention
            item = queue.add(
                args.channel,
                args.text,
                due.timestamp(),
                args.file_name,
                data,
                int(mention) if mention else None,
            )
        except ValueError as e:
            sys.exit(f"No se programó: {e}")
        print(f"{item.id} programado para {due:%Y-%m-%d %H:%M} (Lima)")
    elif args.action == "list":
        for item in queue.pending():
            due = datetime.fromtimestamp(item.due_at, LIMA)
            print(
                f"{item.id} · {due:%Y-%m-%d %H:%M} · canal {item.channel_id} · "
                f"adjunto: {item.file_name or 'no'}\n{item.content(guild_id)}\n"
            )
    elif not queue.cancel(args.id):
        sys.exit(f"No hay un anuncio pendiente con id {args.id}")
    else:
        print(f"{args.id} cancelado")


if __name__ == "__main__":
    settings = Settings()
    run(AnnouncementQueue(settings.announcements_path), settings.guild_id)

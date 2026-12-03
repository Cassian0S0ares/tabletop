"""Prepara o teste de carga leve (RNF-P01): mesas com 7 participantes e sessões de login.

Só roda com DJANGO_DEBUG=true: cria usuários e sessões válidas, então nunca em produção.
Uso: python manage.py preparar_carga > carga.json && node scripts/carga.mjs carga.json
"""

import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from django.urls import reverse

from apps.board.services import items
from apps.tables import services as table_services
from apps.tables.models import Table

DOMAIN = "carga.invalid"  # domínio reservado: nenhum e-mail sai daqui


class Command(BaseCommand):
    help = "Cria mesas de carga (mestre + 6 jogadores cada) e imprime as sessões em JSON."

    def add_arguments(self, parser):
        parser.add_argument("--mesas", type=int, default=2)
        parser.add_argument("--jogadores", type=int, default=6)
        parser.add_argument("--base", default="http://127.0.0.1:8000")

    def handle(self, *args, mesas, jogadores, base, **options):
        if not settings.DEBUG:
            raise CommandError("Só em desenvolvimento (DJANGO_DEBUG=true): cria sessões válidas.")
        if jogadores > settings.TABLE_MAX_PLAYERS:
            raise CommandError(f"No máximo {settings.TABLE_MAX_PLAYERS} jogadores por mesa.")
        User = get_user_model()
        # Rodada anterior: as mesas primeiro (o dono é protegido), depois os usuários
        old = User.objects.filter(email__endswith=f"@{DOMAIN}")
        Table.objects.filter(owner__in=old).delete()
        old.delete()

        def person(label):
            user = User.objects.create_user(
                f"{label}@{DOMAIN}", None, display_name=label[:30], email_verified=True
            )
            client = Client()
            client.force_login(user, backend="apps.accounts.backends.EmailBackend")
            return user, client.cookies[settings.SESSION_COOKIE_NAME].value

        tables = []
        for t in range(mesas):
            dm_user, dm_session = person(f"mestre{t}")
            table = table_services.create_table(dm_user, f"Carga {t + 1}")
            dm = table_services.get_active_member(dm_user, table.pk)
            invite = table_services.create_invite(dm)
            clients = [{"session": dm_session, "token": None}]
            for n in range(jogadores):
                user, session = person(f"jogador{t}-{n}")
                member, _ = table_services.join_with_code(user, invite.code)
                token, _ = items.create_item(
                    dm,
                    {
                        "kind": "token",
                        "name": f"J{n}",
                        "x": 1 + n * 2,
                        "y": 1,
                        "controller_ids": [str(member.pk)],
                    },
                )
                clients.append({"session": session, "token": str(token.pk)})
            # Para o roteiro móvel: um token travado (só o mestre move) e alguém que ainda vai
            # entrar pelo link de convite
            locked, _ = items.create_item(
                dm, {"kind": "token", "name": "Pedra", "x": 2, "y": 8, "locked": True}
            )
            _guest, guest_session = person(f"visitante{t}")
            tables.append(
                {
                    "id": str(table.pk),
                    "clients": clients,
                    "locked_token": str(locked.pk),
                    "join_path": reverse("tables:join", args=[invite.code]),
                    "guest": guest_session,
                }
            )
        self.stdout.write(json.dumps({"base": base, "tables": tables}))

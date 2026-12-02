# Tabletop

Tabletop virtual para RPG de mesa (D&D 5e, edição de 2024) feito em Django: mapa em grade, tokens e
sincronização em tempo real entre mestre e jogadores. Especificação completa em
[`docs/ESPECIFICACAO.md`](docs/ESPECIFICACAO.md).

## Estado atual

| Fase | Conteúdo | Situação |
|---|---|---|
| 0 | Fundação (projeto, CI, banco, `/saude/`) | feita |
| 1 | Contas, mesas e convites | feita |
| 2 | Mapa, itens e painel do mestre | feita  |
| 3 | Tempo real e movimentação | feita (C7 é coberto nos testes de mesas; C8 depende das áreas da Fase 4) |
| 4 | Áreas de efeito | a fazer |
| 5 | Acabamento e entrega | a fazer |

## Como rodar (atalho)

```powershell
run.bat            # Windows (duplo clique também funciona)
./run.sh           # Linux, macOS ou Git Bash
./run.sh 9000      # outra porta (o padrão é 8000)
```

Na primeira vez o script cria o `.venv`, instala as dependências, cria o `.env` (com SQLite local,
sem precisar do Supabase) e aplica as migrações. Depois é só rodar de novo. Acesse
`http://localhost:8000/`.

## Como rodar (passo a passo, Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env      # depois edite o .env (veja abaixo)
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver
```

Em Linux/macOS, troque `.venv\Scripts\python` por `.venv/bin/python` e `copy` por `cp`.

### Configuração (`.env`)

- `DJANGO_SECRET_KEY`: obrigatória fora do modo debug.
- `DATABASE_URL`: PostgreSQL do Supabase. Troque `[YOUR-DATABASE-PASSWORD]` pela senha do banco.
  Se estiver vazia, o projeto usa SQLite local (`db.sqlite3`). Se a conexão direta do Supabase
  falhar, use a string do *Session pooler* mostrada no painel (a conexão direta é IPv6).
- `REDIS_URL`: vazio = camada de canais e cache em memória (serve com 1 processo). Com mais de
  um processo em produção, o Redis é obrigatório: ele guarda os *leases* de arrasto e a
  deduplicação de comandos, além de levar os eventos entre processos.
- `EMAIL_HOST` e relacionados: vazio = e-mails (verificação, redefinição de senha) saem no console.

O arquivo `.env` está no `.gitignore`. **Nunca** faça commit dele.

## Testes e qualidade

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
```

Os testes usam SQLite em memória por padrão e **nunca** tocam o banco do `.env`. Para rodar contra
PostgreSQL, defina `TEST_DATABASE_URL`. O CI (GitHub Actions) faz isso.

## Estrutura

```
config/          settings, urls, asgi
apps/accounts/   usuário (login por e-mail), verificação de e-mail
apps/tables/     mesas, participantes, convites (regras em services.py)
apps/board/      mapas, itens, imagens (services/, permissions.py, api.py)
apps/core/       /saude/
templates/ static/ (js/board = tabuleiro em canvas) tests/ docs/
```

As regras de negócio e de autorização ficam em `services.py`, e as views só chamam os serviços.
Isso permite reaproveitar as mesmas regras nos consumers WebSocket.

## Tempo real (WebSocket `/ws/mesas/<id>/`)

- Ao conectar (e a cada `sync.request`) o servidor manda `state.snapshot`. Depois chegam os
  eventos persistentes (`item.updated`, `item.deleted`, `members.updated`), cada um com o `seq`
  da mesa; o cliente (`static/js/board/live.js`) aplica em ordem, ignora repetidos e pede um
  snapshot novo quando há lacuna.
- Movimento: `item.grab` (pede o *lease*; o mestre pode tomá-lo) → `item.drag` (efêmero, sem
  banco) → `item.move` (grava, responde `ack`/`error` e é idempotente pelo `id` do comando).
  As demais edições continuam por HTTP e também chegam a todos pelo WebSocket.
- Presença por aba (`board.Connection`): duas abas contam como uma pessoa.
- Sem conexão a interface fica em somente leitura e reconecta sozinha com *backoff*.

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
| 3 | Tempo real e movimentação | em andamento: WebSocket já difunde itens e o arrasto ao vivo; faltam presença, reconexão com contagem de eventos e cenários de conflito |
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
- `REDIS_URL`: vazio = camada de canais em memória (serve com 1 processo). Redis só é
  necessário a partir da Fase 3 em produção.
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
Isso permite reaproveitar as mesmas regras nos consumers WebSocket da Fase 3.

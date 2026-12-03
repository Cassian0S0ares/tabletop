# Implantação

Guia para colocar o Tabletop no ar para uma mesa de verdade. O servidor de desenvolvimento
(`run.sh`, `run.bat`, `manage.py runserver`) **não** serve para produção.

## Peças

| Peça | Para quê | Observação |
| :--- | :--- | :--- |
| Daphne (ASGI) | HTTP e WebSocket do Django | Já vem com `channels[daphne]` |
| PostgreSQL | Banco | `DATABASE_URL`; o SQLite não aguenta vários processos escrevendo |
| Redis | Camada de canais e cache (leases, idempotência, varredura das áreas) | `REDIS_URL`; **obrigatório** com mais de um processo |
| Proxy reverso (nginx, Caddy…) | HTTPS/WSS e cabeçalhos `Upgrade` | O WebSocket precisa passar pelo proxy |
| Disco persistente | Imagens enviadas (`media/`) | Fora do diretório do código, com backup |

## Variáveis de ambiente

Copie `.env.example` para `.env` (ou configure no painel do provedor). Em produção:

| Variável | Valor |
| :--- | :--- |
| `DJANGO_DEBUG` | `false` |
| `DJANGO_SECRET_KEY` | Chave longa e aleatória: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DJANGO_ALLOWED_HOSTS` | O domínio, ex.: `mesa.exemplo.com` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Com esquema, ex.: `https://mesa.exemplo.com` |
| `DATABASE_URL` | `postgresql://usuario:senha@host:5432/banco` |
| `REDIS_URL` | `redis://host:6379/0` |
| `EMAIL_*`, `DEFAULT_FROM_EMAIL` | SMTP real (confirmação de e-mail e redefinição de senha) |
| `DJANGO_SECURE_SSL_REDIRECT` | `true` quando o proxy não redireciona HTTP → HTTPS sozinho |
| `DJANGO_SECURE_HSTS_SECONDS` | Ligue **depois** de confirmar o HTTPS. Comece com `300`, depois `31536000` |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | `true` só se todos os subdomínios tiverem HTTPS |

Sem `DEBUG`, os cookies de sessão e CSRF ficam `Secure` e o Django confia no cabeçalho
`X-Forwarded-Proto: https` do proxy. A CSP, `X-Frame-Options`, `Permissions-Policy` e o restante
dos cabeçalhos de segurança valem em todos os ambientes.

## Passo a passo

```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy          # sobram só HSTS/SSL_REDIRECT se ainda não ligou
daphne -b 127.0.0.1 -p 8000 config.asgi:application
```

Mantenha o Daphne rodando com o gerenciador do sistema (systemd, Supervisor, o do provedor). Os
arquivos estáticos são servidos pelo próprio app (WhiteNoise); as imagens enviadas passam por
uma view que confere se a pessoa participa da mesa (não as sirva direto pelo proxy).

Para mais de um processo (ou mais de uma máquina), use o **mesmo** Redis em todos: é por ele que
os eventos de uma conexão chegam às outras.

## Proxy reverso (nginx)

```nginx
server {
    listen 443 ssl;
    server_name mesa.exemplo.com;
    # ssl_certificate / ssl_certificate_key: do seu certificado (ex.: Let's Encrypt)

    client_max_body_size 12m;   # acima do limite de upload do app

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        # WebSocket (/ws/mesas/<id>/)
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120s;  # o cliente pinga a cada 25 s
    }
}

server {
    listen 80;
    server_name mesa.exemplo.com;
    return 301 https://$host$request_uri;
}
```

Com Caddy, `reverse_proxy 127.0.0.1:8000` já cuida do HTTPS, dos cabeçalhos e do WebSocket.

## Conferir depois de subir

1. `https://mesa.exemplo.com/saude/` responde `{"status": "ok", "banco": true}`.
2. Abra uma mesa em dois navegadores: o indicador fica verde ("Conectado") e um movimento aparece
   no outro. Se ficar em "Reconectando…", o proxy não está repassando o `Upgrade` do WebSocket.
3. No console do navegador não deve aparecer nenhum bloqueio de *Content-Security-Policy*.
4. Rode o roteiro móvel (abaixo) num Android e num iPhone de verdade.

## Testes além do `pytest`

Ficam em `scripts/` e usam um servidor em **modo de desenvolvimento** (`DJANGO_DEBUG=true`):
`preparar_carga` cria usuários e sessões válidas, por isso se recusa a rodar com o `DEBUG`
desligado. Requerem Node 22 ou mais recente e, os dois últimos, o Google Chrome (ou defina
`CHROME` com o caminho do navegador).

```bash
python manage.py runserver 127.0.0.1:8000        # em outro terminal

# Carga leve (RNF-P01): 2 mesas × 7 conexões; meta p95 ≤ 300 ms
python manage.py preparar_carga --base http://127.0.0.1:8000 > carga.json
node scripts/carga.mjs carga.json 20 4

# Ponta a ponta (RNF-Q07): mestre move → jogador vê; queda de rede e reconexão
python manage.py preparar_carga --mesas 1 --jogadores 1 --base http://127.0.0.1:8000 > e2e.json
node scripts/e2e.mjs e2e.json

# Roteiro móvel emulado (§9.4): toque, pinça, cone, modo avião
python manage.py preparar_carga --mesas 1 --jogadores 1 --base http://127.0.0.1:8000 > e2e.json
node scripts/aceite-movel.mjs e2e.json
```

Cada rodada do `preparar_carga` apaga as mesas e os usuários de teste da rodada anterior (e-mails
em `@carga.invalid`). Os arquivos `.json` contêm sessões de login: não os publique.

### Roteiro móvel em aparelhos de verdade (§9.4)

O script acima emula um celular no Chrome; Safari no iPhone e Chrome no Android ainda precisam
ser conferidos à mão, **sem recarregar a página** em nenhum passo:

- [ ] Entrar na mesa pelo link de convite.
- [ ] Arrastar o próprio token 5 quadrados.
- [ ] Tentar arrastar um token travado: não move e aparece o aviso.
- [ ] Pinça para ampliar; dois dedos para deslocar o mapa.
- [ ] Criar um cone de 3 quadrados (◎ Área) e confirmar.
- [ ] Modo avião por 15 s: a faixa "somente leitura" aparece; ao voltar, reconecta sozinho.

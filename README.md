<div align="center">
  <img src="docs/assets/tabletop-banner.svg" alt="Tabletop — Virtual tabletop para D&D 5e" width="100%">

  <p>
    <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-29463D?style=flat-square&amp;logo=python&amp;logoColor=F1D3A1">
    <img alt="Django 6" src="https://img.shields.io/badge/Django-6.0-29463D?style=flat-square&amp;logo=django&amp;logoColor=F1D3A1">
    <img alt="WebSocket" src="https://img.shields.io/badge/WebSocket-tempo%20real-755533?style=flat-square">
    <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-banco-29463D?style=flat-square&amp;logo=postgresql&amp;logoColor=F1D3A1">
    <img alt="D&D 2024" src="https://img.shields.io/badge/D%26D-5e%20%7C%202024-783D42?style=flat-square">
  </p>

  <strong>Uma mesa virtual para jogar RPG de mesa com seus amigos.</strong>

  <p><a href="#aventura">A aventura</a> · <a href="#como-rodar">Como rodar</a> · <a href="#diario-da-campanha">Roadmap</a> · <a href="#arquitetura">Arquitetura</a> · <a href="docs/ESPECIFICACAO.md">Especificação</a></p>
</div>

---

<a name="aventura"></a>

## <img src="docs/assets/icons/map.svg" width="18" height="18" alt=""> A aventura

O **Tabletop** é uma aplicação web de RPG de mesa (*Virtual Tabletop*, ou VTT), criada para facilitar sessões de **Dungeons & Dragons 5e, edição de 2024**. A proposta é reunir mestre e jogadores em um tabuleiro compartilhado, sem precisar depender de outra ferramenta para organizar mapas, personagens e movimentação durante a partida.

O mestre cria uma mesa, prepara os cenários e convida até **seis jogadores** por link ou código. Cada participante vê o mesmo mapa ativo, acompanha os movimentos em tempo real e interage com os tokens que tem permissão para controlar.

<img src="docs/assets/battlefield.svg" alt="Ilustração conceitual de um tabuleiro de RPG com personagens, inimigos e área de magia, acompanhado dos papéis de mestre e jogador." width="100%">

> A imagem acima representa a proposta visual do projeto, não uma captura da interface atual.

### <img src="docs/assets/icons/swords.svg" width="18" height="18" alt=""> O que já está na mesa

| Recurso | O que permite fazer |
| :--- | :--- |
| <img src="docs/assets/icons/castle.svg" width="18" height="18" alt=""> **Mesas e convites** | Criar mesas, convidar jogadores por link ou código e gerenciar participantes. |
| <img src="docs/assets/icons/shield.svg" width="18" height="18" alt=""> **Mestre e jogadores** | Definir permissões de controle, bloquear itens e gerenciar personagens, NPCs e objetos. |
| <img src="docs/assets/icons/map.svg" width="18" height="18" alt=""> **Mapas interativos** | Criar cenários em grade quadrada, navegar com zoom e deslocamento e alternar o mapa ativo. |
| <img src="docs/assets/icons/image.svg" width="18" height="18" alt=""> **Biblioteca de imagens** | Enviar imagens e reutilizá-las em mapas, objetos e tokens; jogadores podem personalizar os tokens sob seu controle. |
| <img src="docs/assets/icons/network.svg" width="18" height="18" alt=""> **Multiplayer** | Sincronizar ações e arrastos por WebSocket, acompanhar presença e recuperar a conexão automaticamente. |
| <img src="docs/assets/icons/key.svg" width="18" height="18" alt=""> **Contas** | Cadastro, login por e-mail, verificação de conta e recuperação de senha. |

### <img src="docs/assets/icons/wand.svg" width="18" height="18" alt=""> Magia no campo de batalha

O diferencial é a ferramenta de **áreas de efeito** (botão **◎ Área**): escolha a forma ou um atalho de magia, o tamanho em quadrados ou metros, toque no mapa para a origem e arraste para apontar (passos de 45°; Shift = ângulo livre). Confirme com uma duração (30 s, 2 min, 10 min ou até remover) e o painel lista os tokens atingidos.

| Forma | Representação no mapa |
| :--- | :--- |
| Esfera | Círculo definido por um raio |
| Cone | Área triangular orientada |
| Cubo | Quadrado de lado definido |
| Linha | Faixa com comprimento e largura |
| Cilindro | Círculo com altura informativa |

A grade usa **1 quadrado = 1,5 m (5 pés)**. Um token é atingido quando o centro de algum dos seus quadrados está dentro da forma; o cálculo é feito no servidor (`apps/board/geometry.py`) e o cliente só desenha. Jogadores lançam a partir de um token que controlam (até 2 áreas por pessoa, 20 por mapa) e não veem tokens ocultos na lista de atingidos. A emanação da edição 2024 é uma extensão desejável, ainda não confirmada.

<a name="como-rodar"></a>

## <img src="docs/assets/icons/dice.svg" width="18" height="18" alt=""> Como rodar

### Requisitos

- [Python 3.12 ou superior](https://www.python.org/downloads/)
- [Git](https://git-scm.com/downloads)
- Um navegador moderno

Para experimentar localmente, **não é necessário criar conta no Supabase nem instalar Redis**. Os scripts configuram SQLite e a camada de canais em memória por padrão.

### 1. Clone o repositório

~~~bash
git clone https://github.com/Cassian0S0ares/tabletop.git
cd tabletop
~~~

### 2. Inicie o servidor

<table>
<tr><th align="left"><img src="docs/assets/icons/windows.svg" width="18" height="18" alt=""> Windows</th><th align="left"><img src="docs/assets/icons/terminal.svg" width="18" height="18" alt=""> Linux / macOS / Git Bash</th></tr>
<tr><td>

~~~powershell
.\run.bat
~~~

Também funciona com duplo clique em <code>run.bat</code>.

</td><td>

~~~bash
bash run.sh
~~~

Para usar outra porta:

~~~bash
bash run.sh 9000
~~~

</td></tr>
</table>

Na primeira execução, o script cria o ambiente virtual <code>.venv</code>, instala as dependências, cria o <code>.env</code> se ainda não existir e aplica as migrações. Nas próximas vezes, basta repetir o comando.

**Acesse:** [http://localhost:8000/](http://localhost:8000/). Para encerrar o servidor, pressione <kbd>Ctrl</kbd> + <kbd>C</kbd>. No Windows, também é possível escolher outra porta com <code>.\run.bat 9000</code>.

### 3. Comece sua primeira campanha

1. Cadastre uma conta e confirme seu e-mail. No modo local sem SMTP, o link de confirmação aparece no terminal do servidor.
2. Faça login, crie uma mesa e prepare o primeiro mapa.
3. Gere um convite para um jogador.
4. Para testar o multiplayer na mesma máquina, abra outro navegador ou uma janela anônima, cadastre outra conta e entre pelo convite.
5. Atribua um token ao jogador e experimente movimentá-lo com as duas sessões abertas.

> Os scripts iniciam um servidor de desenvolvimento. Para acesso externo ou produção, configure hospedagem, HTTPS, hosts permitidos, banco e Redis conforme o ambiente.

<details>
<summary><strong><img src="docs/assets/icons/settings.svg" width="18" height="18" alt=""> Instalação manual (Windows e Linux)</strong></summary>

**Windows — PowerShell**

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
~~~

Edite o <code>.env</code> e deixe <code>DATABASE_URL=</code> para usar SQLite. Depois:

~~~powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
~~~

**Linux / macOS**

~~~bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
cp .env.example .env
~~~

Edite o <code>.env</code> e deixe <code>DATABASE_URL=</code> para usar SQLite. Depois:

~~~bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver
~~~

Se o <code>.env</code> já existir, não o sobrescreva.

</details>

<a name="diario-da-campanha"></a>

## <img src="docs/assets/icons/book.svg" width="18" height="18" alt=""> Diário da campanha

<img src="docs/assets/campaign-roadmap.svg" alt="Roadmap: fundação, mesas, tabuleiro e tempo real concluídos; magias concluídas; entrega pendente." width="100%">

| Fase | Missão | Estado |
| :---: | :--- | :--- |
| 0 | Fundação, banco, CI e rota de saúde | <img src="docs/assets/icons/check.svg" width="18" height="18" alt=""> Concluída |
| 1 | Contas, mesas e convites | <img src="docs/assets/icons/check.svg" width="18" height="18" alt=""> Concluída |
| 2 | Mapas, itens e painel do mestre | <img src="docs/assets/icons/check.svg" width="18" height="18" alt=""> Concluída |
| 3 | Tempo real e movimentação | <img src="docs/assets/icons/check.svg" width="18" height="18" alt=""> Concluída |
| 4 | Áreas de efeito | <img src="docs/assets/icons/check.svg" width="18" height="18" alt=""> Concluída |
| 5 | Acabamento, robustez e entrega | <img src="docs/assets/icons/clock.svg" width="18" height="18" alt=""> Pendente |

A fase 3 registra C7 como coberto pelos testes de mesas; C8 é coberto nos testes de áreas. O roadmap representa fases, não uma estimativa percentual do trabalho.

**Além do MVP:** rolagem de dados, chat, iniciativa, névoa de guerra e importação de fichas. Consulte a [especificação completa](docs/ESPECIFICACAO.md) para os requisitos e critérios de aceite.

<a name="arquitetura"></a>

## <img src="docs/assets/icons/code.svg" width="18" height="18" alt=""> Por trás do tabuleiro

| Tecnologia | Responsabilidade |
| :--- | :--- |
| Python + Django | Backend, autenticação, regras de negócio e permissões |
| Django Channels + Daphne | Servidor ASGI e WebSockets |
| Redis | Eventos entre processos, leases e deduplicação de comandos |
| SQLite / PostgreSQL (Supabase) | Persistência local e banco configurável |
| HTML, JavaScript e Canvas | Interface e renderização do tabuleiro |
| Pillow | Validação e processamento de imagens |
| Pytest, Ruff, GitHub Actions | Testes, qualidade e integração contínua |

### Comunicação em tempo real

~~~mermaid
flowchart LR
    M["Mestre"] --> B["Tabuleiro · Canvas"]
    J["Jogadores"] --> B
    B <-->|HTTP / WebSocket| D["Django + Channels"]
    D --> S["Serviços e permissões"]
    S <--> P[("SQLite / PostgreSQL")]
    D <--> R[("Redis ou memória")]
~~~

O servidor é a autoridade sobre as ações da mesa: o cliente não decide sozinho quem pode mover ou editar um item.

<details>
<summary><strong><img src="docs/assets/icons/settings.svg" width="18" height="18" alt=""> Protocolo WebSocket</strong></summary>

Endpoint: <code>/ws/mesas/&lt;id&gt;/</code>.

- Ao conectar ou receber <code>sync.request</code>, o servidor envia <code>state.snapshot</code>. Eventos persistentes (<code>item.updated</code>, <code>item.deleted</code>, <code>members.updated</code>) possuem um <code>seq</code>; o cliente aplica em ordem, ignora duplicatas e solicita novo snapshot quando identifica lacunas.
- Arrastar um item: <code>item.grab</code> (lease; o mestre pode tomá-lo) → <code>item.drag</code> (prévia efêmera, sem gravação) → <code>item.move</code> (posição persistida, <code>ack</code>/<code>error</code>, idempotência pelo ID do comando).
- As demais edições são feitas por HTTP e propagadas pelo WebSocket.
- A presença é registrada por aba (<code>board.Connection</code>), mas duas abas do mesmo usuário contam como uma pessoa.
- Sem conexão, o tabuleiro fica em somente leitura e reconecta automaticamente com backoff.
- Áreas: <code>area.create</code> → <code>area.update</code> (em preview é efêmero, até 15/s) → <code>area.confirm</code> (congela os atingidos), além de <code>area.recalculate</code> e <code>area.remove</code>. Eventos: <code>area.updated</code> e <code>area.removed</code>. Áreas com prazo somem sozinhas; um preview cuja conexão caiu é descartado em 30 s.

</details>

### Estrutura do projeto

~~~text
tabletop/
├── apps/
│   ├── accounts/      # Autenticação e verificação de e-mail
│   ├── tables/        # Mesas, membros e convites
│   ├── board/         # Mapas, itens, imagens e permissões
│   └── core/          # Rota /saude/
├── config/            # Settings, URLs e ASGI
├── templates/         # Interface HTML
├── static/js/board/   # Canvas e sincronização do tabuleiro
├── tests/             # Testes automatizados
├── docs/              # Especificação e recursos visuais
├── run.bat            # Inicialização no Windows
└── run.sh             # Inicialização no Linux/macOS
~~~

As regras de negócio e autorização ficam nos serviços, compartilhados pelas views HTTP e pelos consumers WebSocket.

## <img src="docs/assets/icons/lock.svg" width="18" height="18" alt=""> Configuração do ambiente

O arquivo <code>.env.example</code> fornece as variáveis necessárias. **Nunca publique o seu <code>.env</code>**, que pode conter credenciais.

| Variável | Finalidade |
| :--- | :--- |
| <code>DJANGO_SECRET_KEY</code> | Chave secreta do Django; obrigatória fora do modo debug |
| <code>DJANGO_DEBUG</code> | Modo de desenvolvimento; desabilite em produção |
| <code>DJANGO_ALLOWED_HOSTS</code> | Hosts aceitos pelo Django |
| <code>DJANGO_CSRF_TRUSTED_ORIGINS</code> | Origens confiáveis para CSRF |
| <code>DATABASE_URL</code> | Vazio para SQLite; preencha com a URL do PostgreSQL para usar Supabase |
| <code>REDIS_URL</code> | Vazio para canais/cache em memória com um processo; obrigatório para múltiplos processos |
| <code>EMAIL_HOST</code> e relacionados | Configuração SMTP; quando vazio, mensagens de e-mail aparecem no console |

Ao usar Supabase, substitua o marcador de senha da URL pela credencial real. Se a conexão direta IPv6 falhar, use a string do *Session pooler* disponibilizada no painel. Para produção, configure HTTPS/WSS, armazenamento persistente e credenciais seguras; não use o servidor de desenvolvimento.

## <img src="docs/assets/icons/flask.svg" width="18" height="18" alt=""> Testes e qualidade

Instale as dependências de desenvolvimento antes de executar os testes:

~~~bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check .
python -m ruff format --check .
~~~

Execute os comandos dentro do ambiente virtual ativo, ou substitua <code>python</code> por <code>.venv/bin/python</code> no Linux/macOS e <code>.\.venv\Scripts\python.exe</code> no Windows.

Os testes usam SQLite em memória por padrão, sem tocar o banco configurado no <code>.env</code>. Para testar com PostgreSQL, defina <code>TEST_DATABASE_URL</code> apontando para um banco exclusivo de testes. O CI do GitHub Actions também realiza testes com PostgreSQL.

---

<div align="center">

  <sub>Um projeto de engenharia de software para quem gosta de RPG de mesa.</sub>

  <a href="docs/ESPECIFICACAO.md">Ler a especificação técnica</a>

</div>

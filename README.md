![Tabletop — Mesa virtual de RPG para D&D 5e](docs/assets/tabletop-banner.svg)

<p align="center">
  <a href="#como-rodar"><strong>Montar uma mesa</strong></a> ·
  <a href="#a-mesa">A mesa</a> ·
  <a href="#áreas-de-efeito">Áreas de efeito</a> ·
  <a href="#condições">Condições</a> ·
  <a href="#arquitetura">Arquitetura</a> ·
  <a href="docs/ESPECIFICACAO.md">Especificação</a>
</p>

O **Tabletop** é uma mesa virtual de **Dungeons & Dragons 5e**, pensada para a edição de 2024. O mestre prepara os mapas, coloca os tokens e chama até seis jogadores por link ou código, com validade e limite de usos à escolha. Quando alguém move um token ou marca uma área de efeito, a mudança aparece no mapa de todo mundo.

## A mesa

A mesa pode ter vários mapas preparados. O mestre escolhe qual fica ativo para o grupo. A grade, o zoom e o deslocamento ajudam a navegar pela cena, e a biblioteca da mesa guarda as imagens usadas em mapas, objetos e tokens.

| Na mesa | Mestre | Jogador |
| --- | --- | --- |
| **Preparar o mapa** | Monta cenários com fundos, objetos e tokens. Escolhe o mapa ativo e o que fica visível. | Acompanha o mapa ativo e os itens visíveis. |
| **Ajustar itens** | Move, gira, redimensiona e duplica qualquer item. A cópia fica um quadrado ao lado, sem controladores. | Move, gira e redimensiona itens visíveis e destravados. Pode travar ou destravar itens visíveis. |
| **Personalizar tokens** | Distribui o controle dos tokens e troca suas imagens. | Envia imagens à biblioteca e troca a de tokens visíveis e destravados que controla. |
| **Marcar condições** | Marca condições e efeitos em qualquer token. | Marca nos tokens visíveis que controla. |
| **Marcar áreas** | Posiciona e gerencia qualquer área da mesa e ajusta à mão quem foi atingido. | Lança a partir de um token que controla e gerencia as próprias áreas. |

## Áreas de efeito

Uma **Bola de Fogo** de 6 m de raio alcança quatro quadrados a partir do centro. No tabuleiro, abra **Área**, escolha o atalho da magia ou configure a forma e o tamanho. Marque a origem na grade, arraste para orientar as formas direcionais e confirme a duração. O painel **Atingidos** lista os tokens dentro da área.

![Diagrama em grade de uma Bola de Fogo. Dois tokens têm o centro dentro do raio de quatro quadrados. Um terceiro tem o centro fora do círculo.](docs/assets/battlefield.svg)

A regra usa o **centro de cada quadrado que o token ocupa**, incluindo centros sobre a borda da forma. Basta um deles cair na área para o token entrar na lista. Ao criar a área, dá para trocar a regra por **qualquer parte**: aí basta a forma cobrir um pedaço do token. O mestre ainda pode incluir ou tirar tokens à mão, e eles aparecem marcados como *manual*. O servidor faz o cálculo e o mestre também vê os tokens ocultos que foram atingidos. [Regra no código](apps/board/geometry.py)

| Forma | Medidas no tabuleiro |
| --- | --- |
| Esfera | Raio |
| Cilindro | Raio e altura opcional, exibida no painel |
| Cubo | Lado e direção |
| Cone | Comprimento e direção |
| Linha | Comprimento, largura e direção |

Cada quadrado equivale a **1,5 m (5 pés)**. A origem encaixa no vértice ou no centro da célula. Ao arrastar, a direção encaixa em passos de 45° e <kbd>Shift</kbd> libera o ajuste em passos de 1°. A área fica marcada por 30 segundos, 2 minutos, 10 minutos ou até ser removida.

## Condições

Ao selecionar um token, o painel mostra as condições ativas, com o resumo da regra, e um seletor por grupo: as condições do 5e (exaustão com nível de 1 a 6), vida e morte, habilidades de classe como **Fúria** e **Inspiração de Bardo**, e magias e estados como **Concentrando** e **Abençoado**. No mapa, cada condição ganha uma fatia colorida no anel do token e um selo com ícone, para não depender só da cor. Algumas mudam o próprio token: invisível fica translúcido, caído deita, inconsciente fica acinzentado e fúria pulsa. Com o token selecionado, uma legenda lista os nomes. [Catálogo](apps/board/conditions.py)

## Como rodar

Tenha **Python 3.12+** e **Git** instalados. Os scripts criam o ambiente virtual, instalam as dependências, geram o `.env` na primeira execução e aplicam as migrações. A configuração inicial usa **SQLite** e canais em memória.

```bash
git clone https://github.com/Cassian0S0ares/tabletop.git
cd tabletop
```

**Windows (PowerShell)**

```powershell
.\run.bat
```

**Linux, macOS ou Git Bash**

```bash
bash run.sh
```

Abra [localhost:8000](http://localhost:8000/). Para trocar de porta, passe o número ao script, como em `bash run.sh 9000` ou `.\run.bat 9000`.

### Teste com duas contas

1. Cadastre a conta do mestre e confirme o e-mail. O nome de exibição e a senha podem ser trocados depois em **Perfil**, clicando no seu nome no topo. Na configuração inicial, o link chega pelo terminal em que o servidor está rodando.
2. Crie uma mesa, abra **Abrir o mapa** e coloque um token no mapa.
3. Gere um convite nos detalhes da mesa. Em uma janela anônima ou outro navegador, cadastre uma segunda conta, confirme o e-mail e entre pelo convite.
4. Mova um item visível e destravado em uma sessão e acompanhe o movimento na outra. Para testar **Área** como jogador, atribua a ele o controle de um token.

<details>
<summary>Instalação manual e configuração</summary>

Crie um ambiente virtual com `python -m venv .venv` (ou `python3`) e ative-o com `.\.venv\Scripts\Activate.ps1` no PowerShell ou `source .venv/bin/activate` no Bash. Se ainda estiver configurando o projeto, copie `.env.example` para `.env` e deixe `DATABASE_URL=` vazio para usar SQLite.

```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

| Variável | Quando configurar |
| --- | --- |
| `DATABASE_URL` | Para conectar ao PostgreSQL, inclusive no Supabase. Se a conexão direta do Supabase exigir IPv6, use a URL do *Session pooler*. |
| `REDIS_URL` | Para compartilhar eventos e cache entre processos ASGI. Vazio usa memória local. |
| `EMAIL_HOST` e opções `EMAIL_*` | Para enviar e-mails por SMTP. Com `EMAIL_HOST` vazio, os e-mails saem no console. |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` e `DJANGO_CSRF_TRUSTED_ORIGINS` | Para configurar chave, modo de execução, hosts e origens da aplicação. |

Para hospedar a aplicação, use um servidor ASGI com HTTPS/WSS, armazenamento persistente e as credenciais no ambiente. O passo a passo, com proxy para o WebSocket e as opções `DJANGO_SECURE_*` (HSTS e redirecionamento para HTTPS), está no [guia de implantação](docs/IMPLANTACAO.md). [Arquivo de exemplo](.env.example)

</details>

## Arquitetura

O navegador desenha o tabuleiro em **Canvas**. O **Django** serve as páginas e a API, e **Django Channels** mantém a conexão WebSocket. As duas entradas usam os mesmos serviços para aplicar as permissões e gravar mudanças.

![O navegador se conecta ao Django e ao Channels por HTTP e WebSocket. A camada de canais usa Redis ou memória para distribuir eventos da mesa. Os serviços aplicam as regras e persistem o estado em SQLite ou PostgreSQL.](docs/assets/architecture.svg)

Durante o arrasto, o WebSocket distribui prévias da posição. Ao soltar o item, o servidor valida e grava a posição final. Na reconexão, o cliente recebe o estado atual da mesa. [Protocolo e fluxo de reconexão](docs/ESPECIFICACAO.md#7-contratos-de-comunicação-em-tempo-real)

| Código | Responsabilidade |
| --- | --- |
| [`apps/accounts/`](apps/accounts/) e [`apps/tables/`](apps/tables/) | Contas, mesas, participantes e convites |
| [`apps/board/`](apps/board/) | Mapas, imagens, permissões, geometria e WebSocket |
| [`static/js/board/`](static/js/board/) e [`templates/`](templates/) | Tabuleiro, sincronização no navegador e páginas |
| [`config/`](config/) e [`tests/`](tests/) | Configuração do Django e suíte de testes |

### Testes

Rode os comandos abaixo com o ambiente virtual ativo.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

A suíte usa SQLite em memória por padrão. Para rodar os cenários que precisam de PostgreSQL, defina `TEST_DATABASE_URL` com a URL de um banco exclusivo para testes, como faz o [CI](.github/workflows/ci.yml).

Com Node 22+ e o Chrome, `scripts/` traz o teste de carga leve, o ponta a ponta (mestre move, jogador vê, reconexão) e o roteiro móvel emulado. [Como rodar](docs/IMPLANTACAO.md#testes-além-do-pytest)

## Estado do projeto

Contas, convites, tabuleiro compartilhado, áreas de efeito e condições nos tokens já estão disponíveis. A fase de acabamento do MVP está implementada (perfil, duplicar itens, cabeçalhos de segurança, testes de carga, ponta a ponta e móvel emulado); faltam o roteiro em celulares de verdade e uma sessão real com o grupo. Rolagem de dados, chat, iniciativa, névoa de guerra e importação de fichas estão no planejamento pós-MVP. [Fases e critérios de aceite](docs/ESPECIFICACAO.md#11-divisão-em-fases-de-entrega)

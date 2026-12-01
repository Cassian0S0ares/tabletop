# Especificação — Tabletop Virtual para D&D 5e

**Versão:** 1.1 (decisões do usuário incorporadas — ver §16) · **Data:** 2026-12-01 · **Idioma:** pt-BR
**Escopo detalhado:** MVP. Itens fora do MVP aparecem apenas como fases futuras.

> **Legenda de prioridade:** **[E]** Essencial (MVP) · **[D]** Desejável (entra no MVP se sobrar tempo, ou logo depois) · **[F]** Futuro (fora do MVP).
> **Identificadores:** `RF-` requisito funcional, `RNF-` não funcional, `AC-` critério de aceite.
> Decisões que tomei por falta de definição estão em **§13 Suposições adotadas**. Dúvidas que dependem de você estão em **§15**.

## Sumário

1. Visão geral e objetivos
2. Perfis de usuário e permissões
3. Requisitos funcionais (inclui §3.7 Áreas de efeito)
4. Requisitos não funcionais
5. Arquitetura sugerida
6. Modelo de dados
7. Contratos de comunicação em tempo real
8. Fluxos principais
9. Requisitos de interface (desktop e celular)
10. Riscos
11. Fases de entrega
12. Importação de ficha do D&D Beyond (análise, funcionalidade futura)
13. Suposições adotadas
14. Sugestões opcionais para versões futuras
15. Perguntas em aberto
16. Histórico de decisões

---

## 1. Visão geral e objetivos

### 1.1 Resumo

Aplicação web (Django) em que um usuário cria uma **mesa** e se torna o **mestre**. Ele convida até **6 jogadores** por link ou código. Todos veem o mesmo **mapa em grade quadrada** e os mesmos **itens** (imagens de mapa, tokens, objetos). O mestre prepara e gerencia os itens em um painel próprio. Cada jogador só move os itens que o mestre liberou para ele. Qualquer movimento aparece para todos em tempo real. Magias de área, como Bola de Fogo, são desenhadas no mapa com origem, forma e indicação dos tokens atingidos.

### 1.2 Objetivos

| # | Objetivo | Como verificar |
|---|----------|----------------|
| O1 | Permitir jogar uma sessão de D&D 5e com o grupo, sem depender de outra ferramenta para o mapa | Sessão real de 2 h com 1 mestre + 4–6 jogadores sem queda que exija recarregar a página mais de uma vez |
| O2 | Sincronização em tempo real confiável | Movimento de um token visível aos demais em ≤ 300 ms (p95, rede doméstica) |
| O3 | Autoridade do servidor: jogador não burla regras | Suíte de testes de permissão cobrindo 100% da matriz da §2.3 |
| O4 | Áreas de efeito corretas conforme D&D 5e | Testes de geometria com casos tabulados (§3.7.9) |
| O5 | Funcionar bem em celular (toque) | Roteiro de aceite da §9.4 passa em Android Chrome e iOS Safari |
| O6 | Servir de portfólio | Repositório com README, ADRs, testes, CI, Docker Compose e deploy documentado |

### 1.3 Fora do escopo do MVP

Chat, rolagem de dados, névoa de guerra, controle de iniciativa e importação de ficha. Ver §11 (fases futuras) e §12.

### 1.4 Dimensionamento

O uso inicial é de cerca de 2 mesas simultâneas × (1 mestre + 6 jogadores) = **~14 conexões WebSocket**. Isso é **dimensionamento de referência, não regra de negócio**: o sistema **não impõe limite** de mesas simultâneas e esse número deve crescer no futuro. O MVP roda em um único processo ASGI, mas a arquitetura não pode assumir um teto fixo (nada em memória de processo que impeça adicionar processos). Ver §5.5.

---

## 2. Perfis de usuário e permissões

### 2.1 Perfis

Os perfis são **por mesa**, não globais. O mesmo usuário pode ser mestre em uma mesa e jogador em outra.

| Perfil | Como se torna | Descrição |
|--------|---------------|-----------|
| **Visitante** | — | Não autenticado. Só vê login, cadastro e a página pública de entrada por convite (que exige login para concluir). |
| **Usuário** | Cadastro | Autenticado, ainda sem vínculo com a mesa em questão. |
| **Mestre** (`dm`) | Cria a mesa | Um por mesa. Controla tudo na mesa. |
| **Jogador** (`player`) | Entra por convite | Até 6 por mesa. Vê o mapa, move apenas os itens que controla e pode enviar imagens (para os próprios tokens). |

### 2.2 Visões distintas

- **Visão do mestre:** mapa + **painel do mestre** (aba lateral/inferior) com biblioteca de itens, lista de itens do mapa, gestão de mapas, gestão de participantes e convites, e ferramenta de áreas de efeito sem restrição.
- **Visão do jogador:** mapa + lista de participantes online + seus tokens (destacados) + ferramenta de área de efeito restrita aos próprios tokens. Não existe painel de criação/edição. Itens ocultos pelo mestre **não são enviados** ao navegador do jogador (ver §7.6).

### 2.3 Matriz de permissões

Legenda: ✅ permitido · ❌ negado · 🔸 permitido com condição (descrita na coluna "Condição").

| Ação | Visitante | Usuário (sem vínculo) | Jogador | Mestre | Condição / observação |
|------|:--:|:--:|:--:|:--:|----|
| Cadastrar-se / entrar | ✅ | — | — | — | |
| Criar mesa | ❌ | ✅ | ✅ | ✅ | Quem cria vira mestre daquela mesa |
| Listar "minhas mesas" | ❌ | ✅ | ✅ | ✅ | Só as mesas em que tem vínculo ativo |
| Entrar na mesa com código/link | ❌ | ✅ | — | — | Convite válido, mesa com menos de 6 jogadores, usuário não banido |
| Ver mapa e itens visíveis | ❌ | ❌ | ✅ | ✅ | Vínculo ativo na mesa |
| Ver itens ocultos | ❌ | ❌ | ❌ | ✅ | |
| Abrir o painel do mestre | ❌ | ❌ | ❌ | ✅ | |
| Criar / editar / excluir item (token, objeto, imagem de mapa) | ❌ | ❌ | ❌ | ✅ | |
| Upload de imagem | ❌ | ❌ | ✅ | ✅ | Tipo, tamanho e dimensões validados (RNF-S06); cotas por papel (RF-040) |
| Trocar a imagem de um token que controla | ❌ | ❌ | 🔸 | ✅ | Jogador: só a **imagem** de token sob seu controle, com imagem da biblioteca da mesa (RF-051b) |
| Excluir imagem da biblioteca | ❌ | ❌ | 🔸 | ✅ | Jogador: só as que ele enviou e que não estejam em uso por outro item |
| Mover item | ❌ | ❌ | 🔸 | ✅ | Jogador: só se for controlador do item, item não travado, item visível |
| Mover item travado pelo mestre | ❌ | ❌ | ❌ | ✅ | |
| Atribuir/remover controle de um item a um jogador | ❌ | ❌ | ❌ | ✅ | |
| Criar/ativar/renomear/excluir mapa | ❌ | ❌ | ❌ | ✅ | Um mapa ativo por mesa |
| Criar área de efeito | ❌ | ❌ | 🔸 | ✅ | Jogador: só com `caster_token` sob seu controle; limites da §3.7.7 |
| Editar/mover área de efeito | ❌ | ❌ | 🔸 | ✅ | Jogador: só as áreas que ele criou |
| Remover área de efeito | ❌ | ❌ | 🔸 | ✅ | Jogador: só as que ele criou |
| Gerar / revogar convite | ❌ | ❌ | ❌ | ✅ | |
| Remover (expulsar) ou banir participante | ❌ | ❌ | ❌ | ✅ | O mestre não pode remover a si mesmo |
| Sair da mesa | ❌ | ❌ | ✅ | ❌ | Mestre só encerra/exclui a mesa |
| Encerrar/excluir mesa | ❌ | ❌ | ❌ | ✅ | Confirmação explícita |
| Ver lista de participantes e presença | ❌ | ❌ | ✅ | ✅ | |

### 2.4 Princípio de validação

**Toda** regra da matriz é verificada no servidor. A interface apenas esconde ou desabilita o que o usuário não pode fazer, por conveniência. Detalhes em §5.4 e §7.5.

---

## 3. Requisitos funcionais

### 3.1 Contas e autenticação

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-001 | E | Cadastro com e-mail, nome de exibição e senha | AC: e-mail único (sem diferenciar maiúsculas/minúsculas); senha passa nos validadores do Django (mín. 8, não comum, não só numérica); nome de exibição de 2–30 caracteres; erros exibidos por campo |
| RF-002 | E | Login e logout por e-mail e senha | AC: credencial inválida mostra mensagem genérica (não revela se o e-mail existe); logout encerra a sessão e fecha WebSockets abertos daquele navegador |
| RF-003 | E | Páginas protegidas redirecionam ao login e voltam ao destino (`next`) após autenticar | AC: abrir `/mesas/<id>/` deslogado leva ao login e, após entrar, à mesa |
| RF-004 | E | Redefinição de senha por e-mail | AC: link de uso único com expiração; em desenvolvimento usa o backend de e-mail de console; em produção usa SMTP configurado por variáveis de ambiente |
| RF-005 | E | Verificação de e-mail | AC: conta não verificada pode logar, mas não criar mesa nem entrar em mesa; o link de verificação expira e pode ser reenviado (limite de 1 reenvio por minuto) |
| RF-006 | D | Editar nome de exibição e trocar senha | AC: troca exige senha atual |
| RF-007 | F | Exclusão de conta | — |

### 3.2 Mesas

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-010 | E | Usuário autenticado cria mesa informando nome (3–60 caracteres) | AC: criador vira mestre; mesa nasce com 1 mapa vazio ativo (20×15 quadrados) |
| RF-011 | E | "Minhas mesas" lista mesas onde o usuário tem vínculo, com o papel dele | AC: mesas de outros nunca aparecem; ordenação por último acesso |
| RF-012 | E | Mestre renomeia a mesa | AC: mudança aparece para os conectados via evento `table.updated` |
| RF-013 | E | Mestre encerra (exclui) a mesa com confirmação digitando o nome | AC: todos os conectados recebem `table.closed`, são desconectados, e as imagens da mesa são removidas do armazenamento |
| RF-014 | E | Limite de **6 jogadores** ativos por mesa | AC: 7º a entrar recebe "mesa cheia"; a checagem é transacional (duas entradas simultâneas no último lugar: apenas uma vence) |

### 3.3 Convites e participantes

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-020 | E | Mestre gera convite com **código** de 8 caracteres (alfabeto sem ambíguos: sem `0/O/1/I/L`) e **link** `/entrar/<código>/` | AC: código gerado com `secrets`; único globalmente; link abre a tela "Entrar na mesa X?" |
| RF-021 | E | Entrar por link ou por digitação do código em "Entrar com código" | AC: usuário deslogado é levado ao login e retorna; já participante é redirecionado à mesa sem duplicar vínculo |
| RF-022 | E | Mestre revoga convite e gera outro | AC: convite revogado ou expirado retorna erro claro; participantes já dentro não são afetados |
| RF-023 | D | Convite com expiração (padrão: 7 dias) e limite de usos opcionais | AC: uso após expiração/limite é recusado |
| RF-024 | E | Mestre vê lista de participantes (nome, papel, online/offline) | AC: presença atualiza em ≤ 5 s após conectar/desconectar |
| RF-025 | E | Mestre **remove** participante | AC: conexões ativas dele são fechadas imediatamente; ele perde o controle de tokens; pode voltar com convite válido |
| RF-026 | E | Mestre **bane** participante | AC: banido não consegue entrar de novo mesmo com convite válido; mestre pode desfazer o banimento |
| RF-027 | E | Jogador pode sair da mesa | AC: vínculo some; tokens que ele controlava ficam sem controlador |

### 3.4 Mapa e grade

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-030 | E | Cada mapa tem grade **quadrada** de `cols × rows` quadrados (1–100 cada) | AC: 1 quadrado = 1,5 m (5 pés), exibido na legenda do mapa |
| RF-031 | E | Uma mesa tem vários mapas, **apenas um ativo** por vez | AC: restrição no banco (índice único parcial); ativar outro mapa desativa o anterior na mesma transação |
| RF-032 | E | Mestre cria, renomeia, redimensiona, ativa e exclui mapas | AC: ao ativar, todos recebem `map.activated` com o novo snapshot; redimensionar para menos que o espaço usado por itens é recusado com mensagem |
| RF-033 | E | Itens e áreas pertencem a um mapa; mapa inativo não envia itens aos jogadores | AC: jogador não consegue obter dados de mapa inativo por nenhuma rota |
| RF-034 | E | Grade desenhada sobre as imagens de mapa; opção de mostrar/ocultar grade (preferência local de cada usuário) | AC: o toggle não afeta os outros |
| RF-035 | E | Coordenadas em unidades de quadrado, origem no canto superior esquerdo, x para a direita, y para baixo | AC: documentado em §7.2 e coberto por testes |

### 3.5 Itens do mapa (painel do mestre)

Tipos: `map_image` (imagem de fundo/cenário), `token` (personagem, monstro) e `object` (porta, baú, mobília). Todos compartilham a mesma estrutura (§6) e a mesma sincronização.

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-040 | E | **Mestre e jogadores** fazem upload de imagem (PNG, JPEG, WebP; até 8192 px por lado). Mestre: até 10 MB por arquivo e uso livre em mapa, token ou objeto. Jogador: até 5 MB por arquivo, no máximo 10 imagens ativas por jogador, uso restrito a tokens que controla (RF-051b) | AC: arquivo inválido é recusado com mensagem; o servidor reprocessa a imagem com Pillow, o que descarta metadados (EXIF) e conteúdo ativo; nome de arquivo gerado (UUID); excesso de cota retorna `limit_reached`; o mestre vê quem enviou cada imagem e pode excluir qualquer uma |
| RF-041 | E | Mestre cria item informando tipo, nome, imagem (ou cor/iniciais, para token e objeto), posição e tamanho em quadrados | AC: item aparece para todos os jogadores em ≤ 300 ms (se visível) |
| RF-042 | E | `map_image` tem posição e largura/altura em quadrados (decimais, 2 casas) e fica sempre **abaixo** de objetos e tokens | AC: ordem de desenho fixa por tipo: `map_image` < `object` < `token` < áreas; dentro do tipo, pelo campo `z` |
| RF-043 | E | Token tem tamanho em quadrados (1, 2, 3 ou 4; conforme categoria de tamanho do D&D 5e: Médio=1, Grande=2, Enorme=3, Imenso=4) e posição inteira (canto superior esquerdo, alinhado à grade) | AC: posição não inteira para token é recusada (a menos que "encaixar na grade" esteja desligado; ver RF-052) |
| RF-044 | E | Mestre edita nome, imagem, tamanho, rotação (0/90/180/270), `z` e cor de qualquer item | AC: edição propaga como `item.updated` |
| RF-045 | E | Mestre exclui item | AC: some para todos; áreas que referenciavam o item como `caster_token` ficam com a referência nula; tokens afetados listados em áreas ativas são removidos da lista |
| RF-046 | E | Mestre define **quem controla** cada item (zero ou mais jogadores) | AC: mudança tem efeito imediato na permissão do servidor; um jogador em arrasto perde o direito (ver §7.4) |
| RF-047 | E | Mestre **trava** item (`locked`) para que ninguém, exceto ele, o mova | AC: jogador controlador recebe `forbidden` ao tentar |
| RF-048 | D | Mestre marca item como **oculto** para jogadores (preparar cenas sem mostrar). Não é névoa de guerra. | AC: item oculto não está no snapshot nem nos eventos enviados a jogadores; ao revelar, chega como `item.created` |
| RF-049 | D | Duplicar item | AC: cópia sem controladores, deslocada 1 quadrado |
| RF-050 | E | Biblioteca de imagens enviadas na mesa (reutilizar sem novo upload) | AC: lista imagens da mesa com autor; excluir imagem em uso é recusado; se um jogador sai ou é removido, as imagens dele permanecem até o mestre excluí-las |

### 3.6 Movimentação e sincronização

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-051 | E | Mestre move **qualquer** item; jogador move apenas itens que controla, não travados e visíveis | AC: tentativa de jogador sobre item alheio é recusada **no servidor** com `forbidden`, o cliente reverte a posição e nada é transmitido |
| RF-051b | E | Jogador **troca a imagem** de um token que controla, usando uma imagem da biblioteca (própria ou enviada por outros). Nenhum outro campo do token muda | AC: comando `item.set_image` aceito só para controlador; qualquer outro campo é recusado (`forbidden`); o mestre pode reverter a imagem a qualquer momento; a troca respeita `locked` |
| RF-052 | E | Movimento por arrastar (mouse/toque). Tokens encaixam no quadrado ao soltar; opção de "movimento livre" apenas para o mestre | AC: posição final de token do jogador é sempre inteira (servidor arredonda/valida) |
| RF-053 | E | Durante o arrasto, os demais veem o item se mover (pré-visualização efêmera) e, ao soltar, a posição confirmada | AC: pré-visualização limitada a 15 mensagens/s por item; posição final sempre vem de `item.moved` |
| RF-054 | E | Posição dentro dos limites do mapa | AC: o servidor recusa `x,y` fora de `[0, cols−w] × [0, rows−h]` (`out_of_bounds`) |
| RF-055 | E | **Conflito de movimentação**: ver §7.4 | AC: cenários C1–C6 da §7.4 cobertos por testes automatizados |
| RF-056 | E | **Reconexão automática** com backoff e ressincronização total | AC: derrubar a rede por 20 s e restaurar leva à tela atualizada sem recarregar a página e sem intervenção |
| RF-057 | E | Indicador de conexão (conectado / reconectando / offline) e **modo somente leitura** enquanto desconectado | AC: durante a desconexão, arrastar está desabilitado e há um aviso visível |
| RF-058 | E | Presença: lista de quem está online | AC: abrir 2 abas do mesmo usuário conta como 1 online; só vira offline quando a última aba fecha |
| RF-059 | E | Consistência: todos os clientes convergem para o mesmo estado | AC: teste de convergência: N clientes simulados aplicam ações concorrentes; ao final, os estados são idênticos entre si e iguais ao do banco |

### 3.7 Áreas de efeito (mecanismo central)

#### 3.7.1 Objetivo

Quando um personagem usa uma magia de área, a pessoa define **forma**, **tamanho**, **ponto de origem** e **direção**. O sistema mostra a área sobre o mapa **para todos** e destaca os **tokens atingidos**.

#### 3.7.2 Convenção de unidades

- **1 quadrado = 1,5 m = 5 pés.**
- O usuário informa tamanhos em **quadrados** ou em **metros** (seletor de unidade; padrão: quadrados).
- Conversão: `quadrados = metros ÷ 1,5`. Metros devem ser **múltiplos de 1,5** (1,5; 3; 4,5; 6…). Valor fora disso é recusado com a mensagem "use múltiplos de 1,5 m (1 quadrado)". O sistema **não arredonda em silêncio**.
- O servidor armazena e transmite **sempre em quadrados** (inteiros ≥ 1). A interface converte para exibição. Quando exibir metros, mostrar também o equivalente em pés entre parênteses é desejável **[D]**.
- Limite: 1 a 60 quadrados por dimensão.

#### 3.7.3 Sistema de coordenadas

- Origem do mapa: canto superior esquerdo. `x` cresce para a direita, `y` para baixo. Unidade: 1 quadrado.
- O **centro** do quadrado `(i, j)` é `(i + 0,5; j + 0,5)`. Os **vértices** da grade têm coordenadas inteiras.
- O ponto de origem da área aceita múltiplos de 0,5: vértice (inteiro, padrão para esfera, cilindro, cone, linha e cubo) ou centro de quadrado (`x,5`). Isso permite os dois estilos de mesa.
- **Direção** `direction_deg`: ângulo em graus, 0° = leste (+x), crescendo no sentido horário (porque y aponta para baixo). Padrão: múltiplos de 45° (8 direções). Ângulo livre é **[D]**.

#### 3.7.4 Formas e parâmetros

Os nomes das formas seguem a terminologia do D&D 5e. O "tamanho" é o valor que a descrição da magia informa.

| Forma (`shape`) | Nome no D&D 5e | Parâmetros | Definição geométrica (plano do mapa) |
|---|---|---|---|
| `sphere` | Esfera / círculo | `size` = **raio** (quadrados) | Pontos a distância ≤ `size` da origem |
| `cylinder` | Cilindro | `size` = **raio**; `height` = altura (quadrados, informativa) | Igual à esfera no plano. A altura é só exibida (o mapa é 2D) |
| `cube` | Cubo / quadrado | `size` = **lado**; `direction_deg` | Quadrado de lado `size`. A origem fica no **meio de uma face**, e o cubo se estende na direção informada |
| `cone` | Cone | `size` = **comprimento**; `direction_deg` | Triângulo com ápice na origem. Largura na ponta = comprimento. Ponto `P` está dentro se `0 ≤ t ≤ size` e `|s| ≤ t/2`, sendo `t` a projeção de `P−origem` na direção e `s` a componente perpendicular |
| `line` | Linha | `size` = **comprimento**; `width` = **largura** (padrão 1 quadrado); `direction_deg` | Retângulo que começa na origem, vai `size` na direção, com `width` centrado no eixo |

Exemplos de referência (mostrados na interface como "atalhos"; valores do SRD 5.1):

| Magia | Forma | Informado | Em quadrados | Em metros |
|---|---|---|---|---|
| Bola de Fogo | `sphere` | raio 20 pés | raio 4 | raio 6 m |
| Cone de Frio | `cone` | 60 pés | comprimento 12 | 18 m |
| Mãos Flamejantes | `cone` | 15 pés | comprimento 3 | 4,5 m |
| Relâmpago | `line` | 100 pés × 5 pés | comprimento 20, largura 1 | 30 m × 1,5 m |
| Onda Trovejante | `cube` | 15 pés | lado 3 | 4,5 m |
| Coluna de Chamas | `cylinder` | raio 10 pés, altura 40 pés | raio 2, altura 8 | raio 3 m, altura 12 m |

Os nomes e medidas dos exemplos foram escritos de memória (SRD 5.1) e **não foram conferidos contra a edição de 2024**. Como você usa a edição de 2024, confirme cada magia no livro ou no SRD 5.2 antes de embutir os atalhos. Em especial, **acredito** (não verificado) que na edição de 2024 *Onda Trovejante* deixou de ser um cubo e passou a ser uma **Emanação** de 15 pés, isto é, uma área que parte do lançador em todas as direções.

**Emanação (edição de 2024), [D], RF-069:** a edição de 2024 introduz esta forma, que não estava na sua lista. Se confirmada, seria uma 6ª `shape` = `emanation`: área em torno do token lançador, com `size` em quadrados contados a partir da **borda** do espaço dele. Fica como desejável, para decidir depois. Não altera o modelo das 5 formas.

#### 3.7.5 Regra de "token atingido"

**Regra padrão (`cover_mode = "center"`):** um token está atingido se o **centro de pelo menos um dos quadrados que ele ocupa** estiver dentro da forma (fronteira inclusiva, com tolerância de 1e-9). Um token Grande (2×2) tem 4 quadrados candidatos.

**Alternativa `any_part` [D]:** atingido se a forma intersecta qualquer parte do quadrado ocupado. Selecionável por área.

Essa regra é uma **decisão minha**, para a ferramenta ser determinística e testável. Os livros do D&D 5e deixam os casos de borda na grade a critério do mestre, e eu não validei uma regra oficial única. O mestre pode retirar ou incluir um token manualmente depois (RF-064).

**Quais tokens entram no cálculo:** todos os tokens visíveis do mapa. Tokens ocultos entram no cálculo, mas o servidor **não envia ao jogador** o id de token oculto. A lista de `affected_token_ids` enviada aos jogadores é filtrada.

#### 3.7.6 Ciclo de vida e visibilidade

```
(criação) → preview ──confirmar──▶ active ──(expira / remoção)──▶ [removida]
               └──cancelar/expira (30 s sem atualização)──▶ [removida]
```

- **`preview`:** o criador está posicionando a área. Todos veem a forma tracejada, atualizada em tempo real (até 15 atualizações/s). Os tokens atingidos já aparecem destacados, calculados pelo servidor.
- **`active`:** a área está **confirmada**. O servidor **congela** a lista `affected_token_ids` no momento da confirmação (um *snapshot*). Mover tokens depois **não** altera a lista, porque Bola de Fogo é instantânea. Mover a área, ou apertar "Recalcular" (mestre ou criador), recalcula a lista.
- **Duração (`ttl`):** escolhida na confirmação: 30 s, 2 min (**padrão**), 10 min ou **"até remover"** (para áreas persistentes, como Névoa Fétida). O servidor grava `expires_at` (UTC). Os clientes escondem a área em `expires_at`, usando o relógio do servidor. O servidor também a remove de fato (§5.6).
- **Remoção:** pelo **criador** ou pelo **mestre** a qualquer momento (botão "Remover" ou toque longo na área), ou por expiração, ou ao **trocar o mapa ativo** (as áreas do mapa anterior são removidas), ou ao encerrar a mesa.
- **Preview abandonado:** uma `preview` sem atualização por 30 s é removida pelo servidor. A desconexão do criador remove os previews dele.

#### 3.7.7 Quem pode criar e limites

| Regra | Mestre | Jogador |
|---|---|---|
| Criar área | Qualquer, em qualquer lugar. `caster_token` opcional | Somente informando `caster_token_id` de **token que ele controla** (a "própria magia") |
| Distância máxima da origem | Sem limite | Sem limite no MVP. O alcance da magia fica a cargo da mesa, e o mestre pode remover |
| Editar, mover ou remover | Qualquer área | Só as próprias |
| Áreas simultâneas | 20 por mapa | 2 por jogador (1 `preview` + 1 `active` por padrão; "até remover" conta no limite), 20 por mapa no total |

Quando um token é excluído, a área perde a referência ao `caster_token`, mas continua e permanece de posse do criador.

#### 3.7.8 Requisitos

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-060 | E | Criar área de efeito escolhendo forma, tamanho (quadrados ou metros), origem e direção | AC: as 5 formas funcionam; tamanho inválido (≤ 0, > 60, metros não múltiplos de 1,5) é recusado com `invalid_size` |
| RF-061 | E | Preview compartilhado em tempo real com destaque dos tokens atingidos | AC: dois clientes veem a mesma forma e os mesmos tokens destacados (≤ 300 ms de diferença) |
| RF-062 | E | Confirmar a área com duração; lista de atingidos congelada | AC: mover um token depois da confirmação não muda `affected_token_ids`; "Recalcular" muda |
| RF-063 | E | Remoção manual (criador/mestre) e por expiração | AC: remoção por quem não pode é `forbidden`; expiração remove a área em todos os clientes em ≤ 2 s do prazo |
| RF-064 | D | Mestre inclui/exclui manualmente um token da lista de atingidos de uma área | AC: marcado como `manual` na interface |
| RF-065 | E | Painel lateral "Atingidos" lista nomes dos tokens atingidos (para o jogador, apenas visíveis) | AC: lista = tokens destacados |
| RF-066 | E | Rótulo opcional (nome da magia, até 40 caracteres) e cor da área (paleta fixa de 8 cores, com contraste verificado) | AC: o rótulo aparece junto à origem |
| RF-067 | E | Campo de altura do cilindro é informativo e exibido no rótulo | AC: não altera a lista de atingidos |
| RF-068 | E | Servidor é a **única fonte** do cálculo de atingidos; o cliente desenha a forma localmente apenas para feedback imediato | AC: se cliente e servidor discordarem, vale o servidor |

#### 3.7.9 Casos de teste de geometria (tabulados)

Estes casos são obrigatórios na suíte (RNF-Q02). Todos usam `cover_mode = "center"` e um mapa grande o bastante.

| Caso | Entrada | Resultado esperado |
|---|---|---|
| G1 | `sphere`, raio 4, origem vértice `(10,10)` | Cobre exatamente **52** centros de quadrado (13 por quadrante). Calculado à mão: centros em `±0,5, ±1,5, ±2,5, ±3,5` com `a²+b² ≤ 16`; só os pares (3,5; 3,5), (2,5; 3,5) e (3,5; 2,5) ficam fora |
| G2 | `sphere`, raio 4, origem no centro do quadrado `(10,5; 10,5)` | Resultado simétrico em torno do quadrado central. O teste verifica a simetria |
| G3 | `cone`, comprimento 3, origem vértice `(5,5)`, 0° (leste) | Cobre exatamente **4** quadrados (resultado aceito por você). Com `t = cx−5` e `s = cy−5`: em `t=0,5` nenhum (`|s|=0,5 > 0,25`); em `t=1,5` os centros `s=±0,5` (2); em `t=2,5` os centros `s=±0,5` (2), pois `s=±1,5 > 1,25`. Resultado: colunas 5, 6 e 7 com 0, 2 e 2 quadrados |
| G4 | `line`, comprimento 20, largura 1, origem `(0; 5,5)`, 0° | Cobre exatamente a linha de 20 quadrados na linha `y=5` (centros `y=5,5`), colunas 0 a 19 |
| G5 | `cube`, lado 3, origem no meio da face em `(5; 6,5)`, 0° | Cobre o bloco 3×3 com colunas 5–7 e linhas 5–7 |
| G6 | Token Grande (2×2) com 1 de 4 quadrados dentro | Atingido (modo `center`) |
| G7 | Origem fora do mapa ou área parcialmente fora | Permitido (as partes fora são ignoradas); origem fora de `[0,cols]×[0,rows]` é recusada |
| G8 | `cone` com direção 45° | Resultado igual ao do cone a 0° rotacionado 45° em torno da origem (verificação por rotação do ponto) |

> **Nota sobre G3:** o cone em grade quadrada é o caso mais sensível à interpretação (aqui, nenhum quadrado fica sobre o eixo e o primeiro quadrado adjacente à origem não é atingido). Verifique se esse resultado condiz com o que seu grupo jogaria. Se não, ajuste a regra de cobertura (§3.7.5) antes de fixar os testes.

### 3.8 Interface de apoio (resumo funcional)

| ID | Pri. | Requisito | Critério de aceite |
|----|:--:|-----------|--------------------|
| RF-070 | E | Zoom (roda/pinça) e deslocamento (arrastar fundo / dois dedos) do mapa, local a cada usuário | AC: zoom de 25% a 400%; não afeta os outros |
| RF-071 | E | Selecionar item mostra nome, tamanho e (mestre) controladores | AC: toque/clique seleciona; toque no vazio deseleciona |
| RF-072 | E | Tokens que o jogador controla ficam destacados e há atalho "centralizar no meu token" | AC: o botão leva a câmera ao token em ≤ 1 toque |

### 3.9 Funcionalidades futuras (apenas registro)

| ID | Pri. | Funcionalidade |
|----|:--:|----------------|
| RF-F01 | F | Chat da mesa |
| RF-F02 | F | Rolagem de dados |
| RF-F03 | F | Névoa de guerra |
| RF-F04 | F | Controle de iniciativa |
| RF-F05 | F | Importação de ficha de personagem (ver §12) |

---

## 4. Requisitos não funcionais

### 4.1 Desempenho e tempo real

| ID | Pri. | Requisito | Meta / verificação |
|----|:--:|-----------|--------------------|
| RNF-P01 | E | Latência de propagação de um movimento confirmado | p95 ≤ 300 ms entre a ação e a renderização no outro cliente, com 7 conexões em uma mesa e a outra mesa ativa. Verificar com script de carga simples (clientes simulados) |
| RNF-P02 | E | Tamanho do snapshot | ≤ 150 KB para 300 itens e 20 áreas. As imagens vão por URL, não inline |
| RNF-P03 | E | Renderização do mapa | ≥ 30 quadros/s em celular de gama média com 150 itens (medir com o profiler do navegador) |
| RNF-P04 | E | Mensagens efêmeras de arrasto limitadas | ≤ 15/s por item (cliente) com descarte no servidor acima de 30/s |
| RNF-P05 | D | Imagens com cache HTTP longo (nomes imutáveis por UUID) | Cabeçalho `Cache-Control` verificado |

As metas numéricas são **objetivos de projeto que defini**, não exigências suas. Ajuste-as.

### 4.2 Confiabilidade e consistência

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RNF-R01 | E | Servidor é a fonte da verdade. Estado persistido em banco **antes** da difusão. |
| RNF-R02 | E | Cada mesa tem contador monotônico `seq`. Todo evento persistente carrega o `seq` dele. Cliente detecta lacuna e pede ressincronização. |
| RNF-R03 | E | Mensagens de comando são idempotentes via `id` do cliente (deduplicação por 5 min). |
| RNF-R04 | E | Reinício do servidor: clientes reconectam sozinhos e recebem o estado do banco sem perda de ações confirmadas. |
| RNF-R05 | D | Backup do banco documentado (comando e frequência sugerida). |

### 4.3 Segurança

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RNF-S01 | E | Validação de autorização **no servidor** para cada comando (§5.4, §7.5). Nenhuma decisão de permissão vem de dados enviados pelo cliente. |
| RNF-S02 | E | WebSocket autenticado pela sessão do Django; `AllowedHostsOriginValidator` ativo; conexão só com vínculo ativo na mesa. |
| RNF-S03 | E | HTTPS/WSS em produção; cookies `Secure`, `HttpOnly`, `SameSite=Lax`; CSRF ativo em formulários. |
| RNF-S04 | E | Senhas com o hasher padrão do Django (PBKDF2 ou Argon2 se instalado). Nunca registradas em log. |
| RNF-S05 | E | Limite de taxa: tentativas de login por IP+e-mail; mensagens WS por conexão (token bucket). |
| RNF-S06 | E | Upload (mestre **e jogadores**): tipo real do arquivo checado por Pillow (não pela extensão), limites de tamanho/dimensões, reprocessamento, nome gerado, cota por jogador, cota total por mesa (ex.: 200 MB), limite de taxa de uploads (ex.: 5/min por usuário) e arquivos servidos com `Content-Type` fixo e `X-Content-Type-Options: nosniff`. |
| RNF-S07 | E | Acesso a imagens exige vínculo com a mesa (URL não adivinhável + verificação). Ver §5.7. |
| RNF-S08 | E | Segredos por variáveis de ambiente; `DEBUG=False` em produção; `.env` fora do Git. |
| RNF-S09 | E | Nenhuma informação oculta ao jogador trafega para o navegador dele (itens ocultos, ids de tokens ocultos). |
| RNF-S10 | D | Cabeçalhos de segurança (CSP restritiva, `Referrer-Policy`). |

### 4.4 Usabilidade e compatibilidade

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RNF-U01 | E | Navegadores: últimas 2 versões de Chrome, Edge, Firefox e Safari (desktop), Chrome (Android) e Safari (iOS). |
| RNF-U02 | E | Funciona com mouse e com toque, sem depender de *hover*. Alvos de toque ≥ 44×44 px. |
| RNF-U03 | E | Layout responsivo de 360 px de largura em diante. |
| RNF-U04 | D | Acessibilidade básica nas telas de formulário (rótulos, foco visível, contraste AA); a prancheta (canvas) tem alternativa textual das listas de itens. |
| RNF-U05 | E | Textos da interface em pt-BR, centralizados para facilitar uma futura tradução. |

### 4.5 Qualidade de código, testes e documentação (portfólio)

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RNF-Q01 | E | Código organizado em apps Django por domínio, com **camada de serviços** separada de views/consumers (§5.3). |
| RNF-Q02 | E | Testes automatizados com `pytest-django`: (a) unidade de geometria (§3.7.9); (b) matriz de permissões parametrizada, 1 teste por célula da §2.3; (c) consumers com `channels.testing.WebsocketCommunicator`; (d) concorrência (§7.4); (e) views HTTP. |
| RNF-Q03 | E | Meta de cobertura: ≥ 85% nos módulos de domínio (`services`, `geometry`, `permissions`). |
| RNF-Q04 | E | CI (GitHub Actions) rodando lint (`ruff`), testes e checagem de migrações (`makemigrations --check`) em cada push. |
| RNF-Q05 | E | Documentação: `README` (instalação em 5 comandos), `docs/` com esta especificação, **ADRs** curtos das decisões da §5, e o contrato WS (§7) mantido junto do código. |
| RNF-Q06 | E | Deploy reproduzível com `docker compose` (web ASGI + Redis + PostgreSQL). |
| RNF-Q07 | D | Teste ponta a ponta (Playwright) do fluxo "mestre move → jogador vê" e do cenário de reconexão. |
| RNF-Q08 | D | Formatação e *hooks* de commit (`pre-commit`). |
| RNF-Q09 | D | Tipagem estática nos módulos de domínio (`mypy` ou `pyright`) e **JSON Schema** das mensagens WS usado na validação e na documentação. |

### 4.6 Observabilidade

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RNF-O01 | E | Logs estruturados com `table_id`, `user_id` e tipo de mensagem; negações de permissão em nível WARNING. |
| RNF-O02 | E | Endpoint `/saude/` verificando banco e Redis. |
| RNF-O03 | D | Contadores simples (conexões abertas, mensagens/s, erros) expostos em log periódico. |

---

## 5. Arquitetura sugerida

### 5.1 Visão geral

```mermaid
flowchart LR
  subgraph Cliente["Navegador (desktop/celular)"]
    UI["Páginas HTML (templates + HTMX)"]
    Board["Módulo do tabuleiro (Canvas 2D + Pointer Events)"]
  end
  subgraph Servidor["Processo ASGI (Daphne)"]
    HTTP["Views Django (HTTP)"]
    WS["Consumers (Channels)"]
    SVC["Camada de serviços\n(permissões, geometria, regras)"]
  end
  DB[("PostgreSQL")]
  R[("Redis\ncamada de canais + leases + dedup")]
  FS[("Armazenamento de mídia")]
  UI -->|HTTP| HTTP
  Board <-->|WSS| WS
  HTTP --> SVC
  WS --> SVC
  SVC --> DB
  WS <--> R
  HTTP --> FS
```

### 5.2 Decisões e alternativas

**D1. Tempo real.**

| Opção | Prós | Contras |
|---|---|---|
| **Django Channels + Redis (WebSocket) — recomendada** | Pedida por você; bidirecional e baixa latência; integra com auth/ORM do Django; vitrine de portfólio | Exige servidor ASGI e Redis |
| SSE (servidor→cliente) + HTTP POST (cliente→servidor) | Mais simples; reconexão nativa | Dois canais; mais latência para o arrasto; sem mensagens efêmeras bidirecionais |
| Polling | Trivial | Latência e carga ruins; não atende "imediatamente" |
| Serviço gerenciado (Pusher/Ably) | Sem infraestrutura de tempo real | Dependência externa e custo; esconde a parte técnica do portfólio |
| Camada de canais em PostgreSQL (pacote de terceiros) | Dispensa o Redis | Menos madura, mais latência. Eu não a avaliei a fundo |

**D2. Servidor ASGI.** Daphne (referência do Channels, integra ao `runserver`) **recomendado** pela simplicidade. Uvicorn ou Hypercorn também servem; a escolha não afeta o desenho.

**D3. Banco.** **PostgreSQL recomendado.** Precisamos de `SELECT ... FOR UPDATE` (serializar eventos por mesa), índices únicos parciais e JSON. SQLite serve para um desenvolvimento rápido, mas **não** prova a concorrência: os testes de §7.4 devem rodar em PostgreSQL (no CI via serviço do GitHub Actions).

**D4. Frontend.**

| Opção | Prós | Contras |
|---|---|---|
| **Templates Django + HTMX para telas comuns + módulo JS (ES modules) para o tabuleiro — recomendada** | Mantém o foco em Django; sem *bundler* no MVP; o tabuleiro isolado é testável | Estado do tabuleiro manual (pequeno e controlado) |
| SPA (React/Vue) + DRF | Ecossistema rico | Dobra o escopo; desvia o portfólio de Django |
| Tudo em templates sem JS próprio | Mínimo | Inviável para canvas/arrasto |

**D5. Renderização do tabuleiro.** **Canvas 2D recomendado** (zoom/deslocamento fluidos, centenas de itens, desenho de áreas com geometria própria). Alternativas: SVG (mais simples de depurar e acessível, mas pesado com muitos itens e zoom) e PixiJS/WebGL (excessivo para este porte).

**D6. Entrada.** Pointer Events unificam mouse e toque. `touch-action: none` no canvas.

**D7. Autenticação.** `AbstractBaseUser` personalizado com e-mail como identificador. Telas com views do Django. O `django-allauth` é opcional se você quiser login social no futuro. Não o uso no MVP, para reduzir dependências.

**D8. API HTTP.** Para o MVP, views e formulários Django comuns. Endpoints JSON só onde o tabuleiro precisa (upload de imagem, ver §7.7). **DRF não é obrigatório.**

**D9. Mutações do tabuleiro.** Pela conexão WebSocket (latência). CRUD de mesas, convites, membros, mapas e uploads via HTTP, com o servidor difundindo o resultado por WS. **Ambos os caminhos chamam as mesmas funções de serviço**, de modo que as regras ficam em um só lugar.

### 5.3 Estrutura de código sugerida

```
tabletop/
├─ manage.py
├─ config/                 # settings (base/dev/prod), asgi.py, urls.py
├─ apps/
│  ├─ accounts/            # User, cadastro, login
│  ├─ tables/              # Table, TableMember, Invite (views HTTP, serviços)
│  ├─ board/               # Map, MapItem, Asset, AreaEffect
│  │  ├─ models.py
│  │  ├─ services/         # ← regras: mover item, criar área, aplicar evento
│  │  ├─ permissions.py    # ← política de autorização pura (testável sem WS)
│  │  ├─ geometry.py       # ← formas e "token atingido" (puro, sem Django)
│  │  ├─ schemas.py        # ← validação das mensagens WS
│  │  ├─ consumers.py      # fino: autentica, valida, chama serviço, difunde
│  │  └─ routing.py
│  └─ core/                # saúde, utilidades
├─ static/js/board/        # módulos: net.js, state.js, render.js, input.js, areas.js
├─ templates/
├─ tests/
├─ docs/                   # esta especificação, ADRs, contrato WS
├─ docker-compose.yml
└─ .github/workflows/ci.yml
```

`geometry.py` não importa Django. Isso permite testá-lo com milhares de casos, rapidamente.

### 5.4 Validação no servidor (defesa em camadas)

1. **Conexão:** sessão válida → usuário existe → `TableMember` ativo na mesa da URL → senão fecha com código 4403. O `role` e o `member_id` ficam no *scope* da conexão e **nunca** vêm do cliente.
2. **Esquema:** cada mensagem é validada contra o esquema (tipos, faixas, tamanho máximo de 8 KB). Falha → `error: invalid_message`.
3. **Autorização:** função pura `authorize(member, action, target)` em `permissions.py`. A mesma função serve a HTTP e WS e é a que a matriz da §2.3 testa.
4. **Reautorização no commit:** dentro da transação, com a linha da mesa travada, o serviço **relê** do banco o papel, o controle do item, o `locked` e a versão. Assim, uma revogação de controle que chegue durante um arrasto vale na hora.
5. **Filtro de saída:** eventos sobre itens ocultos vão só ao grupo do mestre (§7.6).
6. **Remoção/banimento:** o servidor fecha as conexões do usuário e a reconexão é recusada pela etapa 1.

### 5.5 Escalabilidade

Um processo ASGI basta. Se houver vários, o Redis como camada de canais faz o *fan-out* entre eles. O serializador de eventos por mesa é a **trava de linha no banco** (não memória do processo), então a correção não depende de haver um só processo. Os *leases* de arrasto e a deduplicação ficam no Redis.

### 5.6 Tarefas em segundo plano

Sem Celery no MVP. Duas necessidades, com soluções leves:
- **Expiração de áreas e *previews* abandonados:** uma *task* `asyncio` iniciada com o app (`AppConfig`/*lifespan*) varre `expires_at` a cada 1 s e emite `area.removed`. O filtro de expiração também é aplicado na leitura (snapshot), então um atraso não gera dado incorreto. Com múltiplos processos, a varredura é idempotente (a remoção é `DELETE ... RETURNING`).
- **Limpeza de mídia órfã:** comando de gerenciamento (`manage.py clean_assets`) agendado por cron.

### 5.7 Mídia

- Local (volume Docker) por padrão; compatível com armazenamento S3 via `django-storages` **[D]**.
- Servir imagens por uma view autenticada que verifica o vínculo com a mesa. É a opção mais simples e atende à RNF-S07. Alternativa: URLs assinadas com expiração, que servem a arquivos estáticos direto pelo servidor web.
- A view usa `FileResponse` com cache longo (`Cache-Control: private, max-age=31536000, immutable`; o nome é imutável).

### 5.8 Implantação

`docker compose up` sobe `web` (Daphne), `redis` e `db` (PostgreSQL). WhiteNoise serve os arquivos estáticos. Um `README` descreve também a implantação em uma VPS comum ou em PaaS com suporte a WebSocket. **Não presumo nenhum provedor**; ver §15.

---

## 6. Modelo de dados

### 6.1 Diagrama

```mermaid
erDiagram
  User ||--o{ TableMember : "participa"
  Table ||--o{ TableMember : "tem"
  Table ||--o{ Invite : "tem"
  Table ||--o{ Map : "tem"
  Table ||--o{ Asset : "tem"
  Map ||--o{ MapItem : "contém"
  Map ||--o{ AreaEffect : "contém"
  MapItem ||--o{ ItemControl : "controlado por"
  TableMember ||--o{ ItemControl : "controla"
  Asset ||--o{ MapItem : "imagem de"
  MapItem ||--o{ AreaEffect : "lançador (caster_token)"
  TableMember ||--o{ AreaEffect : "criada por"
```

### 6.2 Entidades

Tipos: `uuid` = UUID v4; `int` = inteiro; `dec` = decimal; `ts` = timestamp com fuso (UTC).

**User**
| Campo | Tipo | Observações |
|---|---|---|
| id | bigint PK | |
| email | varchar(254) | único, normalizado em minúsculas |
| display_name | varchar(30) | |
| password | varchar | hash do Django |
| is_active, date_joined, last_login | | padrão Django |

**Table** (mesa)
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | usado nas URLs |
| name | varchar(60) | |
| owner_id | FK User | o mestre; imutável no MVP |
| seq | bigint | contador de eventos, começa em 0 |
| max_players | smallint | padrão 6, `CHECK 1..6` |
| created_at, updated_at | ts | |

**TableMember**
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | |
| table_id, user_id | FK | `UNIQUE(table_id, user_id)` |
| role | enum `dm` \| `player` | `UNIQUE(table_id) WHERE role='dm'` (parcial) |
| status | enum `active` \| `removed` \| `banned` | |
| joined_at | ts | |

O limite de 6 jogadores ativos é imposto no serviço de entrada, em transação, travando a linha de `Table` (`select_for_update`) antes de contar. Não basta um `CHECK`.

**Invite**
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | |
| table_id | FK | |
| code | char(8) | único; alfabeto sem ambíguos |
| created_by | FK TableMember | |
| expires_at | ts nulo | |
| max_uses | int nulo; uses int | |
| revoked_at | ts nulo | |

**Asset** (imagem)
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | também nome do arquivo |
| table_id | FK | |
| uploaded_by | FK TableMember | mestre ou jogador; base das cotas e da regra "jogador exclui só o que enviou" |
| file | path | |
| width_px, height_px, size_bytes | int | |
| sha256 | char(64) | evita duplicar uploads idênticos na mesma mesa |

**Map**
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | |
| table_id | FK | |
| name | varchar(60) | |
| cols, rows | smallint | `CHECK 1..100` |
| is_active | bool | `UNIQUE(table_id) WHERE is_active` (parcial) |
| created_at | ts | |

**MapItem**
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | |
| map_id | FK | `ON DELETE CASCADE` |
| kind | enum `map_image` \| `token` \| `object` | |
| name | varchar(60) | |
| x, y | dec(7,2) | posição do canto superior esquerdo, em quadrados |
| w, h | dec(7,2) | tamanho em quadrados. Token: inteiros 1–4 |
| rotation | smallint | 0, 90, 180 ou 270 |
| z | int | ordem dentro do tipo |
| asset_id | FK nulo | |
| color | char(7) nulo | `#RRGGBB`; usada quando não há imagem |
| visible_to_players | bool | padrão `true` |
| locked | bool | padrão `false` |
| version | int | começa em 1; +1 a cada alteração. Base do controle de concorrência |
| created_at, updated_at | ts | |

Restrições: `CHECK` de limites (`x ≥ 0`, `y ≥ 0`, `x + w ≤ cols`, `y + h ≤ rows`) é verificada no serviço (depende do mapa); no banco ficam `CHECK` de faixa para `w, h > 0`.

**ItemControl** — `item_id` FK, `member_id` FK, `UNIQUE(item_id, member_id)`.

**AreaEffect**
| Campo | Tipo | Observações |
|---|---|---|
| id | uuid PK | |
| map_id | FK | `ON DELETE CASCADE` |
| created_by | FK TableMember | |
| caster_token_id | FK MapItem nulo | `ON DELETE SET NULL`; obrigatório quando o criador é jogador |
| shape | enum `sphere` \| `cylinder` \| `cube` \| `cone` \| `line` | |
| origin_x, origin_y | dec(6,1) | múltiplos de 0,5 |
| direction_deg | smallint | 0–359 (múltiplos de 45 no MVP) |
| size | smallint | raio, lado ou comprimento (quadrados, 1–60) |
| width | smallint nulo | só `line`; padrão 1 |
| height | smallint nulo | só `cylinder`; informativo |
| cover_mode | enum `center` \| `any_part` | padrão `center` |
| status | enum `preview` \| `active` | |
| affected_token_ids | JSON (lista de uuid) | congelada na confirmação |
| manual_overrides | JSON nulo | **[D]** RF-064 |
| label | varchar(40) | |
| color | char(7) | da paleta fixa |
| created_at, updated_at | ts | |
| expires_at | ts nulo | nulo = "até remover" (quando `active`) |
| version | int | |

`CHECK` por forma: `line` exige `width`; `cylinder` aceita `height`; as demais exigem ambos nulos.

**TableEvent** **[D]** (registro de auditoria): `id`, `table_id`, `seq`, `type`, `actor_id`, `payload` (JSON), `created_at`. Serve para depuração e, no futuro, para reenvio incremental.

### 6.3 Índices relevantes

`MapItem(map_id)`, `AreaEffect(map_id, expires_at)`, `TableMember(user_id, status)`, `Invite(code)` único, `Asset(table_id, sha256)`.

### 6.4 Regras de integridade

- Excluir `Table` apaga em cascata membros, convites, mapas, itens, áreas e assets (e os arquivos, em um passo explícito).
- Todo `MapItem`/`AreaEffect` modificado incrementa `version` e `Table.seq` na **mesma transação**.
- O dono da mesa tem sempre um `TableMember` com `role='dm'` e `status='active'`.

---

## 7. Contratos de comunicação em tempo real

### 7.1 Conexão

- **URL:** `wss://<host>/ws/mesas/<table_id>/`
- **Autenticação:** cookie de sessão do Django (mesma origem). Origem verificada.
- **Códigos de fechamento:**

| Código | Significado | Ação do cliente |
|---|---|---|
| 4401 | Não autenticado | Ir ao login |
| 4403 | Sem vínculo ativo / removido / banido | Mostrar "sem acesso", não reconectar |
| 4404 | Mesa inexistente ou encerrada | Voltar à lista de mesas |
| 4408 | Inatividade (sem *ping* por 60 s) | Reconectar |
| 4429 | Excesso de mensagens | Reconectar com *backoff* maior |
| 1006 / demais | Queda de rede | Reconectar com *backoff* |

### 7.2 Envelope e convenções

Todas as mensagens são JSON em texto UTF-8, com no máximo 8 KB.

```jsonc
// Cliente → servidor (comando)
{ "v": 1, "type": "item.move", "id": "7d1e…(uuid gerado pelo cliente)", "payload": { … } }

// Servidor → cliente (evento persistente)
{ "v": 1, "type": "item.moved", "seq": 1842, "ts": "2026-12-01T20:15:03.120Z", "payload": { … } }

// Servidor → cliente (resposta a um comando)
{ "v": 1, "type": "ack",   "reply_to": "7d1e…", "payload": { "seq": 1842 } }
{ "v": 1, "type": "error", "reply_to": "7d1e…", "payload": { "code": "forbidden", "message": "…", "detail": { … } } }
```

- **Coordenadas:** em quadrados, origem no canto superior esquerdo, `x→`, `y↓`. Decimais com no máximo 2 casas.
- **Ângulos:** graus, 0° = leste, sentido horário.
- **Tamanhos de área:** sempre em quadrados (inteiros). A conversão de metros é da interface.
- **Datas:** ISO 8601 em UTC.
- **IDs:** UUID.
- **`seq`:** presente em eventos **persistentes**. Eventos efêmeros (`*.dragging`, `presence.*`, `pong`) não têm `seq`.
- **Versionamento:** `v` no envelope; mudança incompatível sobe o número e o servidor recusa `v` desconhecido (`unsupported_version`).

### 7.3 Catálogo de mensagens

**Cliente → servidor**

| `type` | Quem pode | `payload` | Observações |
|---|---|---|---|
| `ping` | todos | `{}` | A cada 25 s. Responde `pong` |
| `sync.request` | todos | `{}` | Pede um novo snapshot (lacuna detectada) |
| `item.grab` | mestre; jogador controlador | `{ item_id }` | Pede o *lease* de arrasto. Resposta: `ack` ou `error: item_locked` |
| `item.drag` | quem tem o *lease* | `{ item_id, x, y }` | Efêmera. Máx. 15/s |
| `item.move` | mestre; jogador controlador | `{ item_id, x, y, base_version }` | Confirma o movimento. Libera o *lease* |
| `item.release` | quem tem o *lease* | `{ item_id }` | Cancela o arrasto sem mover |
| `item.create` | mestre | `{ map_id, kind, name, x, y, w, h, rotation?, z?, asset_id?, color?, visible_to_players?, controller_ids? }` | |
| `item.update` | mestre | `{ item_id, base_version, changes: { name?, w?, h?, rotation?, z?, asset_id?, color?, visible_to_players?, locked?, controller_ids? } }` | |
| `item.set_image` | mestre; jogador controlador | `{ item_id, base_version, asset_id }` | Só troca a imagem. Para o jogador é o único campo editável de um token |
| `item.delete` | mestre | `{ item_id }` | |
| `map.activate` | mestre | `{ map_id }` | |
| `area.create` | mestre; jogador (com `caster_token_id` próprio) | `{ map_id, shape, origin: {x,y}, direction_deg, size, width?, height?, cover_mode?, caster_token_id?, label?, color? }` | Cria em `preview` |
| `area.update` | criador; mestre | `{ area_id, base_version, changes: { origin?, direction_deg?, size?, width?, height?, cover_mode?, label?, color? } }` | Em `preview` é efêmera-persistente (ver §7.3.1). Em `active`, recalcula os atingidos |
| `area.confirm` | criador; mestre | `{ area_id, ttl_seconds }` | `ttl_seconds`: 30, 120, 600 ou `null` (até remover) |
| `area.recalculate` | criador; mestre | `{ area_id }` | Recalcula `affected_token_ids` |
| `area.remove` | criador; mestre | `{ area_id }` | |

**Servidor → cliente**

| `type` | Persistente (`seq`) | `payload` | Destino |
|---|:--:|---|---|
| `state.snapshot` | — (traz o `seq` atual) | ver §7.3.2 | Só o cliente que conectou/pediu |
| `item.created` | ✅ | item completo | Todos (jogadores só se visível) |
| `item.updated` | ✅ | item completo (inclui `version`) | Idem |
| `item.moved` | ✅ | `{ item_id, x, y, version, by: member_id }` | Idem |
| `item.deleted` | ✅ | `{ item_id }` | Idem (para jogadores, também ao ocultar) |
| `item.dragging` | ❌ | `{ item_id, x, y, by }` | Todos, exceto o remetente |
| `item.grabbed` / `item.released` | ❌ | `{ item_id, by }` | Todos |
| `map.activated` | ✅ | `{ map, items, areas }` (snapshot do mapa) | Todos |
| `area.created` / `area.updated` | ✅ | área completa | Todos |
| `area.confirmed` | ✅ | área completa (com `affected_token_ids`, `expires_at`) | Todos |
| `area.removed` | ✅ | `{ area_id, reason: "manual"\|"expired"\|"abandoned"\|"map_changed" }` | Todos |
| `member.joined` / `member.updated` / `member.removed` | ✅ | membro | Todos |
| `presence.update` | ❌ | `{ online: [member_id…] }` | Todos |
| `table.updated` | ✅ | `{ name }` | Todos |
| `table.closed` | ✅ | `{}` | Todos |
| `ack` / `error` / `pong` | ❌ | ver §7.2 | Remetente |

#### 7.3.1 Atualizações de *preview* de área

Enquanto a área está em `preview`, o criador envia `area.update` com a nova origem/direção/tamanho, no máximo 15 vezes por segundo. O servidor **não incrementa `seq` por *preview*** (evita inflar o contador): usa o evento `area.updated` com a flag `"transient": true` e **sem `seq`**, recalcula os atingidos e difunde. Só `area.create` e `area.confirm` gravam `seq` e persistem o estado final. Após a confirmação, todo `area.update` é persistente e leva `seq`.

#### 7.3.2 Snapshot

```jsonc
{
  "type": "state.snapshot", "seq": 1842, "server_time": "2026-12-01T20:15:03.500Z",
  "payload": {
    "table":  { "id": "…", "name": "A Mina Perdida" },
    "me":     { "member_id": "…", "role": "player" },
    "members": [ { "id": "…", "display_name": "Ana", "role": "dm", "online": true } ],
    "map":    { "id": "…", "name": "Caverna", "cols": 30, "rows": 20 },
    "items":  [ { "id": "…", "kind": "token", "name": "Goblin 1", "x": 4, "y": 7, "w": 1, "h": 1,
                  "rotation": 0, "z": 0, "asset_url": "/midia/…", "color": null,
                  "locked": false, "controller_ids": ["…"], "version": 5 } ],
    "areas":  [ { "id": "…", "shape": "sphere", "origin": {"x":10,"y":10}, "direction_deg": 0,
                  "size": 4, "status": "active", "affected_token_ids": ["…"],
                  "expires_at": "2026-12-01T20:17:00Z", "created_by": "…", "label": "Bola de Fogo", "version": 2 } ]
  }
}
```

Para o jogador, `items` omite os ocultos, e `controller_ids` de itens alheios pode ser omitido (decisão de privacidade; o cliente só precisa saber se ele mesmo controla).

### 7.4 Concorrência, conflitos e consistência

**Mecanismo.**
1. **Serialização por mesa:** todo comando que altera estado abre uma transação e executa `SELECT ... FOR UPDATE` na linha da `Table`. Incrementa `Table.seq` e grava o que mudou. Os eventos têm uma ordem total (`seq`).
2. **Difusão após o *commit*** (`transaction.on_commit`), para ninguém ver um estado que acabou desfeito.
3. **Controle otimista por item:** `item.move` e `item.update` trazem `base_version`. Se `base_version ≠ item.version` atual, o servidor recusa com `error: stale_version` e envia, em `detail.current`, o item atual.
4. ***Lease* de arrasto (trava suave):** antes de arrastar, o cliente envia `item.grab`. O servidor faz `SET lease:<mesa>:<item> = <member> NX EX 10` no Redis. O *lease* é renovado a cada `item.drag` e liberado em `item.move`, `item.release`, desconexão ou expiração (10 s). Se outro membro o detém, a resposta é `error: item_locked` com o nome de quem arrasta. **O mestre pode tomar o *lease*** (o anterior recebe `item.released`).
5. **Idempotência:** o servidor guarda por 5 min o resultado de cada `id` de comando. Reenvio do mesmo `id` (após reconexão) devolve o mesmo `ack`/`error` sem reaplicar.
6. **Um comando pendente por item:** o cliente não envia novo `item.move` do mesmo item antes do `ack` do anterior. Evita falsos `stale_version` por si mesmo.

**Cenários e comportamento esperado (todos com teste automatizado):**

| # | Cenário | Resultado |
|---|---|---|
| C1 | Dois jogadores controladores tentam arrastar o mesmo token ao mesmo tempo | O primeiro `item.grab` vence. O segundo recebe `item_locked` e a interface mostra "Ana está movendo". |
| C2 | Mestre move um token enquanto o jogador o arrasta | O mestre toma o *lease*. O jogador recebe `item.released`, seu arrasto é cancelado, e a posição volta à do servidor. Se o `item.move` do jogador chegar depois, recebe `stale_version`/`item_locked` e nada muda. |
| C3 | Mestre exclui o item durante o arrasto | `item.deleted` chega; o `item.move` posterior recebe `item_not_found`. O arrasto é descartado. |
| C4 | Mestre revoga o controle (ou trava o item) durante o arrasto | O `item.move` seguinte recebe `forbidden` (reautorização no commit). A posição volta à do servidor. |
| C5 | Dois comandos de itens **diferentes** chegam juntos | Sem conflito. Ambos aplicados em ordem de `seq`. |
| C6 | Mensagens duplicadas por reenvio | Idempotência por `id`: aplicadas uma só vez. |
| C7 | Dois cliques simultâneos de entrada para a última vaga | Só um entra (trava de linha em `Table`). O outro recebe "mesa cheia". |
| C8 | Duas pessoas editam a mesma área | O `base_version` decide: o segundo recebe `stale_version` e o estado atual. |

**Política de resolução:** o servidor decide pela ordem de chegada ao *lock* da mesa (*last-writer-wins* **controlado**: só vale se a versão-base bate). Quem perde recebe o estado atual e a interface reverte. Nenhuma alteração é perdida em silêncio: toda recusa gera `error` ao autor.

**Detecção de lacunas.** Cada evento persistente tem `seq` consecutivo. Se o cliente receber `seq > último + 1`, descarta o evento, pede `sync.request` e substitui o estado local pelo snapshot. Eventos com `seq ≤ último` são ignorados (duplicata).

**Reconexão e perda de conexão.**
1. O cliente envia `ping` a cada 25 s. Sem `pong` em 10 s, considera a conexão morta e fecha.
2. Reconexão automática: espera 0,5 s, 1 s, 2 s, 4 s, 8 s, depois 15 s fixos, com variação aleatória de ±20% (*jitter*). Ao voltar a ficar visível (`visibilitychange`) ou ficar *online* (`online`), tenta na hora.
3. A cada conexão bem-sucedida o servidor envia **`state.snapshot`**. O cliente substitui o estado local por inteiro, descartando o que estava pendente. **Decisão:** não existe fila de comandos offline no MVP, pois reaplicar ações antigas sobre um estado que mudou geraria conflitos difíceis de explicar ao usuário.
4. Enquanto desconectado: interface em **somente leitura** com faixa "Reconectando…". Um arrasto em andamento é cancelado e o item volta à última posição conhecida.
5. Comandos enviados sem `ack` no momento da queda são tratados como **desconhecidos**: após reconectar, o cliente olha o snapshot. Não reenvia automaticamente, a não ser que o usuário repita.
6. Do lado do servidor, `disconnect` libera os *leases* e *previews* da conexão e atualiza a presença (só vira offline se não houver outra aba).
7. Reinício do servidor: ver RNF-R04. O estado persistido garante que nada confirmado se perde. Um arrasto em curso se perde (esperado).

**Por que snapshot completo e não reenvio incremental?** O estado de uma mesa é pequeno (RNF-P02), então o snapshot é simples, robusto e fácil de testar. O reenvio incremental (a partir do `TableEvent`) fica como otimização **[D]**.

### 7.5 Códigos de erro

| `code` | Significado |
|---|---|
| `invalid_message` | JSON ou esquema inválido |
| `unsupported_version` | `v` desconhecido |
| `forbidden` | Papel/controle insuficiente (inclui item travado) |
| `item_not_found`, `area_not_found`, `map_not_found` | Alvo inexistente (ou de outra mesa) |
| `stale_version` | `base_version` desatualizada (`detail.current` traz o estado atual) |
| `item_locked` | Outro membro detém o *lease* (`detail.by`) |
| `out_of_bounds` | Posição fora do mapa |
| `invalid_size` | Tamanho de área ou de item inválido |
| `limit_reached` | Limite de áreas, itens ou jogadores |
| `rate_limited` | Excesso de mensagens |
| `internal_error` | Falha inesperada (sem vazar detalhes) |

Mensagens sobre alvos de **outra mesa** retornam o mesmo `*_not_found`, para não revelar a existência de dados alheios.

### 7.6 Visibilidade (grupos do Channels)

Cada conexão entra em dois grupos: `mesa.<id>` (todos) e, se for o mestre, `mesa.<id>.dm`. Eventos sobre itens **visíveis** vão ao grupo `mesa.<id>`. Eventos sobre itens **ocultos** vão só ao `mesa.<id>.dm`. Quando o mestre revela um item, os jogadores recebem `item.created`. Quando oculta, recebem `item.deleted`. As listas `affected_token_ids` e o painel "Atingidos" são filtrados por papel antes do envio (o servidor monta um *payload* para jogadores e outro para o mestre quando há diferença).

### 7.7 Endpoints HTTP (complemento)

| Método e caminho | Quem | Descrição |
|---|---|---|
| `POST /mesas/<id>/imagens/` | mestre, jogador | Upload (multipart), com cotas por papel (RF-040). Retorna `{ asset_id, url, width_px, height_px }` |
| `DELETE /mesas/<id>/imagens/<asset_id>/` | mestre; jogador (só as próprias, sem uso por outro item) | Remove a imagem |
| `GET /midia/<asset_id>/` | membros da mesa | Entrega o arquivo, após verificar o vínculo |
| `GET /saude/` | público | Saúde (banco e Redis) |
| Demais telas (contas, mesas, convites, membros, mapas) | conforme §2.3 | Views/formulários Django. Mudanças relevantes são difundidas por WS |

---

## 8. Fluxos principais

### 8.1 Cadastro, criação de mesa e convite

1. Usuário se cadastra (RF-001) e entra (RF-002).
2. Em "Minhas mesas" escolhe "Nova mesa", informa o nome → mesa criada, ele é o mestre, um mapa vazio fica ativo (RF-010).
3. No painel do mestre, "Convidar" gera o código/link (RF-020) e o mestre o envia por onde preferir.
4. Jogador abre o link (ou digita o código), faz login se preciso e vê "Entrar na mesa X?". Ao confirmar, o servidor valida convite e vaga (RF-014) e cria o vínculo.
5. O jogador é levado à mesa; o mestre vê `member.joined` e a presença.

### 8.2 Preparar o mapa (mestre)

1. Abre o painel do mestre → "Imagens" → envia a imagem do mapa (RF-040). Os jogadores podem enviar suas próprias imagens e usá-las nos tokens que controlam (RF-051b).
2. Cria um item `map_image` usando essa imagem; ajusta posição/tamanho para alinhar à grade.
3. Cria tokens (imagem ou cor/iniciais), define o tamanho e **atribui o controle** de cada token de personagem ao jogador correspondente (RF-046). Como o mestre não é jogador, ele também cria **NPCs e inimigos** (sem controlador: só ele os move) e **tokens controlados** por jogadores, como aliados, montarias e invocações. Um mesmo token pode ter mais de um controlador.
4. Opcional: oculta itens ainda não revelados (RF-048).

### 8.3 Mover um token

```mermaid
sequenceDiagram
  participant J as Jogador (navegador)
  participant S as Servidor (consumer + serviços)
  participant R as Redis
  participant DB as PostgreSQL
  participant O as Outros clientes
  J->>S: item.grab {item_id}
  S->>S: autoriza (papel, controle, locked, visível)
  S->>R: SET lease NX EX 10
  S-->>J: ack
  loop arrastando (≤15/s)
    J->>S: item.drag {x,y}
    S-->>O: item.dragging {x,y} (efêmero)
  end
  J->>S: item.move {x,y,base_version}
  S->>DB: BEGIN; lock Table; reautoriza; confere versão e limites
  S->>DB: grava item (version+1), Table.seq+1; COMMIT
  S->>R: libera lease
  S-->>O: item.moved {seq,...} (após commit)
  S-->>J: ack {seq} + item.moved
```

**Falha:** se a autorização, a versão ou os limites falharem, o servidor responde `error` só ao autor; o cliente reverte o item à posição do servidor e mostra um aviso curto. Nada é difundido.

### 8.4 Lançar Bola de Fogo (jogador)

```mermaid
sequenceDiagram
  participant J as Jogador
  participant S as Servidor
  participant O as Mestre e demais
  J->>J: Ferramenta "Área" → Esfera → raio 4 q (6 m) → seleciona o próprio token como lançador
  J->>S: area.create {sphere, origin, size:4, caster_token_id}
  S->>S: autoriza (token é dele?) + valida tamanho + calcula atingidos
  S-->>O: area.created (status=preview, atingidos)
  loop ajustando a origem
    J->>S: area.update {origin} (≤15/s)
    S-->>O: area.updated (transient, atingidos recalculados)
  end
  J->>S: area.confirm {ttl_seconds:120}
  S->>S: congela affected_token_ids; expires_at = agora+120 s
  S-->>O: area.confirmed {seq, affected_token_ids, expires_at}
  Note over O: Forma sólida + tokens destacados + painel "Atingidos"
  S-->>O: area.removed {reason:"expired"} (aos 120 s) — ou remoção manual antes
```

### 8.5 Mestre cria área "do nada"

Igual a 8.4, sem `caster_token_id` obrigatório, e podendo escolher "até remover" como duração.

### 8.6 Perda e retomada da conexão

1. A rede cai. O cliente perde o `pong`, muda para "Reconectando…" e entra em somente leitura (RF-057).
2. As tentativas seguem o *backoff* da §7.4.
3. Conectou: o servidor valida o vínculo e envia o snapshot. O cliente substitui o estado e remove a faixa.
4. Os demais veem a presença oscilar (offline → online).

### 8.7 Remoção de um participante

Mestre → "Remover" → servidor marca `status=removed`, fecha as conexões (4403), emite `member.removed` e remove o controle dele nos tokens. Os demais veem a mudança. Banir é igual, mas bloqueia novos convites para aquele usuário.

---

## 9. Requisitos de interface

### 9.1 Princípios

Mapa em primeiro plano; controles secundários recolhíveis; só uma tarefa por tela no celular; sem *hover*; feedback imediato em toda ação.

### 9.2 Desktop (≥ 1024 px)

```
┌─────────────────────────────────────────────────────────────────┐
│ Mesa: A Mina Perdida   ● Conectado    [Grade] [Zoom −/+]  [Sair]│
├───────────────┬─────────────────────────────────┬───────────────┤
│ Participantes │                                 │ Painel do     │
│ ● Ana (Mestre)│        MAPA (canvas)            │ mestre (abas) │
│ ● Bruno       │                                 │ • Itens       │
│ ○ Carla       │                                 │ • Imagens     │
│               │                                 │ • Mapas       │
│ Barra de      │                                 │ • Pessoas     │
│ ferramentas:  │                                 │ • Convites    │
│ ▢ Selecionar  │                                 │               │
│ ◎ Área        │                                 │ (jogador: sem │
│               │                                 │  este painel; │
│               │                                 │  vê "Atingi-  │
│               │                                 │  dos")        │
└───────────────┴─────────────────────────────────┴───────────────┘
```

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RI-D01 | E | Mouse: arrastar token move; arrastar fundo desloca; roda do mouse dá zoom centrado no cursor |
| RI-D02 | E | Atalhos: `Esc` cancela arrasto/ferramenta; `Del` exclui item selecionado (mestre, com confirmação); `G` alterna grade |
| RI-D03 | E | Painéis laterais recolhíveis para ampliar o mapa |
| RI-D04 | E | O cursor e os realces indicam o que é arrastável (tokens do jogador) e o que não é |

### 9.3 Celular (< 768 px)

```
┌───────────────────────────┐
│ A Mina Perdida  ● ☰      │  ← cabeçalho compacto; ☰ abre menu
├───────────────────────────┤
│                           │
│        MAPA (canvas)      │  ← ocupa o máximo de altura
│                           │
├───────────────────────────┤
│ [Selecionar] [Área] [Mais]│  ← barra inferior (polegar)
└───────────────────────────┘
  "Mais" → painéis (Participantes / Painel do mestre) como *bottom sheet*
```

| ID | Pri. | Requisito |
|----|:--:|-----------|
| RI-M01 | E | **Um dedo** sobre token controlado arrasta o token; sobre o fundo desloca o mapa; **dois dedos** dão zoom (pinça) e deslocamento |
| RI-M02 | E | Alvos de toque ≥ 44×44 px; tokens pequenos têm área de toque ampliada (mínimo efetivo de 44 px na tela) |
| RI-M03 | E | Para evitar arrastos acidentais, o arrasto de token inicia após deslocamento de ≥ 6 px; **toque longo** (500 ms) em um item abre o menu contextual (substitui o clique direito) |
| RI-M04 | E | O token arrastado fica **acima do dedo** (deslocamento visual) para o dedo não cobrir o destino, com alvo (quadrado de destino) destacado |
| RI-M05 | E | Painéis laterais viram *bottom sheets* ou telas dedicadas; o painel do mestre usa abas rolantes na horizontal |
| RI-M06 | E | Ferramenta de área em passos: forma → tamanho → toque no mapa para a origem → ajustar a direção arrastando → Confirmar. O botão Confirmar fica na barra inferior |
| RI-M07 | E | O canvas usa `touch-action: none`; o resto da página rola normalmente; impede o zoom padrão do navegador dentro do canvas |
| RI-M08 | E | Suporta orientação retrato e paisagem; redimensionar não perde o estado de zoom/posição |
| RI-M09 | D | Evitar que a tela apague durante a sessão (*Screen Wake Lock API*, quando disponível) |

### 9.4 Roteiro de aceite de interface móvel

Em Android (Chrome) e iPhone (Safari): (1) entrar por link de convite; (2) arrastar o próprio token 5 quadrados; (3) tentar arrastar token alheio (não move, aviso aparece); (4) pinça para ampliar e deslocar; (5) criar um cone de 3 quadrados e confirmar; (6) ativar o modo avião por 15 s e reconectar. Todos os passos devem passar sem recarregar a página.

### 9.5 Ferramenta de área (detalhe de interação)

- Seletor de forma com ícones e rótulos (Esfera, Cilindro, Cubo, Cone, Linha).
- Campo de tamanho com seletor "quadrados | metros" e tradução instantânea (ex.: `4 q = 6 m`). Para linha, dois campos (comprimento e largura); para cilindro, raio e altura.
- Atalhos de magias da tabela da §3.7.4.
- A origem é escolhida tocando/clicando no mapa; o ponto "encaixa" em vértice ou centro de quadrado (alternável).
- A direção é definida arrastando a partir da origem (em passos de 45°).
- A forma tem preenchimento translúcido + contorno tracejado em *preview* e contínuo ao confirmar; tokens atingidos recebem um anel de destaque **e** um ícone (não depender só de cor).
- Contagem regressiva visível da duração restante.

### 9.6 Estados e mensagens

Toda ação recusada pelo servidor exibe um aviso curto (ex.: "Este token é controlado por Ana") e reverte visualmente. Estados vazios explicam o próximo passo ("Nenhum item. Envie uma imagem para começar").

---

## 10. Riscos

| # | Risco | Prob. | Impacto | Mitigação |
|---|---|:--:|:--:|---|
| R1 | Interação de toque (arrastar token × deslocar mapa × pinça) ficar frustrante | Alta | Alto | Protótipo cedo (fase 2); *threshold* de arrasto; testes em aparelhos reais; ver RI-M01–M04 |
| R2 | Conflitos de movimentação gerarem estados divergentes | Média | Alto | Serialização por mesa, versionamento, *lease*, snapshot na reconexão e testes de convergência (RF-059) |
| R3 | Regra de "token atingido" não agradar ao grupo | Baixa | Médio | Regra do centro do quadrado aceita; modo `any_part` e ajuste manual pelo mestre como válvulas de escape |
| R4 | Escopo crescer (chat, dados, névoa, iniciativa, ficha) | Alta | Alto | Fases futuras registradas; seção de sugestões separada; critério "não está na §3 → não entra" |
| R5 | Ambientes de implantação sem suporte confiável a WebSocket (alguns provedores, *proxies*) | Média | Alto | Testar a implantação cedo (fase 0/1); documentar a configuração do *proxy* (cabeçalhos `Upgrade`); ver §15 |
| R6 | Upload de imagens, agora também por **jogadores**: abuso, arquivos maliciosos, uso de disco, conteúdo impróprio | Média | Médio | RNF-S06, cotas por jogador e por mesa, limite de taxa, reprocessamento, mestre pode excluir qualquer imagem, limpeza de órfãos |
| R7 | Testar WebSocket e concorrência ser trabalhoso e frágil | Média | Médio | Lógica em serviços puros; poucos testes de consumer, bem focados; PostgreSQL no CI |
| R8 | Redis indisponível derruba o tempo real | Baixa | Alto | `/saude/` e alerta no log; o cliente reconecta; documentar o reinício |
| R9 | Dependência da importação de ficha do D&D Beyond (sem API oficial, termos, formato instável) | Alta (se for feita) | Médio | Mantida fora do MVP; abordagem do usuário enviar o PDF e *fallback* manual (§12) |
| R10 | Direitos autorais: imagens de mapa/token enviadas pelos usuários e conteúdo de D&D | Baixa | Médio | Uso privado entre amigos; sem catálogo público; só o conteúdo livre do SRD embutido nos atalhos; aviso nos termos de uso |
| R11 | Desempenho do canvas em celulares fracos com mapas grandes | Média | Médio | Imagens limitadas a 8192 px, `createImageBitmap`, desenho sob demanda (*dirty flag*), RNF-P03 |
| R12 | Segurança: IDOR (acessar dados de outra mesa por ID) | Média | Alto | Toda consulta filtra por mesa e vínculo; respostas `*_not_found` uniformes; testes de acesso cruzado |
| R13 | Perda de dados (sem *backup*) | Média | Médio | RNF-R05 |

---

## 11. Divisão em fases de entrega

Não estimo prazos (não os informou). Cada fase termina com algo demonstrável e testado.

### Fase 0 — Fundação
Repositório, estrutura do §5.3, `docker-compose` (web + Redis + PostgreSQL), settings por ambiente, CI (lint + testes + migrações), `README`, primeiros ADRs, `/saude/`, **conexão WebSocket "olá mundo" implantada** para validar o risco R5.
**Pronto quando:** `docker compose up` roda localmente e o CI passa.

### Fase 1 — Contas, mesas e convites [E]
RF-001–005, RF-010–014, RF-020–022, RF-024–027. Páginas HTML responsivas. Inclui verificação de e-mail e redefinição de senha.
**Pronto quando:** um usuário cria uma mesa, convida outro por link e o mestre remove/bane; a matriz de permissões HTTP tem testes.

### Fase 2 — Mapa, itens e painel do mestre (sem tempo real) [E]
RF-030–035, RF-040–047, RF-050, RF-051b (parte HTTP), RF-070–072. Canvas com grade, zoom, deslocamento; upload do mestre e dos jogadores com cotas; CRUD de itens e controle.
**Pronto quando:** o mestre monta uma cena com mapa e tokens e a recarrega com tudo no lugar. Já se testa o toque aqui (R1).

### Fase 3 — Tempo real e movimentação [E]
RF-051–059; contratos da §7 (exceto áreas). Consumer, snapshot, `seq`, *leases*, idempotência, reconexão, presença, somente leitura offline, cenários C1–C8.
**Pronto quando:** dois navegadores veem o movimento um do outro, a suíte de concorrência passa e a queda de rede de 20 s se recupera sozinha.

### Fase 4 — Áreas de efeito [E]
RF-060–068, geometria (§3.7.9), eventos `area.*`, expiração, painel "Atingidos".
**Pronto quando:** uma Bola de Fogo de um jogador aparece para todos com os tokens corretos; todos os casos G1–G8 têm resultado fixado e passam.

### Fase 5 — Acabamento, robustez e entrega [E/D]
Roteiro de aceite móvel (§9.4); itens **[D]** priorizados (RF-006, RF-023, RF-048, RF-049, RF-064, `any_part`); teste ponta a ponta (RNF-Q07); testes de carga leve (RNF-P01); cabeçalhos de segurança; documentação final e implantação.
**Pronto quando:** uma sessão real com o grupo é jogada de ponta a ponta e o `README` permite a outra pessoa subir o projeto.

### Fases futuras (fora do MVP, ordem sugerida, ajustável)
| Fase | Conteúdo |
|---|---|
| F1 | Rolagem de dados (RF-F02) e chat (RF-F01) |
| F2 | Controle de iniciativa (RF-F04) |
| F3 | Névoa de guerra (RF-F03), que se apoia na visibilidade por item já existente |
| F4 | Importação de ficha (RF-F05; §12) |

---

## 12. Importação de ficha do D&D Beyond (funcionalidade futura)

> **Status:** análise para decisão futura. **Não faz parte do MVP.**
> **Método:** consultei fontes públicas por busca na web em 2026-12-01. **Não consegui abrir e ler integralmente os Termos de Uso**, e algumas conclusões vêm de relatos de usuários e de pessoal de suporte em fóruns. Marco o que **não** pude confirmar.

### 12.1 O que foi verificado

| Afirmação | Situação | Fonte |
|---|---|---|
| O D&D Beyond **não oferece API pública oficial** de personagens. Pessoal de suporte afirma que os dados JSON da ficha fazem parte da arquitetura do site e **não são uma API pública**. | **Confirmado em fóruns oficiais** (posts de equipe). Alguns posts antigos mencionam uma API pública "no *roadmap*"; **não encontrei evidência de que tenha sido lançada**. Não confirmado como estado atual. | [Fórum: D&D Beyond API](https://www.dndbeyond.com/forums/d-d-beyond-general/d-d-beyond-feedback/188822-d-d-beyond-api/unread), [Fórum: character sheet raw data](https://www.dndbeyond.com/forums/d-d-beyond-general/bugs-support/72946-character-sheet-raw-data) |
| Existe um *endpoint* não documentado que devolve o JSON de um personagem. A equipe **desencoraja** ferramentas que dependam dele, pois "pode mudar sem aviso". Houve também um tópico de **remoção de *endpoints* não documentados**. | Relatado por usuários e por equipe. **Não testei o *endpoint*** e não o descrevo aqui. | [Fórum: removed undocumented api endpoints](https://www.dndbeyond.com/forums/d-d-beyond-general/d-d-beyond-feedback/71065-removed-undocumented-api-endpoints-regarding?page=2), [Fórum: computer readable character export](https://www.dndbeyond.com/forums/d-d-beyond-general/bugs-support/18969-computer-readable-character-export?comment=2) |
| A única exportação **oficial** é em **PDF**: *Manage* → *Export to PDF*. | **Confirmado** pelo artigo de suporte. | [Suporte: Export Sheet](https://dndbeyond-support.wizards.com/hc/en-us/articles/7747238449556-Export-Sheet) |
| O PDF exportado é um formulário **preenchível** (campos legíveis). | **Parcialmente confirmado**: vem de resumos de busca e de relatos de usuários. **Não abri um PDF real** para checar os nomes dos campos. | [Fórum: PDF export beta](https://www.dndbeyond.com/forums/d-d-beyond-general/news-announcements/5700-beta-update-august-4th-pdf-export-and-custom?comment=69) |
| Há relatos de PDFs **em branco ou desatualizados** (o PDF só reflete o personagem no momento da exportação). | Relatos de usuários. Tratar como risco. | [Fórum: character exports are empty](https://www.dndbeyond.com/forums/d-d-beyond-general/bugs-support/11036-character-exports-are-empty?comment=2) |
| Os **Termos** proíbem *scraping* / acesso automatizado. | **Não confirmado.** Há relatos de usuários e de suporte de que é proibido, e de que há limitação de taxa contra robôs, mas **não li a cláusula**. A página de termos listava atualização em 25/06/2026. Leia-a: [Termos do D&D Beyond](https://www.dndbeyond.com/terms-conditions). | [Termos](https://www.dndbeyond.com/terms-conditions) |
| Para um acesso externo ao personagem, ele precisaria estar **público/compartilhável**. | **Não confirmado** (é a minha expectativa pelo funcionamento do site). Verificar. | — |

### 12.2 Alternativas viáveis

| # | Abordagem | Prós | Contras e riscos | Dependências |
|---|---|---|---|---|
| A | **Usuário exporta o PDF e envia ao tabletop**; o servidor lê os campos do formulário (ex.: `pypdf`, `get_fields()`) | Caminho **oficial**; o usuário age com o próprio dado; sem acesso automático ao site; sem depender de ficha pública | Nomes de campos podem mudar entre versões e entre as regras 2014/2024 (**a verificar**); PDFs vazios/desatualizados; imagem do personagem e lista de magias podem não vir (**a verificar**); exige passo manual | Biblioteca de PDF; camada de mapeamento por versão; PDF real de teste |
| B | **Usuário envia/cola o JSON** copiado do navegador | Dados mais ricos que o PDF | Formato **não documentado e instável**; zona cinzenta dos termos; instruções pouco amigáveis, sobretudo no celular | Esquema próprio tolerante a mudanças |
| C | **Servidor busca o JSON** diretamente do *endpoint* não documentado | Experiência mais fluida | Contraria a recomendação da equipe; risco de violar os termos (a verificar); quebra sem aviso; ficha precisa estar pública; risco de bloqueio por taxa | Ficha pública; aceitar a fragilidade |
| D | **Extensão de navegador / *bookmarklet*** que lê a ficha na sessão do próprio usuário (modelo de extensões de terceiros existentes, como a Beyond20) | O dado sai do navegador do usuário | Exige desenvolver e distribuir uma extensão; manutenção contínua; também depende da estrutura do site | Extensão por navegador |
| E | **Ficha simples própria** (nome, imagem, PV, atributos, magias) preenchida à mão | Sem dependências externas; estável | Trabalho manual do jogador | Nenhuma |

### 12.3 Recomendação

1. **Fazer E primeiro** (formulário de ficha simples), porque é o *fallback* de todas as outras e define o **modelo interno** da ficha.
2. **Adicionar A** (envio do PDF exportado) como importação **opcional**, atrás de uma interface `CharacterImporter`, com **tela de pré-visualização e confirmação** antes de gravar. Qualquer campo não reconhecido cai para preenchimento manual.
3. **Não implementar C** no servidor: fragilidade e risco de termos. Reavaliar apenas se houver API oficial.
4. **Antes de começar A:** (i) exportar PDFs reais de personagens seus (com e sem magias) e **inspecionar os campos**; (ii) ler os Termos; (iii) confirmar se imagem e magias vêm no PDF.
5. **Privacidade e direitos:** guardar apenas os campos úteis; descartar o PDF original após a leitura (ou guardá-lo só se o usuário optar); não copiar textos de descrição de conteúdo que não seja do SRD.

### 12.4 Dados da ficha úteis ao tabletop

| Dado | Uso no tabletop | Observação |
|---|---|---|
| Nome | Rótulo do token e da lista de participantes | |
| Imagem | Imagem do token | Pode não estar no PDF (a verificar); alternativa: upload manual |
| Pontos de vida (máx. e atuais) | Barra/valor no token e no painel | Atualização durante o jogo exigiria um campo editável no tabletop (decisão futura) |
| Atributos (FOR, DES, CON, INT, SAB, CAR) | Consulta rápida na tela do jogador | |
| Lista de magias | Atalhos de "Área de efeito" | **Só o nome vem do PDF**; a **forma e o tamanho** da área vêm de um catálogo próprio |

**Catálogo de magias com área:** a ficha não traz a geometria. A abordagem é um catálogo local (nome → forma, tamanho em quadrados) baseado no **SRD 5.1**, que é conteúdo livre (a licença é a Creative Commons; **confirme os termos de atribuição na fonte oficial antes de publicar**). Magias fora do SRD ficam sem atalho, e o jogador informa a área à mão. O modelo `AreaEffect` desta especificação já comporta isso: o atalho só preenche os campos.

---

## 13. Suposições adotadas

Corrija o que não condizer.

| # | Suposição | Impacto se errada |
|---|---|---|
| S1 | Aplicação web acessada pelo navegador; sem *app* nativo | Alto |
| S2 | Tempo real por WebSocket com Django Channels + Redis (alternativas na §5.2) | Alto |
| S3 | Autenticação por e-mail e senha, sem login social | Baixo |
| S4 | **Mestre e jogadores** fazem upload. Jogadores só usam a imagem em tokens que controlam; cotas: jogador 5 MB/arquivo e 10 imagens; mestre 10 MB/arquivo; 200 MB por mesa (valores meus) | Médio |
| S5 | Um mapa ativo por mesa por vez; a mesa pode ter vários mapas guardados | Médio |
| S6 | "2 mesas simultâneas" é **dimensionamento de referência, não requisito**: o sistema não bloqueia mais mesas e deve poder crescer (confirmado por você) | Baixo |
| S7 | Cada mesa tem 1 mestre fixo (o criador); transferência de mestre é futura | Baixo |
| S8 | O mestre **não** é jogador, mas coloca NPCs, inimigos e tokens controlados por jogadores (confirmado por você) | Baixo |
| S9 | Entrada por convite é **imediata** (sem fila de aprovação); o controle é por remoção/banimento | Médio |
| S10 | Banco PostgreSQL; mídia em disco local | Médio |
| S11 | Frontend com templates + HTMX + módulo JS de Canvas, sem SPA e sem *bundler* | Médio |
| S12 | Regras: **D&D 5e, edição de 2024** (confirmado). As 5 formas pedidas seguem iguais. A edição de 2024 acrescenta a forma **Emanação** (ver §3.7.4), registrada como desejável | Baixo |
| S13 | Regra de "atingido": **centro do quadrado** dentro da forma (§3.7.5) | Médio |
| S14 | Origem de área em **vértice ou centro** de quadrado (múltiplos de 0,5); direção em passos de 45° | Médio |
| S15 | Duração padrão da área: **2 min**, com opções 30 s, 10 min e "até remover" | Baixo |
| S16 | Limites: 2 áreas por jogador, 20 por mapa, tamanhos de 1 a 60 quadrados, mapas até 100×100, imagens até 10 MB / 8192 px, convite de 8 caracteres e 7 dias | Baixo |
| S17 | Jogador pode criar área **em qualquer origem**, desde que seja para o próprio token; alcance da magia não é validado | Médio |
| S18 | Tokens se movem sem limite de deslocamento (sem validar velocidade) | Baixo |
| S19 | Sem fila de comandos offline; reconexão = snapshot completo | Médio |
| S20 | Sem Celery; tarefas leves em `asyncio`/cron | Baixo |
| S21 | Hospedagem em **VPS** e SMTP disponível (confirmado); sem outros detalhes que afetem o desenho | Baixo |
| S24 | Metas numéricas de desempenho (§4.1) são propostas minhas | Baixo |
| S22 | Interface somente em pt-BR | Baixo |
| S23 | Itens ocultos (RF-048) entram como **desejável** porque o painel do mestre precisa de um jeito de preparar cenas. **Não** é névoa de guerra | Baixo |

---

## 14. Sugestões opcionais para versões futuras

Não fazem parte do que foi pedido. Estão aqui só como ideias.

- Régua de medição de distância (em quadrados e metros).
- "Ping" no mapa para chamar a atenção.
- Desfazer/refazer para o mestre.
- Transferência de mestre; mestre-assistente.
- Barra de PV no token e condições (cego, caído…) como ícones.
- Alcance e deslocamento: mostrar o alcance de movimento do token.
- Áreas ancoradas a um token que se move junto com ele (auras).
- Duração de área contada em **rodadas** (1 rodada = 6 s) em vez de segundos.
- Grade hexagonal.
- Exportar/importar uma mesa (mapas, itens) como arquivo.
- Biblioteca de tokens e mapas reaproveitável entre mesas.
- PWA instalável e tema escuro.
- Notas privadas do mestre por item.
- Login social (Google/Discord).
- Alcance de magia validado a partir do token lançador.

---

## 15. Perguntas em aberto

Já resolvidas por você (ver §16): hospedagem (VPS), edição das regras (2024), regra de atingido, papel do mestre, SMTP, limite de mesas, upload por jogadores e demo pública. Restam:

1. **Emanação (2024):** quer a 6ª forma `emanation` (RF-069, desejável)? E as magias dos atalhos precisam ser conferidas contra o livro ou o SRD 5.2 de 2024.
2. **Domínio e HTTPS:** haverá domínio? (WSS exige HTTPS em produção; numa VPS, certificado automático via Let's Encrypt resolve se houver domínio.)
3. **Retenção:** mesas inativas devem ser arquivadas ou apagadas após algum tempo? (Padrão atual: nunca.)
4. **Moderação de imagens:** além de o mestre poder excluir qualquer imagem, quer que ele aprove imagens de jogadores antes de aparecerem? (Padrão atual: sem aprovação.)
5. **Prazo e equipe** não foram informados e não influenciaram nada.
6. **Termos do D&D Beyond:** só você pode decidir se vale ler os Termos e exportar PDFs reais antes de iniciar a importação (§12.3).

---

### Apêndice A — Resumo da matriz "quem faz o quê com áreas"

| Ação | Mestre | Jogador |
|---|---|---|
| Criar (`preview`) | ✅ qualquer | 🔸 só com seu token como lançador |
| Confirmar | ✅ | 🔸 só a própria |
| Mover/editar | ✅ | 🔸 só a própria |
| Remover | ✅ | 🔸 só a própria |
| Recalcular atingidos | ✅ | 🔸 só a própria |
| Excluir/incluir token manualmente [D] | ✅ | ❌ |

### Apêndice B — Fontes consultadas (§12)

- [D&D Beyond Support — Export Sheet](https://dndbeyond-support.wizards.com/hc/en-us/articles/7747238449556-Export-Sheet)
- [Fórum D&D Beyond — "D&D Beyond API"](https://www.dndbeyond.com/forums/d-d-beyond-general/d-d-beyond-feedback/188822-d-d-beyond-api/unread)
- [Fórum D&D Beyond — "character sheet raw data"](https://www.dndbeyond.com/forums/d-d-beyond-general/bugs-support/72946-character-sheet-raw-data)
- [Fórum D&D Beyond — "computer readable character export"](https://www.dndbeyond.com/forums/d-d-beyond-general/bugs-support/18969-computer-readable-character-export?comment=2)
- [Fórum D&D Beyond — "removed undocumented api endpoints"](https://www.dndbeyond.com/forums/d-d-beyond-general/d-d-beyond-feedback/71065-removed-undocumented-api-endpoints-regarding?page=2)
- [Fórum D&D Beyond — "PDF export" (beta)](https://www.dndbeyond.com/forums/d-d-beyond-general/news-announcements/5700-beta-update-august-4th-pdf-export-and-custom?comment=69)
- [Fórum D&D Beyond — "character exports are empty"](https://www.dndbeyond.com/forums/d-d-beyond-general/bugs-support/11036-character-exports-are-empty?comment=2)
- [D&D Beyond — Terms & Conditions](https://www.dndbeyond.com/terms-conditions) (indicada, **não lida na íntegra**)

---

## 16. Histórico de decisões

### v1.1 — 2026-12-01 (respostas do usuário)

| Tema | Decisão | Onde foi aplicado |
|---|---|---|
| Hospedagem | VPS, sem foco nisso agora | S21, §5.8 |
| Regras | D&D 5e, edição de 2024 | S12, §3.7.4 (nota sobre Emanação), §15 |
| Token atingido | Regra do centro do quadrado aceita; cone de 3 quadrados cobre 4 quadrados | §3.7.5, G3, R3 |
| Papel do mestre | Não é jogador; coloca NPCs, inimigos e tokens controlados por jogadores | S8, §8.2 |
| E-mail | SMTP disponível; reset de senha e verificação de e-mail viram **essenciais** | RF-004, RF-005, Fase 1 |
| Mesas simultâneas | 2 é só referência, não requisito; deve crescer | §1.4, S6 |
| Upload | Jogadores também enviam imagens (restritas a tokens que controlam, com cotas) | RF-040, RF-050, RF-051b, matriz §2.3, RNF-S06, §7.3, §7.7, S4, R6 |
| Demo pública | Fora de questão por ora | §15 |

"""Catálogo de condições e efeitos de status dos tokens (D&D 5e).

Fonte única: o servidor valida as chaves e manda o catálogo no snapshot (`config.conditions`);
o cliente só desenha. Cada entrada tem:
  key    identificador estável gravado no banco
  name   nome em português
  icon   glifo desenhado no selo do token (distinto entre si, não depende só da cor)
  color  cor do selo e do anel segmentado
  group  agrupamento no painel
  rule   resumo da regra (dica no painel)
  fx     efeito visual no token (opcional): ghost, gray, dim, glow, pulse, tilt

Exaustão guarda o nível junto da chave ("exhaustion:3", níveis de 1 a 6).
"""

# ruff: noqa: E501

MAX_PER_TOKEN = 12
EXHAUSTION = "exhaustion"
EXHAUSTION_LEVELS = 6

GROUPS = [
    ("condition", "Condições"),
    ("life", "Vida e morte"),
    ("class", "Habilidades de classe"),
    ("spell", "Magias e estados"),
]

# (key, name, icon, color, group, rule, fx); tabela alinhada à mão, fora do formatador
# fmt: off
_ROWS = [
    # --- Condições do D&D 5e ---
    ("blinded", "Cego", "🙈", "#8e9aaf", "condition",
     "Não enxerga e falha em testes que dependam da visão. Ataques contra ele têm vantagem; os dele têm desvantagem.", None),
    ("charmed", "Enfeitiçado", "💘", "#e75a9b", "condition",
     "Não pode atacar quem o enfeitiçou nem mirá-lo com efeitos nocivos. O enfeitiçador tem vantagem em testes sociais contra ele.", None),
    ("deafened", "Surdo", "🔇", "#a1887f", "condition",
     "Não ouve e falha em testes que dependam da audição.", None),
    ("frightened", "Amedrontado", "😱", "#8e5bd6", "condition",
     "Desvantagem em testes e ataques enquanto a fonte do medo estiver à vista. Não se aproxima dela por vontade própria.", None),
    ("grappled", "Agarrado", "✊", "#d9822b", "condition",
     "Deslocamento 0. Termina se o agarrador ficar incapacitado ou for afastado do alcance.", None),
    ("incapacitated", "Incapacitado", "🚫", "#c0392b", "condition",
     "Não pode realizar ações nem reações.", "dim"),
    ("invisible", "Invisível", "👻", "#7fd6e8", "condition",
     "Só é visto com magia ou sentido especial. Ataques contra ele têm desvantagem; os dele têm vantagem.", "ghost"),
    ("paralyzed", "Paralisado", "⚡", "#f1c40f", "condition",
     "Incapacitado, não se move nem fala. Falha em salvaguardas de For e Des. Ataques contra ele têm vantagem; a até 1,5 m, acertos são críticos.", "dim"),
    ("petrified", "Petrificado", "🗿", "#95a5a6", "condition",
     "Vira pedra, incapacitado, sem se mover. Resistência a todo dano; imune a veneno e doença.", "gray"),
    ("poisoned", "Envenenado", "☠️", "#6fbf3f", "condition",
     "Desvantagem em jogadas de ataque e testes de habilidade.", None),
    ("prone", "Caído", "⬇️", "#b08968", "condition",
     "Só rasteja. Desvantagem nos ataques. Ataques a até 1,5 m contra ele têm vantagem; à distância, desvantagem.", "tilt"),
    ("restrained", "Contido", "⛓️", "#7f8c8d", "condition",
     "Deslocamento 0. Ataques contra ele têm vantagem; os dele têm desvantagem. Desvantagem em salvaguardas de Des.", None),
    ("stunned", "Atordoado", "💫", "#f39c12", "condition",
     "Incapacitado, não se move, fala com dificuldade. Falha em salvaguardas de For e Des. Ataques contra ele têm vantagem.", "dim"),
    ("unconscious", "Inconsciente", "💤", "#5d6d7e", "condition",
     "Incapacitado, cai e solta o que segura. Falha em For e Des. Ataques contra ele têm vantagem; a até 1,5 m, acertos são críticos.", "gray"),
    (EXHAUSTION, "Exaustão", "🥵", "#a93226", "condition",
     "Níveis 1–6: 1 desv. em testes · 2 deslocamento pela metade · 3 desv. em ataques e salvaguardas · 4 PV máx. pela metade · 5 deslocamento 0 · 6 morte.", None),
    # --- Vida e morte ---
    ("dying", "Morrendo", "🩸", "#e03131", "life",
     "A 0 PV e inconsciente: faz salvaguardas contra a morte a cada turno.", "pulse"),
    ("stable", "Estável", "🩹", "#4dabf7", "life",
     "A 0 PV, mas não faz mais salvaguardas contra a morte. Segue inconsciente.", "gray"),
    ("dead", "Morto", "💀", "#343a40", "life",
     "Fora de combate. O token fica apagado no mapa.", "gray"),
    # --- Classe ---
    ("rage", "Fúria", "😡", "#e8590c", "class",
     "Bárbaro. Vantagem em testes e salvaguardas de For, dano extra corpo a corpo com For e resistência a dano contundente, cortante e perfurante.", "pulse"),
    ("reckless", "Ataque Descuidado", "⚔️", "#fa5252", "class",
     "Bárbaro. Vantagem nos ataques de For neste turno, mas ataques contra ele têm vantagem até o próximo turno.", None),
    ("bardic_inspiration", "Inspiração de Bardo", "🎵", "#f783ac", "class",
     "Bardo. Tem um dado de inspiração para somar a um teste de habilidade, ataque ou salvaguarda.", "glow"),
    ("guidance", "Guiado", "🕊️", "#e9ecef", "class",
     "Clérigo. Orientação: soma 1d4 em um teste de habilidade.", None),
    ("wild_shape", "Forma Selvagem", "🐺", "#51cf66", "class",
     "Druida. Transformado em fera: usa as estatísticas dela, mas mantém personalidade e proficiências.", None),
    ("action_surge", "Surto de Ação", "⏩", "#fcc419", "class",
     "Guerreiro. Tem uma ação adicional neste turno.", "glow"),
    ("patient_defense", "Defesa Paciente", "🧘", "#38d9a9", "class",
     "Monge. Esquiva como ação bônus: ataques contra ele têm desvantagem e tem vantagem em salvaguardas de Des.", None),
    ("protection_aura", "Aura de Proteção", "🔆", "#ffd43b", "class",
     "Paladino. Soma o modificador de Car às salvaguardas dele e dos aliados próximos.", "glow"),
    ("hunters_mark", "Marca do Caçador", "🎯", "#ff922b", "class",
     "Patrulheiro. Causa 1d6 de dano extra no alvo marcado e tem vantagem para rastreá-lo.", None),
    ("steady_aim", "Mira Firme", "🏹", "#868e96", "class",
     "Ladino. Vantagem no próximo ataque do turno, mas o deslocamento fica em 0.", None),
    ("innate_sorcery", "Feitiçaria Inata", "🔥", "#ff6b6b", "class",
     "Feiticeiro. Vantagem em ataques de magia e CD das magias aumentada enquanto durar.", "glow"),
    ("hex", "Maldição (Hex)", "🔮", "#9c36b5", "class",
     "Bruxo. O alvo amaldiçoado sofre 1d6 necrótico extra e tem desvantagem em testes de uma habilidade.", None),
    ("mage_armor", "Armadura Arcana", "🧥", "#3bc9db", "class",
     "Mago. CA base 13 + Des enquanto não usa armadura.", None),
    # --- Magias e estados ---
    ("concentrating", "Concentrando", "🧠", "#4c6ef5", "spell",
     "Mantém uma magia de concentração. Dano ou outra magia de concentração pode quebrá-la (salvaguarda de Con).", None),
    ("blessed", "Abençoado", "🙏", "#ffe066", "spell",
     "Bênção: soma 1d4 em jogadas de ataque e salvaguardas.", "glow"),
    ("bane", "Perdição", "😈", "#862e9c", "spell",
     "Perdição: subtrai 1d4 de jogadas de ataque e salvaguardas.", None),
    ("hasted", "Acelerado", "💨", "#22b8cf", "spell",
     "Velocidade dobrada, +2 na CA, vantagem em salvaguardas de Des e uma ação extra limitada.", "glow"),
    ("slowed", "Lento", "🐌", "#748ffc", "spell",
     "Deslocamento pela metade, −2 na CA e nas salvaguardas de Des, sem reações e uma só ação ou ação bônus.", None),
    ("shielded", "Protegido", "🔰", "#339af0", "spell",
     "Bônus de CA de uma magia protetora (como Escudo da Fé, +2 de CA).", None),
    ("flying", "Voando", "🪽", "#74c0fc", "spell",
     "Está no ar. Atenção a quedas se perder o voo.", None),
    ("hidden", "Escondido", "🌑", "#495057", "spell",
     "Não pode ser visto. Ataques dele têm vantagem até revelar-se.", "ghost"),
    ("dodging", "Esquivando", "🌀", "#69db7c", "spell",
     "Ação Esquivar: ataques contra ele têm desvantagem e tem vantagem em salvaguardas de Des.", None),
]
# fmt: on

CATALOG = [
    {"key": k, "name": n, "icon": i, "color": c, "group": g, "rule": r, "fx": fx}
    for k, n, i, c, g, r, fx in _ROWS
]
KEYS = {entry["key"] for entry in CATALOG}


def catalog_payload() -> dict:
    return {"items": CATALOG, "groups": [{"id": g, "name": n} for g, n in GROUPS]}


def clean_conditions(value) -> list[str]:
    """Valida e normaliza a lista: sem repetição, ordem de entrada, exaustão como `exhaustion:N`."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("Lista de condições inválida.")
    out: list[str] = []
    seen: set[str] = set()
    for raw in value:
        if not isinstance(raw, str):
            raise ValueError("Condição inválida.")
        base, _, level = raw.partition(":")
        if base not in KEYS:
            raise ValueError("Condição desconhecida.")
        if base == EXHAUSTION:
            if not level.isdigit() or not 1 <= int(level) <= EXHAUSTION_LEVELS:
                raise ValueError("Nível de exaustão inválido (1 a 6).")
            raw = f"{EXHAUSTION}:{int(level)}"
        elif level:
            raise ValueError("Condição inválida.")
        if base in seen:
            continue
        seen.add(base)
        out.append(raw)
    if len(out) > MAX_PER_TOKEN:
        raise ValueError(f"No máximo {MAX_PER_TOKEN} condições por token.")
    return out

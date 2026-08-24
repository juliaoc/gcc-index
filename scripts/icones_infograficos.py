from pathlib import Path

from matplotlib.font_manager import FontProperties
from matplotlib.patches import Circle

# =============================================================================
# Icones vetoriais dos infograficos
# =============================================================================
# Conjunto Phosphor (https://phosphoricons.com), licenca MIT, Copyright (c) 2020-2021
# Phosphor Icons. Licenca completa em scripts/assets/Phosphor-LICENSE.txt.
#
# Os glifos sao desenhados como texto com assets/Phosphor.ttf: cor e tamanho ficam sendo
# parametros normais do matplotlib e a saida continua vetorial.
# =============================================================================

ARQUIVO_FONTE = Path(__file__).resolve().parent / "assets" / "Phosphor.ttf"

if not ARQUIVO_FONTE.exists():
    raise FileNotFoundError(
        f"Fonte de ícones não encontrada: {ARQUIVO_FONTE}. "
        "Ver o cabeçalho deste módulo para a origem do arquivo."
    )

FONTE_ICONES = FontProperties(fname=str(ARQUIVO_FONTE))

CODEPOINTS = {
    # estrutura da página
    "info": 0xE2CE,
    "funnel": 0xE266,
    "warning-circle": 0xE4E2,
    # infográfico 1
    "user": 0xE4C2,
    "users-three": 0xE68E,
    "scales": 0xE750,
    "shield-check": 0xE40C,
    "check": 0xE182,
    "x": 0xE4F6,
    # infográfico 2, cartões da base
    "graph": 0xEB58,
    "calculator": 0xE538,
    # infográfico 2, grandes áreas
    "book-open": 0xE0E6,
    "users": 0xE4D6,
    "heartbeat": 0xE2AC,
    "dna": 0xE924,
    "bank": 0xE0B4,
    "dots-three-circle": 0xE200,
    "plant": 0xEBAE,
    "atom": 0xE5E4,
    "gear": 0xE270,
}

# Grande área do conhecimento -> ícone, usado no bloco 3 do infográfico 2.
# A chave é a mesma da coluna `primeira_grande_area` das tabelas do pipeline.
ICONE_POR_GRANDE_AREA = {
    "LINGUISTICA_LETRAS_E_ARTES": "book-open",
    "CIENCIAS_HUMANAS": "users",
    "CIENCIAS_DA_SAUDE": "heartbeat",
    "CIENCIAS_BIOLOGICAS": "dna",
    "CIENCIAS_SOCIAIS_APLICADAS": "bank",
    "OUTROS": "dots-three-circle",
    "CIENCIAS_AGRARIAS": "plant",
    "CIENCIAS_EXATAS_E_DA_TERRA": "atom",
    "ENGENHARIAS": "gear",
}

def glifo(nome):
    """Caractere correspondente ao ícone, para uso em `ax.text`."""
    try:
        return chr(CODEPOINTS[nome])
    except KeyError:
        disponiveis = ", ".join(sorted(CODEPOINTS))
        raise KeyError(f"Ícone '{nome}' não mapeado. Disponíveis: {disponiveis}") from None

def icone(ax, nome, x, y, tamanho, cor, ha="center", va="center", zorder=4):
    """Desenha o ícone solto, sem fundo. `tamanho` é o corpo da fonte em pontos."""
    return ax.text(x, y, glifo(nome), fontproperties=FONTE_ICONES, fontsize=tamanho,
                   ha=ha, va=va, color=cor, zorder=zorder)

def selo(ax, nome, x, y, raio, cor_fundo, cor_icone="white", proporcao=0.72, zorder=3):
    """Ícone claro dentro de um círculo preenchido.

    `proporcao` é a fração do diâmetro do círculo que o glifo deve ocupar. Como
    os ícones do Phosphor preenchem quase toda a caixa da fonte, valores acima
    de 1 fazem o desenho ultrapassar a borda: a parte que sai do círculo fica
    branca sobre o fundo branco da página e o ícone parece cortado.

    A conversão usa 5,95 pt por unidade do eixo, que é a escala das páginas dos
    infográficos (595,44 pt de largura para 100 unidades).
    """
    ax.add_patch(Circle((x, y), raio, facecolor=cor_fundo, edgecolor="none", zorder=zorder))
    icone(ax, nome, x, y, raio * 2 * proporcao * 5.95, cor_icone, zorder=zorder + 1)

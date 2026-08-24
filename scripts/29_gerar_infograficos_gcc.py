from pathlib import Path
import json
import shutil

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, FancyBboxPatch, Circle, FancyArrowPatch, Polygon

# =============================================================================
# Infograficos A4 do Apendice C
# =============================================================================
# O primeiro e conceitual e explica o calculo do indicador sem usar resultado empirico.
# O segundo resume sete leituras dos resultados, com todos os numeros lidos das tabelas
# e relatorios do pipeline: nada e escrito a mao aqui, para nao divergir do TCC.
#
# Cor: verde e vinho so para direcao da composicao de genero; grafite e azuis para
# estrutura da pagina e quantidades sem direcao.
#
# Cada tamanho de fonte e multiplicado por 0,740 na pagina do TCC, porque a figura entra
# com height=0.88\textheight. O piso e 8,5, que sai com 6,3 pt impressos.
# =============================================================================

from icones_infograficos import icone, selo, ICONE_POR_GRANDE_AREA
from estilo_infograficos_gcc import (
    aplicar_estilo_graficos,
    VERDE_GCC,
    VINHO_GCC,
    CINZA_GCC,
    CINZA_GCC_ESCURO,
    COR_LINHA_ZERO,
    CMAP_GCC,
    CORES_GCC,
    GRAFITE_NEUTRO,
    AZUL_1,
    AZUL_2,
    AZUL_3,
    AZUL_4,
    COR_TITULO,
    COR_TEXTO,
    COR_NOTA,
    COR_BORDA,
    COR_FUNDO_CARTAO,
)

# =============================================================================
# Caminhos do projeto
# =============================================================================

raiz = Path(__file__).resolve().parents[1]

pasta_tabelas_18 = raiz / "resultados" / "tabelas" / "18_visualizacoes_alternativas_revisado"
pasta_tabelas_24 = raiz / "resultados" / "tabelas" / "24_gcc_temporal"
pasta_tabelas_26 = raiz / "resultados" / "tabelas" / "26_gcc_relativo_area"
pasta_relatorios = raiz / "resultados" / "relatorios_numerados"

pasta_figuras = raiz / "figuras" / "29_infograficos_gcc"
pasta_figuras_latex = raiz / "latex" / "figuras" / "29_infograficos_gcc"

# =============================================================================
# Geometria e tipografia
# =============================================================================

A4_L, A4_A = 8.27, 11.69
W, H = 100.0, 141.35

MARGEM = 7.0
X0, X1 = MARGEM, W - MARGEM
LARG = X1 - X0

# Multiplicar por 0,740 para obter o tamanho impresso no TCC. O piso é 8,5,
# que sai com 6,3 pt na página; abaixo disso o texto deixa de ser legível.
FS_TITULO = 21      # 15,5 pt
FS_BLOCO = 13.5     # 10,0 pt
FS_DESTAQUE = 14    # 10,4 pt
FS_CORPO = 12       #  8,9 pt
FS_NOTA = 10        #  7,4 pt
FS_MINI = 9.5       #  7,0 pt
FS_MICRO = 8.5      #  6,3 pt

GAP = 1.5
EPS = 0.10

# =============================================================================
# Helpers de desenho
# =============================================================================

def nova_pagina():
    fig = plt.figure(figsize=(A4_L, A4_A))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.axis("off")
    ax.set_facecolor("white")
    return fig, ax

def cabecalho(ax, titulo, subtitulo):
    ax.text(X0, H - 6.5, titulo, fontsize=FS_TITULO, weight="bold", va="top", color=COR_TITULO)
    ax.text(X0, H - 11.2, subtitulo, fontsize=FS_NOTA, va="top", color=COR_NOTA)
    # régua com o gradiente da escala: traz as duas cores semânticas ao topo
    # sem lhes atribuir função decorativa
    faixa(ax, X0, H - 14.6, LARG, 0.9, alpha=1.0)
    return H - 14.6 - 2.2

# contador de blocos, reiniciado a cada página
_BLOCO = {"n": 0}

def reiniciar_blocos():
    _BLOCO["n"] = 0

def titulo_bloco(ax, y, texto, recorte=None, drop=5.6, largura_titulo=None, x=None, fs=None):
    """Badge numerado em chevron, título e régua fina até a margem direita."""
    _BLOCO["n"] += 1
    x0 = X0 if x is None else x
    h, w = 3.6, 5.0
    yc = y - h / 2
    ax.add_patch(Polygon(
        [(x0, y), (x0 + w, y), (x0 + w + 1.4, yc), (x0 + w, y - h), (x0, y - h)],
        closed=True, facecolor=GRAFITE_NEUTRO, edgecolor="none", zorder=3))
    ax.text(x0 + w / 2 - 0.3, yc, str(_BLOCO["n"]), fontsize=FS_BLOCO,
            weight="bold", ha="center", va="center", color="white", zorder=4)

    x_texto = x0 + w + 3.4
    ax.text(x_texto, yc, texto, fontsize=fs or FS_BLOCO, weight="bold",
            ha="left", va="center", color=COR_TITULO)

    fim = largura_titulo if largura_titulo else X1
    if recorte:
        ax.text(fim, yc, recorte, fontsize=FS_MICRO, ha="right", va="center", color=COR_NOTA)
    return y - drop

def painel(ax, x, y, larg, alt, cor_fundo="#FBFCFD"):
    """Fundo claríssimo com fio fino, para conter o conteúdo de um bloco."""
    caixa(ax, x, y, larg, alt, cor_borda=CINZA_GCC, cor_fundo=cor_fundo, lw=0.7)

def separador(ax, y, x0=None, x1=None):
    ax.plot([x0 or X0, x1 or X1], [y, y], color=CINZA_GCC, lw=0.6,
            ls=(0, (1, 3)), zorder=1)

def nota(ax, x, y, textos, largura=None, fs=None):
    """Nota com selo 'i' à esquerda. `textos` é uma lista de linhas."""
    fs = fs or FS_MICRO
    selo(ax, "info", x + 1.1, y - 1.1, 1.1, CINZA_GCC_ESCURO)
    for k, t in enumerate(textos):
        ax.text(x + 3.4, y - 0.4 - k * 2.7, t, fontsize=fs, va="top", color=COR_NOTA)
    return y - 0.4 - len(textos) * 2.7

def caixa(ax, x, y, larg, alt, cor_borda=COR_BORDA, cor_fundo="white", lw=0.9):
    ax.add_patch(
        FancyBboxPatch(
            (x, y), larg, alt,
            boxstyle="round,pad=0,rounding_size=1.2",
            linewidth=lw, edgecolor=cor_borda, facecolor=cor_fundo, zorder=1,
        )
    )

def linhas(ax, x, y, textos, fs=FS_MINI, dy=3.0, cor=COR_TEXTO, ha="left"):
    for i, t in enumerate(textos):
        ax.text(x, y - i * dy, t, fontsize=fs, va="top", ha=ha, color=cor)
    return y - (len(textos) - 1) * dy - dy

def faixa(ax, x, y, larg, alt, alpha=1.0, zorder=2):
    """Gradiente CMAP_GCC de -1 a +1."""
    grad = np.linspace(-1, 1, 512).reshape(1, -1)
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    ax.imshow(grad, extent=[x, x + larg, y, y + alt], aspect="auto",
              cmap=CMAP_GCC, vmin=-1, vmax=1, alpha=alpha, zorder=zorder)
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)

def virgula(valor, casas=2):
    return f"{valor:,.{casas}f}".replace(",", "@").replace(".", ",").replace("@", ".")

def milhar(valor):
    return f"{int(valor):,}".replace(",", ".")

def cor_por_valor(v, eps=EPS):
    if v > eps:
        return CORES_GCC["predominio_F"]
    if v < -eps:
        return CORES_GCC["predominio_M"]
    return CORES_GCC["equilibrio_aproximado"]

def cor_rotulo_por_valor(v, eps=EPS):
    """Como cor_por_valor, mas para texto: o cinza da classe de equilíbrio é
    claro demais para ser lido, então usa o tom escuro da mesma família."""
    cor = cor_por_valor(v, eps)
    return CINZA_GCC_ESCURO if cor == CORES_GCC["equilibrio_aproximado"] else cor

def ego_rede(ax, cx, cy, r, composicao, raio_no=0.85, raio_ego=1.3, fs=None):
    """Mini vizinhança: `composicao` é uma lista de 'F'/'M'/'NI'."""
    cores = {"F": VINHO_GCC, "M": VERDE_GCC, "NI": CINZA_GCC_ESCURO}
    angulos = np.linspace(90, 90 + 360, len(composicao), endpoint=False)
    for g, a in zip(composicao, angulos):
        px_ = cx + r * np.cos(np.radians(a))
        py_ = cy + r * np.sin(np.radians(a))
        ax.plot([cx, px_], [cy, py_], color=CINZA_GCC, lw=0.7, zorder=1)
        ax.add_patch(Circle((px_, py_), raio_no, facecolor=cores[g],
                            edgecolor="white", lw=0.6, zorder=3))
        if fs:
            ax.text(px_, py_, g, fontsize=fs, ha="center", va="center",
                    color="white", weight="bold", zorder=4)
    ax.add_patch(Circle((cx, cy), raio_ego, facecolor="white",
                        edgecolor=GRAFITE_NEUTRO, lw=1.2, zorder=3))

# =============================================================================
# Leitura dos números
# =============================================================================

def carregar_numeros():
    visao = pd.read_csv(pasta_tabelas_18 / "18_01_visao_geral.csv").set_index("metrica")["valor"]
    classes = pd.read_csv(pasta_tabelas_18 / "18_05_distribuicao_classes_gcc.csv").set_index("classe_gcc")
    areas = pd.read_csv(pasta_tabelas_18 / "18_06_gcc_por_grande_area.csv")
    faixas = pd.read_csv(pasta_tabelas_18 / "18_11_gcc_por_faixa_coautores.csv")
    temporal = pd.read_csv(pasta_tabelas_24 / "27_03_mediana_gcc_acumulado_por_ano.csv")
    genero = pd.read_csv(
        pasta_tabelas_18 / "18_10_gcc_por_genero_inferido_autor.csv"
    ).set_index("genero_autor_analise")
    # 26_03 vem em formato longo; a pivotagem só reorganiza, não recalcula nada
    relativo = (
        pd.read_csv(pasta_tabelas_26 / "26_03_classes_relativas_por_grande_area.csv")
        .pivot(index="primeira_grande_area",
               columns="classe_gcc_relativa_grande_area",
               values="percentual_na_grande_area")
    )

    with open(pasta_relatorios / "10_validacao_extracao_gexf.json", encoding="utf-8") as f:
        val_gexf = json.load(f)
    with open(pasta_relatorios / "12_calculo_gcc_index.json", encoding="utf-8") as f:
        calc_gcc = json.load(f)

    return {
        "total_autores": int(calc_gcc["total_autores_saida"]),
        "total_arestas": int(val_gexf["total_arestas"]),
        "prop_calculavel": float(calc_gcc["proporcao_gcc_calculavel"]),
        "gcc_media": float(calc_gcc["resumo_gcc"]["gcc_media"]),
        "gcc_mediana": float(calc_gcc["resumo_gcc"]["gcc_mediana"]),
        "cobertura_media": float(calc_gcc["resumo_cobertura"]["cobertura_media"]),
        "cobertura_mediana": float(calc_gcc["resumo_cobertura"]["cobertura_mediana"]),
        "n_figuras": int(visao["autores_usados_nas_figuras_principais"]),
        "classes": classes,
        "areas": areas,
        "n_areas": int(areas["qtd_autores"].sum()),
        "faixas": faixas,
        "temporal": temporal,
        "n_temporal": int(temporal.loc[temporal["ano"].idxmax(), "autores"]),
        "genero_autor": genero,
        "relativo_area": relativo,
    }

NOMES_AREA = {
    "LINGUISTICA_LETRAS_E_ARTES": "Linguística, Letras e Artes",
    "CIENCIAS_HUMANAS": "Ciências Humanas",
    "CIENCIAS_DA_SAUDE": "Ciências da Saúde",
    "CIENCIAS_BIOLOGICAS": "Ciências Biológicas",
    "CIENCIAS_SOCIAIS_APLICADAS": "Ciências Sociais Aplicadas",
    "OUTROS": "Outros (residual)",
    "CIENCIAS_AGRARIAS": "Ciências Agrárias",
    "CIENCIAS_EXATAS_E_DA_TERRA": "Ciências Exatas e da Terra",
    "ENGENHARIAS": "Engenharias",
}

NOMES_FAIXA = {
    "2": "2 coautores", "3_5": "3 a 5", "6_10": "6 a 10",
    "11_20": "11 a 20", "21_50": "21 a 50", "51_mais": "51 ou mais",
}

def marca_ok(ax, x, y, cor, s=0.55):
    ax.plot([x - s, x - s * 0.2, x + s], [y, y - s * 0.8, y + s * 0.9],
            color=cor, lw=1.2, solid_capstyle="round", zorder=4)

def marca_nao(ax, x, y, cor, s=0.45):
    ax.plot([x - s, x + s], [y - s, y + s], color=cor, lw=1.1, solid_capstyle="round", zorder=4)
    ax.plot([x - s, x + s], [y + s, y - s], color=cor, lw=1.1, solid_capstyle="round", zorder=4)

# =============================================================================
# Infográfico 1 — conceitual
# =============================================================================

def infografico_conceitual():
    reiniciar_blocos()
    fig, ax = nova_pagina()

    cur = cabecalho(
        ax,
        "GCC-Index: como o indicador é calculado",
        "Composição de gênero inferido entre os coautores diretos distintos de um autor",
    )

    # ---- 1. Vizinhança direta ----------------------------------------------
    y = titulo_bloco(ax, cur, "O autor focal e sua vizinhança direta")

    cx, cy, r = 23.0, y - 11.4, 8.4
    composicao = ["F"] * 3 + ["M"] * 5 + ["NI"] * 2
    cores = {"F": VINHO_GCC, "M": VERDE_GCC, "NI": CINZA_GCC_ESCURO}
    angulos = np.linspace(90, 90 + 360, len(composicao), endpoint=False)
    for g, a in zip(composicao, angulos):
        px_ = cx + r * np.cos(np.radians(a))
        py_ = cy + r * np.sin(np.radians(a))
        ax.plot([cx, px_], [cy, py_], color=CINZA_GCC_ESCURO, lw=0.8, zorder=1)
        ax.add_patch(Circle((px_, py_), 1.9, facecolor=cores[g], edgecolor="white", lw=1.0, zorder=3))
        ax.text(px_, py_, g, fontsize=FS_MICRO - 1.5, ha="center", va="center",
                color="white", weight="bold", zorder=4)
    ax.add_patch(Circle((cx, cy), 3.3, facecolor="white", edgecolor=GRAFITE_NEUTRO, lw=2.0, zorder=3))
    ax.text(cx, cy, "$a$", fontsize=FS_CORPO, ha="center", va="center", color=GRAFITE_NEUTRO, zorder=4)

    xl = 42.0
    selo(ax, "user", xl + 1.6, y - 1.2, 1.6, GRAFITE_NEUTRO)
    ax.text(xl + 4.4, y, "Autor focal $a$ e sua vizinhança $C(a)$", fontsize=FS_NOTA,
            weight="bold", va="top", color=COR_TITULO)
    ax.text(xl + 4.4, y - 3.4, "ligados a ele por ao menos uma publicação em comum",
            fontsize=FS_MINI, va="top", color=COR_TEXTO)

    selo(ax, "users-three", xl + 1.6, y - 9.8, 1.6, GRAFITE_NEUTRO)
    ax.text(xl + 4.4, y - 8.6, "Coautores diretos distintos", fontsize=FS_NOTA,
            weight="bold", va="top", color=COR_TITULO)
    ax.text(xl + 4.4, y - 12.0, "cada coautor entra uma única vez, e a recorrência da",
            fontsize=FS_MINI, va="top", color=COR_TEXTO)
    ax.text(xl + 4.4, y - 15.0, "parceria não recebe peso:",
            fontsize=FS_MINI, va="top", color=COR_TEXTO)

    yd = y - 22.0
    for off in (-1.4, -0.5, 0.4, 1.3):
        ax.plot([xl + 3.0, xl + 12.0], [yd + off * 0.9, yd + off * 0.9],
                color=CINZA_GCC_ESCURO, lw=0.9, zorder=1)
    for xx in (xl + 3.0, xl + 12.0):
        ax.add_patch(Circle((xx, yd), 1.5, facecolor="white", edgecolor=GRAFITE_NEUTRO, lw=1.2, zorder=3))
    ax.text(xl + 7.5, yd + 2.6, "4 artigos", fontsize=FS_MICRO, ha="center", va="bottom", color=COR_NOTA)

    ax.add_patch(FancyArrowPatch((xl + 15.5, yd), (xl + 20.5, yd),
                                 arrowstyle="-|>", mutation_scale=9,
                                 color=GRAFITE_NEUTRO, lw=1.1, zorder=3))

    ax.plot([xl + 24.0, xl + 33.0], [yd, yd], color=CINZA_GCC_ESCURO, lw=0.9, zorder=1)
    for xx in (xl + 24.0, xl + 33.0):
        ax.add_patch(Circle((xx, yd), 1.5, facecolor="white", edgecolor=GRAFITE_NEUTRO, lw=1.2, zorder=3))
    ax.text(xl + 28.5, yd + 2.6, "1 coautor", fontsize=FS_MICRO, ha="center", va="bottom", color=COR_NOTA)

    ylg = min(cy - r - 3.8, yd - 4.2)
    for i, (rot, cor) in enumerate([
        ("F — inferido como mulher", VINHO_GCC),
        ("M — inferido como homem", VERDE_GCC),
        ("NI — não identificado", CINZA_GCC_ESCURO),
    ]):
        xx = X0 + i * 29.5
        ax.add_patch(Circle((xx + 1.2, ylg), 1.3, facecolor=cor, edgecolor="white", lw=0.8))
        ax.text(xx + 3.5, ylg, rot, fontsize=FS_MICRO, va="center", color=COR_TEXTO)

    nota(ax, X0, ylg - 2.0,
         ["O gênero é inferido a partir do nome, e não autodeclarado; a inferência está sujeita a erros em nomes ambíguos."])
    cur = ylg - 4.2 - GAP

    # ---- 2. Contagens, fórmula e cobertura ---------------------------------
    y = titulo_bloco(ax, cur, "Contagens, fórmula e cobertura")

    caixa(ax, X0, y - 20.5, LARG, 20.5, cor_fundo="#FAFBFC")

    # os dez coautores como pontos: são as próprias contagens
    n_pontos = 10
    x_p0 = X0 + 8.0
    passo = 4.6
    ys = y - 4.6
    for i, g in enumerate(composicao):
        xp = x_p0 + i * passo
        ax.add_patch(Circle((xp, ys), 1.5, facecolor=cores[g], edgecolor="white", lw=0.8, zorder=3))
        ax.text(xp, ys, g, fontsize=FS_MICRO - 2, ha="center", va="center",
                color="white", weight="bold", zorder=4)

    # colchete sobre os oito que entram no denominador do indicador
    x_ini, x_fim = x_p0 - 1.9, x_p0 + 7 * passo + 1.9
    yb = ys + 2.2
    ax.plot([x_ini, x_ini, x_fim, x_fim], [yb - 0.9, yb, yb, yb - 0.9],
            color=GRAFITE_NEUTRO, lw=0.9, zorder=3)
    ax.text((x_ini + x_fim) / 2, yb + 0.5, "os 8 que entram no indicador",
            fontsize=FS_MICRO, ha="center", va="bottom", color=COR_NOTA)

    x_ni0 = x_p0 + 8 * passo - 1.9
    x_ni1 = x_p0 + 9 * passo + 1.9
    ax.plot([x_ni0, x_ni0, x_ni1, x_ni1], [ys - 2.6 + 0.9, ys - 2.6, ys - 2.6, ys - 2.6 + 0.9],
            color=CINZA_GCC_ESCURO, lw=0.9, zorder=3)
    ax.text((x_ni0 + x_ni1) / 2, ys - 3.4, "2 NI, fora", fontsize=FS_MICRO,
            ha="center", va="top", color=COR_NOTA)

    ax.text(X1 - 3.0, ys, "$N_F = 3$   $N_M = 5$   $N_{NI} = 2$",
            fontsize=FS_MINI, ha="right", va="center", color=COR_TEXTO)

    # duas fórmulas lado a lado, cada uma com a substituição embaixo
    meia_f = LARG / 2
    ax.plot([X0 + meia_f, X0 + meia_f], [y - 19.4, y - 8.6], color=CINZA_GCC, lw=0.7)

    selo(ax, "scales", X0 + 4.2, y - 12.4, 1.9, GRAFITE_NEUTRO)
    ax.text(X0 + meia_f / 2 + 2.5, y - 9.8, "$GCC(a) = \\dfrac{N_F(a) - N_M(a)}{N_F(a) + N_M(a)}$",
            fontsize=FS_CORPO + 1, ha="center", va="top", color=GRAFITE_NEUTRO)
    ax.text(X0 + meia_f / 2 - 4.0, y - 15.8, "$= \\dfrac{3-5}{3+5} =$",
            fontsize=FS_CORPO, ha="center", va="top", color=COR_TEXTO)
    ax.text(X0 + meia_f / 2 + 5.0, y - 16.5, "−0,25", fontsize=FS_DESTAQUE,
            weight="bold", ha="center", va="top", color=VERDE_GCC)

    selo(ax, "shield-check", X0 + meia_f + 3.4, y - 12.4, 1.9, GRAFITE_NEUTRO)
    ax.text(X0 + meia_f + meia_f / 2 + 2.5, y - 9.8,
            "$Cobertura(a) = \\dfrac{N_F(a) + N_M(a)}{|C(a)|}$",
            fontsize=FS_CORPO + 1, ha="center", va="top", color=GRAFITE_NEUTRO)
    ax.text(X0 + meia_f + meia_f / 2 - 4.0, y - 15.8, "$= \\dfrac{3+5}{10} =$",
            fontsize=FS_CORPO, ha="center", va="top", color=COR_TEXTO)
    ax.text(X0 + meia_f + meia_f / 2 + 4.0, y - 16.5, "0,80", fontsize=FS_DESTAQUE,
            weight="bold", ha="center", va="top", color=AZUL_4)

    nota(ax, X0, y - 22.2,
         ["Havendo coautores, mas com $N_F(a) + N_M(a) = 0$, o indicador não é calculável e a cobertura permanece definida."])
    cur = y - 24.4 - GAP

    # ---- 3. A escala --------------------------------------------------------
    y = titulo_bloco(ax, cur, "A escala de −1 a +1",
                     "faixa tracejada: equilíbrio aproximado, $|GCC| \\leq 0{,}10$")

    def px(v):
        return X0 + (v + 1) / 2 * LARG

    y_barra = y - 7.8
    alt_barra = 4.2
    faixa(ax, X0, y_barra, LARG, alt_barra)
    ax.add_patch(Rectangle((X0, y_barra), LARG, alt_barra, fill=False,
                           edgecolor=CINZA_GCC_ESCURO, lw=0.8, zorder=3))
    ax.add_patch(Rectangle((px(-EPS), y_barra), px(EPS) - px(-EPS), alt_barra,
                           facecolor="white", alpha=0.55, edgecolor=COR_LINHA_ZERO,
                           lw=1.0, ls="--", zorder=4))

    ax.text(px(-0.58), y, "mais coautores\ninferidos como homens", fontsize=FS_MICRO,
            ha="center", va="top", color=VERDE_GCC)
    ax.text(px(0.0), y, "equilíbrio\naproximado", fontsize=FS_MICRO,
            ha="center", va="top", color=CINZA_GCC_ESCURO)
    ax.text(px(0.58), y, "mais coautoras\ninferidas como mulheres", fontsize=FS_MICRO,
            ha="center", va="top", color=VINHO_GCC)

    for v, rot in [(-1, "−1,00"), (0, "0,00"), (1, "+1,00")]:
        ax.text(px(v), y_barra - 0.7, rot, fontsize=FS_MICRO, ha="center", va="top", color=COR_TEXTO)
    for v, rot in [(-EPS, "−0,10"), (EPS, "+0,10")]:
        ax.plot([px(v), px(v)], [y_barra - 0.6, y_barra], color=COR_LINHA_ZERO, lw=0.7, zorder=5)
        ax.text(px(v), y_barra - 0.7, rot, fontsize=FS_MICRO - 1.5,
                ha="right" if v < 0 else "left", va="top", color=COR_NOTA)

    y_mini = y_barra - 8.0
    exemplos = [
        (-0.60, ["M"] * 4 + ["F"], "1 F, 4 M"),
        (0.00, ["F"] * 3 + ["M"] * 3, "3 F, 3 M"),
        (0.60, ["F"] * 4 + ["M"], "4 F, 1 M"),
    ]
    for v, comp, rot in exemplos:
        xm = px(v)
        ax.plot([xm, xm], [y_barra - 2.4, y_mini + 3.8], color=CINZA_GCC, lw=0.7, ls=":", zorder=1)
        ego_rede(ax, xm, y_mini, 2.7, comp, raio_no=0.75, raio_ego=1.1)
        ax.text(xm, y_mini - 4.2, f"{virgula(v)}  ·  {rot}", fontsize=FS_MICRO, weight="bold",
                ha="center", va="top", color=cor_rotulo_por_valor(v))

    cur = y_mini - 6.8 - GAP

    # ---- 4. Alcance ---------------------------------------------------------
    # Linha de escopo: a régua separa o que está dentro do que está fora.
    # Nada aqui usa verde ou vinho — não é direção de composição, é escopo,
    # então vale a família neutra.
    y = titulo_bloco(ax, cur, "O alcance do indicador")

    ax.text(X0, y - 1.4, "MEDE", fontsize=FS_MINI, weight="bold",
            va="center", color=GRAFITE_NEUTRO)
    selo(ax, "check", X0 + 14.0, y - 1.4, 1.3, GRAFITE_NEUTRO)
    ax.text(X0 + 16.5, y - 1.4,
            "composição de gênero inferido entre os coautores diretos distintos, no nível do autor",
            fontsize=FS_MICRO, va="center", color=COR_TEXTO)

    ax.plot([X0, X1], [y - 4.2, y - 4.2], color=CINZA_GCC_ESCURO, lw=0.8)

    ax.text(X0, y - 6.2, "NÃO MEDE", fontsize=FS_MINI, weight="bold",
            va="center", color=GRAFITE_NEUTRO)

    nao_mede = [
        "produtividade", "posição de autoria", "discriminação",
        "impacto", "força ou recorrência", "homofilia",
        "qualidade da produção", "preferência individual", "qualquer relação causal",
    ]
    n_col = 3
    x_lista = X0 + 14.0
    passo_col = (X1 - x_lista) / n_col
    for i_t, t in enumerate(nao_mede):
        linha_i, col = divmod(i_t, n_col)
        xc = x_lista + col * passo_col
        yc = y - 6.2 - linha_i * 3.0
        icone(ax, "x", xc, yc, 9, CINZA_GCC_ESCURO)
        ax.text(xc + 2.4, yc, t, fontsize=FS_MICRO, va="center", color=COR_TEXTO)

    return fig

def barra_classes(ax, x, y, larg, alt, partes, rotulos=False, fs=None, pular=()):
    """Barra empilhada de 100%. `partes` é uma lista de (percentual, cor, cor_texto).

    `pular` recebe os índices dos segmentos que não devem exibir o percentual.
    """
    xx = x
    for i, (pct, cor, cor_txt) in enumerate(partes):
        w = larg * pct / 100
        ax.add_patch(Rectangle((xx, y), w, alt, facecolor=cor, edgecolor="white", lw=0.8, zorder=2))
        if rotulos and w > 3.2 and i not in pular:
            ax.text(xx + w / 2, y + alt / 2, f"{virgula(pct)}%", fontsize=fs or FS_MICRO,
                    ha="center", va="center", color=cor_txt, weight="bold", zorder=3)
        xx += w

# =============================================================================
# Infográfico 2 — resultados
# =============================================================================

def infografico_resultados(num):
    reiniciar_blocos()
    fig, ax = nova_pagina()

    cur = cabecalho(
        ax,
        "GCC-Index: o que a rede Lattes mostra",
        "Resultados descritivos e agregados da composição de gênero inferido na coautoria",
    )

    n_base = num["total_autores"]
    n_fig = num["n_figuras"]

    # ---- 1. A base analisada ------------------------------------------------
    y = titulo_bloco(ax, cur, "A base analisada", f"base completa · n = {milhar(n_base)}")

    larg = (LARG - 3 * 2.4) / 4
    destaques = [
        (milhar(n_base), "autores na rede"),
        (milhar(num["total_arestas"]), "relações de coautoria"),
        (virgula(num["prop_calculavel"] * 100) + "%", "com GCC-Index calculável"),
        (virgula(num["cobertura_media"] * 100) + "%", "cobertura média"),
    ]
    icones_cartao = ["users-three", "graph", "calculator", "shield-check"]
    for i, (valor, rot) in enumerate(destaques):
        x = X0 + i * (larg + 2.4)
        caixa(ax, x, y - 8.2, larg, 8.2, cor_borda=AZUL_3, cor_fundo=COR_FUNDO_CARTAO)
        selo(ax, icones_cartao[i], x + 3.2, y - 3.4, 1.8, AZUL_4)
        ax.text(x + 6.0, y - 2.5, valor, fontsize=FS_BLOCO - 2.0, weight="bold",
                ha="left", va="top", color=AZUL_4)
        ax.text(x + larg / 2, y - 6.0, rot, fontsize=FS_MICRO,
                ha="center", va="top", color=COR_TEXTO)
    cur = y - 8.0 - GAP

    # ---- 2. Distribuição das classes ---------------------------------------
    cls = num["classes"]
    y = titulo_bloco(ax, cur, "Como os autores se distribuem",
                     f"≥ 2 coautores · n = {milhar(n_fig)}")

    partes = [
        (float(cls.loc["predominio_M", "percentual"]), CORES_GCC["predominio_M"], "white"),
        (float(cls.loc["equilibrio_aproximado", "percentual"]), CORES_GCC["equilibrio_aproximado"], COR_TEXTO),
        (float(cls.loc["predominio_F", "percentual"]), CORES_GCC["predominio_F"], "white"),
    ]
    barra_classes(ax, X0, y - 7.0, LARG, 7.0, partes, rotulos=True, fs=FS_NOTA)

    xx = X0
    for pct, rot in zip([p[0] for p in partes],
                        ["Predomínio masculino", "Equilíbrio aproximado", "Predomínio feminino"]):
        w = LARG * pct / 100
        ax.text(xx + w / 2, y - 8.3, rot, fontsize=FS_MICRO, ha="center", va="top", color=COR_TEXTO)
        xx += w

    nota(ax, X0, y - 11.6,
         [f"$\\epsilon = 0{{,}}10$, no recorte acima. Na base completa: "
          f"mediana {virgula(num['gcc_mediana'])}, média {virgula(num['gcc_media'], 4)}."])
    cur = y - 14.0 - GAP

    # ---- 3. Contraste por grande área --------------------------------------
    areas = num["areas"].copy().sort_values("gcc_mediana", ascending=False)
    y = titulo_bloco(ax, cur, "O contraste entre as grandes áreas",
                     f"com área informada · n = {milhar(num['n_areas'])}")

    x_icone = X0 + 10.0
    x_nome = X0 + 13.5
    x_esq, x_dir = X0 + 31.0, X0 + 65.0
    x_n = X0 + 77.0             # coluna de autores, alinhada à direita

    def pxa(v):
        return x_esq + (v + 1) / 2 * (x_dir - x_esq)

    dy = 1.45
    y_top = y - 4.6
    y_bot = y_top - (len(areas) - 1) * dy

    ax.text(x_n, y - 1.2, "Autores", fontsize=FS_MICRO, weight="bold",
            ha="right", va="top", color=COR_NOTA)

    # só a referência do zero: as demais verticais competiam com os dados
    ax.plot([pxa(0), pxa(0)], [y_bot - 1.4, y_top + 1.4],
            color=COR_LINHA_ZERO, lw=0.9, ls="--", zorder=1)
    for i, (_, linha) in enumerate(areas.iterrows()):
        yy = y_top - i * dy
        v = float(linha["gcc_mediana"])
        cor = cor_por_valor(v)
        icone(ax, ICONE_POR_GRANDE_AREA[linha["primeira_grande_area"]],
              x_icone, yy, 9, GRAFITE_NEUTRO)
        ax.text(x_nome, yy, NOMES_AREA[linha["primeira_grande_area"]], fontsize=FS_MICRO,
                ha="left", va="center", color=COR_TEXTO)
        ax.plot([pxa(0), pxa(v)], [yy, yy], color=cor, lw=2.0, solid_capstyle="round", zorder=3)
        ax.plot([pxa(v)], [yy], "o", color=cor, markersize=4.2, zorder=4)
        desloc = 1.8 if v >= 0 else -1.8
        ax.text(pxa(v) + desloc, yy, virgula(v), fontsize=FS_MICRO,
                ha="left" if v >= 0 else "right", va="center", color=cor_rotulo_por_valor(v))
        ax.text(x_n, yy, milhar(linha["qtd_autores"]), fontsize=FS_MICRO,
                ha="right", va="center", color=COR_TEXTO)

    nota(ax, X0, y_bot - 2.6,
         ["Mediana do GCC-Index de cada área, na escala completa do indicador. "
          "Nenhuma grande área se aproxima dos extremos."])
    cur = y_bot - 4.2 - GAP

    # ---- 4 e 5, lado a lado -------------------------------------------------
    meia = (LARG - 5.0) / 2
    x_dir_bloco = X0 + meia + 5.0
    y_par = cur

    # 4. redes pequenas
    faixas = num["faixas"]
    titulo_bloco(ax, y_par, "Redes pequenas e extremos", drop=0, fs=FS_BLOCO - 1.5)
    ax.text(X0, y_par - 5.0, f"autores com $|GCC| = 1$ · n = {milhar(n_fig)}",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    x_rot4 = X0 + 12.0
    x_ini4, x_fim4 = X0 + 14.0, X0 + meia - 8.0
    dyb = 2.5
    pct_max = float(faixas["pct_gcc_extremo_abs"].max())
    for i, (_, linha) in enumerate(faixas.iterrows()):
        pct = float(linha["pct_gcc_extremo_abs"])
        yy = y_par - 8.8 - i * dyb
        ax.text(x_rot4, yy, NOMES_FAIXA[str(linha["faixa_coautores_analise"])],
                fontsize=FS_MICRO, ha="right", va="center", color=COR_TEXTO)
        w = (x_fim4 - x_ini4) * pct / pct_max
        ax.add_patch(Rectangle((x_ini4, yy - 0.8), max(w, 0.12), 1.6,
                               facecolor=AZUL_3 if pct > 0 else CINZA_GCC, edgecolor="none"))
        ax.text(X0 + meia, yy, f"{virgula(pct)}%", fontsize=FS_MICRO,
                ha="right", va="center", color=COR_TEXTO)
    y_fim4 = y_par - 8.8 - (len(faixas) - 1) * dyb
    ax.text(X0, y_fim4 - 2.9,
            "A medida agrega os dois extremos, então não indica direção.",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    # 5. gênero inferido do autor
    gen = num["genero_autor"]
    # Titulo em duas linhas: o bloco 5 e' de meia largura e nao comporta os 45
    # caracteres em uma linha so' sem invadir a margem direita.
    titulo_bloco(ax, y_par, "Como a composição varia\ncom o gênero do autor",
                 drop=0, x=x_dir_bloco, fs=FS_BLOCO - 1.5)
    ax.text(x_dir_bloco, y_par - 5.0, f"≥ 2 coautores · n = {milhar(n_fig)}",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    for i_l, (rot_l, cor_l) in enumerate([("masculino", CORES_GCC["predominio_M"]),
                                          ("equilíbrio", CORES_GCC["equilibrio_aproximado"]),
                                          ("feminino", CORES_GCC["predominio_F"])]):
        xx = x_dir_bloco + i_l * 10.0
        ax.add_patch(Rectangle((xx, y_par - 8.7), 2.2, 1.5, facecolor=cor_l, edgecolor="none"))
        ax.text(xx + 3.0, y_par - 7.95, rot_l, fontsize=FS_MICRO - 1, va="center", color=COR_TEXTO)
    ax.text(X0 + 0.0, 0.0, "", fontsize=1)  # sem efeito; mantém a indentação do bloco

    x_bar5 = x_dir_bloco + 12.5
    larg_bar5 = X1 - 7.0 - x_bar5
    for i, (chave, rot) in enumerate([("F", "gênero inferido:\nmulher"),
                                      ("M", "gênero inferido:\nhomem")]):
        linha = gen.loc[chave]
        yy = y_par - 11.6 - i * 5.6
        ax.text(x_dir_bloco, yy, rot, fontsize=FS_MICRO, ha="left", va="center", color=COR_TEXTO)
        partes_g = [
            (float(linha["predominio_M"]), CORES_GCC["predominio_M"], "white"),
            (float(linha["equilibrio_aproximado"]), CORES_GCC["equilibrio_aproximado"], COR_TEXTO),
            (float(linha["predominio_F"]), CORES_GCC["predominio_F"], "white"),
        ]
        barra_classes(ax, x_bar5, yy - 1.8, larg_bar5, 3.6, partes_g,
                      rotulos=True, fs=FS_MICRO - 1, pular=(1,))
        ax.text(X1, yy, virgula(float(linha["gcc_mediana"])), fontsize=FS_MICRO,
                ha="right", va="center", weight="bold",
                color=cor_por_valor(float(linha["gcc_mediana"])))
    ax.text(X1, y_par - 7.95, "Mediana", fontsize=FS_MICRO, weight="bold",
            ha="right", va="center", color=COR_NOTA)

    ax.text(x_dir_bloco, y_par - 19.8,
            # Duas linhas de ate' ~58 caracteres; acima disso invade a margem,
            # e uma terceira linha colide com o bloco 6.
            "Cada linha soma 100%. A categoria NI, residual, não\naparece. Descreve composição observada, não homofilia.",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    cur = min(y_fim4 - 2.9, y_par - 23.4) - 1.2 - GAP

    # ---- 6 e 7, lado a lado -------------------------------------------------
    y_par = cur
    rel = num["relativo_area"]

    # 6. relativo à área
    titulo_bloco(ax, y_par, "Cada autor e a própria área", drop=0, fs=FS_BLOCO - 1.5)
    ax.text(X0, y_par - 5.0, "posição frente à mediana da própria grande área",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    x_bar6 = X0 + 18.0
    larg_bar6 = X0 + meia - x_bar6
    for i, (chave, rot) in enumerate([("ENGENHARIAS", "Engenharias\n(mediana −0,39)"),
                                      ("CIENCIAS_HUMANAS", "Ciências Humanas\n(mediana 0,25)")]):
        linha = rel.loc[chave]
        yy = y_par - 13.0 - i * 5.6
        ax.text(X0, yy, rot, fontsize=FS_MICRO, ha="left", va="center", color=COR_TEXTO)
        partes_r = [
            (float(linha["abaixo_do_padrao_da_area"]), AZUL_2, COR_TEXTO),
            (float(linha["proximo_ao_padrao_da_area"]), AZUL_3, "white"),
            (float(linha["acima_do_padrao_da_area"]), AZUL_4, "white"),
        ]
        barra_classes(ax, x_bar6, yy - 1.8, larg_bar6, 3.6, partes_r,
                      rotulos=True, fs=FS_MICRO - 1)

    for i, (rot, cor) in enumerate([("abaixo", AZUL_2), ("próximo", AZUL_3), ("acima", AZUL_4)]):
        xx = X0 + i * 13.5
        ax.add_patch(Rectangle((xx, y_par - 9.4), 2.2, 1.5, facecolor=cor, edgecolor="none"))
        ax.text(xx + 3.0, y_par - 8.65, rot, fontsize=FS_MICRO, va="center", color=COR_TEXTO)

    ax.text(X0, y_par - 22.4,
            "Medianas opostas, mas cerca de um terço de cada área fica\nacima do próprio padrão.",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    # 7. trajetória acumulada
    temp = num["temporal"]
    anos = temp["ano"].to_numpy()
    med = temp["mediana_gcc_acumulado"].to_numpy()
    ano_zero = int(temp.loc[temp["mediana_gcc_acumulado"] >= 0, "ano"].min())

    titulo_bloco(ax, y_par, "Trajetória acumulada", drop=0, x=x_dir_bloco, fs=FS_BLOCO - 1.5)
    ax.text(x_dir_bloco, y_par - 5.0,
            f"mediana acumulada · ≥ 2 coautores F/M · n = {milhar(num['n_temporal'])}",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    gx0, gx1 = x_dir_bloco + 6.5, X1 - 2.0
    gy0, gy1 = y_par - 18.6, y_par - 9.2

    def pxt(a):
        return gx0 + (a - anos.min()) / (anos.max() - anos.min()) * (gx1 - gx0)

    def pyt(v):
        return gy0 + (v - (-0.40)) / (0.10 - (-0.40)) * (gy1 - gy0)

    ax.plot([gx0, gx1], [pyt(0), pyt(0)], color=COR_LINHA_ZERO, lw=0.8, ls="--", zorder=2)
    ax.text(gx0 - 0.8, pyt(0), "0", fontsize=FS_MICRO, ha="right", va="center", color=COR_NOTA)
    ax.text(gx0 - 0.8, pyt(-0.33), "−0,33", fontsize=FS_MICRO, ha="right", va="center", color=COR_NOTA)
    ax.plot([pxt(a) for a in anos], [pyt(v) for v in med], color=GRAFITE_NEUTRO, lw=1.8, zorder=3)
    ax.plot([pxt(anos[0])], [pyt(med[0])], "o", color=GRAFITE_NEUTRO, markersize=4, zorder=4)
    ax.plot([pxt(ano_zero)], [pyt(0)], "o", color=GRAFITE_NEUTRO, markersize=4, zorder=4)
    for a in (anos.min(), ano_zero, anos.max()):
        ax.text(pxt(a), gy0 - 0.6, str(a), fontsize=FS_MICRO, ha="center", va="top", color=COR_NOTA)

    ax.text(x_dir_bloco, y_par - 22.4,
            "A subida vem em boa parte da entrada de autores novos ao\nlongo do período, não de mudança individual.",
            fontsize=FS_MICRO, va="top", color=COR_NOTA)

    cur = y_par - 26.6

    # ---- Rodapé -------------------------------------------------------------
    ax.plot([X0, X1], [cur, cur], color=CINZA_GCC_ESCURO, lw=0.8)
    for i_r, (rotulo, texto) in enumerate([
        ("Recortes:", "cada bloco indica o próprio denominador; recortes diferentes não devem ser comparados entre si."),
        ("Limites:", "gênero inferido a partir do nome, não autodeclarado; resultados descritivos, sem leitura causal."),
    ]):
        yy_r = cur - 1.3 - i_r * 2.3
        if rotulo:
            icone(ax, "funnel" if i_r == 0 else "warning-circle",
                  X0 + 1.0, yy_r - 1.0, 9, CINZA_GCC_ESCURO)
            ax.text(X0 + 3.4, yy_r, rotulo, fontsize=FS_MICRO, weight="bold",
                    va="top", color=COR_NOTA)
        ax.text(X0 + 14.0, yy_r, texto, fontsize=FS_MICRO, va="top", color=COR_NOTA)

    return fig

# =============================================================================
# Execução
# =============================================================================

def salvar(fig, nome):
    pasta_figuras.mkdir(parents=True, exist_ok=True)
    pasta_figuras_latex.mkdir(parents=True, exist_ok=True)
    pdf = pasta_figuras / f"{nome}.pdf"
    png = pasta_figuras / f"{nome}.png"
    fig.savefig(pdf, format="pdf", facecolor="white")
    fig.savefig(png, format="png", dpi=200, facecolor="white")
    shutil.copy2(pdf, pasta_figuras_latex / f"{nome}.pdf")
    shutil.copy2(png, pasta_figuras_latex / f"{nome}.png")
    plt.close(fig)
    print(f"[OK] {pdf}", flush=True)

def main():
    aplicar_estilo_graficos()
    salvar(infografico_conceitual(), "29_01_infografico_conceitual_gcc")
    num = carregar_numeros()
    salvar(infografico_resultados(num), "29_02_infografico_resultados_gcc")

if __name__ == "__main__":
    main()

from datetime import datetime
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from estilo_graficos_academico_v2 import (  # noqa: E402
    aplicar_estilo_graficos,
    COR_LINHA_ZERO,
    VERDE_GCC,
    VINHO_GCC,
)

# nao importar COR_BARRA do modulo de estilo: la ela e VERDE_GCC, reservado a
# predominio masculino. o notebook 18 sobrescreve com este grafite na celula 3
GRAFITE_NEUTRO = "#4F5B62"
COR_BARRA = GRAFITE_NEUTRO

# =============================================================================
# Painel duplo do histograma do GCC-Index
# =============================================================================
# Painel (a): autores com indicador calculavel e pelo menos dois coautores, o mesmo
# recorte da figura original. Painel (b): mais de dois coautores, o que remove a faixa
# responsavel pela maior parte dos autores em |GCC| = 1.
#
# Mesmos bins, mesma cor de barra e mesmas linhas em -0,10, 0 e 0,10 da celula original
# do notebook 18. Eixo y compartilhado entre os paineis.
# =============================================================================

RAIZ = Path(__file__).resolve().parent.parent
ARQ_BASE = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico_completo.parquet"
PASTA_FIG = RAIZ / "figuras" / "18_visualizacoes_alternativas_revisado"
PASTA_TAB = RAIZ / "resultados" / "tabelas" / "18_visualizacoes_alternativas_revisado"
PASTA_REL = RAIZ / "resultados" / "relatorios"
PASTA_LATEX = RAIZ / "latex" / "figuras" / "18_visualizacoes_alternativas_revisado"

NOME = "18_04b_histograma_gcc_index_painel"
EPSILON = 0.10


def resumir(serie):
    """Estatísticas do recorte, usadas na anotação da figura e no relatório."""
    return {
        "n_autores": int(serie.size),
        "mediana": float(serie.median()),
        "media": float(serie.mean()),
        "pct_extremo_abs": float((serie.abs() == 1).mean() * 100),
        "pct_equilibrio": float((serie.abs() <= EPSILON).mean() * 100),
    }


def main():
    inicio = time.perf_counter()
    aplicar_estilo_graficos()

    df = pd.read_parquet(
        ARQ_BASE, columns=["gcc_calculavel", "total_coautores", "gcc_index"]
    )
    calculavel = df["gcc_calculavel"].eq(1)

    recortes = [
        ("(a) dois ou mais coautores", df.loc[calculavel & (df["total_coautores"] >= 2), "gcc_index"].dropna()),
        ("(b) mais de dois coautores", df.loc[calculavel & (df["total_coautores"] > 2), "gcc_index"].dropna()),
    ]

    bins = np.linspace(-1, 1, 41)
    fig, axes = plt.subplots(1, 2, figsize=(9.4, 3.9), sharey=True)

    linhas_tabela = []
    for ax, (titulo, serie) in zip(axes, recortes):
        stats = resumir(serie)
        linhas_tabela.append({"recorte": titulo, **stats})

        ax.hist(serie, bins=bins, color=COR_BARRA, edgecolor="white", linewidth=0.4)
        ax.axvline(-EPSILON, color=VERDE_GCC, linestyle="--", linewidth=1.0)
        ax.axvline(0, color=COR_LINHA_ZERO, linewidth=0.9)
        ax.axvline(EPSILON, color=VINHO_GCC, linestyle="--", linewidth=1.0)

        ax.set_title(
            f"{titulo}\nn = {stats['n_autores']:,}".replace(",", "."),
            fontsize=10,
            pad=8,
        )
        ax.set_xlabel("GCC-Index")
        ax.annotate(
            f"|GCC| = 1: {stats['pct_extremo_abs']:.2f}%".replace(".", ","),
            xy=(0.02, 0.99),
            xycoords="axes fraction",
            ha="left",
            va="top",
            fontsize=9,
            color=COR_LINHA_ZERO,
        )

    axes[0].set_ylabel("Quantidade de autores")
    fig.tight_layout()

    PASTA_FIG.mkdir(parents=True, exist_ok=True)
    PASTA_TAB.mkdir(parents=True, exist_ok=True)
    PASTA_REL.mkdir(parents=True, exist_ok=True)
    PASTA_LATEX.mkdir(parents=True, exist_ok=True)

    for pasta in (PASTA_FIG, PASTA_LATEX):
        for ext in ("pdf", "png"):
            fig.savefig(pasta / f"{NOME}.{ext}", bbox_inches="tight")
    plt.close(fig)

    tabela = pd.DataFrame(linhas_tabela)
    tabela.to_csv(PASTA_TAB / "18_04b_painel_histograma_gcc.csv", index=False)

    duracao = time.perf_counter() - inicio
    relatorio = [
        "30 - Painel duplo do histograma do GCC-Index",
        f"data_processamento: {datetime.now().isoformat(timespec='seconds')}",
        f"entrada: {ARQ_BASE.relative_to(RAIZ)}",
        f"linhas lidas: {len(df):,}",
        f"epsilon: {EPSILON}",
        "",
    ]
    for linha in linhas_tabela:
        relatorio += [
            f"recorte: {linha['recorte']}",
            f"  n_autores      : {linha['n_autores']:,}",
            f"  mediana        : {linha['mediana']:.4f}",
            f"  media          : {linha['media']:.4f}",
            f"  pct |GCC| = 1  : {linha['pct_extremo_abs']:.2f}",
            f"  pct equilibrio : {linha['pct_equilibrio']:.2f}",
            "",
        ]
    relatorio += [
        f"saidas: {NOME}.pdf/.png em figuras/ e latex/figuras/",
        "observacao: eixos y compartilhados entre os dois paineis",
        f"tempo de execucao: {duracao:.1f}s",
    ]
    (PASTA_REL / "30_painel_histograma_gcc.txt").write_text(
        "\n".join(relatorio), encoding="utf-8"
    )

    print("\n".join(relatorio))


if __name__ == "__main__":
    main()

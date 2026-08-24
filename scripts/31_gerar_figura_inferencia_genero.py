from datetime import datetime
from pathlib import Path
import json
import shutil
import subprocess
import time

import pandas as pd

# =============================================================================
# Figura do percurso da inferencia de genero
# =============================================================================
# Le a base de genero final e gera dois artefatos: o TikZ da figura e um arquivo de
# macros LaTeX com os percentuais, para que texto e figura nao possam divergir.
#
# Os percentuais tem como denominador as atribuicoes feitas pela base original
# (metodo_genero_final == "base_original"), nao o total de registros.
# =============================================================================

RAIZ = Path(__file__).resolve().parent.parent
ARQ_BASE = RAIZ / "dados" / "intermediarios" / "base_genero_final.parquet"
PASTA_GERADAS = RAIZ / "latex" / "figuras_geradas"
ARQ_TEX = PASTA_GERADAS / "fig_inferencia_genero.tex"
ARQ_PDF = PASTA_GERADAS / "fig_inferencia_genero.pdf"
ARQ_MACROS = PASTA_GERADAS / "numeros_inferencia_genero.tex"
PASTA_REL = RAIZ / "resultados" / "relatorios"

# o mesmo PDF alimenta a dissertacao e a apresentacao: copiar evita que divirjam
DESTINOS_PDF = [
    RAIZ / "latex" / "figuras" / "31_inferencia_genero" / "inferencia_genero.pdf",
    RAIZ / "apresentacao" / "gcc_index_A_institucional" / "figuras"
         / "31_inferencia_genero" / "inferencia_genero.pdf",
]

METODO_BASE_ORIGINAL = "base_original"
ROTULO_NOME_COMPLETO = "USEI-NOME-COMPLETO"


def milhar(n):
    """1234567 -> 1.234.567"""
    return f"{n:,}".replace(",", ".")


def virgula(x, casas=2):
    """9.6194 -> 9,62"""
    return f"{x:.{casas}f}".replace(".", ",")


def calcular():
    df = pd.read_parquet(
        ARQ_BASE, columns=["ordem_inferencia", "metodo_genero_final"]
    )
    total_registros = len(df)

    base = df[df["metodo_genero_final"].eq(METODO_BASE_ORIGINAL)]
    denominador = len(base)

    ordem = base["ordem_inferencia"].astype("string")
    n_completo = int((ordem == ROTULO_NOME_COMPLETO).sum())
    n_primeiro = int((ordem == "1").sum())
    n_demais = denominador - n_completo - n_primeiro

    if n_demais < 0:
        raise ValueError(
            "contagem inconsistente: nome completo + primeiro nome excede o denominador"
        )

    return {
        "total_registros": total_registros,
        "denominador_atribuicoes": denominador,
        "n_nome_completo": n_completo,
        "n_primeiro_nome": n_primeiro,
        "n_demais_posicoes": n_demais,
        "pct_nome_completo": n_completo / denominador * 100,
        "pct_primeiro_nome": n_primeiro / denominador * 100,
        "pct_demais_posicoes": n_demais / denominador * 100,
    }


MACROS = r"""%% Arquivo gerado por scripts/31_gerar_figura_inferencia_genero.py
%% Nao editar a mao: rode o script novamente para atualizar os numeros.
%% Gerado em: {data}
%%
%% Numeros da inferencia de genero, usados na Secao 4.5 e na figura do percurso.
%% Os percentuais tem como denominador as {denominador} atribuicoes feitas pela
%% base original (metodo_genero_final == "base_original").
\newcommand{{\totalRegistrosGenero}}{{{total}}}
\newcommand{{\atribuicoesBaseOriginal}}{{{denominador}}}
\newcommand{{\pctNomeCompleto}}{{{pct_completo}}}
\newcommand{{\pctPrimeiroNome}}{{{pct_primeiro}}}
\newcommand{{\pctDemaisPosicoes}}{{{pct_demais}}}
"""

TEMPLATE = r"""%% Arquivo gerado por scripts/31_gerar_figura_inferencia_genero.py
%% Nao editar a mao: rode o script novamente para atualizar os numeros.
%% Gerado em: {data}
%% Denominador dos percentuais: {denominador} atribuicoes da base original.
%%
%% Documento standalone: compila sozinho e produz fig_inferencia_genero.pdf,
%% incluido tanto pela dissertacao quanto pela apresentacao de defesa.
%% 12pt e lmodern reproduzem a fonte do corpo da dissertacao.
\documentclass[12pt,border=3pt]{{standalone}}
\usepackage[T1]{{fontenc}}
\usepackage[utf8]{{inputenc}}
\usepackage[brazilian]{{babel}}
\usepackage{{lmodern}}
\usepackage{{xcolor}}
\usepackage{{tikz}}
\usetikzlibrary{{arrows.meta,positioning,calc,shapes.geometric}}

\definecolor{{GccGrafite}}{{HTML}}{{4F5B62}}
\definecolor{{GccAzulEscuro}}{{HTML}}{{1F4E79}}
\definecolor{{GccAzulClaro}}{{HTML}}{{D7E6F2}}

\input{{numeros_inferencia_genero}}

\begin{{document}}
\begin{{tikzpicture}}[
		x=1cm, y=1cm,
		cx/.style={{draw=GccGrafite!60, line width=0.7pt, rounded corners=2pt,
			align=center, font=\scriptsize, inner sep=4pt, fill=black!4}},
		aq/.style={{cx, draw=GccAzulEscuro, fill=GccAzulClaro!45}},
		fio/.style={{draw=GccGrafite!75, line width=0.7pt}},
		seta/.style={{fio, -{{Latex[length=2mm]}}}},
		pct/.style={{font=\scriptsize\bfseries, text=GccGrafite, fill=white, inner sep=2pt}},
		nota/.style={{font=\scriptsize\itshape, text=GccGrafite!85}}
	]
	\node[cx, text width=4.2cm] (base) at (0,3.0) {{Base tabular com \textbf{{\totalRegistrosGenero}} registros}};
	\node[cx, text width=4.2cm] (e1) at (-3.7,1.2)
	{{correspondência exata do nome completo\\com a base histórica Lattes}};
	\node[cx, text width=4.2cm] (e2) at (3.7,1.2)
	{{imputação probabilística pela\\frequência dos nomes próprios}};
	\node[aq, text width=5.0cm] (norm) at (0,-0.85)
	{{normalizar em \texttt{{F}} / \texttt{{M}} / \texttt{{NI}}}};
	\node[aq, text width=5.0cm] (casc) at (0,-1.95)
	{{cascata só sobre os \texttt{{NI}}:\\\textit{{br-gender}} \(\rightarrow\) \textit{{gender-guesser}}}};

	\draw[fio] (base.south) -- (0,2.2);
	\draw[fio] (-3.7,2.2) -- (3.7,2.2);
	\draw[seta] (-3.7,2.2) -- (e1.north);
	\draw[seta] (3.7,2.2) -- (e2.north);
	\draw[fio] (e1.south) -- (-3.7,0.0);
	\draw[fio] (e2.south) -- (3.7,0.0);
	\draw[fio] (-3.7,0.0) -- (3.7,0.0);
	\draw[seta] (0,0.0) -- (norm.north);
	\draw[seta] (norm.south) -- (casc.north);

	\node[pct] at (-3.7,0.35) {{\pctNomeCompleto\%}};
	\node[pct, align=center] at (3.7,0.35) {{\pctPrimeiroNome\% primeiro nome\\\pctDemaisPosicoes\% demais posições}};
	%% Notas ao lado das caixas, nao acima/abaixo: economiza ~1,5cm de altura e
	%% aproveita a largura livre, o que faz a figura caber tambem no slide 16:9.
	\node[nota, right=3mm of base, align=left] {{produzido antes\\deste trabalho}};
	\node[nota, right=3mm of norm, align=left] {{executado\\neste trabalho}};
\end{{tikzpicture}}
\end{{document}}
"""


def compilar_pdf():
    """Compila o standalone e distribui o PDF para a dissertação e a apresentação."""
    proc = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
         ARQ_TEX.name],
        cwd=ARQ_TEX.parent,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not ARQ_PDF.exists():
        cauda = "\n".join(proc.stdout.splitlines()[-25:])
        raise RuntimeError(f"pdflatex falhou ao compilar {ARQ_TEX.name}:\n{cauda}")

    for destino in DESTINOS_PDF:
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ARQ_PDF, destino)

    for sufixo in (".aux", ".log"):
        aux = ARQ_PDF.with_suffix(sufixo)
        if aux.exists():
            aux.unlink()

    return [d.relative_to(RAIZ) for d in DESTINOS_PDF]


def main():
    inicio = time.perf_counter()
    n = calcular()

    ARQ_TEX.parent.mkdir(parents=True, exist_ok=True)
    PASTA_REL.mkdir(parents=True, exist_ok=True)

    ARQ_MACROS.write_text(
        MACROS.format(
            data=datetime.now().isoformat(timespec="seconds"),
            total=milhar(n["total_registros"]),
            denominador=milhar(n["denominador_atribuicoes"]),
            pct_completo=virgula(n["pct_nome_completo"]),
            pct_primeiro=virgula(n["pct_primeiro_nome"]),
            pct_demais=virgula(n["pct_demais_posicoes"]),
        ),
        encoding="utf-8",
    )

    ARQ_TEX.write_text(
        TEMPLATE.format(
            data=datetime.now().isoformat(timespec="seconds"),
            denominador=milhar(n["denominador_atribuicoes"]),
        ),
        encoding="utf-8",
    )

    copias = compilar_pdf()

    duracao = time.perf_counter() - inicio
    relatorio = [
        "31 - Figura do percurso da inferencia de genero",
        f"data_processamento: {datetime.now().isoformat(timespec='seconds')}",
        f"entrada: {ARQ_BASE.relative_to(RAIZ)}",
        f"saida (fonte)  : {ARQ_TEX.relative_to(RAIZ)}",
        f"saida (macros) : {ARQ_MACROS.relative_to(RAIZ)}",
        f"saida (pdf)    : {ARQ_PDF.relative_to(RAIZ)}",
        *[f"  copiado para : {c}" for c in copias],
        "",
        f"linhas lidas (total da base)      : {n['total_registros']:,}",
        f"denominador (base_original)       : {n['denominador_atribuicoes']:,}",
        "",
        f"nome completo   : {n['n_nome_completo']:>9,}  {n['pct_nome_completo']:.4f}%  -> {virgula(n['pct_nome_completo'])}%",
        f"primeiro nome   : {n['n_primeiro_nome']:>9,}  {n['pct_primeiro_nome']:.4f}%  -> {virgula(n['pct_primeiro_nome'])}%",
        f"demais posicoes : {n['n_demais_posicoes']:>9,}  {n['pct_demais_posicoes']:.4f}%  -> {virgula(n['pct_demais_posicoes'])}%",
        "",
        "observacao: o percentual de demais posicoes e' calculado direto sobre o",
        "denominador. Arredondar o complemento (100 - 9,62 - 86,82) daria 3,56%,",
        "valor que aparecia na versao de defesa e nao corresponde ao calculo direto.",
        f"tempo de execucao: {duracao:.1f}s",
    ]
    (PASTA_REL / "31_figura_inferencia_genero.txt").write_text(
        "\n".join(relatorio), encoding="utf-8"
    )
    (PASTA_REL / "31_figura_inferencia_genero.json").write_text(
        json.dumps(n, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("\n".join(relatorio))


if __name__ == "__main__":
    main()

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time

import duckdb

from utils import (
    caminho_duckdb,
    consulta_tabela,
    consulta_valor,
    nfmt,
    print_linha,
    print_titulo,
    salvar_relatorios,
    uso_memoria,
)


# =============================================================================
# Etapa 28 — Cobertura temporal da coleta
# =============================================================================
# Esta etapa mede o quanto cada ano-calendário podia ser observado na base, dado
# que o grafo foi montado a partir de currículos com datas de atualização
# diferentes. Uma publicação de ano Y só pode constar em um currículo se a última
# atualização desse currículo for posterior a Y; currículos parados em 2020 não
# registram nada de 2021 em diante.
#
# Serve para qualificar a leitura do volume anual de novas coautorias na seção
# "Evolução temporal do GCC-Index acumulado": a série achata no fim do período,
# e a questão é separar perda de observação de queda real de produção.
#
# Não recalcula nada do indicador. Lê apenas duas colunas de nos_brutos e a
# coluna de ano de arestas_temporais, ambas já extraídas na etapa 09 e na 24.
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_NOS = RAIZ / "dados" / "intermediarios" / "nos_brutos.parquet"
ARQ_ARESTAS_TEMPORAIS = RAIZ / "dados" / "intermediarios" / "arestas_temporais.parquet"

PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios_numerados"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "28_cobertura_temporal_coleta"
ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "28_cobertura_temporal_coleta.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "28_cobertura_temporal_coleta.txt"

ANO_INICIAL = 2000
ANO_FINAL = 2026


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def preparar_saida() -> None:
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    PASTA_TABELAS.mkdir(parents=True, exist_ok=True)


# atualizacao_cv vem do GEXF como texto no formato DDMMYYYY, com um apóstrofo
# na frente para o Excel não converter em data. Aqui ele é separado em ano e mês.
CTE_ATUALIZACAO = """
WITH bruto AS (
    SELECT replace(atualizacao_cv, '''', '') AS data_cv,
           total_publications
    FROM '{nos}'
),
cv AS (
    SELECT CAST(substr(data_cv, 5, 4) AS INTEGER) AS ano_cv,
           CAST(substr(data_cv, 3, 2) AS INTEGER) AS mes_cv,
           COALESCE(total_publications, 0) AS publicacoes
    FROM bruto
    WHERE length(data_cv) = 8
      AND TRY_CAST(substr(data_cv, 5, 4) AS INTEGER) IS NOT NULL
      AND TRY_CAST(substr(data_cv, 3, 2) AS INTEGER) BETWEEN 1 AND 12
)
"""


def main() -> None:
    inicio_total = time.time()
    print_titulo("ETAPA 28 — COBERTURA TEMPORAL DA COLETA")
    print(f"[INFO] {uso_memoria()}", flush=True)

    for arquivo in (ARQ_NOS, ARQ_ARESTAS_TEMPORAIS):
        if not arquivo.exists():
            raise SystemExit(f"[ERRO] Arquivo de entrada não encontrado: {arquivo}")

    preparar_saida()
    con = duckdb.connect()
    nos = caminho_duckdb(ARQ_NOS)
    arestas = caminho_duckdb(ARQ_ARESTAS_TEMPORAIS)

    total_nos = consulta_valor(
        con, "Total de nós", f"SELECT count(*) FROM '{nos}'"
    )
    cv_validos = consulta_valor(
        con,
        "Currículos com data de atualização válida",
        CTE_ATUALIZACAO.format(nos=nos) + "SELECT count(*) FROM cv",
    )
    cv_invalidos = total_nos - cv_validos

    atualizacao_por_ano = consulta_tabela(
        con,
        "Distribuição do ano da última atualização do currículo",
        CTE_ATUALIZACAO.format(nos=nos)
        + """
        SELECT ano_cv AS ano_ultima_atualizacao,
               count(*) AS curriculos,
               round(100.0 * count(*) / sum(count(*)) OVER (), 4) AS pct_curriculos
        FROM cv
        GROUP BY 1
        ORDER BY 1
        """,
    )

    # Para um currículo atualizado em (ano_cv, mes_cv), a fração do ano Y que ele
    # alcança é 1 se ano_cv > Y, 0 se ano_cv < Y e (mes_cv - 1) / 12 se ano_cv = Y.
    # É um teto: mede quanto de Y já estava no passado quando o currículo foi
    # atualizado pela última vez, não se a publicação foi de fato lançada nele.
    #
    # A versão ponderada usa total_publications como peso, porque os currículos
    # atualizados mais recentemente concentram os pesquisadores mais ativos e a
    # média simples por currículo subestima a cobertura das publicações.
    cobertura_por_ano = consulta_tabela(
        con,
        "Fração alcançável de cada ano-calendário",
        CTE_ATUALIZACAO.format(nos=nos)
        + f"""
        , anos AS (SELECT range AS ano FROM range({ANO_INICIAL}, {ANO_FINAL + 1}))
        , alcance AS (
            SELECT a.ano,
                   CASE WHEN c.ano_cv > a.ano THEN 1.0
                        WHEN c.ano_cv = a.ano THEN (c.mes_cv - 1) / 12.0
                        ELSE 0.0 END AS fracao,
                   c.publicacoes
            FROM anos a CROSS JOIN cv c
        )
        SELECT ano,
               round(100.0 * avg(fracao), 4) AS pct_fracao_media_alcancavel,
               round(100.0 * sum(fracao * publicacoes) / nullif(sum(publicacoes), 0), 4)
                   AS pct_fracao_media_alcancavel_ponderada,
               sum(CASE WHEN fracao = 0.0 THEN 1 ELSE 0 END) AS curriculos_sem_alcance,
               round(100.0 * avg(CASE WHEN fracao = 0.0 THEN 1.0 ELSE 0.0 END), 4)
                   AS pct_curriculos_sem_alcance
        FROM alcance
        GROUP BY ano
        ORDER BY ano
        """,
    )

    # Volume de novas coautorias por ano: cada linha de arestas_temporais é o
    # primeiro ano observado de um par, conforme a etapa 24.
    novas_coautorias = consulta_tabela(
        con,
        "Novas coautorias por ano",
        f"""
        SELECT ano, count(*) AS novas_coautorias
        FROM '{arestas}'
        WHERE ano BETWEEN {ANO_INICIAL} AND {ANO_FINAL}
        GROUP BY ano
        ORDER BY ano
        """,
    )

    volume = {int(linha["ano"]): int(linha["novas_coautorias"]) for linha in novas_coautorias}

    linhas = []
    anterior = None
    for registro in cobertura_por_ano:
        ano = int(registro["ano"])
        atual = volume.get(ano)
        variacao = None
        if anterior not in (None, 0) and atual is not None:
            variacao = round(100.0 * (atual / anterior - 1), 4)
        linhas.append(
            {
                "ano": ano,
                "pct_fracao_media_alcancavel": registro["pct_fracao_media_alcancavel"],
                "pct_fracao_media_alcancavel_ponderada": registro["pct_fracao_media_alcancavel_ponderada"],
                "curriculos_sem_alcance": int(registro["curriculos_sem_alcance"]),
                "pct_curriculos_sem_alcance": registro["pct_curriculos_sem_alcance"],
                "novas_coautorias": atual,
                "variacao_pct_novas_coautorias": variacao,
            }
        )
        if atual is not None:
            anterior = atual

    con.execute("CREATE TEMP TABLE cobertura_ano AS SELECT * FROM (VALUES " +
                ",".join(
                    "(%d, %s, %s, %d, %s, %s, %s)" % (
                        l["ano"],
                        l["pct_fracao_media_alcancavel"],
                        l["pct_fracao_media_alcancavel_ponderada"],
                        l["curriculos_sem_alcance"],
                        l["pct_curriculos_sem_alcance"],
                        "NULL" if l["novas_coautorias"] is None else l["novas_coautorias"],
                        "NULL" if l["variacao_pct_novas_coautorias"] is None else l["variacao_pct_novas_coautorias"],
                    )
                    for l in linhas
                ) +
                ") AS t(ano, pct_fracao_media_alcancavel, pct_fracao_media_alcancavel_ponderada,"
                " curriculos_sem_alcance, pct_curriculos_sem_alcance, novas_coautorias,"
                " variacao_pct_novas_coautorias)")

    tabela_1 = PASTA_TABELAS / "28_01_cobertura_por_ano.csv"
    tabela_2 = PASTA_TABELAS / "28_02_atualizacao_cv_por_ano.csv"
    con.execute(f"COPY cobertura_ano TO '{caminho_duckdb(tabela_1)}' (HEADER, DELIMITER ',')")
    con.execute(
        "COPY ("
        + CTE_ATUALIZACAO.format(nos=nos)
        + """
            SELECT ano_cv AS ano_ultima_atualizacao,
                   count(*) AS curriculos,
                   round(100.0 * count(*) / sum(count(*)) OVER (), 4) AS pct_curriculos
            FROM cv GROUP BY 1 ORDER BY 1
        """
        + f") TO '{caminho_duckdb(tabela_2)}' (HEADER, DELIMITER ',')"
    )
    print(f"[OK] Tabela salva em: {tabela_1}", flush=True)
    print(f"[OK] Tabela salva em: {tabela_2}", flush=True)

    ate_2024 = sum(l["curriculos"] for l in atualizacao_por_ano if l["ano_ultima_atualizacao"] <= 2024)
    ano_mais_recente = max(l["ano_ultima_atualizacao"] for l in atualizacao_por_ano)
    mes_mais_recente = consulta_valor(
        con,
        "Mês da atualização mais recente",
        CTE_ATUALIZACAO.format(nos=nos)
        + f"SELECT max(mes_cv) FROM cv WHERE ano_cv = {ano_mais_recente}",
    )

    print_linha()
    print("[INFO] Cobertura por ano (fração alcançável x volume observado):", flush=True)
    for l in linhas:
        print(
            "  %d  alcancavel %6.2f%%  ponderada %6.2f%%  sem alcance %6.2f%%  novas coautorias %s"
            % (
                l["ano"],
                l["pct_fracao_media_alcancavel"],
                l["pct_fracao_media_alcancavel_ponderada"],
                l["pct_curriculos_sem_alcance"],
                nfmt(l["novas_coautorias"]),
            ),
            flush=True,
        )

    resultado = {
        "gerado_em": agora(),
        "entradas": {"nos": str(ARQ_NOS), "arestas_temporais": str(ARQ_ARESTAS_TEMPORAIS)},
        "saidas": {"tabelas": [str(tabela_1), str(tabela_2)]},
        "parametros": {"ano_inicial": ANO_INICIAL, "ano_final": ANO_FINAL},
        "definicao": (
            "Uma publicação de ano Y só pode constar em um currículo se a última "
            "atualização desse currículo for posterior a Y. A fração alcançável de Y "
            "é 1 para currículos atualizados depois de Y, 0 para currículos "
            "atualizados antes de Y e (mes-1)/12 para currículos atualizados durante Y."
        ),
        "contagens": {
            "nos_totais": int(total_nos),
            "curriculos_com_data_valida": int(cv_validos),
            "curriculos_com_data_invalida": int(cv_invalidos),
            "curriculos_atualizados_ate_2024": int(ate_2024),
            "pct_curriculos_atualizados_ate_2024": round(100.0 * ate_2024 / cv_validos, 4),
        },
        "snapshot": {
            "ano_atualizacao_mais_recente": int(ano_mais_recente),
            "mes_atualizacao_mais_recente": int(mes_mais_recente),
        },
        "ressalvas": [
            "A fração alcançável é um teto, não uma estimativa de cobertura efetiva: "
            "quem atualizou o currículo em dezembro pode ainda não ter lançado a "
            "publicação de novembro.",
            "As médias simples são por currículo, não por publicação. Como os "
            "currículos atualizados recentemente concentram os pesquisadores mais "
            "ativos, a versão ponderada por total_publications é maior e explica por "
            "que o volume observado cai menos do que a média simples sugeriria.",
            "O mês de atualização é tratado como corte, com (mes-1)/12 como "
            "aproximação da fração do ano já transcorrida.",
            "Etapa apenas descritiva da coleta: não altera o GCC-Index, a "
            "classificação nem qualquer recorte do capítulo de resultados.",
        ],
        "cobertura_por_ano": linhas,
        "atualizacao_cv_por_ano": atualizacao_por_ano,
        "tempo_execucao_segundos": round(time.time() - inicio_total, 1),
    }

    resumo = {
        "curriculos_com_data_valida": nfmt(cv_validos),
        "curriculos_com_data_invalida": nfmt(cv_invalidos),
        "atualizacao_mais_recente": f"{int(mes_mais_recente):02d}/{ano_mais_recente}",
        "curriculos_atualizados_ate_2024": f"{nfmt(ate_2024)} ({100.0 * ate_2024 / cv_validos:.2f}%)",
        "tempo_execucao_segundos": resultado["tempo_execucao_segundos"],
    }

    salvar_relatorios(
        ARQ_RELATORIO_TXT,
        ARQ_RELATORIO_JSON,
        "ETAPA 28 — COBERTURA TEMPORAL DA COLETA",
        resultado,
        resumo=resumo,
        secoes=[
            ("DEFINICAO", resultado["definicao"]),
            ("RESSALVAS", resultado["ressalvas"]),
            ("COBERTURA POR ANO", linhas),
            ("ULTIMA ATUALIZACAO DO CURRICULO POR ANO", atualizacao_por_ano),
        ],
    )

    print_linha()
    print(f"[OK] Etapa 28 concluída em {time.time() - inicio_total:.1f}s", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)


if __name__ == "__main__":
    main()

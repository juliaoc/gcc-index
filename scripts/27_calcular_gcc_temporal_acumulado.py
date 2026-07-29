from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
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
# Objetivo da etapa
# =============================================================================
# Calcular o GCC-Index acumulado por autor e por ano.
#
# A lógica temporal adotada aqui é cumulativa: a partir do primeiro ano em que um
# coautor aparece para um autor, esse coautor passa a contar nos anos seguintes.
# Assim, a trajetória representa a composição acumulada da vizinhança direta de
# coautoria ao longo do tempo, e não somente as coautorias novas de cada ano.
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_ARESTAS_TEMPORAIS = RAIZ / "dados" / "intermediarios" / "arestas_temporais.parquet"
ARQ_ANALITICA = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico_completo.parquet"
ARQ_ESTABILIDADE = RAIZ / "dados" / "tratados" / "gcc_index_autores_estabilidade.parquet"
ARQ_AREA_RELATIVA = RAIZ / "dados" / "tratados" / "gcc_index_autores_gcc_relativo_area.parquet"

PASTA_TRATADOS = RAIZ / "dados" / "tratados"
ARQ_AUTOR_ANO = PASTA_TRATADOS / "gcc_index_temporal_acumulado_autor_ano.parquet"
ARQ_RESUMO_AUTOR = PASTA_TRATADOS / "gcc_index_temporal_resumo_autor.parquet"
ARQ_FINAL = PASTA_TRATADOS / "gcc_index_autores_analitico_temporal_completo.parquet"

PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios_numerados"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "24_gcc_temporal"
ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "27_gcc_temporal_acumulado.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "27_gcc_temporal_acumulado.txt"

EPSILON_EQUILIBRIO = float(os.environ.get("GCC_EPSILON_EQUILIBRIO", "0.10"))
MIN_ANOS_OBSERVADOS = int(os.environ.get("GCC_MIN_ANOS_OBSERVADOS", "2"))
MIN_COAUTORES_FM = int(os.environ.get("GCC_MIN_COAUTORES_FM", "2"))
COBERTURA_MINIMA = float(os.environ.get("GCC_COBERTURA_MINIMA_TEMPORAL", "0.50"))
MIN_AUTORES_ANO_GRANDE_AREA = int(os.environ.get("GCC_MIN_AUTORES_ANO_GRANDE_AREA", "100"))
MIN_AUTORES_ANO_AREA_ESPECIFICA = int(os.environ.get("GCC_MIN_AUTORES_ANO_AREA_ESPECIFICA", "100"))
TOP_AREAS_ESPECIFICAS_TEMPORAL = int(os.environ.get("GCC_TOP_AREAS_ESPECIFICAS_TEMPORAL", "30"))


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def remover_se_existir(caminho: Path) -> None:
    if caminho.exists():
        caminho.unlink()


def preparar_saida() -> None:
    PASTA_TRATADOS.mkdir(parents=True, exist_ok=True)
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    PASTA_TABELAS.mkdir(parents=True, exist_ok=True)

    for caminho in [ARQ_AUTOR_ANO, ARQ_RESUMO_AUTOR, ARQ_FINAL]:
        remover_se_existir(caminho)


def escolher_base_modelo() -> Path:
    """Escolhe a base mais completa disponível para receber as colunas temporais."""
    if ARQ_AREA_RELATIVA.exists():
        return ARQ_AREA_RELATIVA
    if ARQ_ESTABILIDADE.exists():
        return ARQ_ESTABILIDADE
    return ARQ_ANALITICA


def calcular_gcc_temporal() -> None:
    if not ARQ_ARESTAS_TEMPORAIS.exists():
        raise FileNotFoundError(
            "Arestas temporais não encontradas. Rode antes o script 24: "
            f"{ARQ_ARESTAS_TEMPORAIS}"
        )

    if not ARQ_ANALITICA.exists():
        raise FileNotFoundError(f"Base analítica não encontrada: {ARQ_ANALITICA}")

    preparar_saida()

    print_titulo("GCC-INDEX TEMPORAL ACUMULADO POR AUTOR")
    print(f"[INFO] {uso_memoria()}", flush=True)

    inicio = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    arestas = caminho_duckdb(ARQ_ARESTAS_TEMPORAIS)
    analitica = caminho_duckdb(ARQ_ANALITICA)
    autor_ano = caminho_duckdb(ARQ_AUTOR_ANO)
    resumo_autor = caminho_duckdb(ARQ_RESUMO_AUTOR)

    total_arestas_temporais = consulta_valor(
        con,
        "Linhas de arestas temporais",
        f"SELECT COUNT(*) FROM read_parquet('{arestas}')",
    )

    total_autores_analitica = consulta_valor(
        con,
        "Autores na base analítica",
        f"SELECT COUNT(*) FROM read_parquet('{analitica}')",
    )

    ano_min, ano_max, qtd_anos = con.execute(
        f"""
        SELECT MIN(ano), MAX(ano), COUNT(DISTINCT ano)
        FROM read_parquet('{arestas}')
        """
    ).fetchone()

    # Tabela mínima de gênero do autor. A coluna genero_autor_analise é usada como
    # principal porque já é a versão harmonizada para o cálculo do indicador.
    con.execute(
        f"""
        CREATE TEMP TABLE genero AS
        SELECT
            CAST(id_lattes AS VARCHAR) AS id_lattes,
            CASE
                WHEN genero_autor_analise IN ('F', 'M') THEN genero_autor_analise
                WHEN genero_autor_final IN ('F', 'M') THEN genero_autor_final
                ELSE 'NI'
            END AS genero
        FROM read_parquet('{analitica}')
        """
    )

    # Primeiro ano observado de cada par autor-coautor. Depois do primeiro ano, o
    # coautor permanece na vizinhança acumulada daquele autor.
    con.execute(
        f"""
        CREATE TEMP TABLE primeira_coautoria AS
        WITH arestas_unicas AS (
            SELECT
                CAST(source AS VARCHAR) AS source,
                CAST(target AS VARCHAR) AS target,
                MIN(CAST(ano AS INTEGER)) AS ano
            FROM read_parquet('{arestas}')
            WHERE source <> target
            GROUP BY 1, 2
        ), pares_direcionados AS (
            SELECT source AS id_lattes, target AS id_coautor, ano
            FROM arestas_unicas
            UNION ALL
            SELECT target AS id_lattes, source AS id_coautor, ano
            FROM arestas_unicas
        )
        SELECT
            id_lattes,
            id_coautor,
            MIN(ano) AS ano_primeira_coautoria
        FROM pares_direcionados
        GROUP BY 1, 2
        """
    )

    con.execute(
        """
        CREATE TEMP TABLE eventos_anuais AS
        SELECT
            p.id_lattes,
            p.ano_primeira_coautoria AS ano,
            SUM(CASE WHEN COALESCE(g.genero, 'NI') = 'F' THEN 1 ELSE 0 END) AS novos_f,
            SUM(CASE WHEN COALESCE(g.genero, 'NI') = 'M' THEN 1 ELSE 0 END) AS novos_m,
            SUM(CASE WHEN COALESCE(g.genero, 'NI') NOT IN ('F', 'M') THEN 1 ELSE 0 END) AS novos_ni
        FROM primeira_coautoria p
        LEFT JOIN genero g
            ON p.id_coautor = g.id_lattes
        GROUP BY 1, 2
        """
    )

    con.execute(
        f"""
        COPY (
            WITH primeiro_ano AS (
                SELECT id_lattes, MIN(ano) AS ano_inicial
                FROM eventos_anuais
                GROUP BY 1
            ), grade_autor_ano AS (
                SELECT
                    id_lattes,
                    CAST(y.ano AS INTEGER) AS ano
                FROM primeiro_ano,
                     range(ano_inicial, {int(ano_max) + 1}) AS y(ano)
            ), anual AS (
                SELECT
                    g.id_lattes,
                    g.ano,
                    COALESCE(e.novos_f, 0) AS novos_f,
                    COALESCE(e.novos_m, 0) AS novos_m,
                    COALESCE(e.novos_ni, 0) AS novos_ni
                FROM grade_autor_ano g
                LEFT JOIN eventos_anuais e
                    ON g.id_lattes = e.id_lattes
                   AND g.ano = e.ano
            ), acumulado AS (
                SELECT
                    id_lattes,
                    ano,
                    SUM(novos_f) OVER (PARTITION BY id_lattes ORDER BY ano) AS n_f_acumulado,
                    SUM(novos_m) OVER (PARTITION BY id_lattes ORDER BY ano) AS n_m_acumulado,
                    SUM(novos_ni) OVER (PARTITION BY id_lattes ORDER BY ano) AS n_ni_acumulado
                FROM anual
            )
            SELECT
                id_lattes,
                ano,
                n_f_acumulado,
                n_m_acumulado,
                n_ni_acumulado,
                n_f_acumulado + n_m_acumulado + n_ni_acumulado AS total_coautores_acumulado,
                CASE
                    WHEN n_f_acumulado + n_m_acumulado > 0
                    THEN (n_f_acumulado - n_m_acumulado)::DOUBLE
                         / (n_f_acumulado + n_m_acumulado)::DOUBLE
                    ELSE NULL
                END AS gcc_index_acumulado,
                CASE
                    WHEN n_f_acumulado + n_m_acumulado + n_ni_acumulado > 0
                    THEN (n_f_acumulado + n_m_acumulado)::DOUBLE
                         / (n_f_acumulado + n_m_acumulado + n_ni_acumulado)::DOUBLE
                    ELSE NULL
                END AS cobertura_genero_acumulada,
                CASE
                    WHEN n_f_acumulado + n_m_acumulado = 0 THEN 'nao_calculavel'
                    WHEN (n_f_acumulado - n_m_acumulado)::DOUBLE
                         / (n_f_acumulado + n_m_acumulado)::DOUBLE < -{EPSILON_EQUILIBRIO}
                         THEN 'predominio_M'
                    WHEN (n_f_acumulado - n_m_acumulado)::DOUBLE
                         / (n_f_acumulado + n_m_acumulado)::DOUBLE > {EPSILON_EQUILIBRIO}
                         THEN 'predominio_F'
                    ELSE 'equilibrio_aproximado'
                END AS classe_gcc_acumulado
            FROM acumulado
        ) TO '{autor_ano}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    con.execute(
        f"""
        COPY (
            WITH base AS (
                SELECT *
                FROM read_parquet('{autor_ano}')
                WHERE gcc_index_acumulado IS NOT NULL
            ), extremos AS (
                SELECT
                    id_lattes,
                    MIN(ano) AS ano_primeiro_gcc,
                    MAX(ano) AS ano_ultimo_gcc,
                    COUNT(*) AS anos_observados
                FROM base
                GROUP BY 1
            ), inicial AS (
                SELECT b.*
                FROM base b
                JOIN extremos e
                    ON b.id_lattes = e.id_lattes
                   AND b.ano = e.ano_primeiro_gcc
            ), final AS (
                SELECT b.*
                FROM base b
                JOIN extremos e
                    ON b.id_lattes = e.id_lattes
                   AND b.ano = e.ano_ultimo_gcc
            )
            SELECT
                e.id_lattes,
                e.ano_primeiro_gcc,
                e.ano_ultimo_gcc,
                e.anos_observados,
                i.gcc_index_acumulado AS gcc_index_inicial,
                f.gcc_index_acumulado AS gcc_index_final,
                f.gcc_index_acumulado - i.gcc_index_acumulado AS delta_gcc,
                i.classe_gcc_acumulado AS classe_gcc_inicial,
                f.classe_gcc_acumulado AS classe_gcc_final,
                f.n_f_acumulado AS n_f_final_temporal,
                f.n_m_acumulado AS n_m_final_temporal,
                f.n_ni_acumulado AS n_ni_final_temporal,
                f.total_coautores_acumulado AS total_coautores_final_temporal,
                f.cobertura_genero_acumulada AS cobertura_genero_final_temporal,
                CASE
                    WHEN e.anos_observados < {MIN_ANOS_OBSERVADOS}
                        THEN 'trajetoria_curta'
                    WHEN f.n_f_acumulado + f.n_m_acumulado < {MIN_COAUTORES_FM}
                        THEN 'poucos_coautores_fm'
                    WHEN f.cobertura_genero_acumulada < {COBERTURA_MINIMA}
                        THEN 'baixa_cobertura'
                    WHEN i.classe_gcc_acumulado = f.classe_gcc_acumulado
                        THEN 'classe_mantida'
                    ELSE 'classe_alterada'
                END AS trajetoria_gcc,
                CASE
                    WHEN e.anos_observados >= {MIN_ANOS_OBSERVADOS}
                     AND f.n_f_acumulado + f.n_m_acumulado >= {MIN_COAUTORES_FM}
                     AND f.cobertura_genero_acumulada >= {COBERTURA_MINIMA}
                     AND i.classe_gcc_acumulado = f.classe_gcc_acumulado
                    THEN 1
                    ELSE 0
                END AS gcc_temporal_estavel
            FROM extremos e
            JOIN inicial i USING (id_lattes)
            JOIN final f USING (id_lattes)
        ) TO '{resumo_autor}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    base_modelo = escolher_base_modelo()

    con.execute(
        f"""
        COPY (
            SELECT
                b.*,
                r.ano_primeiro_gcc,
                r.ano_ultimo_gcc,
                r.anos_observados,
                r.gcc_index_inicial,
                r.gcc_index_final,
                r.delta_gcc,
                r.classe_gcc_inicial,
                r.classe_gcc_final,
                r.trajetoria_gcc,
                r.gcc_temporal_estavel
            FROM read_parquet('{caminho_duckdb(base_modelo)}') b
            LEFT JOIN read_parquet('{resumo_autor}') r
                ON CAST(b.id_lattes AS VARCHAR) = r.id_lattes
        ) TO '{caminho_duckdb(ARQ_FINAL)}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    tabelas = {
        "24_01_resumo_temporal_autores.csv": f"""
            SELECT trajetoria_gcc, COUNT(*) AS autores
            FROM read_parquet('{resumo_autor}')
            GROUP BY 1
            ORDER BY autores DESC
        """,
        "24_02_autores_com_coautoria_por_ano.csv": f"""
            SELECT
                ano,
                COUNT(DISTINCT id_lattes) AS autores_com_coautoria_acumulada
            FROM read_parquet('{autor_ano}')
            WHERE n_f_acumulado + n_m_acumulado >= {MIN_COAUTORES_FM}
            GROUP BY 1
            ORDER BY 1
        """,
        "24_03_mediana_gcc_acumulado_por_ano.csv": f"""
            SELECT
                ano,
                COUNT(*) AS autores,
                quantile_cont(gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado,
                AVG(gcc_index_acumulado) AS media_gcc_acumulado
            FROM read_parquet('{autor_ano}')
            WHERE gcc_index_acumulado IS NOT NULL
              AND n_f_acumulado + n_m_acumulado >= {MIN_COAUTORES_FM}
            GROUP BY 1
            ORDER BY 1
        """,
        "24_04_classes_gcc_acumulado_por_ano.csv": f"""
            SELECT
                ano,
                classe_gcc_acumulado,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (PARTITION BY ano) AS percentual_no_ano
            FROM read_parquet('{autor_ano}')
            WHERE n_f_acumulado + n_m_acumulado >= {MIN_COAUTORES_FM}
              AND classe_gcc_acumulado IN ('predominio_M', 'equilibrio_aproximado', 'predominio_F')
            GROUP BY 1, 2
            ORDER BY 1, 2
        """,
        "24_05_gcc_temporal_por_grande_area.csv": f"""
            WITH base AS (
                SELECT
                    t.ano,
                    a.primeira_grande_area,
                    t.gcc_index_acumulado
                FROM read_parquet('{autor_ano}') t
                JOIN read_parquet('{analitica}') a
                    ON CAST(t.id_lattes AS VARCHAR) = CAST(a.id_lattes AS VARCHAR)
                WHERE t.gcc_index_acumulado IS NOT NULL
                  AND t.n_f_acumulado + t.n_m_acumulado >= {MIN_COAUTORES_FM}
                  AND NULLIF(TRIM(COALESCE(a.primeira_grande_area, '')), '') IS NOT NULL
            ), resumo AS (
                SELECT
                    ano,
                    primeira_grande_area,
                    COUNT(*) AS autores,
                    quantile_cont(gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado,
                    AVG(gcc_index_acumulado) AS media_gcc_acumulado
                FROM base
                GROUP BY 1, 2
            )
            SELECT *
            FROM resumo
            WHERE autores >= {MIN_AUTORES_ANO_GRANDE_AREA}
            ORDER BY primeira_grande_area, ano
        """,
        "24_06_matriz_temporal_grande_area.csv": f"""
            WITH base AS (
                SELECT
                    t.ano,
                    a.primeira_grande_area,
                    t.gcc_index_acumulado
                FROM read_parquet('{autor_ano}') t
                JOIN read_parquet('{analitica}') a
                    ON CAST(t.id_lattes AS VARCHAR) = CAST(a.id_lattes AS VARCHAR)
                WHERE t.gcc_index_acumulado IS NOT NULL
                  AND t.n_f_acumulado + t.n_m_acumulado >= {MIN_COAUTORES_FM}
                  AND NULLIF(TRIM(COALESCE(a.primeira_grande_area, '')), '') IS NOT NULL
            ), resumo AS (
                SELECT
                    ano,
                    primeira_grande_area,
                    COUNT(*) AS autores,
                    quantile_cont(gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado
                FROM base
                GROUP BY 1, 2
            )
            SELECT *
            FROM resumo
            WHERE autores >= {MIN_AUTORES_ANO_GRANDE_AREA}
            ORDER BY primeira_grande_area, ano
        """,
        "24_07_variacao_temporal_grande_area.csv": f"""
            WITH resumo AS (
                SELECT
                    t.ano,
                    a.primeira_grande_area,
                    COUNT(*) AS autores,
                    quantile_cont(t.gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado
                FROM read_parquet('{autor_ano}') t
                JOIN read_parquet('{analitica}') a
                    ON CAST(t.id_lattes AS VARCHAR) = CAST(a.id_lattes AS VARCHAR)
                WHERE t.gcc_index_acumulado IS NOT NULL
                  AND t.n_f_acumulado + t.n_m_acumulado >= {MIN_COAUTORES_FM}
                  AND NULLIF(TRIM(COALESCE(a.primeira_grande_area, '')), '') IS NOT NULL
                GROUP BY 1, 2
                HAVING COUNT(*) >= {MIN_AUTORES_ANO_GRANDE_AREA}
            ), extremos AS (
                SELECT
                    primeira_grande_area,
                    MIN(ano) AS ano_inicial,
                    MAX(ano) AS ano_final
                FROM resumo
                GROUP BY 1
            ), inicial AS (
                SELECT r.*
                FROM resumo r
                JOIN extremos e
                  ON r.primeira_grande_area = e.primeira_grande_area
                 AND r.ano = e.ano_inicial
            ), final AS (
                SELECT r.*
                FROM resumo r
                JOIN extremos e
                  ON r.primeira_grande_area = e.primeira_grande_area
                 AND r.ano = e.ano_final
            )
            SELECT
                e.primeira_grande_area,
                e.ano_inicial,
                e.ano_final,
                i.autores AS autores_ano_inicial,
                f.autores AS autores_ano_final,
                i.mediana_gcc_acumulado AS mediana_gcc_inicial,
                f.mediana_gcc_acumulado AS mediana_gcc_final,
                f.mediana_gcc_acumulado - i.mediana_gcc_acumulado AS delta_mediana_gcc
            FROM extremos e
            JOIN inicial i USING (primeira_grande_area)
            JOIN final f USING (primeira_grande_area)
            ORDER BY delta_mediana_gcc DESC
        """,
        "24_08_gcc_temporal_por_area_especifica.csv": f"""
            WITH base AS (
                SELECT
                    t.ano,
                    a.primeira_area,
                    t.gcc_index_acumulado
                FROM read_parquet('{autor_ano}') t
                JOIN read_parquet('{analitica}') a
                    ON CAST(t.id_lattes AS VARCHAR) = CAST(a.id_lattes AS VARCHAR)
                WHERE t.gcc_index_acumulado IS NOT NULL
                  AND t.n_f_acumulado + t.n_m_acumulado >= {MIN_COAUTORES_FM}
                  AND NULLIF(TRIM(COALESCE(a.primeira_area, '')), '') IS NOT NULL
            ), resumo AS (
                SELECT
                    ano,
                    primeira_area,
                    COUNT(*) AS autores,
                    quantile_cont(gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado,
                    AVG(gcc_index_acumulado) AS media_gcc_acumulado
                FROM base
                GROUP BY 1, 2
            )
            SELECT *
            FROM resumo
            WHERE autores >= {MIN_AUTORES_ANO_AREA_ESPECIFICA}
            ORDER BY primeira_area, ano
        """,
        "24_09_matriz_temporal_area_especifica_top30.csv": f"""
            WITH top_areas AS (
                SELECT
                    primeira_area,
                    COUNT(*) AS autores_total
                FROM read_parquet('{analitica}')
                WHERE gcc_calculavel = 1
                  AND COALESCE(n_f, 0) + COALESCE(n_m, 0) >= {MIN_COAUTORES_FM}
                  AND NULLIF(TRIM(COALESCE(primeira_area, '')), '') IS NOT NULL
                GROUP BY 1
                ORDER BY autores_total DESC
                LIMIT {TOP_AREAS_ESPECIFICAS_TEMPORAL}
            ), base AS (
                SELECT
                    t.ano,
                    a.primeira_area,
                    t.gcc_index_acumulado
                FROM read_parquet('{autor_ano}') t
                JOIN read_parquet('{analitica}') a
                    ON CAST(t.id_lattes AS VARCHAR) = CAST(a.id_lattes AS VARCHAR)
                JOIN top_areas ta
                    ON a.primeira_area = ta.primeira_area
                WHERE t.gcc_index_acumulado IS NOT NULL
                  AND t.n_f_acumulado + t.n_m_acumulado >= {MIN_COAUTORES_FM}
            ), resumo AS (
                SELECT
                    ano,
                    primeira_area,
                    COUNT(*) AS autores,
                    quantile_cont(gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado
                FROM base
                GROUP BY 1, 2
            )
            SELECT *
            FROM resumo
            WHERE autores >= {MIN_AUTORES_ANO_AREA_ESPECIFICA}
            ORDER BY primeira_area, ano
        """,
        "24_10_variacao_temporal_area_especifica.csv": f"""
            WITH resumo AS (
                SELECT
                    t.ano,
                    a.primeira_area,
                    COUNT(*) AS autores,
                    quantile_cont(t.gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado
                FROM read_parquet('{autor_ano}') t
                JOIN read_parquet('{analitica}') a
                    ON CAST(t.id_lattes AS VARCHAR) = CAST(a.id_lattes AS VARCHAR)
                WHERE t.gcc_index_acumulado IS NOT NULL
                  AND t.n_f_acumulado + t.n_m_acumulado >= {MIN_COAUTORES_FM}
                  AND NULLIF(TRIM(COALESCE(a.primeira_area, '')), '') IS NOT NULL
                GROUP BY 1, 2
                HAVING COUNT(*) >= {MIN_AUTORES_ANO_AREA_ESPECIFICA}
            ), extremos AS (
                SELECT
                    primeira_area,
                    MIN(ano) AS ano_inicial,
                    MAX(ano) AS ano_final
                FROM resumo
                GROUP BY 1
            ), inicial AS (
                SELECT r.*
                FROM resumo r
                JOIN extremos e
                  ON r.primeira_area = e.primeira_area
                 AND r.ano = e.ano_inicial
            ), final AS (
                SELECT r.*
                FROM resumo r
                JOIN extremos e
                  ON r.primeira_area = e.primeira_area
                 AND r.ano = e.ano_final
            )
            SELECT
                e.primeira_area,
                e.ano_inicial,
                e.ano_final,
                i.autores AS autores_ano_inicial,
                f.autores AS autores_ano_final,
                i.mediana_gcc_acumulado AS mediana_gcc_inicial,
                f.mediana_gcc_acumulado AS mediana_gcc_final,
                f.mediana_gcc_acumulado - i.mediana_gcc_acumulado AS delta_mediana_gcc
            FROM extremos e
            JOIN inicial i USING (primeira_area)
            JOIN final f USING (primeira_area)
            ORDER BY delta_mediana_gcc DESC
        """,
        "24_11_transicao_classes_gcc.csv": f"""
            SELECT classe_gcc_inicial, classe_gcc_final, COUNT(*) AS autores
            FROM read_parquet('{resumo_autor}')
            GROUP BY 1, 2
            ORDER BY autores DESC
        """,
        # Compatibilidade com nomes gerados pela primeira versão da etapa temporal.
        "27_01_resumo_temporal_autores.csv": f"""
            SELECT trajetoria_gcc, COUNT(*) AS autores
            FROM read_parquet('{resumo_autor}')
            GROUP BY 1
            ORDER BY autores DESC
        """,
        "27_02_transicao_classes_gcc.csv": f"""
            SELECT classe_gcc_inicial, classe_gcc_final, COUNT(*) AS autores
            FROM read_parquet('{resumo_autor}')
            GROUP BY 1, 2
            ORDER BY autores DESC
        """,
        "27_03_mediana_gcc_acumulado_por_ano.csv": f"""
            SELECT
                ano,
                COUNT(*) AS autores,
                quantile_cont(gcc_index_acumulado, 0.5) AS mediana_gcc_acumulado,
                AVG(gcc_index_acumulado) AS media_gcc_acumulado
            FROM read_parquet('{autor_ano}')
            WHERE gcc_index_acumulado IS NOT NULL
              AND n_f_acumulado + n_m_acumulado >= {MIN_COAUTORES_FM}
            GROUP BY 1
            ORDER BY 1
        """,
        "27_04_classes_gcc_acumulado_por_ano.csv": f"""
            SELECT ano, classe_gcc_acumulado, COUNT(*) AS autores
            FROM read_parquet('{autor_ano}')
            WHERE n_f_acumulado + n_m_acumulado >= {MIN_COAUTORES_FM}
            GROUP BY 1, 2
            ORDER BY 1, 2
        """,
    }

    for nome_arquivo, consulta in tabelas.items():
        con.execute(
            f"""
            COPY ({consulta})
            TO '{caminho_duckdb(PASTA_TABELAS / nome_arquivo)}'
            (HEADER, DELIMITER ',')
            """
        )

    total_autor_ano = consulta_valor(
        con,
        "Linhas autor-ano geradas",
        f"SELECT COUNT(*) FROM read_parquet('{autor_ano}')",
    )
    total_resumo = consulta_valor(
        con,
        "Autores com resumo temporal",
        f"SELECT COUNT(*) FROM read_parquet('{resumo_autor}')",
    )
    total_final = consulta_valor(
        con,
        "Linhas na base final atualizada",
        f"SELECT COUNT(*) FROM read_parquet('{caminho_duckdb(ARQ_FINAL)}')",
    )

    dist_trajetoria = consulta_tabela(
        con,
        "Distribuição das trajetórias temporais",
        f"""
        SELECT
            trajetoria_gcc,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{resumo_autor}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    transicoes = consulta_tabela(
        con,
        "Transições entre classe inicial e final",
        f"""
        SELECT classe_gcc_inicial, classe_gcc_final, COUNT(*) AS qtd
        FROM read_parquet('{resumo_autor}')
        GROUP BY 1, 2
        ORDER BY qtd DESC
        """,
    )

    resultado = {
        "gerado_em": agora(),
        "parametros": {
            "epsilon_equilibrio": EPSILON_EQUILIBRIO,
            "min_anos_observados": MIN_ANOS_OBSERVADOS,
            "min_coautores_fm": MIN_COAUTORES_FM,
            "cobertura_minima": COBERTURA_MINIMA,
            "min_autores_ano_grande_area": MIN_AUTORES_ANO_GRANDE_AREA,
            "min_autores_ano_area_especifica": MIN_AUTORES_ANO_AREA_ESPECIFICA,
            "top_areas_especificas_temporal": TOP_AREAS_ESPECIFICAS_TEMPORAL,
        },
        "entradas": {
            "arestas_temporais": str(ARQ_ARESTAS_TEMPORAIS),
            "base_analitica": str(ARQ_ANALITICA),
            "base_modelo_final": str(base_modelo),
        },
        "saidas": {
            "autor_ano": str(ARQ_AUTOR_ANO),
            "resumo_autor": str(ARQ_RESUMO_AUTOR),
            "base_final_atualizada": str(ARQ_FINAL),
            "tabelas": [str(PASTA_TABELAS / nome) for nome in tabelas],
        },
        "contagens": {
            "arestas_temporais": total_arestas_temporais,
            "autores_analitica": total_autores_analitica,
            "linhas_autor_ano": total_autor_ano,
            "autores_resumo_temporal": total_resumo,
            "linhas_base_final": total_final,
        },
        "periodo": {
            "ano_min": ano_min,
            "ano_max": ano_max,
            "qtd_anos": qtd_anos,
        },
        "validacoes": {
            "total_final_bate_base_analitica": total_final == total_autores_analitica,
            "usa_primeiro_ano_do_par_autor_coautor": True,
            "calculo_temporal_acumulado": True,
        },
        "distribuicoes": {
            "trajetoria_gcc": dist_trajetoria,
            "transicoes_classe_gcc": transicoes,
        },
        "tempo_execucao_segundos": round(time.time() - inicio, 1),
    }

    resumo = {
        "Linhas autor-ano": nfmt(total_autor_ano),
        "Autores com resumo temporal": nfmt(total_resumo),
        "Período": f"{ano_min}–{ano_max}",
        "Base final": str(ARQ_FINAL),
        "Tempo": f"{resultado['tempo_execucao_segundos']:.1f}s",
    }

    salvar_relatorios(
        ARQ_RELATORIO_TXT,
        ARQ_RELATORIO_JSON,
        "RELATÓRIO 27 — GCC-INDEX TEMPORAL ACUMULADO",
        resultado,
        resumo,
        [
            ("PARÂMETROS", resultado["parametros"]),
            ("VALIDAÇÕES", resultado["validacoes"]),
            ("TRAJETÓRIAS", dist_trajetoria),
            ("TRANSIÇÕES", transicoes),
        ],
    )

    print_linha()
    print("[OK] GCC temporal acumulado finalizado.", flush=True)


if __name__ == "__main__":
    calcular_gcc_temporal()

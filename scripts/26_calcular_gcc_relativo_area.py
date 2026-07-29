from __future__ import annotations

from datetime import datetime
from pathlib import Path
import json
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
# Etapa 26 — GCC-Index relativo à área
# =============================================================================
# Esta etapa compara o valor individual do GCC-Index com o padrão observado na
# grande área e na área específica do autor. A comparação é feita de duas formas:
#   1) distância em relação à mediana da área;
#   2) concordância entre o predomínio do autor e o predomínio agregado da área.
#
# A análise principal fica alinhada ao notebook 18: autores com GCC calculável e
# pelo menos 2 coautores F/M. O limiar relativo padrão é 0,20; limiares menores
# são salvos apenas para sensibilidade.
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_ANALITICA = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico_completo.parquet"
ARQ_ESTABILIDADE = RAIZ / "dados" / "tratados" / "gcc_index_autores_estabilidade.parquet"
ARQ_SAIDA = RAIZ / "dados" / "tratados" / "gcc_index_autores_gcc_relativo_area.parquet"
ARQ_FINAL = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico_temporal_completo.parquet"

PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios_numerados"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "26_gcc_relativo_area"
ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "26_gcc_relativo_area.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "26_gcc_relativo_area.txt"

EPSILON_GCC = float(os.environ.get("GCC_EPSILON_EQUILIBRIO", "0.10"))
EPSILON_PROXIMIDADE_AREA = float(os.environ.get("GCC_EPSILON_PROXIMIDADE_AREA", os.environ.get("GCC_EPSILON_RELATIVO_AREA", "0.20")))
MIN_COAUTORES_FM = int(os.environ.get("GCC_MIN_COAUTORES_FM", "2"))
MIN_AUTORES_GRANDE_AREA = int(os.environ.get("GCC_MIN_AUTORES_GRANDE_AREA", "20"))
MIN_AUTORES_AREA = int(os.environ.get("GCC_MIN_AUTORES_AREA_ESPECIFICA", "20"))
MAD_MINIMO = float(os.environ.get("GCC_MAD_MINIMO", "0.01"))
LIMIARES_SENSIBILIDADE = [0.10, 0.15, 0.20, 0.25]


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def remover_se_existir(caminho: Path) -> None:
    if caminho.exists():
        caminho.unlink()


def escolher_origem_saida() -> Path:
    """Preserva as colunas da etapa 25 quando ela já tiver sido executada."""
    return ARQ_ESTABILIDADE if ARQ_ESTABILIDADE.exists() else ARQ_ANALITICA


def preparar_saida() -> None:
    ARQ_SAIDA.parent.mkdir(parents=True, exist_ok=True)
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    PASTA_TABELAS.mkdir(parents=True, exist_ok=True)

    for caminho in [ARQ_SAIDA, ARQ_FINAL]:
        remover_se_existir(caminho)


def salvar_parametros_json() -> Path:
    parametros = {
        "epsilon_gcc": EPSILON_GCC,
        "epsilon_proximidade_area": EPSILON_PROXIMIDADE_AREA,
        "min_coautores_fm": MIN_COAUTORES_FM,
        "min_autores_grande_area": MIN_AUTORES_GRANDE_AREA,
        "min_autores_area_especifica": MIN_AUTORES_AREA,
        "mad_minimo": MAD_MINIMO,
        "limiares_sensibilidade": LIMIARES_SENSIBILIDADE,
    }

    caminho = PASTA_TABELAS / "26_10_parametros_area_relativa.json"
    caminho.write_text(json.dumps(parametros, ensure_ascii=False, indent=2), encoding="utf-8")
    return caminho


def calcular_relativo_area() -> None:
    if not ARQ_ANALITICA.exists():
        raise FileNotFoundError(f"Base analítica não encontrada: {ARQ_ANALITICA}")

    preparar_saida()
    origem_saida = escolher_origem_saida()

    print_titulo("GCC-INDEX RELATIVO À ÁREA")
    print(f"[INFO] Origem da saída: {origem_saida}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)

    inicio = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    analitica = caminho_duckdb(ARQ_ANALITICA)
    origem = caminho_duckdb(origem_saida)
    saida = caminho_duckdb(ARQ_SAIDA)

    total_analitica = consulta_valor(
        con,
        "Linhas na base analítica",
        f"SELECT COUNT(*) FROM read_parquet('{analitica}')",
    )

    total_origem = consulta_valor(
        con,
        "Linhas na origem da saída",
        f"SELECT COUNT(*) FROM read_parquet('{origem}')",
    )

    # Medianas da área: calculadas somente com os autores que entram na análise
    # principal. Isso evita que autores com apenas 1 coautor definam o padrão da
    # área, mantendo coerência com o notebook 18.
    con.execute(
        f"""
        CREATE TEMP TABLE base_medianas AS
        SELECT
            CAST(id_lattes AS VARCHAR) AS id_lattes,
            NULLIF(TRIM(COALESCE(primeira_grande_area, '')), '') AS primeira_grande_area_norm,
            NULLIF(TRIM(COALESCE(primeira_area, '')), '') AS primeira_area_norm,
            gcc_index,
            classe_gcc,
            CAST(COALESCE(n_f, 0) + COALESCE(n_m, 0) AS BIGINT) AS coautores_fm_area
        FROM read_parquet('{analitica}')
        WHERE gcc_calculavel = 1
          AND gcc_index IS NOT NULL
          AND COALESCE(n_f, 0) + COALESCE(n_m, 0) >= {MIN_COAUTORES_FM}
        """
    )

    con.execute(
        f"""
        CREATE TEMP TABLE stats_grande_area AS
        WITH s AS (
            SELECT
                primeira_grande_area_norm AS primeira_grande_area,
                COUNT(*) AS n_autores_gcc_grande_area,
                quantile_cont(gcc_index, 0.50) AS mediana_gcc_primeira_grande_area,
                quantile_cont(gcc_index, 0.25) AS q1_gcc_primeira_grande_area,
                quantile_cont(gcc_index, 0.75) AS q3_gcc_primeira_grande_area,
                AVG(gcc_index) AS media_gcc_primeira_grande_area
            FROM base_medianas
            WHERE primeira_grande_area_norm IS NOT NULL
            GROUP BY 1
        )
        SELECT
            *,
            CASE
                WHEN mediana_gcc_primeira_grande_area < -{EPSILON_GCC} THEN 'predominio_M'
                WHEN mediana_gcc_primeira_grande_area > {EPSILON_GCC} THEN 'predominio_F'
                ELSE 'equilibrio_aproximado'
            END AS classe_gcc_primeira_grande_area
        FROM s
        """
    )

    con.execute(
        f"""
        CREATE TEMP TABLE stats_area_mediana AS
        WITH s AS (
            SELECT
                primeira_area_norm AS primeira_area,
                COUNT(*) AS n_autores_gcc_area,
                quantile_cont(gcc_index, 0.50) AS mediana_gcc_primeira_area,
                quantile_cont(gcc_index, 0.25) AS q1_gcc_primeira_area,
                quantile_cont(gcc_index, 0.75) AS q3_gcc_primeira_area,
                AVG(gcc_index) AS media_gcc_primeira_area
            FROM base_medianas
            WHERE primeira_area_norm IS NOT NULL
            GROUP BY 1
        )
        SELECT
            *,
            CASE
                WHEN mediana_gcc_primeira_area < -{EPSILON_GCC} THEN 'predominio_M'
                WHEN mediana_gcc_primeira_area > {EPSILON_GCC} THEN 'predominio_F'
                ELSE 'equilibrio_aproximado'
            END AS classe_gcc_primeira_area
        FROM s
        """
    )

    con.execute(
        """
        CREATE TEMP TABLE stats_area AS
        SELECT
            m.*,
            mad.mad_gcc_area
        FROM stats_area_mediana m
        LEFT JOIN (
            SELECT
                b.primeira_area_norm AS primeira_area,
                quantile_cont(ABS(b.gcc_index - m.mediana_gcc_primeira_area), 0.50) AS mad_gcc_area
            FROM base_medianas b
            JOIN stats_area_mediana m
                ON b.primeira_area_norm = m.primeira_area
            GROUP BY 1
        ) mad USING (primeira_area)
        """
    )

    con.execute(
        f"""
        COPY (
            WITH base AS (
                SELECT
                    * EXCLUDE(n_amb, n_ni, n_amb_ni),
                    CAST(0 AS BIGINT) AS n_amb,
                    CAST(COALESCE(n_amb_ni, COALESCE(n_ni, 0) + COALESCE(n_amb, 0)) AS BIGINT) AS n_ni,
                    CAST(COALESCE(n_amb_ni, COALESCE(n_ni, 0) + COALESCE(n_amb, 0)) AS BIGINT) AS n_amb_ni,
                    CAST(COALESCE(n_f, 0) + COALESCE(n_m, 0) AS BIGINT) AS coautores_fm_relativo_area,
                    NULLIF(TRIM(COALESCE(primeira_grande_area, '')), '') AS primeira_grande_area_norm,
                    NULLIF(TRIM(COALESCE(primeira_area, '')), '') AS primeira_area_norm
                FROM read_parquet('{origem}')
            ), combinado AS (
                SELECT
                    b.* EXCLUDE(primeira_grande_area_norm, primeira_area_norm),
                    g.n_autores_gcc_grande_area,
                    g.mediana_gcc_primeira_grande_area,
                    g.classe_gcc_primeira_grande_area,
                    b.gcc_index - g.mediana_gcc_primeira_grande_area AS desvio_gcc_primeira_grande_area,
                    a.n_autores_gcc_area,
                    a.mediana_gcc_primeira_area,
                    a.classe_gcc_primeira_area,
                    b.gcc_index - a.mediana_gcc_primeira_area AS desvio_gcc_primeira_area,
                    a.mad_gcc_area
                FROM base b
                LEFT JOIN stats_grande_area g
                    ON b.primeira_grande_area_norm = g.primeira_grande_area
                LEFT JOIN stats_area a
                    ON b.primeira_area_norm = a.primeira_area
            )
            SELECT
                *,
                CASE
                    WHEN gcc_calculavel = 0
                      OR gcc_index IS NULL
                      OR coautores_fm_relativo_area < {MIN_COAUTORES_FM}
                      OR primeira_grande_area IS NULL
                      OR COALESCE(n_autores_gcc_grande_area, 0) < {MIN_AUTORES_GRANDE_AREA}
                        THEN 'sem_area_suficiente'
                    WHEN desvio_gcc_primeira_grande_area < -{EPSILON_PROXIMIDADE_AREA}
                        THEN 'abaixo_do_padrao_da_area'
                    WHEN desvio_gcc_primeira_grande_area > {EPSILON_PROXIMIDADE_AREA}
                        THEN 'acima_do_padrao_da_area'
                    ELSE 'proximo_ao_padrao_da_area'
                END AS classe_gcc_relativa_grande_area,
                CASE
                    WHEN gcc_calculavel = 0
                      OR gcc_index IS NULL
                      OR coautores_fm_relativo_area < {MIN_COAUTORES_FM}
                      OR primeira_area IS NULL
                      OR COALESCE(n_autores_gcc_area, 0) < {MIN_AUTORES_AREA}
                        THEN 'sem_area_suficiente'
                    WHEN desvio_gcc_primeira_area < -{EPSILON_PROXIMIDADE_AREA}
                        THEN 'abaixo_do_padrao_da_area'
                    WHEN desvio_gcc_primeira_area > {EPSILON_PROXIMIDADE_AREA}
                        THEN 'acima_do_padrao_da_area'
                    ELSE 'proximo_ao_padrao_da_area'
                END AS classe_gcc_relativa_area,
                CASE
                    WHEN gcc_calculavel = 0
                      OR gcc_index IS NULL
                      OR coautores_fm_relativo_area < {MIN_COAUTORES_FM}
                      OR primeira_grande_area IS NULL
                      OR COALESCE(n_autores_gcc_grande_area, 0) < {MIN_AUTORES_GRANDE_AREA}
                      OR classe_gcc NOT IN ('predominio_M', 'equilibrio_aproximado', 'predominio_F')
                        THEN 'sem_area_suficiente'
                    WHEN classe_gcc = 'equilibrio_aproximado'
                     AND classe_gcc_primeira_grande_area = 'equilibrio_aproximado'
                        THEN 'ambos_equilibrados'
                    WHEN classe_gcc = classe_gcc_primeira_grande_area
                        THEN 'mesmo_predominio'
                    WHEN classe_gcc = 'equilibrio_aproximado'
                      OR classe_gcc_primeira_grande_area = 'equilibrio_aproximado'
                        THEN 'um_lado_equilibrado'
                    ELSE 'predominio_oposto'
                END AS concordancia_predominio_grande_area,
                CASE
                    WHEN gcc_calculavel = 0
                      OR gcc_index IS NULL
                      OR coautores_fm_relativo_area < {MIN_COAUTORES_FM}
                      OR primeira_area IS NULL
                      OR COALESCE(n_autores_gcc_area, 0) < {MIN_AUTORES_AREA}
                      OR classe_gcc NOT IN ('predominio_M', 'equilibrio_aproximado', 'predominio_F')
                        THEN 'sem_area_suficiente'
                    WHEN classe_gcc = 'equilibrio_aproximado'
                     AND classe_gcc_primeira_area = 'equilibrio_aproximado'
                        THEN 'ambos_equilibrados'
                    WHEN classe_gcc = classe_gcc_primeira_area
                        THEN 'mesmo_predominio'
                    WHEN classe_gcc = 'equilibrio_aproximado'
                      OR classe_gcc_primeira_area = 'equilibrio_aproximado'
                        THEN 'um_lado_equilibrado'
                    ELSE 'predominio_oposto'
                END AS concordancia_predominio_area,
                CASE
                    WHEN mad_gcc_area > {MAD_MINIMO}
                     AND COALESCE(n_autores_gcc_area, 0) >= {MIN_AUTORES_AREA}
                     AND gcc_index IS NOT NULL
                    THEN 0.6745 * desvio_gcc_primeira_area / mad_gcc_area
                    ELSE NULL
                END AS z_robusto_gcc_area
            FROM combinado
        ) TO '{saida}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    con.execute(
        f"""
        COPY (
            SELECT *
            FROM read_parquet('{saida}')
        ) TO '{caminho_duckdb(ARQ_FINAL)}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    limiares_sql = ", ".join(f"({v:.2f})" for v in LIMIARES_SENSIBILIDADE)

    tabelas = {
        "26_01_mediana_gcc_por_grande_area.csv": """
            SELECT *
            FROM stats_grande_area
            ORDER BY n_autores_gcc_grande_area DESC
        """,
        "26_02_mediana_gcc_por_area_especifica.csv": """
            SELECT *
            FROM stats_area
            ORDER BY n_autores_gcc_area DESC
        """,
        # Compatibilidade com versões anteriores do notebook.
        "26_02_mediana_gcc_por_area.csv": """
            SELECT *
            FROM stats_area
            ORDER BY n_autores_gcc_area DESC
        """,
        "26_03_classes_relativas_por_grande_area.csv": f"""
            SELECT
                primeira_grande_area,
                classe_gcc_relativa_grande_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0
                    / SUM(COUNT(*)) OVER (PARTITION BY primeira_grande_area)
                    AS percentual_na_grande_area
            FROM read_parquet('{saida}')
            WHERE classe_gcc_relativa_grande_area IN (
                'abaixo_do_padrao_da_area',
                'proximo_ao_padrao_da_area',
                'acima_do_padrao_da_area'
            )
            GROUP BY 1, 2
            ORDER BY 1, autores DESC
        """,
        "26_04_classes_relativas_por_area_especifica.csv": f"""
            SELECT
                primeira_area,
                classe_gcc_relativa_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0
                    / SUM(COUNT(*)) OVER (PARTITION BY primeira_area)
                    AS percentual_na_area
            FROM read_parquet('{saida}')
            WHERE classe_gcc_relativa_area IN (
                'abaixo_do_padrao_da_area',
                'proximo_ao_padrao_da_area',
                'acima_do_padrao_da_area'
            )
            GROUP BY 1, 2
            ORDER BY 1, autores DESC
        """,
        # Compatibilidade com versões anteriores do notebook.
        "26_04_classes_relativas_por_area.csv": f"""
            SELECT
                primeira_area,
                classe_gcc_relativa_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0
                    / SUM(COUNT(*)) OVER (PARTITION BY primeira_area)
                    AS percentual_na_area
            FROM read_parquet('{saida}')
            WHERE classe_gcc_relativa_area IN (
                'abaixo_do_padrao_da_area',
                'proximo_ao_padrao_da_area',
                'acima_do_padrao_da_area'
            )
            GROUP BY 1, 2
            ORDER BY 1, autores DESC
        """,
        "26_05_concordancia_predominio_grande_area.csv": f"""
            SELECT
                primeira_grande_area,
                concordancia_predominio_grande_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0
                    / SUM(COUNT(*)) OVER (PARTITION BY primeira_grande_area)
                    AS percentual_na_grande_area
            FROM read_parquet('{saida}')
            WHERE concordancia_predominio_grande_area <> 'sem_area_suficiente'
            GROUP BY 1, 2
            ORDER BY 1, autores DESC
        """,
        "26_06_concordancia_predominio_area_especifica.csv": f"""
            SELECT
                primeira_area,
                concordancia_predominio_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0
                    / SUM(COUNT(*)) OVER (PARTITION BY primeira_area)
                    AS percentual_na_area
            FROM read_parquet('{saida}')
            WHERE concordancia_predominio_area <> 'sem_area_suficiente'
            GROUP BY 1, 2
            ORDER BY 1, autores DESC
        """,
        "26_07_matriz_classe_autor_vs_classe_grande_area.csv": f"""
            SELECT
                classe_gcc AS classe_gcc_autor,
                classe_gcc_primeira_grande_area AS classe_gcc_grande_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual_total
            FROM read_parquet('{saida}')
            WHERE concordancia_predominio_grande_area <> 'sem_area_suficiente'
            GROUP BY 1, 2
            ORDER BY 1, 2
        """,
        "26_08_matriz_classe_autor_vs_classe_area_especifica.csv": f"""
            SELECT
                classe_gcc AS classe_gcc_autor,
                classe_gcc_primeira_area AS classe_gcc_area,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual_total
            FROM read_parquet('{saida}')
            WHERE concordancia_predominio_area <> 'sem_area_suficiente'
            GROUP BY 1, 2
            ORDER BY 1, 2
        """,
        "26_09_sensibilidade_limiar_relativo.csv": f"""
            WITH limiares(limiar) AS (VALUES {limiares_sql}),
            base AS (
                SELECT
                    'grande_area' AS nivel_area,
                    desvio_gcc_primeira_grande_area AS desvio
                FROM read_parquet('{saida}')
                WHERE gcc_calculavel = 1
                  AND coautores_fm_relativo_area >= {MIN_COAUTORES_FM}
                  AND COALESCE(n_autores_gcc_grande_area, 0) >= {MIN_AUTORES_GRANDE_AREA}
                  AND desvio_gcc_primeira_grande_area IS NOT NULL
                UNION ALL
                SELECT
                    'area_especifica' AS nivel_area,
                    desvio_gcc_primeira_area AS desvio
                FROM read_parquet('{saida}')
                WHERE gcc_calculavel = 1
                  AND coautores_fm_relativo_area >= {MIN_COAUTORES_FM}
                  AND COALESCE(n_autores_gcc_area, 0) >= {MIN_AUTORES_AREA}
                  AND desvio_gcc_primeira_area IS NOT NULL
            ), classificada AS (
                SELECT
                    l.limiar,
                    b.nivel_area,
                    CASE
                        WHEN b.desvio < -l.limiar THEN 'abaixo_do_padrao_da_area'
                        WHEN b.desvio > l.limiar THEN 'acima_do_padrao_da_area'
                        ELSE 'proximo_ao_padrao_da_area'
                    END AS classe_relativa
                FROM base b
                CROSS JOIN limiares l
            )
            SELECT
                limiar,
                nivel_area,
                classe_relativa,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (PARTITION BY limiar, nivel_area) AS percentual
            FROM classificada
            GROUP BY 1, 2, 3
            ORDER BY 1, 2, 4 DESC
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

    caminho_parametros = salvar_parametros_json()

    total_saida = consulta_valor(
        con,
        "Linhas na saída",
        f"SELECT COUNT(*) FROM read_parquet('{saida}')",
    )
    total_final = consulta_valor(
        con,
        "Linhas na base final",
        f"SELECT COUNT(*) FROM read_parquet('{caminho_duckdb(ARQ_FINAL)}')",
    )
    total_calculavel = consulta_valor(
        con,
        "Autores com GCC calculável",
        f"SELECT COUNT(*) FROM read_parquet('{saida}') WHERE gcc_calculavel = 1",
    )
    total_analise_principal = consulta_valor(
        con,
        "Autores na análise principal relativa à área",
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{saida}')
        WHERE gcc_calculavel = 1
          AND coautores_fm_relativo_area >= {MIN_COAUTORES_FM}
        """,
    )
    grandes_areas = consulta_valor(con, "Grandes áreas com mediana", "SELECT COUNT(*) FROM stats_grande_area")
    grandes_areas_suficientes = consulta_valor(
        con,
        "Grandes áreas suficientes",
        f"SELECT COUNT(*) FROM stats_grande_area WHERE n_autores_gcc_grande_area >= {MIN_AUTORES_GRANDE_AREA}",
    )
    areas = consulta_valor(con, "Áreas específicas com mediana", "SELECT COUNT(*) FROM stats_area")
    areas_suficientes = consulta_valor(
        con,
        "Áreas específicas suficientes",
        f"SELECT COUNT(*) FROM stats_area WHERE n_autores_gcc_area >= {MIN_AUTORES_AREA}",
    )
    areas_mad_informativo = consulta_valor(
        con,
        "Áreas com MAD informativo",
        f"""
        SELECT COUNT(*)
        FROM stats_area
        WHERE mad_gcc_area > {MAD_MINIMO}
          AND n_autores_gcc_area >= {MIN_AUTORES_AREA}
        """,
    )
    amb_remanescente = consulta_valor(
        con,
        "Registros ambíguos remanescentes",
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{saida}')
        WHERE n_amb <> 0 OR genero_autor_analise = 'Amb'
        """,
    )

    dist_grande_area = consulta_tabela(
        con,
        "Classes relativas à grande área",
        f"""
        SELECT
            classe_gcc_relativa_grande_area,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{saida}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    dist_area = consulta_tabela(
        con,
        "Classes relativas à área específica",
        f"""
        SELECT
            classe_gcc_relativa_area,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{saida}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    dist_concordancia_grande_area = consulta_tabela(
        con,
        "Concordância com predomínio da grande área",
        f"""
        SELECT
            concordancia_predominio_grande_area,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{saida}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    dist_concordancia_area = consulta_tabela(
        con,
        "Concordância com predomínio da área específica",
        f"""
        SELECT
            concordancia_predominio_area,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{saida}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    medianas_grande_area = consulta_tabela(
        con,
        "Medianas por grande área",
        """
        SELECT *
        FROM stats_grande_area
        ORDER BY n_autores_gcc_grande_area DESC
        """,
    )

    top_areas = consulta_tabela(
        con,
        "Top 30 áreas específicas",
        """
        SELECT *
        FROM stats_area
        ORDER BY n_autores_gcc_area DESC
        LIMIT 30
        """,
    )

    resultado = {
        "gerado_em": agora(),
        "parametros": {
            "epsilon_gcc": EPSILON_GCC,
            "epsilon_proximidade_area": EPSILON_PROXIMIDADE_AREA,
            "min_coautores_fm": MIN_COAUTORES_FM,
            "min_autores_grande_area": MIN_AUTORES_GRANDE_AREA,
            "min_autores_area": MIN_AUTORES_AREA,
            "mad_minimo": MAD_MINIMO,
            "limiares_sensibilidade": LIMIARES_SENSIBILIDADE,
        },
        "entradas": {
            "base_analitica_para_medianas": str(ARQ_ANALITICA),
            "base_origem_saida": str(origem_saida),
        },
        "saidas": {
            "gcc_relativo_area": str(ARQ_SAIDA),
            "base_final_atualizada": str(ARQ_FINAL),
            "tabelas": [str(PASTA_TABELAS / nome) for nome in tabelas] + [str(caminho_parametros)],
        },
        "contagens": {
            "linhas_analitica": total_analitica,
            "linhas_origem_saida": total_origem,
            "linhas_saida": total_saida,
            "linhas_base_final": total_final,
            "autores_gcc_calculavel": total_calculavel,
            "autores_analise_principal_2_mais_coautores_fm": total_analise_principal,
            "grandes_areas_com_mediana": grandes_areas,
            "grandes_areas_suficientes": grandes_areas_suficientes,
            "areas_especificas_com_mediana": areas,
            "areas_especificas_suficientes": areas_suficientes,
            "areas_com_mad_informativo": areas_mad_informativo,
            "amb_remanescente": amb_remanescente,
        },
        "validacoes": {
            "total_saida_bate_origem": total_saida == total_origem,
            "total_final_bate_origem": total_final == total_origem,
            "amb_convertido_para_ni": amb_remanescente == 0,
            "usa_mediana_como_medida_principal": True,
            "usa_mesmo_minimo_de_coautores_do_notebook_18": MIN_COAUTORES_FM == 2,
            "calcula_concordancia_predominio_area": True,
            "z_robusto_apenas_mad_informativo": True,
        },
        "distribuicoes": {
            "classe_relativa_grande_area": dist_grande_area,
            "classe_relativa_area": dist_area,
            "concordancia_grande_area": dist_concordancia_grande_area,
            "concordancia_area": dist_concordancia_area,
            "medianas_grande_area": medianas_grande_area,
            "top_30_areas": top_areas,
        },
        "tempo_execucao_segundos": round(time.time() - inicio, 1),
    }

    resumo = {
        "Linhas saída": nfmt(total_saida),
        "Autores análise principal": nfmt(total_analise_principal),
        "Grandes áreas suficientes": nfmt(grandes_areas_suficientes),
        "Áreas suficientes": nfmt(areas_suficientes),
        "MAD informativo": nfmt(areas_mad_informativo),
        "Amb remanescente": nfmt(amb_remanescente),
        "Tempo": f"{resultado['tempo_execucao_segundos']:.1f}s",
    }

    salvar_relatorios(
        ARQ_RELATORIO_TXT,
        ARQ_RELATORIO_JSON,
        "RELATÓRIO 26 — GCC-INDEX RELATIVO À ÁREA",
        resultado,
        resumo,
        [
            ("PARÂMETROS", resultado["parametros"]),
            ("VALIDAÇÕES", resultado["validacoes"]),
            ("CLASSES GRANDE ÁREA", dist_grande_area),
            ("CLASSES ÁREA", dist_area),
            ("CONCORDÂNCIA GRANDE ÁREA", dist_concordancia_grande_area),
            ("CONCORDÂNCIA ÁREA", dist_concordancia_area),
            ("MEDIANAS GRANDE ÁREA", medianas_grande_area),
            ("TOP 30 ÁREAS", top_areas),
        ],
    )

    print_linha()
    print("[OK] GCC relativo à área finalizado.", flush=True)


if __name__ == "__main__":
    calcular_relativo_area()

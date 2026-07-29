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
# Etapa 25 — estabilidade da classificação do GCC-Index
# =============================================================================
# Esta etapa não altera o GCC-Index. Ela apenas classifica a robustez da classe
# atribuída ao autor, observando três aspectos simples:
#   1) distância do valor de GCC até o limiar de classe;
#   2) quantidade de coautores F/M efetivamente usados no indicador;
#   3) cobertura de gênero dos coautores.
#
# A análise principal usa o mesmo recorte adotado nos notebooks finais do TCC:
# autores com pelo menos 2 coautores F/M. Recortes mais rígidos devem ser usados
# apenas como análise de sensibilidade, não como base principal.
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_ENTRADA = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico_completo.parquet"
ARQ_SAIDA = RAIZ / "dados" / "tratados" / "gcc_index_autores_estabilidade.parquet"
ARQ_FINAL = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico_temporal_completo.parquet"

PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios_numerados"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "25_estabilidade_gcc"
ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "25_estabilidade_classificacao_gcc.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "25_estabilidade_classificacao_gcc.txt"

# Mantém o limiar de equilíbrio usado na análise principal do TCC.
EPSILON_EQUILIBRIO = float(os.environ.get("GCC_EPSILON_EQUILIBRIO", "0.10"))
MARGEM_FRONTEIRA = float(os.environ.get("GCC_MARGEM_FRONTEIRA", "0.05"))
MARGEM_ALTA = float(os.environ.get("GCC_MARGEM_ALTA", "0.15"))
COBERTURA_MINIMA = float(os.environ.get("GCC_COBERTURA_MINIMA", "0.80"))
MIN_COAUTORES_FM = int(os.environ.get("GCC_MIN_COAUTORES_FM", "2"))
MIN_COAUTORES_FM_ALTO = int(os.environ.get("GCC_MIN_COAUTORES_FM_ALTO", "10"))


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def remover_se_existir(caminho: Path) -> None:
    if caminho.exists():
        caminho.unlink()


def preparar_saida() -> None:
    ARQ_SAIDA.parent.mkdir(parents=True, exist_ok=True)
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    PASTA_TABELAS.mkdir(parents=True, exist_ok=True)

    for caminho in [ARQ_SAIDA, ARQ_FINAL]:
        remover_se_existir(caminho)


def salvar_parametros_json() -> Path:
    parametros = {
        "epsilon_equilibrio": EPSILON_EQUILIBRIO,
        "margem_fronteira": MARGEM_FRONTEIRA,
        "margem_alta": MARGEM_ALTA,
        "cobertura_minima": COBERTURA_MINIMA,
        "min_coautores_fm": MIN_COAUTORES_FM,
        "min_coautores_fm_alto": MIN_COAUTORES_FM_ALTO,
        "observacao": "A análise principal usa autores com pelo menos 2 coautores F/M.",
    }

    caminho = PASTA_TABELAS / "25_05_parametros_estabilidade.json"
    caminho.write_text(json.dumps(parametros, ensure_ascii=False, indent=2), encoding="utf-8")
    return caminho


def calcular_estabilidade() -> None:
    if not ARQ_ENTRADA.exists():
        raise FileNotFoundError(f"Base de entrada não encontrada: {ARQ_ENTRADA}")

    preparar_saida()

    print_titulo("ESTABILIDADE DA CLASSIFICAÇÃO DO GCC-INDEX")
    print(f"[INFO] {uso_memoria()}", flush=True)

    inicio = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    entrada = caminho_duckdb(ARQ_ENTRADA)
    saida = caminho_duckdb(ARQ_SAIDA)

    total_entrada = consulta_valor(
        con,
        "Linhas na entrada",
        f"SELECT COUNT(*) FROM read_parquet('{entrada}')",
    )

    # A base original pode trazer Amb e NI combinados em versões intermediárias.
    # A recomposição abaixo mantém o padrão adotado no restante do projeto:
    # registros ambíguos passam a compor o grupo NI/sem identificação confiável.
    con.execute(
        f"""
        COPY (
            WITH base AS (
                SELECT
                    * EXCLUDE(n_amb, n_ni, n_amb_ni),
                    CAST(0 AS BIGINT) AS n_amb,
                    CAST(COALESCE(n_amb_ni, COALESCE(n_ni, 0) + COALESCE(n_amb, 0)) AS BIGINT) AS n_ni,
                    CAST(COALESCE(n_amb_ni, COALESCE(n_ni, 0) + COALESCE(n_amb, 0)) AS BIGINT) AS n_amb_ni
                FROM read_parquet('{entrada}')
            ), metricas AS (
                SELECT
                    *,
                    CAST(COALESCE(n_f, 0) + COALESCE(n_m, 0) AS BIGINT) AS coautores_fm_estabilidade,
                    CAST(
                        COALESCE(
                            total_coautores,
                            COALESCE(n_f, 0) + COALESCE(n_m, 0) + COALESCE(n_ni, 0)
                        ) AS BIGINT
                    ) AS total_coautores_estabilidade,
                    CASE
                        WHEN gcc_calculavel = 0 OR gcc_index IS NULL THEN NULL
                        WHEN gcc_index > {EPSILON_EQUILIBRIO} THEN gcc_index - {EPSILON_EQUILIBRIO}
                        WHEN gcc_index < -{EPSILON_EQUILIBRIO} THEN -{EPSILON_EQUILIBRIO} - gcc_index
                        ELSE {EPSILON_EQUILIBRIO} - ABS(gcc_index)
                    END AS margem_classe_gcc,
                    COALESCE(
                        cobertura_genero_coautores,
                        CASE
                            WHEN COALESCE(total_coautores, 0) > 0
                            THEN (COALESCE(n_f, 0) + COALESCE(n_m, 0))::DOUBLE / total_coautores::DOUBLE
                            ELSE NULL
                        END
                    ) AS cobertura_genero_estabilidade
                FROM base
            )
            SELECT
                *,
                CASE
                    WHEN gcc_calculavel = 0 OR gcc_index IS NULL
                        THEN 'nao_avaliavel'
                    WHEN coautores_fm_estabilidade < {MIN_COAUTORES_FM}
                        THEN 'baixa_estabilidade'
                    WHEN COALESCE(cobertura_genero_estabilidade, 0) < {COBERTURA_MINIMA}
                        THEN 'baixa_estabilidade'
                    WHEN margem_classe_gcc < {MARGEM_FRONTEIRA}
                        THEN 'baixa_estabilidade'
                    WHEN coautores_fm_estabilidade < {MIN_COAUTORES_FM_ALTO}
                        THEN 'estabilidade_intermediaria'
                    WHEN margem_classe_gcc < {MARGEM_ALTA}
                        THEN 'estabilidade_intermediaria'
                    ELSE 'alta_estabilidade'
                END AS classe_estabilidade_gcc,
                CASE
                    WHEN gcc_calculavel = 0 OR gcc_index IS NULL
                        THEN 'gcc_nao_calculavel'
                    WHEN coautores_fm_estabilidade < {MIN_COAUTORES_FM}
                        THEN 'menos_de_2_coautores_fm'
                    WHEN COALESCE(cobertura_genero_estabilidade, 0) < {COBERTURA_MINIMA}
                        THEN 'baixa_cobertura_genero_coautores'
                    WHEN margem_classe_gcc < {MARGEM_FRONTEIRA}
                        THEN 'margem_proxima_ao_limiar'
                    WHEN coautores_fm_estabilidade < {MIN_COAUTORES_FM_ALTO}
                        THEN 'rede_fm_moderada'
                    WHEN margem_classe_gcc < {MARGEM_ALTA}
                        THEN 'margem_intermediaria'
                    ELSE 'margem_e_rede_mais_consistentes'
                END AS motivo_estabilidade_gcc
            FROM metricas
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

    tabelas = {
        "25_01_resumo_estabilidade.csv": f"""
            SELECT
                COUNT(*) AS autores,
                SUM(CASE WHEN gcc_calculavel = 1 THEN 1 ELSE 0 END) AS autores_gcc_calculavel,
                SUM(CASE WHEN coautores_fm_estabilidade >= {MIN_COAUTORES_FM} THEN 1 ELSE 0 END) AS autores_com_2_mais_coautores_fm,
                quantile_cont(margem_classe_gcc, 0.50) AS margem_mediana,
                quantile_cont(cobertura_genero_estabilidade, 0.50) AS cobertura_mediana
            FROM read_parquet('{saida}')
        """,
        "25_02_classes_estabilidade.csv": f"""
            SELECT
                classe_estabilidade_gcc,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY autores DESC
        """,
        "25_02b_motivos_estabilidade.csv": f"""
            SELECT
                motivo_estabilidade_gcc,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY autores DESC
        """,
        "25_03_estabilidade_por_classe_gcc.csv": f"""
            SELECT
                classe_gcc,
                classe_estabilidade_gcc,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (PARTITION BY classe_gcc) AS percentual_na_classe_gcc
            FROM read_parquet('{saida}')
            WHERE classe_gcc IN ('predominio_M', 'equilibrio_aproximado', 'predominio_F')
            GROUP BY 1, 2
            ORDER BY 1, autores DESC
        """,
        "25_04_estabilidade_por_faixa_coautores.csv": f"""
            WITH base_faixa AS (
                SELECT
                    CASE
                        WHEN coautores_fm_estabilidade = 2 THEN '2'
                        WHEN coautores_fm_estabilidade BETWEEN 3 AND 5 THEN '3_5'
                        WHEN coautores_fm_estabilidade BETWEEN 6 AND 10 THEN '6_10'
                        WHEN coautores_fm_estabilidade BETWEEN 11 AND 20 THEN '11_20'
                        WHEN coautores_fm_estabilidade BETWEEN 21 AND 50 THEN '21_50'
                        WHEN coautores_fm_estabilidade >= 51 THEN '51_mais'
                        ELSE 'fora_recorte'
                    END AS faixa_coautores_estabilidade,
                    classe_estabilidade_gcc
                FROM read_parquet('{saida}')
                WHERE gcc_calculavel = 1
                  AND coautores_fm_estabilidade >= {MIN_COAUTORES_FM}
            )
            SELECT
                faixa_coautores_estabilidade,
                classe_estabilidade_gcc,
                COUNT(*) AS autores,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (PARTITION BY faixa_coautores_estabilidade) AS percentual_na_faixa
            FROM base_faixa
            GROUP BY 1, 2
            ORDER BY
                CASE faixa_coautores_estabilidade
                    WHEN '2' THEN 1
                    WHEN '3_5' THEN 2
                    WHEN '6_10' THEN 3
                    WHEN '11_20' THEN 4
                    WHEN '21_50' THEN 5
                    WHEN '51_mais' THEN 6
                    ELSE 99
                END,
                autores DESC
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
        "Autores com 2+ coautores F/M",
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{saida}')
        WHERE gcc_calculavel = 1
          AND coautores_fm_estabilidade >= {MIN_COAUTORES_FM}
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

    dist_estabilidade = consulta_tabela(
        con,
        "Distribuição das classes de estabilidade",
        f"""
        SELECT
            classe_estabilidade_gcc,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{saida}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    dist_motivos = consulta_tabela(
        con,
        "Motivos da estabilidade",
        f"""
        SELECT
            motivo_estabilidade_gcc,
            COUNT(*) AS qtd,
            COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
        FROM read_parquet('{saida}')
        GROUP BY 1
        ORDER BY qtd DESC
        """,
    )

    estabilidade_por_classe = consulta_tabela(
        con,
        "Estabilidade por classe do GCC",
        f"""
        SELECT classe_gcc, classe_estabilidade_gcc, COUNT(*) AS qtd
        FROM read_parquet('{saida}')
        WHERE classe_gcc IN ('predominio_M', 'equilibrio_aproximado', 'predominio_F')
        GROUP BY 1, 2
        ORDER BY 1, qtd DESC
        """,
    )

    resultado = {
        "gerado_em": agora(),
        "parametros": {
            "epsilon_equilibrio": EPSILON_EQUILIBRIO,
            "margem_fronteira": MARGEM_FRONTEIRA,
            "margem_alta": MARGEM_ALTA,
            "cobertura_minima": COBERTURA_MINIMA,
            "min_coautores_fm": MIN_COAUTORES_FM,
            "min_coautores_fm_alto": MIN_COAUTORES_FM_ALTO,
        },
        "entradas": {"base_analitica": str(ARQ_ENTRADA)},
        "saidas": {
            "base_estabilidade": str(ARQ_SAIDA),
            "base_final_atualizada": str(ARQ_FINAL),
            "tabelas": [str(PASTA_TABELAS / nome) for nome in tabelas] + [str(caminho_parametros)],
        },
        "contagens": {
            "linhas_entrada": total_entrada,
            "linhas_saida": total_saida,
            "linhas_base_final": total_final,
            "autores_gcc_calculavel": total_calculavel,
            "autores_analise_principal_2_mais_coautores_fm": total_analise_principal,
            "amb_remanescente": amb_remanescente,
        },
        "validacoes": {
            "total_saida_bate_entrada": total_saida == total_entrada,
            "total_final_bate_entrada": total_final == total_entrada,
            "amb_convertido_para_ni": amb_remanescente == 0,
            "estabilidade_nao_altera_gcc_index": True,
            "usa_mesmo_minimo_de_coautores_do_notebook_18": MIN_COAUTORES_FM == 2,
        },
        "distribuicoes": {
            "classe_estabilidade_gcc": dist_estabilidade,
            "motivo_estabilidade_gcc": dist_motivos,
            "estabilidade_por_classe_gcc": estabilidade_por_classe,
        },
        "tempo_execucao_segundos": round(time.time() - inicio, 1),
    }

    resumo = {
        "Linhas saída": nfmt(total_saida),
        "Autores GCC calculável": nfmt(total_calculavel),
        "Autores análise principal": nfmt(total_analise_principal),
        "Amb remanescente": nfmt(amb_remanescente),
        "Base final": str(ARQ_FINAL),
        "Tempo": f"{resultado['tempo_execucao_segundos']:.1f}s",
    }

    salvar_relatorios(
        ARQ_RELATORIO_TXT,
        ARQ_RELATORIO_JSON,
        "RELATÓRIO 25 — ESTABILIDADE DA CLASSIFICAÇÃO DO GCC-INDEX",
        resultado,
        resumo,
        [
            ("PARÂMETROS", resultado["parametros"]),
            ("VALIDAÇÕES", resultado["validacoes"]),
            ("CLASSES DE ESTABILIDADE", dist_estabilidade),
            ("MOTIVOS", dist_motivos),
            ("ESTABILIDADE POR CLASSE", estabilidade_por_classe),
        ],
    )

    print_linha()
    print("[OK] Estabilidade da classificação finalizada.", flush=True)


if __name__ == "__main__":
    calcular_estabilidade()

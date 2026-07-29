from pathlib import Path
import time
import duckdb

from utils import (
    nfmt,
    gb,
    uso_memoria,
    agora_iso,
    caminho_duckdb,
    consulta_valor,
    consulta_tabela,
    substituir_se_existir,
    salvar_relatorios,
    print_titulo,
    print_linha,
)

# =============================================================================
# Caminhos do projeto
# =============================================================================

raiz = Path(__file__).resolve().parents[1]

arq_gcc_classificado = raiz / "dados" / "tratados" / "gcc_index_autores_classificado.parquet"
arq_autores_genero = raiz / "dados" / "tratados" / "autores_com_genero.parquet"

pasta_tratados = raiz / "dados" / "tratados"
arq_saida = pasta_tratados / "gcc_index_autores_analitico.parquet"

pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "base_analitica_gcc.txt"
relatorio_json = pasta_relatorios / "base_analitica_gcc.json"


# =============================================================================
# Base analítica do GCC-Index
# =============================================================================

# Esta etapa não recalcula o GCC.
# Ela apenas organiza a base classificada e adiciona variáveis de recorte
# que serão usadas nos notebooks de resultados.
def criar_base_analitica():
    if not arq_gcc_classificado.exists():
        raise FileNotFoundError(
            "Arquivo gcc_index_autores_classificado.parquet não encontrado.\n"
            f"Esperado em: {arq_gcc_classificado}\n"
            "Antes deste script, rode o script 16_classificar_gcc_index.py."
        )

    if not arq_autores_genero.exists():
        raise FileNotFoundError(
            "Arquivo autores_com_genero.parquet não encontrado.\n"
            f"Esperado em: {arq_autores_genero}\n"
            "Antes deste script, rode o script 11_cruzar_nos_com_genero.py."
        )

    pasta_tratados.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    gcc = caminho_duckdb(arq_gcc_classificado)
    autores = caminho_duckdb(arq_autores_genero)
    saida = caminho_duckdb(arq_saida)

    print_titulo("CRIAÇÃO DA BASE ANALÍTICA DO GCC-INDEX")
    print(f"[INFO] GCC classificado: {arq_gcc_classificado}", flush=True)
    print(f"[INFO] Autores com gênero: {arq_autores_genero}", flush=True)
    print(f"[INFO] Saída: {arq_saida}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio_total = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    try:
        total_entrada = consulta_valor(
            con,
            "Total de autores na base classificada",
            f"SELECT COUNT(*) FROM read_parquet('{gcc}')",
        )

        print("[INFO] Criando base analítica...", flush=True)
        inicio = time.time()

        con.execute(
            f"""
            COPY (
                WITH base AS (
                    SELECT
                        g.*,
                        a.ordem_inferencia
                    FROM read_parquet('{gcc}') AS g
                    LEFT JOIN (
                        SELECT
                            id_lattes,
                            ordem_inferencia
                        FROM read_parquet('{autores}')
                    ) AS a
                        ON g.id_lattes = a.id_lattes
                )

                SELECT
                    id_lattes,
                    nome_grafo,
                    label,

                    genero_autor_original,
                    genero_autor_final,

                    CASE
                        WHEN genero_autor_final IN ('F', 'M') THEN genero_autor_final
                        ELSE 'NI'
                    END AS genero_autor_analise,

                    metodo_genero_autor_final,
                    ordem_inferencia,
                    maior_titulacao,

                    total_publications,

                    CASE
                        WHEN total_publications IS NULL THEN 'sem_informacao'
                        WHEN total_publications = 0 THEN '0'
                        WHEN total_publications BETWEEN 1 AND 5 THEN '1_5'
                        WHEN total_publications BETWEEN 6 AND 20 THEN '6_20'
                        WHEN total_publications BETWEEN 21 AND 50 THEN '21_50'
                        WHEN total_publications BETWEEN 51 AND 100 THEN '51_100'
                        ELSE '101_mais'
                    END AS faixa_total_publications,

                    instituicao,
                    uf,

                    CASE
                        WHEN uf IN ('AC', 'AP', 'AM', 'PA', 'RO', 'RR', 'TO') THEN 'Norte'
                        WHEN uf IN ('AL', 'BA', 'CE', 'MA', 'PB', 'PE', 'PI', 'RN', 'SE') THEN 'Nordeste'
                        WHEN uf IN ('DF', 'GO', 'MT', 'MS') THEN 'Centro-Oeste'
                        WHEN uf IN ('ES', 'MG', 'RJ', 'SP') THEN 'Sudeste'
                        WHEN uf IN ('PR', 'RS', 'SC') THEN 'Sul'
                        ELSE 'Sem informação'
                    END AS regiao,

                    cidade,
                    primeira_grande_area,
                    primeira_area,

                    COALESCE(primeira_grande_area, 'SEM_AREA')
                        || ' | '
                        || COALESCE(uf, 'SEM_UF') AS area_uf,

                    COALESCE(primeira_grande_area, 'SEM_AREA')
                        || ' | '
                        || CASE
                            WHEN uf IN ('AC', 'AP', 'AM', 'PA', 'RO', 'RR', 'TO') THEN 'Norte'
                            WHEN uf IN ('AL', 'BA', 'CE', 'MA', 'PB', 'PE', 'PI', 'RN', 'SE') THEN 'Nordeste'
                            WHEN uf IN ('DF', 'GO', 'MT', 'MS') THEN 'Centro-Oeste'
                            WHEN uf IN ('ES', 'MG', 'RJ', 'SP') THEN 'Sudeste'
                            WHEN uf IN ('PR', 'RS', 'SC') THEN 'Sul'
                            ELSE 'Sem informação'
                        END AS area_regiao,

                    total_coautores,

                    CASE
                        WHEN total_coautores = 0 THEN '0'
                        WHEN total_coautores BETWEEN 1 AND 2 THEN '1_2'
                        WHEN total_coautores BETWEEN 3 AND 5 THEN '3_5'
                        WHEN total_coautores BETWEEN 6 AND 10 THEN '6_10'
                        WHEN total_coautores BETWEEN 11 AND 20 THEN '11_20'
                        WHEN total_coautores BETWEEN 21 AND 50 THEN '21_50'
                        ELSE '51_mais'
                    END AS faixa_total_coautores,

                    CASE
                        WHEN total_coautores BETWEEN 1 AND 2 THEN 1
                        ELSE 0
                    END AS autor_com_rede_pequena,

                    n_f,
                    n_m,
                    n_amb,
                    n_ni,
                    n_amb + n_ni AS n_amb_ni,
                    n_coautores_genero_calculavel,

                    gcc_index,
                    gcc_calculavel,
                    classe_sinal_gcc,
                    classe_gcc,
                    limiar_equilibrio,

                    prop_f_coautores,
                    prop_m_coautores,

                    CASE
                        WHEN total_coautores > 0
                        THEN CAST(n_amb + n_ni AS DOUBLE) / CAST(total_coautores AS DOUBLE)
                        ELSE NULL
                    END AS prop_amb_ni_coautores,

                    cobertura_genero_coautores,

                    CASE
                        WHEN cobertura_genero_coautores IS NULL THEN 'sem_cobertura'
                        WHEN cobertura_genero_coautores < 0.80 THEN 'menor_80'
                        WHEN cobertura_genero_coautores < 0.95 THEN '80_95'
                        ELSE '95_100'
                    END AS faixa_cobertura_genero,

                    CASE
                        WHEN cobertura_genero_coautores IS NOT NULL
                             AND cobertura_genero_coautores < 0.80
                        THEN 1
                        ELSE 0
                    END AS autor_com_baixa_cobertura,

                    interpretacao_gcc

                FROM base
            )
            TO '{saida}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )

        print(f"[OK] Base analítica criada ({time.time() - inicio:.1f}s)", flush=True)

        total_saida = consulta_valor(
            con,
            "Total de autores na base analítica",
            f"SELECT COUNT(*) FROM read_parquet('{saida}')",
        )

        dist_regiao = consulta_tabela(
            con,
            "Distribuição por região",
            f"""
            SELECT
                regiao,
                COUNT(*) AS qtd,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_faixa_coautores = consulta_tabela(
            con,
            "Distribuição por faixa de coautores",
            f"""
            SELECT
                faixa_total_coautores,
                COUNT(*) AS qtd,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_faixa_publications = consulta_tabela(
            con,
            "Distribuição por faixa de publicações",
            f"""
            SELECT
                faixa_total_publications,
                COUNT(*) AS qtd,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        resumo_qualidade = consulta_tabela(
            con,
            "Resumo de qualidade analítica",
            f"""
            SELECT
                COUNT(*) AS total_autores,
                SUM(autor_com_rede_pequena) AS autores_rede_pequena,
                SUM(autor_com_baixa_cobertura) AS autores_baixa_cobertura,
                AVG(cobertura_genero_coautores) AS cobertura_media,
                AVG(prop_amb_ni_coautores) AS prop_amb_ni_media
            FROM read_parquet('{saida}')
            """
        )

    finally:
        con.close()
        print("[OK] Conexão DuckDB fechada.", flush=True)

    tempo_total = time.time() - inicio_total
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    resultado = {
        "data_processamento": agora_iso(),
        "arquivo_gcc_classificado": str(arq_gcc_classificado),
        "arquivo_autores_genero": str(arq_autores_genero),
        "arquivo_saida": str(arq_saida),
        "tamanho_saida_gb": gb(tamanho_saida),
        "total_autores_entrada": total_entrada,
        "total_autores_saida": total_saida,
        "dist_regiao": dist_regiao,
        "dist_faixa_coautores": dist_faixa_coautores,
        "dist_faixa_publications": dist_faixa_publications,
        "resumo_qualidade": resumo_qualidade,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    print_titulo("RESUMO DA BASE ANALÍTICA")
    print(f"Autores entrada: {nfmt(total_entrada)}", flush=True)
    print(f"Autores saída:   {nfmt(total_saida)}", flush=True)
    print(f"Tamanho saída:   {gb(tamanho_saida)}", flush=True)
    print(f"Tempo total:     {tempo_total / 60:.1f} min", flush=True)
    print(f"{uso_memoria()}", flush=True)

    return resultado


# =============================================================================
# Relatórios
# =============================================================================

def salvar_relatorio_etapa(resultado):
    resumo = {
        "Data": resultado["data_processamento"],
        "GCC classificado": resultado["arquivo_gcc_classificado"],
        "Autores com gênero": resultado["arquivo_autores_genero"],
        "Saída": resultado["arquivo_saida"],
        "Tamanho saída": resultado["tamanho_saida_gb"],
        "Total autores entrada": resultado["total_autores_entrada"],
        "Total autores saída": resultado["total_autores_saida"],
        "Tempo total segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("DISTRIBUIÇÃO POR REGIÃO", resultado["dist_regiao"]),
        ("DISTRIBUIÇÃO POR FAIXA DE COAUTORES", resultado["dist_faixa_coautores"]),
        ("DISTRIBUIÇÃO POR FAIXA DE PUBLICAÇÕES", resultado["dist_faixa_publications"]),
        ("RESUMO DE QUALIDADE ANALÍTICA", resultado["resumo_qualidade"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DA BASE ANALÍTICA DO GCC-INDEX",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )


def main():
    resultado = criar_base_analitica()
    salvar_relatorio_etapa(resultado)

    print_titulo("FIM DA CRIAÇÃO DA BASE ANALÍTICA")


if __name__ == "__main__":
    main()
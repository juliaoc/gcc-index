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
    consulta_linha,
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
arq_arestas = raiz / "dados" / "intermediarios" / "arestas_brutas.parquet"
arq_autores_genero = raiz / "dados" / "tratados" / "autores_com_genero.parquet"
pasta_tratados = raiz / "dados" / "tratados"
arq_saida = pasta_tratados / "gcc_index_autores.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "calculo_gcc_index.txt"
relatorio_json = pasta_relatorios / "calculo_gcc_index.json"

# =============================================================================
# Cálculo do GCC-Index
# =============================================================================

# O GCC-Index é calculado por autor usando coautores distintos.
# O peso da aresta não entra no cálculo principal, porque o indicador não considera recorrência de coautoria.
def calcular_gcc_index():
    if not arq_arestas.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_arestas}")

    if not arq_autores_genero.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_autores_genero}")

    pasta_tratados.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    arestas = caminho_duckdb(arq_arestas)
    autores = caminho_duckdb(arq_autores_genero)
    saida = caminho_duckdb(arq_saida)

    print_titulo("CÁLCULO DO GCC-INDEX")
    print(f"[INFO] Arestas: {arq_arestas}", flush=True)
    print(f"[INFO] Autores com gênero: {arq_autores_genero}", flush=True)
    print(f"[INFO] Saída: {arq_saida}", flush=True)
    print("[INFO] Observação: o GCC-Index usa coautores distintos, sem ponderar recorrência.", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio_total = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    try:
        total_autores = consulta_valor(
            con,
            "Total de autores",
            f"SELECT COUNT(*) FROM read_parquet('{autores}')",
        )

        total_arestas = consulta_valor(
            con,
            "Total de arestas",
            f"SELECT COUNT(*) FROM read_parquet('{arestas}')",
        )

        print("[INFO] Calculando GCC-Index por autor...", flush=True)
        inicio = time.time()

        # A rede é tratada como não direcionada. Por isso, cada aresta vira duas linhas:
        # source -> target e target -> source.
        # O DISTINCT evita contar o mesmo coautor mais de uma vez.
        con.execute(
            f"""
            COPY (
                WITH coautorias_diretas AS (
                    SELECT DISTINCT
                        source AS id_lattes,
                        target AS id_coautor
                    FROM read_parquet('{arestas}')

                    UNION

                    SELECT DISTINCT
                        target AS id_lattes,
                        source AS id_coautor
                    FROM read_parquet('{arestas}')
                ),

                coautores_com_genero AS (
                    SELECT
                        c.id_lattes,
                        c.id_coautor,
                        COALESCE(g.genero_final, 'NI') AS genero_coautor
                    FROM coautorias_diretas AS c
                    LEFT JOIN read_parquet('{autores}') AS g
                        ON c.id_coautor = g.id_lattes
                ),

                contagens AS (
                    SELECT
                        id_lattes,

                        COUNT(DISTINCT id_coautor) AS total_coautores,

                        COUNT(DISTINCT CASE WHEN genero_coautor = 'F' THEN id_coautor END) AS n_f,
                        COUNT(DISTINCT CASE WHEN genero_coautor = 'M' THEN id_coautor END) AS n_m,
                        COUNT(DISTINCT CASE WHEN genero_coautor = 'Amb' THEN id_coautor END) AS n_amb,
                        COUNT(DISTINCT CASE WHEN genero_coautor = 'NI' THEN id_coautor END) AS n_ni,

                        COUNT(DISTINCT CASE WHEN genero_coautor IN ('F', 'M') THEN id_coautor END) AS n_coautores_genero_calculavel
                    FROM coautores_com_genero
                    GROUP BY id_lattes
                )

                SELECT
                    a.id_lattes,
                    a.nome_grafo,
                    a.label,
                    a.genero_original AS genero_autor_original,
                    a.genero_final AS genero_autor_final,
                    a.metodo_genero_final AS metodo_genero_autor_final,
                    a.maior_titulacao,
                    a.total_publications,
                    a.instituicao,
                    a.uf,
                    a.cidade,
                    a.primeira_grande_area,
                    a.primeira_area,

                    COALESCE(c.total_coautores, 0) AS total_coautores,
                    COALESCE(c.n_f, 0) AS n_f,
                    COALESCE(c.n_m, 0) AS n_m,
                    COALESCE(c.n_amb, 0) AS n_amb,
                    COALESCE(c.n_ni, 0) AS n_ni,
                    COALESCE(c.n_coautores_genero_calculavel, 0) AS n_coautores_genero_calculavel,

                    CASE
                        WHEN COALESCE(c.n_f, 0) + COALESCE(c.n_m, 0) > 0
                        THEN
                            (
                                CAST(COALESCE(c.n_f, 0) AS DOUBLE)
                                - CAST(COALESCE(c.n_m, 0) AS DOUBLE)
                            )
                            /
                            (
                                CAST(COALESCE(c.n_f, 0) AS DOUBLE)
                                + CAST(COALESCE(c.n_m, 0) AS DOUBLE)
                            )
                        ELSE NULL
                    END AS gcc_index,

                    CASE
                        WHEN COALESCE(c.total_coautores, 0) > 0
                        THEN
                            CAST(COALESCE(c.n_coautores_genero_calculavel, 0) AS DOUBLE)
                            / CAST(c.total_coautores AS DOUBLE)
                        ELSE NULL
                    END AS cobertura_genero_coautores,

                    CASE
                        WHEN COALESCE(c.n_f, 0) + COALESCE(c.n_m, 0) > 0
                        THEN 1
                        ELSE 0
                    END AS gcc_calculavel

                FROM read_parquet('{autores}') AS a
                LEFT JOIN contagens AS c
                    ON a.id_lattes = c.id_lattes
            )
            TO '{saida}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )

        print(f"[OK] GCC-Index calculado ({time.time() - inicio:.1f}s)", flush=True)

        total_saida = consulta_valor(
            con,
            "Total de autores na saída GCC",
            f"SELECT COUNT(*) FROM read_parquet('{saida}')",
        )

        autores_gcc_calculavel = consulta_valor(
            con,
            "Autores com GCC calculável",
            f"SELECT COUNT(*) FROM read_parquet('{saida}') WHERE gcc_calculavel = 1",
        )

        autores_gcc_nao_calculavel = consulta_valor(
            con,
            "Autores com GCC não calculável",
            f"SELECT COUNT(*) FROM read_parquet('{saida}') WHERE gcc_calculavel = 0",
        )

        resumo_gcc = consulta_linha(
            con,
            "Resumo estatístico do GCC-Index",
            f"""
            SELECT
                COUNT(*) AS autores_calculaveis,
                MIN(gcc_index) AS gcc_min,
                quantile_cont(gcc_index, 0.25) AS gcc_q1,
                quantile_cont(gcc_index, 0.50) AS gcc_mediana,
                AVG(gcc_index) AS gcc_media,
                quantile_cont(gcc_index, 0.75) AS gcc_q3,
                MAX(gcc_index) AS gcc_max
            FROM read_parquet('{saida}')
            WHERE gcc_calculavel = 1
            """,
        )

        resumo_cobertura = consulta_linha(
            con,
            "Resumo estatístico da cobertura de gênero dos coautores",
            f"""
            SELECT
                COUNT(*) AS autores_com_cobertura,
                MIN(cobertura_genero_coautores) AS cobertura_min,
                quantile_cont(cobertura_genero_coautores, 0.25) AS cobertura_q1,
                quantile_cont(cobertura_genero_coautores, 0.50) AS cobertura_mediana,
                AVG(cobertura_genero_coautores) AS cobertura_media,
                quantile_cont(cobertura_genero_coautores, 0.75) AS cobertura_q3,
                MAX(cobertura_genero_coautores) AS cobertura_max
            FROM read_parquet('{saida}')
            WHERE cobertura_genero_coautores IS NOT NULL
            """,
        )

        distribuicao_classes = consulta_tabela(
            con,
            "Distribuição simples por sinal do GCC-Index",
            f"""
            SELECT
                CASE
                    WHEN gcc_calculavel = 0 THEN 'nao_calculavel'
                    WHEN gcc_index > 0 THEN 'positivo_predominio_F'
                    WHEN gcc_index < 0 THEN 'negativo_predominio_M'
                    ELSE 'equilibrado_zero'
                END AS classe_gcc,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        distribuicao_epsilon_01 = consulta_tabela(
            con,
            "Distribuição por faixa com epsilon = 0.10",
            f"""
            SELECT
                CASE
                    WHEN gcc_calculavel = 0 THEN 'nao_calculavel'
                    WHEN gcc_index > 0.10 THEN 'predominio_F'
                    WHEN gcc_index < -0.10 THEN 'predominio_M'
                    ELSE 'aprox_equilibrado'
                END AS classe_gcc_epsilon_010,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        resumo_por_area = consulta_tabela(
            con,
            "Resumo do GCC por grande área",
            f"""
            SELECT
                COALESCE(primeira_grande_area, '') AS primeira_grande_area,
                COUNT(*) AS total_autores,
                SUM(gcc_calculavel) AS autores_gcc_calculavel,
                AVG(gcc_index) FILTER (WHERE gcc_calculavel = 1) AS gcc_media,
                quantile_cont(gcc_index, 0.50) FILTER (WHERE gcc_calculavel = 1) AS gcc_mediana,
                AVG(cobertura_genero_coautores) AS cobertura_media
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY total_autores DESC
            """,
        )

        top_10_mais_f = consulta_tabela(
            con,
            "Top 10 GCC mais positivo com pelo menos 10 coautores calculáveis",
            f"""
            SELECT
                id_lattes,
                nome_grafo,
                uf,
                primeira_grande_area,
                primeira_area,
                total_coautores,
                n_f,
                n_m,
                n_amb,
                n_ni,
                gcc_index,
                cobertura_genero_coautores
            FROM read_parquet('{saida}')
            WHERE gcc_calculavel = 1
              AND n_coautores_genero_calculavel >= 10
            ORDER BY gcc_index DESC, n_coautores_genero_calculavel DESC
            LIMIT 10
            """,
        )

        top_10_mais_m = consulta_tabela(
            con,
            "Top 10 GCC mais negativo com pelo menos 10 coautores calculáveis",
            f"""
            SELECT
                id_lattes,
                nome_grafo,
                uf,
                primeira_grande_area,
                primeira_area,
                total_coautores,
                n_f,
                n_m,
                n_amb,
                n_ni,
                gcc_index,
                cobertura_genero_coautores
            FROM read_parquet('{saida}')
            WHERE gcc_calculavel = 1
              AND n_coautores_genero_calculavel >= 10
            ORDER BY gcc_index ASC, n_coautores_genero_calculavel DESC
            LIMIT 10
            """,
        )

    finally:
        con.close()
        print("[OK] Conexão DuckDB fechada.", flush=True)

    tempo_total = time.time() - inicio_total
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    resultado = {
        "data_processamento": agora_iso(),
        "arquivo_arestas": str(arq_arestas),
        "arquivo_autores_com_genero": str(arq_autores_genero),
        "arquivo_saida": str(arq_saida),
        "tamanho_saida_gb": gb(tamanho_saida),
        "total_autores_entrada": total_autores,
        "total_arestas_entrada": total_arestas,
        "total_autores_saida": total_saida,
        "autores_gcc_calculavel": autores_gcc_calculavel,
        "autores_gcc_nao_calculavel": autores_gcc_nao_calculavel,
        "proporcao_gcc_calculavel": autores_gcc_calculavel / total_saida if total_saida else 0,
        "resumo_gcc": resumo_gcc,
        "resumo_cobertura": resumo_cobertura,
        "distribuicao_classes": distribuicao_classes,
        "distribuicao_epsilon_01": distribuicao_epsilon_01,
        "resumo_por_area": resumo_por_area,
        "top_10_mais_f": top_10_mais_f,
        "top_10_mais_m": top_10_mais_m,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    return resultado

# =============================================================================
# Relatórios
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    arquivos = {
        "Arestas": resultado["arquivo_arestas"],
        "Autores com gênero": resultado["arquivo_autores_com_genero"],
        "Saída": resultado["arquivo_saida"],
        "Tamanho saída": resultado["tamanho_saida_gb"],
    }

    resumo = {
        "total_autores_entrada": resultado["total_autores_entrada"],
        "total_arestas_entrada": resultado["total_arestas_entrada"],
        "total_autores_saida": resultado["total_autores_saida"],
        "autores_gcc_calculavel": resultado["autores_gcc_calculavel"],
        "autores_gcc_nao_calculavel": resultado["autores_gcc_nao_calculavel"],
        "proporcao_gcc_calculavel": resultado["proporcao_gcc_calculavel"],
        "tempo_total_segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("ARQUIVOS", arquivos),
        ("RESUMO GCC", resultado["resumo_gcc"]),
        ("RESUMO COBERTURA", resultado["resumo_cobertura"]),
        ("DISTRIBUIÇÃO POR SINAL", resultado["distribuicao_classes"]),
        ("DISTRIBUIÇÃO EPSILON 0.10", resultado["distribuicao_epsilon_01"]),
        ("RESUMO POR GRANDE ÁREA", resultado["resumo_por_area"]),
        ("TOP 10 GCC MAIS POSITIVO", resultado["top_10_mais_f"]),
        ("TOP 10 GCC MAIS NEGATIVO", resultado["top_10_mais_m"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE CÁLCULO DO GCC-INDEX",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )

def main():
    resultado = calcular_gcc_index()
    salvar_relatorio_etapa(resultado)
    print_titulo("RESUMO DO CÁLCULO GCC-INDEX")
    print(f"Autores saída: {nfmt(resultado['total_autores_saida'])}", flush=True)
    print(f"Autores GCC calculável: {nfmt(resultado['autores_gcc_calculavel'])}", flush=True)
    print(f"Autores GCC não calculável: {nfmt(resultado['autores_gcc_nao_calculavel'])}", flush=True)
    print(f"Proporção calculável: {resultado['proporcao_gcc_calculavel']:.4%}", flush=True)
    print(f"GCC mediana: {resultado['resumo_gcc'].get('gcc_mediana')}", flush=True)
    print(f"GCC média: {resultado['resumo_gcc'].get('gcc_media')}", flush=True)
    print(f"Cobertura mediana: {resultado['resumo_cobertura'].get('cobertura_mediana')}", flush=True)
    print(f"Cobertura média: {resultado['resumo_cobertura'].get('cobertura_media')}", flush=True)
    print(f"Tempo total: {resultado['tempo_total_segundos'] / 60:.1f} min", flush=True)
    print_titulo("FIM DO CÁLCULO GCC-INDEX")

if __name__ == "__main__":
    main()

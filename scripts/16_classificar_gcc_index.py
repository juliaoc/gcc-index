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
arq_entrada = raiz / "dados" / "tratados" / "gcc_index_autores.parquet"
arq_saida = raiz / "dados" / "tratados" / "gcc_index_autores_classificado.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "classificacao_gcc_index.txt"
relatorio_json = pasta_relatorios / "classificacao_gcc_index.json"

# =============================================================================
# Parâmetro metodológico
# =============================================================================

# Limiar definido no notebook 15_definir_limiar_equilibrio_gcc.ipynb.
# Com epsilon = 0.10, a faixa de equilíbrio aproximado vai de -0.10 a 0.10.
# Em proporção F/M, isso equivale aproximadamente ao intervalo entre 45% F / 55% M
# e 55% F / 45% M.
limiar_equilibrio = 0.10

# =============================================================================
# Classificação do GCC-Index
# =============================================================================

# Esta etapa transforma o valor numérico do GCC em uma classe interpretável.
# O cálculo do GCC continua sendo feito no script 12; aqui apenas aplico o limiar
# escolhido e salvo uma base classificada para os notebooks de resultados.
def classificar_gcc_index():
    if not arq_entrada.exists():
        raise FileNotFoundError(
            "Arquivo gcc_index_autores.parquet não encontrado.\n"
            f"Esperado em: {arq_entrada}\n"
            "Antes deste script, rode o script 12_calcular_gcc_index.py."
        )

    arq_saida.parent.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    entrada = caminho_duckdb(arq_entrada)
    saida = caminho_duckdb(arq_saida)

    print_titulo("CLASSIFICAÇÃO DO GCC-INDEX")
    print(f"[INFO] Entrada: {arq_entrada}", flush=True)
    print(f"[INFO] Saída: {arq_saida}", flush=True)
    print(f"[INFO] Limiar de equilíbrio: {limiar_equilibrio:.2f}", flush=True)
    print("[INFO] Faixa de equilíbrio aproximado: -0.10 a 0.10", flush=True)
    print("[INFO] Equivalência aproximada: 45% F / 55% M a 55% F / 45% M", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio_total = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    try:
        total_entrada = consulta_valor(
            con,
            "Total de autores na entrada",
            f"SELECT COUNT(*) FROM read_parquet('{entrada}')",
        )

        print("[INFO] Criando base classificada...", flush=True)
        inicio = time.time()

        # A proporção F/M é calculada apenas sobre coautores com gênero F ou M,
        # que são os mesmos usados no denominador do GCC.
        con.execute(
            f"""
            COPY (
                SELECT
                    *,

                    {limiar_equilibrio} AS limiar_equilibrio,

                    CASE
                        WHEN gcc_calculavel = 0 OR gcc_index IS NULL THEN 'nao_calculavel'
                        WHEN gcc_index > 0 THEN 'positivo_predominio_F'
                        WHEN gcc_index < 0 THEN 'negativo_predominio_M'
                        ELSE 'equilibrado_zero'
                    END AS classe_sinal_gcc,

                    CASE
                        WHEN gcc_calculavel = 0 OR gcc_index IS NULL THEN 'nao_calculavel'
                        WHEN gcc_index > {limiar_equilibrio} THEN 'predominio_F'
                        WHEN gcc_index < -{limiar_equilibrio} THEN 'predominio_M'
                        ELSE 'equilibrio_aproximado'
                    END AS classe_gcc,

                    CASE
                        WHEN n_f + n_m > 0
                        THEN CAST(n_f AS DOUBLE) / CAST(n_f + n_m AS DOUBLE)
                        ELSE NULL
                    END AS prop_f_coautores,

                    CASE
                        WHEN n_f + n_m > 0
                        THEN CAST(n_m AS DOUBLE) / CAST(n_f + n_m AS DOUBLE)
                        ELSE NULL
                    END AS prop_m_coautores,

                    CASE
                        WHEN gcc_calculavel = 0 OR gcc_index IS NULL
                            THEN 'GCC não calculável'
                        WHEN gcc_index > {limiar_equilibrio}
                            THEN 'predomínio de coautorias F'
                        WHEN gcc_index < -{limiar_equilibrio}
                            THEN 'predomínio de coautorias M'
                        ELSE 'equilíbrio aproximado'
                    END AS interpretacao_gcc

                FROM read_parquet('{entrada}')
            )
            TO '{saida}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )

        print(f"[OK] Base classificada criada ({time.time() - inicio:.1f}s)", flush=True)

        total_saida = consulta_valor(
            con,
            "Total de autores na saída classificada",
            f"SELECT COUNT(*) FROM read_parquet('{saida}')",
        )

        autores_calculaveis = consulta_valor(
            con,
            "Autores com GCC calculável",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE gcc_calculavel = 1
            """,
        )

        autores_nao_calculaveis = consulta_valor(
            con,
            "Autores com GCC não calculável",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE gcc_calculavel = 0
            """,
        )

        dist_classe_gcc = consulta_tabela(
            con,
            "Distribuição da classe final do GCC",
            f"""
            SELECT
                classe_gcc,
                COUNT(*) AS qtd,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_sinal_gcc = consulta_tabela(
            con,
            "Distribuição por sinal do GCC",
            f"""
            SELECT
                classe_sinal_gcc,
                COUNT(*) AS qtd,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () AS percentual
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_genero_autor_classe = consulta_tabela(
            con,
            "Classe GCC por gênero final do autor",
            f"""
            SELECT
                COALESCE(genero_autor_final, 'NI') AS genero_autor_final,
                classe_gcc,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1, 2
            ORDER BY genero_autor_final, qtd DESC
            """,
        )

        dist_area_classe = consulta_tabela(
            con,
            "Classe GCC por grande área",
            f"""
            SELECT
                COALESCE(primeira_grande_area, '') AS primeira_grande_area,
                classe_gcc,
                COUNT(*) AS qtd,
                COUNT(*) * 100.0
                    / SUM(COUNT(*)) OVER (PARTITION BY COALESCE(primeira_grande_area, '')) AS percentual_area
            FROM read_parquet('{saida}')
            GROUP BY 1, 2
            ORDER BY primeira_grande_area, qtd DESC
            """,
        )

        resumo_por_classe = consulta_tabela(
            con,
            "Resumo numérico por classe GCC",
            f"""
            SELECT
                classe_gcc,
                COUNT(*) AS total_autores,
                AVG(gcc_index) AS gcc_medio,
                quantile_cont(gcc_index, 0.50) AS gcc_mediana,
                AVG(total_coautores) AS media_total_coautores,
                AVG(n_coautores_genero_calculavel) AS media_coautores_calculaveis,
                AVG(cobertura_genero_coautores) AS cobertura_media
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY total_autores DESC
            """,
        )

        resumo_prop_fm = consulta_tabela(
            con,
            "Resumo das proporções F/M dos coautores",
            f"""
            SELECT
                COUNT(*) AS autores_com_prop,
                MIN(prop_f_coautores) AS prop_f_min,
                quantile_cont(prop_f_coautores, 0.25) AS prop_f_q1,
                quantile_cont(prop_f_coautores, 0.50) AS prop_f_mediana,
                AVG(prop_f_coautores) AS prop_f_media,
                quantile_cont(prop_f_coautores, 0.75) AS prop_f_q3,
                MAX(prop_f_coautores) AS prop_f_max,
                MIN(prop_m_coautores) AS prop_m_min,
                quantile_cont(prop_m_coautores, 0.50) AS prop_m_mediana,
                AVG(prop_m_coautores) AS prop_m_media,
                MAX(prop_m_coautores) AS prop_m_max
            FROM read_parquet('{saida}')
            WHERE gcc_calculavel = 1
            """,
        )

    finally:
        con.close()
        print("[OK] Conexão DuckDB fechada.", flush=True)

    tempo_total = time.time() - inicio_total
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    resultado = {
        "data_processamento": agora_iso(),
        "arquivo_entrada": str(arq_entrada),
        "arquivo_saida": str(arq_saida),
        "tamanho_saida_gb": gb(tamanho_saida),
        "limiar_equilibrio": limiar_equilibrio,
        "faixa_gcc_equilibrio": f"-{limiar_equilibrio:.2f} a {limiar_equilibrio:.2f}",
        "faixa_equivalente_f_m": "45% F / 55% M a 55% F / 45% M",
        "total_autores_entrada": total_entrada,
        "total_autores_saida": total_saida,
        "autores_gcc_calculavel": autores_calculaveis,
        "autores_gcc_nao_calculavel": autores_nao_calculaveis,
        "proporcao_gcc_calculavel": autores_calculaveis / total_saida if total_saida else 0,
        "dist_classe_gcc": dist_classe_gcc,
        "dist_sinal_gcc": dist_sinal_gcc,
        "dist_genero_autor_classe": dist_genero_autor_classe,
        "dist_area_classe": dist_area_classe,
        "resumo_por_classe": resumo_por_classe,
        "resumo_prop_fm": resumo_prop_fm,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    print_titulo("RESUMO DA CLASSIFICAÇÃO")
    print(f"Autores entrada:        {nfmt(total_entrada)}", flush=True)
    print(f"Autores saída:          {nfmt(total_saida)}", flush=True)
    print(f"GCC calculável:         {nfmt(autores_calculaveis)}", flush=True)
    print(f"GCC não calculável:     {nfmt(autores_nao_calculaveis)}", flush=True)
    print(f"Proporção calculável:   {resultado['proporcao_gcc_calculavel']:.4%}", flush=True)
    print(f"Limiar de equilíbrio:   {limiar_equilibrio:.2f}", flush=True)
    print(f"Tamanho da saída:       {gb(tamanho_saida)}", flush=True)
    print(f"Tempo total:            {tempo_total / 60:.1f} min", flush=True)
    print(f"{uso_memoria()}", flush=True)

    print("\nDistribuição da classe GCC:", flush=True)
    for linha in dist_classe_gcc:
        print(
            f"- {linha['classe_gcc']}: {nfmt(linha['qtd'])} "
            f"({linha['percentual']:.2f}%)",
            flush=True,
        )

    return resultado

# =============================================================================
# Relatórios
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    resumo = {
        "Data": resultado["data_processamento"],
        "Entrada": resultado["arquivo_entrada"],
        "Saída": resultado["arquivo_saida"],
        "Tamanho saída": resultado["tamanho_saida_gb"],
        "Limiar equilíbrio": resultado["limiar_equilibrio"],
        "Faixa GCC equilíbrio": resultado["faixa_gcc_equilibrio"],
        "Faixa equivalente F/M": resultado["faixa_equivalente_f_m"],
        "Total autores entrada": resultado["total_autores_entrada"],
        "Total autores saída": resultado["total_autores_saida"],
        "Autores GCC calculável": resultado["autores_gcc_calculavel"],
        "Autores GCC não calculável": resultado["autores_gcc_nao_calculavel"],
        "Proporção GCC calculável": resultado["proporcao_gcc_calculavel"],
        "Tempo total segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("DISTRIBUIÇÃO CLASSE GCC", resultado["dist_classe_gcc"]),
        ("DISTRIBUIÇÃO POR SINAL GCC", resultado["dist_sinal_gcc"]),
        ("CLASSE GCC POR GÊNERO DO AUTOR", resultado["dist_genero_autor_classe"]),
        ("CLASSE GCC POR GRANDE ÁREA", resultado["dist_area_classe"]),
        ("RESUMO NUMÉRICO POR CLASSE", resultado["resumo_por_classe"]),
        ("RESUMO PROPORÇÕES F/M", resultado["resumo_prop_fm"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE CLASSIFICAÇÃO DO GCC-INDEX",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )

def main():
    resultado = classificar_gcc_index()
    salvar_relatorio_etapa(resultado)

    print_titulo("FIM DA CLASSIFICAÇÃO DO GCC-INDEX")

if __name__ == "__main__":
    main()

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
arq_nos = raiz / "dados" / "intermediarios" / "nos_brutos.parquet"
arq_genero_final = raiz / "dados" / "intermediarios" / "base_genero_final.parquet"
pasta_tratados = raiz / "dados" / "tratados"
arq_saida = pasta_tratados / "autores_com_genero.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "cruzamento_nos_com_genero.txt"
relatorio_json = pasta_relatorios / "cruzamento_nos_com_genero.json"

# =============================================================================
# Cruzamento dos nós com a base de gênero
# =============================================================================

# Esta etapa adiciona a classificação de gênero aos autores do grafo.
# O LEFT JOIN mantém todos os nós do grafo, mesmo quando algum autor não aparece na base de gênero.
def criar_autores_com_genero():
    if not arq_nos.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_nos}")

    if not arq_genero_final.exists():
        raise FileNotFoundError(
            "Arquivo base_genero_final.parquet não encontrado.\n"
            f"Esperado em: {arq_genero_final}\n"
            "Antes deste script, rode o script 07_consolidar_base_genero_final.py."
        )

    pasta_tratados.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    nos = caminho_duckdb(arq_nos)
    genero = caminho_duckdb(arq_genero_final)
    saida = caminho_duckdb(arq_saida)

    print_titulo("CRUZAMENTO DOS NÓS DO GRAFO COM A BASE DE GÊNERO FINAL")
    print(f"[INFO] Nós: {arq_nos}", flush=True)
    print(f"[INFO] Gênero final: {arq_genero_final}", flush=True)
    print(f"[INFO] Saída: {arq_saida}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio_total = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    try:
        total_nos = consulta_valor(
            con,
            "Total de nós no grafo",
            f"SELECT COUNT(*) FROM read_parquet('{nos}')",
        )

        total_genero = consulta_valor(
            con,
            "Total de registros na base de gênero final",
            f"SELECT COUNT(*) FROM read_parquet('{genero}')",
        )

        total_genero_ids_unicos = consulta_valor(
            con,
            "IDs únicos na base de gênero final",
            f"SELECT COUNT(DISTINCT id_lattes) FROM read_parquet('{genero}')",
        )

        print("[INFO] Criando autores_com_genero.parquet...", flush=True)
        inicio = time.time()

        # Mantém todos os autores do grafo e adiciona as informações de gênero quando houver match por id_lattes.
        con.execute(
            f"""
            COPY (
                SELECT
                    n.id_lattes,
                    n.label,
                    n.nome_grafo,

                    g.nome_base_genero,
                    g.primeiro_nome,

                    g.genero_original,
                    g.genero_raw,
                    g.genero_final,
                    g.metodo_genero_final,

                    g.ordem_inferencia,
                    g.maior_titulacao,

                    n.total_publications,
                    n.atualizacao_cv,
                    n.nascimento,
                    n.nacionalidade,
                    n.nome_em_citacoes,

                    n.instituicao,
                    n.orgao,
                    n.unidade,
                    n.pais,
                    n.uf,
                    n.cidade,
                    n.primeira_grande_area,
                    n.primeira_area,

                    CASE
                        WHEN g.id_lattes IS NULL THEN 0
                        ELSE 1
                    END AS encontrou_genero,

                    CASE
                        WHEN g.genero_final IN ('F', 'M') THEN 1
                        ELSE 0
                    END AS genero_calculavel_gcc,

                    CASE
                        WHEN g.genero_final = 'Amb' THEN 1
                        ELSE 0
                    END AS genero_ambiguo,

                    CASE
                        WHEN g.genero_final IS NULL OR g.genero_final = 'NI' THEN 1
                        ELSE 0
                    END AS genero_nao_identificado

                FROM read_parquet('{nos}') AS n
                LEFT JOIN read_parquet('{genero}') AS g
                    ON n.id_lattes = g.id_lattes
            )
            TO '{saida}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )

        print(f"[OK] autores_com_genero.parquet criado ({time.time() - inicio:.1f}s)", flush=True)

        total_autores = consulta_valor(
            con,
            "Total de autores na base tratada",
            f"SELECT COUNT(*) FROM read_parquet('{saida}')",
        )

        ids_autores_unicos = consulta_valor(
            con,
            "IDs únicos na base tratada",
            f"SELECT COUNT(DISTINCT id_lattes) FROM read_parquet('{saida}')",
        )

        autores_com_match_genero = consulta_valor(
            con,
            "Autores com correspondência na base de gênero",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE encontrou_genero = 1
            """,
        )

        autores_sem_match_genero = consulta_valor(
            con,
            "Autores sem correspondência na base de gênero",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE encontrou_genero = 0
            """,
        )

        autores_calculaveis_gcc = consulta_valor(
            con,
            "Autores com gênero final F/M",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE genero_final IN ('F', 'M')
            """,
        )

        autores_amb = consulta_valor(
            con,
            "Autores com gênero final Amb",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE genero_final = 'Amb'
            """,
        )

        autores_ni = consulta_valor(
            con,
            "Autores com gênero final NI ou sem gênero",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{saida}')
            WHERE genero_final IS NULL OR genero_final = 'NI'
            """,
        )

        dist_genero_original = consulta_tabela(
            con,
            "Distribuição genero_original nos autores do grafo",
            f"""
            SELECT
                COALESCE(genero_original, 'SEM_MATCH') AS categoria,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_genero_final = consulta_tabela(
            con,
            "Distribuição genero_final nos autores do grafo",
            f"""
            SELECT
                COALESCE(genero_final, 'SEM_MATCH') AS categoria,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_metodo_final = consulta_tabela(
            con,
            "Distribuição metodo_genero_final nos autores do grafo",
            f"""
            SELECT
                COALESCE(metodo_genero_final, 'SEM_MATCH') AS categoria,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1
            ORDER BY qtd DESC
            """,
        )

        dist_area_genero = consulta_tabela(
            con,
            "Distribuição de gênero final por grande área",
            f"""
            SELECT
                COALESCE(primeira_grande_area, '') AS primeira_grande_area,
                COALESCE(genero_final, 'SEM_MATCH') AS genero_final,
                COUNT(*) AS qtd
            FROM read_parquet('{saida}')
            GROUP BY 1, 2
            ORDER BY primeira_grande_area, genero_final
            """,
        )

        exemplos_sem_match = consulta_tabela(
            con,
            "Exemplos de autores sem match de gênero",
            f"""
            SELECT
                id_lattes,
                nome_grafo,
                uf,
                primeira_grande_area,
                primeira_area
            FROM read_parquet('{saida}')
            WHERE encontrou_genero = 0
            LIMIT 20
            """,
        )

    finally:
        con.close()
        print("[OK] Conexão DuckDB fechada.", flush=True)

    tempo_total = time.time() - inicio_total
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    cobertura_match = autores_com_match_genero / total_autores if total_autores else 0
    cobertura_fm = autores_calculaveis_gcc / total_autores if total_autores else 0

    resultado = {
        "data_processamento": agora_iso(),
        "arquivo_nos": str(arq_nos),
        "arquivo_genero_final": str(arq_genero_final),
        "arquivo_saida": str(arq_saida),
        "tamanho_saida_gb": gb(tamanho_saida),
        "total_nos_grafo": total_nos,
        "total_registros_genero_final": total_genero,
        "total_ids_unicos_genero_final": total_genero_ids_unicos,
        "total_autores_saida": total_autores,
        "ids_autores_unicos_saida": ids_autores_unicos,
        "autores_com_match_genero": autores_com_match_genero,
        "autores_sem_match_genero": autores_sem_match_genero,
        "autores_calculaveis_gcc_fm": autores_calculaveis_gcc,
        "autores_genero_amb": autores_amb,
        "autores_genero_ni_ou_sem_genero": autores_ni,
        "cobertura_match_genero": cobertura_match,
        "cobertura_fm_para_gcc": cobertura_fm,
        "dist_genero_original": dist_genero_original,
        "dist_genero_final": dist_genero_final,
        "dist_metodo_final": dist_metodo_final,
        "dist_area_genero": dist_area_genero,
        "exemplos_sem_match": exemplos_sem_match,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    return resultado


# =============================================================================
# Relatórios
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    arquivos = {
        "Nós": resultado["arquivo_nos"],
        "Gênero final": resultado["arquivo_genero_final"],
        "Saída": resultado["arquivo_saida"],
        "Tamanho saída": resultado["tamanho_saida_gb"],
    }

    resumo = {
        "total_nos_grafo": resultado["total_nos_grafo"],
        "total_registros_genero_final": resultado["total_registros_genero_final"],
        "total_ids_unicos_genero_final": resultado["total_ids_unicos_genero_final"],
        "total_autores_saida": resultado["total_autores_saida"],
        "ids_autores_unicos_saida": resultado["ids_autores_unicos_saida"],
        "autores_com_match_genero": resultado["autores_com_match_genero"],
        "autores_sem_match_genero": resultado["autores_sem_match_genero"],
        "autores_calculaveis_gcc_fm": resultado["autores_calculaveis_gcc_fm"],
        "autores_genero_amb": resultado["autores_genero_amb"],
        "autores_genero_ni_ou_sem_genero": resultado["autores_genero_ni_ou_sem_genero"],
        "cobertura_match_genero": f"{resultado['cobertura_match_genero']:.6f}",
        "cobertura_fm_para_gcc": f"{resultado['cobertura_fm_para_gcc']:.6f}",
        "tempo_total_segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("ARQUIVOS", arquivos),
        ("DISTRIBUIÇÃO GÊNERO ORIGINAL", resultado["dist_genero_original"]),
        ("DISTRIBUIÇÃO GÊNERO FINAL", resultado["dist_genero_final"]),
        ("DISTRIBUIÇÃO MÉTODO GÊNERO FINAL", resultado["dist_metodo_final"]),
        ("DISTRIBUIÇÃO ÁREA E GÊNERO", resultado["dist_area_genero"]),
        ("EXEMPLOS SEM MATCH", resultado["exemplos_sem_match"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE CRUZAMENTO DOS NÓS COM GÊNERO",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )

def main():
    resultado = criar_autores_com_genero()
    salvar_relatorio_etapa(resultado)

    print_titulo("RESUMO DO CRUZAMENTO")
    print(f"Autores no grafo: {nfmt(resultado['total_nos_grafo'])}", flush=True)
    print(f"Autores na saída: {nfmt(resultado['total_autores_saida'])}", flush=True)
    print(f"Autores com match de gênero: {nfmt(resultado['autores_com_match_genero'])}", flush=True)
    print(f"Autores sem match de gênero: {nfmt(resultado['autores_sem_match_genero'])}", flush=True)
    print(f"Autores F/M para GCC: {nfmt(resultado['autores_calculaveis_gcc_fm'])}", flush=True)
    print(f"Autores Amb: {nfmt(resultado['autores_genero_amb'])}", flush=True)
    print(f"Autores NI ou sem gênero: {nfmt(resultado['autores_genero_ni_ou_sem_genero'])}", flush=True)
    print(f"Cobertura match gênero: {resultado['cobertura_match_genero']:.4%}", flush=True)
    print(f"Cobertura F/M para GCC: {resultado['cobertura_fm_para_gcc']:.4%}", flush=True)
    print(f"Tempo total: {resultado['tempo_total_segundos'] / 60:.1f} min", flush=True)

    print_titulo("FIM DO CRUZAMENTO DOS NÓS COM GÊNERO")

if __name__ == "__main__":
    main()

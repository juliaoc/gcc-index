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
    salvar_relatorios,
    print_titulo,
    print_linha,
)

# =============================================================================
# Caminhos do projeto
# =============================================================================

raiz = Path(__file__).resolve().parents[1]
arq_nos = raiz / "dados" / "intermediarios" / "nos_brutos.parquet"
arq_arestas = raiz / "dados" / "intermediarios" / "arestas_brutas.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "validacao_extracao_gexf.txt"
relatorio_json = pasta_relatorios / "validacao_extracao_gexf.json"

# =============================================================================
# Validação da extração
# =============================================================================

# Esta etapa valida se os Parquets extraídos do GEXF parecem consistentes:
# - compara quantidade de nós e arestas;
# - verifica IDs nulos, duplicados e self-loops;
# - checa se source/target existem na base de nós;
# - calcula resumos de peso e grau.
def validar_extracao():
    if not arq_nos.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_nos}")

    if not arq_arestas.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_arestas}")

    pasta_relatorios.mkdir(parents=True, exist_ok=True)

    nos = caminho_duckdb(arq_nos)
    arestas = caminho_duckdb(arq_arestas)

    print_titulo("VALIDAÇÃO DA EXTRAÇÃO DO GEXF")
    print(f"[INFO] Nós: {arq_nos}", flush=True)
    print(f"[INFO] Arestas: {arq_arestas}", flush=True)
    print(f"[INFO] Tamanho nós: {gb(arq_nos.stat().st_size)}", flush=True)
    print(f"[INFO] Tamanho arestas: {gb(arq_arestas.stat().st_size)}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio_total = time.time()

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    try:
        total_nos = consulta_valor(con, "Total de nós", f"SELECT COUNT(*) FROM read_parquet('{nos}')")
        total_arestas = consulta_valor(con, "Total de arestas", f"SELECT COUNT(*) FROM read_parquet('{arestas}')")
        ids_nos_unicos = consulta_valor(con, "IDs de nós únicos", f"SELECT COUNT(DISTINCT id_lattes) FROM read_parquet('{nos}')")

        ids_nos_nulos = consulta_valor(
            con,
            "IDs de nós nulos/vazios",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{nos}')
            WHERE id_lattes IS NULL OR id_lattes = ''
            """,
        )

        ids_nos_duplicados = consulta_valor(
            con,
            "IDs de nós duplicados",
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT id_lattes
                FROM read_parquet('{nos}')
                GROUP BY id_lattes
                HAVING COUNT(*) > 1
            )
            """,
        )

        source_nulos = consulta_valor(
            con,
            "Sources nulos/vazios",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{arestas}')
            WHERE source IS NULL OR source = ''
            """,
        )

        target_nulos = consulta_valor(
            con,
            "Targets nulos/vazios",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{arestas}')
            WHERE target IS NULL OR target = ''
            """,
        )

        sources_unicos = consulta_valor(con, "Sources únicos", f"SELECT COUNT(DISTINCT source) FROM read_parquet('{arestas}')")
        targets_unicos = consulta_valor(con, "Targets únicos", f"SELECT COUNT(DISTINCT target) FROM read_parquet('{arestas}')")

        vertices_com_aresta = consulta_valor(
            con,
            "Vértices distintos presentes em source/target",
            f"""
            SELECT COUNT(DISTINCT id_lattes)
            FROM (
                SELECT source AS id_lattes FROM read_parquet('{arestas}')
                UNION ALL
                SELECT target AS id_lattes FROM read_parquet('{arestas}')
            )
            """,
        )

        sources_sem_no = consulta_valor(
            con,
            "Arestas com source sem nó correspondente",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{arestas}') AS a
            LEFT JOIN read_parquet('{nos}') AS n
                ON a.source = n.id_lattes
            WHERE n.id_lattes IS NULL
            """,
        )

        targets_sem_no = consulta_valor(
            con,
            "Arestas com target sem nó correspondente",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{arestas}') AS a
            LEFT JOIN read_parquet('{nos}') AS n
                ON a.target = n.id_lattes
            WHERE n.id_lattes IS NULL
            """,
        )

        self_loops = consulta_valor(
            con,
            "Self-loops",
            f"""
            SELECT COUNT(*)
            FROM read_parquet('{arestas}')
            WHERE source = target
            """,
        )

        pares_unicos_nao_direcionados = consulta_valor(
            con,
            "Pares únicos considerando grafo não direcionado",
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT
                    CASE WHEN source < target THEN source ELSE target END AS no_1,
                    CASE WHEN source < target THEN target ELSE source END AS no_2
                FROM read_parquet('{arestas}')
                GROUP BY 1, 2
            )
            """,
        )

        pares_duplicados_nao_direcionados = consulta_valor(
            con,
            "Pares duplicados considerando grafo não direcionado",
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT
                    CASE WHEN source < target THEN source ELSE target END AS no_1,
                    CASE WHEN source < target THEN target ELSE source END AS no_2
                FROM read_parquet('{arestas}')
                GROUP BY 1, 2
                HAVING COUNT(*) > 1
            )
            """,
        )

        resumo_weight = consulta_linha(
            con,
            "Resumo de weight",
            f"""
            SELECT
                COUNT(*) AS total_arestas,
                SUM(CASE WHEN weight IS NULL THEN 1 ELSE 0 END) AS weights_nulos,
                MIN(weight) AS weight_min,
                quantile_cont(weight, 0.25) AS weight_q1,
                quantile_cont(weight, 0.50) AS weight_mediana,
                AVG(weight) AS weight_media,
                quantile_cont(weight, 0.75) AS weight_q3,
                MAX(weight) AS weight_max,
                SUM(weight) AS weight_soma
            FROM read_parquet('{arestas}')
            """,
        )

        resumo_grau = consulta_linha(
            con,
            "Resumo de grau",
            f"""
            WITH endpoints AS (
                SELECT source AS id_lattes FROM read_parquet('{arestas}')
                UNION ALL
                SELECT target AS id_lattes FROM read_parquet('{arestas}')
            ),
            graus AS (
                SELECT id_lattes, COUNT(*) AS grau
                FROM endpoints
                GROUP BY id_lattes
            ),
            graus_com_zeros AS (
                SELECT
                    n.id_lattes,
                    COALESCE(g.grau, 0) AS grau
                FROM read_parquet('{nos}') AS n
                LEFT JOIN graus AS g
                    ON n.id_lattes = g.id_lattes
            )
            SELECT
                COUNT(*) AS total_nos,
                SUM(CASE WHEN grau = 0 THEN 1 ELSE 0 END) AS nos_isolados,
                MIN(grau) AS grau_min,
                quantile_cont(grau, 0.25) AS grau_q1,
                quantile_cont(grau, 0.50) AS grau_mediana,
                AVG(grau) AS grau_medio,
                quantile_cont(grau, 0.75) AS grau_q3,
                MAX(grau) AS grau_max
            FROM graus_com_zeros
            """,
        )

        top_10_grau = consulta_tabela(
            con,
            "Top 10 autores por grau",
            f"""
            WITH endpoints AS (
                SELECT source AS id_lattes FROM read_parquet('{arestas}')
                UNION ALL
                SELECT target AS id_lattes FROM read_parquet('{arestas}')
            ),
            graus AS (
                SELECT id_lattes, COUNT(*) AS grau
                FROM endpoints
                GROUP BY id_lattes
            )
            SELECT
                g.id_lattes,
                n.nome_grafo,
                n.uf,
                n.primeira_grande_area,
                n.primeira_area,
                g.grau
            FROM graus AS g
            LEFT JOIN read_parquet('{nos}') AS n
                ON g.id_lattes = n.id_lattes
            ORDER BY g.grau DESC
            LIMIT 10
            """,
        )

    finally:
        con.close()
        print("[OK] Conexão DuckDB fechada.", flush=True)

    tempo_total = time.time() - inicio_total

    resultado = {
        "data_validacao": agora_iso(),
        "arquivo_nos": str(arq_nos),
        "arquivo_arestas": str(arq_arestas),
        "tamanho_nos_gb": gb(arq_nos.stat().st_size),
        "tamanho_arestas_gb": gb(arq_arestas.stat().st_size),
        "total_nos": total_nos,
        "total_arestas": total_arestas,
        "ids_nos_unicos": ids_nos_unicos,
        "ids_nos_nulos": ids_nos_nulos,
        "ids_nos_duplicados": ids_nos_duplicados,
        "source_nulos": source_nulos,
        "target_nulos": target_nulos,
        "sources_unicos": sources_unicos,
        "targets_unicos": targets_unicos,
        "vertices_com_aresta": vertices_com_aresta,
        "sources_sem_no": sources_sem_no,
        "targets_sem_no": targets_sem_no,
        "self_loops": self_loops,
        "pares_unicos_nao_direcionados": pares_unicos_nao_direcionados,
        "pares_duplicados_nao_direcionados": pares_duplicados_nao_direcionados,
        "resumo_weight": resumo_weight,
        "resumo_grau": resumo_grau,
        "top_10_grau": top_10_grau,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    return resultado

# =============================================================================
# Relatórios
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    resumo = {
        "data_validacao": resultado["data_validacao"],
        "arquivo_nos": resultado["arquivo_nos"],
        "arquivo_arestas": resultado["arquivo_arestas"],
        "tamanho_nos_gb": resultado["tamanho_nos_gb"],
        "tamanho_arestas_gb": resultado["tamanho_arestas_gb"],
        "tempo_total_segundos": resultado["tempo_total_segundos"],
    }

    resumo_estrutural = {
        "total_nos": resultado["total_nos"],
        "total_arestas": resultado["total_arestas"],
        "ids_nos_unicos": resultado["ids_nos_unicos"],
        "ids_nos_nulos": resultado["ids_nos_nulos"],
        "ids_nos_duplicados": resultado["ids_nos_duplicados"],
        "source_nulos": resultado["source_nulos"],
        "target_nulos": resultado["target_nulos"],
        "sources_unicos": resultado["sources_unicos"],
        "targets_unicos": resultado["targets_unicos"],
        "vertices_com_aresta": resultado["vertices_com_aresta"],
        "sources_sem_no": resultado["sources_sem_no"],
        "targets_sem_no": resultado["targets_sem_no"],
        "self_loops": resultado["self_loops"],
        "pares_unicos_nao_direcionados": resultado["pares_unicos_nao_direcionados"],
        "pares_duplicados_nao_direcionados": resultado["pares_duplicados_nao_direcionados"],
    }

    secoes = [
        ("RESUMO ESTRUTURAL", resumo_estrutural),
        ("RESUMO DE WEIGHT", resultado["resumo_weight"]),
        ("RESUMO DE GRAU", resultado["resumo_grau"]),
        ("TOP 10 AUTORES POR GRAU", resultado["top_10_grau"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE VALIDAÇÃO DA EXTRAÇÃO DO GEXF",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )


def main():
    resultado = validar_extracao()
    salvar_relatorio_etapa(resultado)

    print_titulo("RESUMO DA VALIDAÇÃO")
    print(f"Nós: {nfmt(resultado['total_nos'])}", flush=True)
    print(f"Arestas: {nfmt(resultado['total_arestas'])}", flush=True)
    print(f"IDs de nós únicos: {nfmt(resultado['ids_nos_unicos'])}", flush=True)
    print(f"IDs duplicados nos nós: {nfmt(resultado['ids_nos_duplicados'])}", flush=True)
    print(f"Sources sem nó: {nfmt(resultado['sources_sem_no'])}", flush=True)
    print(f"Targets sem nó: {nfmt(resultado['targets_sem_no'])}", flush=True)
    print(f"Self-loops: {nfmt(resultado['self_loops'])}", flush=True)
    print(f"Pares únicos não direcionados: {nfmt(resultado['pares_unicos_nao_direcionados'])}", flush=True)
    print(f"Pares duplicados não direcionados: {nfmt(resultado['pares_duplicados_nao_direcionados'])}", flush=True)
    print(f"Vértices com pelo menos uma aresta: {nfmt(resultado['vertices_com_aresta'])}", flush=True)
    print(f"Tempo total: {resultado['tempo_total_segundos'] / 60:.1f} min", flush=True)

    print_titulo("FIM DA VALIDAÇÃO DA EXTRAÇÃO DO GEXF")


if __name__ == "__main__":
    main()

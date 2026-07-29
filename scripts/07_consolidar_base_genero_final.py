from pathlib import Path
import time
import duckdb
from utils import (
    nfmt,
    gb,
    uso_memoria,
    agora_iso,
    caminho_duckdb,
    substituir_se_existir,
    salvar_relatorios,
    print_titulo,
    print_linha,
)

# =============================================================================
# Caminhos do projeto
# =============================================================================

raiz = Path(__file__).resolve().parents[1]
arq_base_minima = raiz / "dados" / "intermediarios" / "base_genero_minima.parquet"
arq_ni_inferida = raiz / "dados" / "intermediarios" / "base_genero_ni_inferida.parquet"
arq_saida = raiz / "dados" / "intermediarios" / "base_genero_final.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "consolidacao_base_genero_final.txt"
relatorio_json = pasta_relatorios / "consolidacao_base_genero_final.json"

# =============================================================================
# Funções auxiliares específicas desta etapa
# =============================================================================

# executa uma consulta que retorna apenas um valor
# usei essa função para deixar as estatísticas finais mais organizadas
def buscar_valor(con, sql):
    return con.execute(sql).fetchone()[0]

# executa uma consulta de distribuição e devolve um dicionário
# exemplo: {"F": 100, "M": 200, "NI": 10}
def buscar_distribuicao(con, sql):
    linhas = con.execute(sql).fetchall()
    return {chave: qtd for chave, qtd in linhas}

# =============================================================================
# Processamento principal
# =============================================================================

# Esta etapa consolida a base de gênero final.
# A lógica é:
# - manter F/M já classificados na base original;
# - para registros originalmente NI, usar a segunda inferência feita no script 06;
# - manter Amb e NI quando eles não forem resolvidos.
def consolidar_base_genero_final():
    if not arq_base_minima.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_base_minima}")

    if not arq_ni_inferida.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_ni_inferida}")

    arq_saida.parent.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    print_titulo("CONSOLIDAÇÃO DA BASE DE GÊNERO FINAL")
    print(f"[INFO] Base mínima: {arq_base_minima}", flush=True)
    print(f"[INFO] Segunda inferência NI: {arq_ni_inferida}", flush=True)
    print(f"[INFO] Saída final: {arq_saida}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio = time.time()

    base_minima = caminho_duckdb(arq_base_minima)
    base_ni = caminho_duckdb(arq_ni_inferida)
    base_final = caminho_duckdb(arq_saida)

    print("[INFO] Abrindo conexão com DuckDB...", flush=True)
    con = duckdb.connect()

    # limite simples para evitar que o DuckDB use memória demais no computador local
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='12GB'")

    print("[INFO] Criando base final em Parquet...", flush=True)

    # A base mínima contém todos os autores.
    # A base NI inferida contém apenas os autores que eram NI e passaram pela segunda tentativa de inferência.
    # O LEFT JOIN mantém todos os autores da base mínima e adiciona os campos da segunda inferência quando existirem.
    con.execute(
        f"""
        COPY (
            WITH base AS (
                SELECT
                    id_lattes,
                    nome_base_genero,
                    genero AS genero_original,
                    genero_raw,
                    ordem_inferencia,
                    maior_titulacao
                FROM read_parquet('{base_minima}')
            ),

            ni AS (
                SELECT
                    id_lattes,
                    primeiro_nome,
                    genero_br,
                    resultado_br_raw,
                    genero_internacional,
                    resultado_internacional_raw,
                    genero_final_ni,
                    metodo_genero_final_ni
                FROM read_parquet('{base_ni}')
            )

            SELECT
                base.id_lattes,
                base.nome_base_genero,
                ni.primeiro_nome,

                base.genero_original,
                base.genero_raw,

                CASE
                    WHEN base.genero_original IN ('F', 'M')
                        THEN base.genero_original
                    WHEN base.genero_original = 'NI'
                        THEN COALESCE(ni.genero_final_ni, 'NI')
                    ELSE base.genero_original
                END AS genero_final,

                CASE
                    WHEN base.genero_original IN ('F', 'M')
                        THEN 'base_original'
                    WHEN base.genero_original = 'NI'
                        THEN COALESCE(ni.metodo_genero_final_ni, 'nao_identificado')
                    ELSE 'base_original_outro'
                END AS metodo_genero_final,

                base.ordem_inferencia,
                base.maior_titulacao,

                ni.genero_br,
                ni.resultado_br_raw,
                ni.genero_internacional,
                ni.resultado_internacional_raw

            FROM base
            LEFT JOIN ni
                ON base.id_lattes = ni.id_lattes
        )
        TO '{base_final}'
        (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    print("[OK] Base final criada.", flush=True)
    print("[INFO] Calculando estatísticas da base final...", flush=True)

    total_linhas = buscar_valor(
        con,
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{base_final}')
        """,
    )

    total_ids_unicos = buscar_valor(
        con,
        f"""
        SELECT COUNT(DISTINCT id_lattes)
        FROM read_parquet('{base_final}')
        """,
    )

    dist_genero_original = buscar_distribuicao(
        con,
        f"""
        SELECT genero_original, COUNT(*) AS qtd
        FROM read_parquet('{base_final}')
        GROUP BY genero_original
        ORDER BY genero_original
        """,
    )

    dist_genero_final = buscar_distribuicao(
        con,
        f"""
        SELECT genero_final, COUNT(*) AS qtd
        FROM read_parquet('{base_final}')
        GROUP BY genero_final
        ORDER BY genero_final
        """,
    )

    dist_metodo_final = buscar_distribuicao(
        con,
        f"""
        SELECT metodo_genero_final, COUNT(*) AS qtd
        FROM read_parquet('{base_final}')
        GROUP BY metodo_genero_final
        ORDER BY qtd DESC
        """,
    )

    total_fm_original = buscar_valor(
        con,
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{base_final}')
        WHERE genero_original IN ('F', 'M')
        """,
    )

    total_fm_final = buscar_valor(
        con,
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{base_final}')
        WHERE genero_final IN ('F', 'M')
        """,
    )

    total_amb_final = buscar_valor(
        con,
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{base_final}')
        WHERE genero_final = 'Amb'
        """,
    )

    total_ni_final = buscar_valor(
        con,
        f"""
        SELECT COUNT(*)
        FROM read_parquet('{base_final}')
        WHERE genero_final = 'NI'
        """,
    )

    con.close()
    print("[OK] Conexão DuckDB fechada.", flush=True)

    tempo_total = time.time() - inicio
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    cobertura_original = total_fm_original / total_linhas if total_linhas else 0
    cobertura_final = total_fm_final / total_linhas if total_linhas else 0
    ganho_cobertura = (cobertura_final - cobertura_original) * 100

    resultado = {
        "data_processamento": agora_iso(),
        "base_minima": str(arq_base_minima),
        "base_ni_inferida": str(arq_ni_inferida),
        "base_final": str(arq_saida),
        "total_linhas": total_linhas,
        "total_ids_unicos": total_ids_unicos,
        "tamanho_saida_gb": gb(tamanho_saida),
        "tempo_total_segundos": round(tempo_total, 2),
        "distribuicao_genero_original": dist_genero_original,
        "distribuicao_genero_final": dist_genero_final,
        "distribuicao_metodo_genero_final": dist_metodo_final,
        "total_fm_original": total_fm_original,
        "total_fm_final": total_fm_final,
        "total_amb_final": total_amb_final,
        "total_ni_final": total_ni_final,
        "ganho_fm": total_fm_final - total_fm_original,
        "cobertura_original_fm": cobertura_original,
        "cobertura_final_fm": cobertura_final,
        "ganho_cobertura_pontos_percentuais": ganho_cobertura,
    }

    print_titulo("RESUMO DA CONSOLIDAÇÃO")
    print(f"Total de linhas:        {nfmt(total_linhas)}", flush=True)
    print(f"IDs únicos:             {nfmt(total_ids_unicos)}", flush=True)
    print(f"F/M original:           {nfmt(total_fm_original)}", flush=True)
    print(f"F/M final:              {nfmt(total_fm_final)}", flush=True)
    print(f"Ganho F/M:              {nfmt(resultado['ganho_fm'])}", flush=True)
    print(f"Amb final:              {nfmt(total_amb_final)}", flush=True)
    print(f"NI final:               {nfmt(total_ni_final)}", flush=True)
    print(f"Cobertura F/M original: {cobertura_original:.4%}", flush=True)
    print(f"Cobertura F/M final:    {cobertura_final:.4%}", flush=True)
    print(f"Ganho de cobertura:     {ganho_cobertura:.4f} p.p.", flush=True)
    print(f"Tamanho da saída:       {gb(tamanho_saida)}", flush=True)
    print(f"Tempo total:            {tempo_total / 60:.1f} min", flush=True)
    print(f"{uso_memoria()}", flush=True)

    print("\nDistribuição do gênero final:", flush=True)
    for genero, qtd in dist_genero_final.items():
        print(f"- {genero}: {nfmt(qtd)}", flush=True)

    print("\nMétodo final usado:", flush=True)
    for metodo, qtd in dist_metodo_final.items():
        print(f"- {metodo}: {nfmt(qtd)}", flush=True)

    return resultado

# =============================================================================
# Relatórios
# =============================================================================
# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    resumo = {
        "Data": resultado["data_processamento"],
        "Base mínima": resultado["base_minima"],
        "Base NI inferida": resultado["base_ni_inferida"],
        "Base final": resultado["base_final"],
        "Total de linhas": resultado["total_linhas"],
        "Total de IDs únicos": resultado["total_ids_unicos"],
        "Tamanho saída": resultado["tamanho_saida_gb"],
        "Tempo total segundos": resultado["tempo_total_segundos"],
    }

    cobertura = {
        "F/M original": resultado["total_fm_original"],
        "F/M final": resultado["total_fm_final"],
        "Ganho F/M": resultado["ganho_fm"],
        "Amb final": resultado["total_amb_final"],
        "NI final": resultado["total_ni_final"],
        "Cobertura F/M original": f"{resultado['cobertura_original_fm']:.6f}",
        "Cobertura F/M final": f"{resultado['cobertura_final_fm']:.6f}",
        "Ganho em pontos percentuais": f"{resultado['ganho_cobertura_pontos_percentuais']:.4f}",
    }

    secoes = [
        ("COBERTURA", cobertura),
        ("DISTRIBUIÇÃO GÊNERO ORIGINAL", resultado["distribuicao_genero_original"]),
        ("DISTRIBUIÇÃO GÊNERO FINAL", resultado["distribuicao_genero_final"]),
        ("DISTRIBUIÇÃO MÉTODO GÊNERO FINAL", resultado["distribuicao_metodo_genero_final"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE CONSOLIDAÇÃO DA BASE DE GÊNERO FINAL",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )

# função principal que consolida a base final e salva os relatórios
def main():
    resultado = consolidar_base_genero_final()
    salvar_relatorio_etapa(resultado)
    print_titulo("FIM DA CONSOLIDAÇÃO DA BASE DE GÊNERO FINAL")

if __name__ == "__main__":
    main()
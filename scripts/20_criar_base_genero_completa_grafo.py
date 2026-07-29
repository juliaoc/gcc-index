from pathlib import Path
from datetime import datetime
import gzip
import json
import re
import time

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pyarrow.compute as pc


# =============================================================================
# Caminhos
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_BASE_GENERO = RAIZ / "dados" / "brutos" / "base_genero.csv.gz"
ARQ_ANALITICA = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico.parquet"

PASTA_INTERMEDIARIOS = RAIZ / "dados" / "intermediarios"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "20_base_genero_completa_grafo"
PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios"

ARQ_SAIDA = PASTA_INTERMEDIARIOS / "base_genero_completa_autores_grafo.parquet"
ARQ_COBERTURA_CSV = PASTA_TABELAS / "20_cobertura_base_genero_completa_autores_grafo.csv"
ARQ_COBERTURA_XLSX = PASTA_TABELAS / "20_cobertura_base_genero_completa_autores_grafo.xlsx"
ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "20_base_genero_completa_grafo.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "20_base_genero_completa_grafo.txt"

CHUNKSIZE = 100_000


# =============================================================================
# Funções
# =============================================================================

def agora():
    return datetime.now().isoformat(timespec="seconds")


def nfmt(x):
    return f"{int(x):,}".replace(",", ".")


def print_titulo(txt):
    print("=" * 80, flush=True)
    print(txt, flush=True)
    print("=" * 80, flush=True)


def garantir_pastas():
    for pasta in [PASTA_INTERMEDIARIOS, PASTA_TABELAS, PASTA_RELATORIOS]:
        pasta.mkdir(parents=True, exist_ok=True)


def remover_se_existir(caminho):
    caminho = Path(caminho)
    if caminho.exists():
        print(f"[AVISO] Removendo arquivo antigo: {caminho}", flush=True)
        caminho.unlink()


def limpar_id_lattes(valor):
    if valor is None:
        return None
    texto = re.sub(r"\D", "", str(valor))
    if not texto:
        return None
    if len(texto) < 16:
        texto = texto.zfill(16)
    return texto


def snake(nome):
    nome = str(nome).strip()

    trocas = {
        "á": "a", "à": "a", "â": "a", "ã": "a", "ä": "a",
        "é": "e", "ê": "e", "è": "e", "ë": "e",
        "í": "i", "ì": "i", "î": "i", "ï": "i",
        "ó": "o", "ô": "o", "õ": "o", "ò": "o", "ö": "o",
        "ú": "u", "ù": "u", "û": "u", "ü": "u",
        "ç": "c",
        "Á": "A", "À": "A", "Â": "A", "Ã": "A", "Ä": "A",
        "É": "E", "Ê": "E", "È": "E", "Ë": "E",
        "Í": "I", "Ì": "I", "Î": "I", "Ï": "I",
        "Ó": "O", "Ô": "O", "Õ": "O", "Ò": "O", "Ö": "O",
        "Ú": "U", "Ù": "U", "Û": "U", "Ü": "U",
        "Ç": "C",
    }

    for a, b in trocas.items():
        nome = nome.replace(a, b)

    nome = nome.replace("&", "e")
    nome = re.sub(r"[^0-9a-zA-Z]+", "_", nome)
    nome = re.sub(r"_+", "_", nome)
    nome = nome.strip("_").lower()

    return nome or "variavel"


def nomes_unicos(colunas):
    usados = set()
    saida = []

    especiais = {
        "ID-Lattes": "id_lattes",
        "Maior_Titulacao": "maior_titulacao_base_genero",
        "Genero": "genero_base_genero",
        "Ordem": "ordem_base_genero",
        "Nome": "nome_base_genero",
        "Primeira-Grande-Área": "primeira_grande_area_base_genero",
        "Primeira-Área": "primeira_area_base_genero",
    }

    for col in colunas:
        base = especiais.get(col, "bg_" + snake(col))

        nome = base
        i = 2
        while nome in usados:
            nome = f"{base}_{i}"
            i += 1

        usados.add(nome)
        saida.append(nome)

    return saida


def ler_ids_grafo():
    print("[INFO] Lendo IDs da base analítica...", flush=True)

    ids = set()

    pf = pq.ParquetFile(ARQ_ANALITICA)

    for rg in range(pf.num_row_groups):
        tab = pf.read_row_group(rg, columns=["id_lattes"])
        ids.update(tab["id_lattes"].to_pylist())

    ids.discard(None)

    print(f"[OK] IDs carregados: {nfmt(len(ids))}", flush=True)
    return ids


# =============================================================================
# Extração
# =============================================================================

def criar_base_genero_filtrada():
    if not ARQ_BASE_GENERO.exists():
        raise FileNotFoundError(f"Base de gênero não encontrada: {ARQ_BASE_GENERO}")

    if not ARQ_ANALITICA.exists():
        raise FileNotFoundError(f"Base analítica não encontrada: {ARQ_ANALITICA}")

    garantir_pastas()
    remover_se_existir(ARQ_SAIDA)

    print_titulo("20 - BASE DE GÊNERO COMPLETA FILTRADA AOS AUTORES DO GRAFO")

    ids_grafo = ler_ids_grafo()

    total_linhas = 0
    total_filtradas = 0
    total_lotes = 0
    writer = None
    schema = None
    colunas_saida = None
    inicio = time.time()

    leitor = pd.read_csv(
        ARQ_BASE_GENERO,
        sep="\t",
        encoding="utf-8",
        dtype=str,
        chunksize=CHUNKSIZE,
        compression="gzip",
        low_memory=False,
    )

    for chunk in leitor:
        total_linhas += len(chunk)

        if colunas_saida is None:
            colunas_originais = list(chunk.columns)
            colunas_saida = nomes_unicos(colunas_originais)
            schema = pa.schema([(col, pa.string()) for col in colunas_saida])
            writer = pq.ParquetWriter(ARQ_SAIDA, schema, compression="zstd")

            dicionario = pd.DataFrame({
                "coluna_original": colunas_originais,
                "coluna_parquet": colunas_saida,
            })

            dicionario.to_csv(
                PASTA_TABELAS / "20_dicionario_base_genero_completa.csv",
                index=False,
                encoding="utf-8-sig",
            )

        chunk.columns = colunas_saida
        chunk["id_lattes"] = chunk["id_lattes"].map(limpar_id_lattes)

        chunk = chunk[chunk["id_lattes"].isin(ids_grafo)].copy()

        if not chunk.empty:
            # tudo como texto aqui. É uma base de diagnóstico; se alguma variável for usada,
            # depois ela pode ser convertida com calma.
            chunk = chunk.where(pd.notnull(chunk), None)
            tabela = pa.Table.from_pandas(chunk, schema=schema, preserve_index=False)
            writer.write_table(tabela)

            total_filtradas += len(chunk)
            total_lotes += 1

        if total_linhas % 500_000 < CHUNKSIZE:
            print(
                f"[INFO] Linhas lidas: {nfmt(total_linhas)} | "
                f"mantidas: {nfmt(total_filtradas)}",
                flush=True,
            )

    if writer is not None:
        writer.close()

    print(f"[OK] Linhas lidas: {nfmt(total_linhas)}", flush=True)
    print(f"[OK] Linhas mantidas: {nfmt(total_filtradas)}", flush=True)
    print(f"[OK] Parquet salvo: {ARQ_SAIDA}", flush=True)
    print(f"[INFO] Tempo: {(time.time() - inicio) / 60:.1f} min", flush=True)

    return {
        "linhas_lidas": total_linhas,
        "linhas_mantidas": total_filtradas,
        "lotes_escritos": total_lotes,
        "parquet": str(ARQ_SAIDA),
    }


# =============================================================================
# Cobertura
# =============================================================================

def contar_true(arr_bool):
    return pc.sum(pc.cast(arr_bool, pa.int64())).as_py()


def cobertura_coluna(pf, coluna):
    total = pf.metadata.num_rows
    nulos = 0
    sem_info = 0

    placeholders = pa.array(["", "none", "nan", "null", "sem informação", "sem_informacao"])

    for rg in range(pf.num_row_groups):
        tab = pf.read_row_group(rg, columns=[coluna])
        arr = tab[coluna]

        nulos += contar_true(pc.is_null(arr))

        s = pc.cast(arr, pa.string())
        s = pc.utf8_lower(pc.utf8_trim_whitespace(s))
        sem_info += contar_true(pc.fill_null(pc.is_in(s, value_set=placeholders), False))

    vazios = nulos + sem_info
    preenchidos = total - vazios
    pct = (preenchidos / total) * 100 if total else 0

    if pct >= 95:
        status = "boa cobertura"
    elif pct >= 70:
        status = "verificar"
    else:
        status = "baixa cobertura"

    return {
        "qtd_preenchida": int(preenchidos),
        "qtd_nula": int(nulos),
        "qtd_sem_info": int(sem_info),
        "pct_cobertura": round(float(pct), 4),
        "status_cobertura": status,
    }


def gerar_cobertura():
    print_titulo("COBERTURA DA BASE DE GÊNERO COMPLETA FILTRADA")

    pf = pq.ParquetFile(ARQ_SAIDA)
    linhas = []

    for i, col in enumerate(pf.schema_arrow.names, start=1):
        print(f"[INFO] Cobertura {i}/{len(pf.schema_arrow.names)}: {col}", flush=True)
        linhas.append({
            "ordem": i,
            "coluna": col,
            "tipo": "string",
            "total_linhas": pf.metadata.num_rows,
            **cobertura_coluna(pf, col),
        })

    df_cov = pd.DataFrame(linhas)
    df_cov.to_csv(ARQ_COBERTURA_CSV, index=False, encoding="utf-8-sig")

    try:
        with pd.ExcelWriter(ARQ_COBERTURA_XLSX, engine="openpyxl") as writer:
            resumo = pd.DataFrame([
                {"item": "parquet", "valor": str(ARQ_SAIDA)},
                {"item": "total_linhas", "valor": pf.metadata.num_rows},
                {"item": "total_colunas", "valor": len(pf.schema_arrow.names)},
                {"item": "data_processamento", "valor": agora()},
            ])

            resumo.to_excel(writer, sheet_name="Resumo", index=False)
            df_cov.to_excel(writer, sheet_name="Cobertura", index=False)

        print(f"[OK] Excel salvo: {ARQ_COBERTURA_XLSX}", flush=True)

    except ModuleNotFoundError:
        print("[AVISO] openpyxl não instalado. O CSV foi salvo normalmente.", flush=True)

    return {
        "cobertura_csv": str(ARQ_COBERTURA_CSV),
        "cobertura_xlsx": str(ARQ_COBERTURA_XLSX) if ARQ_COBERTURA_XLSX.exists() else None,
    }


def salvar_relatorio(resultado):
    with ARQ_RELATORIO_JSON.open("w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2, default=str)

    with ARQ_RELATORIO_TXT.open("w", encoding="utf-8") as f:
        f.write("20 - BASE DE GÊNERO COMPLETA FILTRADA AOS AUTORES DO GRAFO\n")
        f.write("=" * 80 + "\n\n")

        for secao, conteudo in resultado.items():
            f.write(secao.upper() + "\n")
            f.write("-" * 80 + "\n")

            if isinstance(conteudo, dict):
                for k, v in conteudo.items():
                    f.write(f"{k}: {v}\n")
            else:
                f.write(str(conteudo) + "\n")

            f.write("\n")


def main():
    inicio = time.time()

    resultado = {
        "data_processamento": agora(),
        "extracao": criar_base_genero_filtrada(),
        "cobertura": gerar_cobertura(),
    }

    resultado["tempo_total_min"] = round((time.time() - inicio) / 60, 2)

    salvar_relatorio(resultado)

    print_titulo("PROCESSAMENTO FINALIZADO")
    print(f"[OK] Saída: {ARQ_SAIDA}", flush=True)


if __name__ == "__main__":
    main()

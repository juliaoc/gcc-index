from pathlib import Path
from datetime import datetime
import json
import re
import time

from lxml import etree
import pyarrow as pa
import pyarrow.parquet as pq
import pyarrow.compute as pc
import duckdb
import pandas as pd
import numpy as np


# =============================================================================
# Caminhos
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_GEXF = RAIZ / "dados" / "brutos" / "grafo_original.gexf"
ARQ_ANALITICA = RAIZ / "dados" / "tratados" / "gcc_index_autores_analitico.parquet"

PASTA_INTERMEDIARIOS = RAIZ / "dados" / "intermediarios"
PASTA_TRATADOS = RAIZ / "dados" / "tratados"
PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "19_base_analitica_completa"

ARQ_NOS_COMPLETO = PASTA_INTERMEDIARIOS / "nos_variaveis_completas.parquet"
ARQ_ANALITICA_COMPLETA = PASTA_TRATADOS / "gcc_index_autores_analitico_completo.parquet"

ARQ_DICIONARIO = PASTA_TABELAS / "19_dicionario_variaveis_gexf.csv"
ARQ_COBERTURA_CSV = PASTA_TABELAS / "19_cobertura_variaveis_analiticas_completas.csv"
ARQ_COBERTURA_XLSX = PASTA_TABELAS / "19_cobertura_variaveis_analiticas_completas.xlsx"

ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "19_base_analitica_completa.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "19_base_analitica_completa.txt"

TAM_LOTE = 50_000
INTERVALO_STATUS = 100_000


# =============================================================================
# Funções simples
# =============================================================================

def agora():
    return datetime.now().isoformat(timespec="seconds")


def nfmt(x):
    return f"{int(x):,}".replace(",", ".")


def gb(x):
    return f"{x / (1024 ** 3):.2f} GB"


def print_titulo(txt):
    print("=" * 80, flush=True)
    print(txt, flush=True)
    print("=" * 80, flush=True)


def garantir_pastas():
    for pasta in [PASTA_INTERMEDIARIOS, PASTA_TRATADOS, PASTA_RELATORIOS, PASTA_TABELAS]:
        pasta.mkdir(parents=True, exist_ok=True)


def remover_se_existir(caminho):
    caminho = Path(caminho)
    if caminho.exists():
        print(f"[AVISO] Removendo arquivo antigo: {caminho}", flush=True)
        caminho.unlink()


def tag_local(tag):
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def limpar_xml(elem):
    elem.clear()
    while elem.getprevious() is not None:
        del elem.getparent()[0]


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


def nome_unico(nome, usados):
    base = nome
    i = 2
    while nome in usados:
        nome = f"{base}_{i}"
        i += 1
    usados.add(nome)
    return nome


def tipo_arrow(tipo_gexf):
    tipo = str(tipo_gexf or "").lower()

    if tipo in {"long", "int", "integer"}:
        return pa.int64()

    if tipo in {"double", "float"}:
        return pa.float64()

    if tipo in {"boolean", "bool"}:
        return pa.bool_()

    return pa.string()


def converter_valor(valor, tipo_gexf):
    if valor is None:
        return None

    texto = str(valor).strip()

    if texto == "" or texto.lower() in {"none", "nan", "null"}:
        return None

    tipo = str(tipo_gexf or "").lower()

    if tipo in {"long", "int", "integer"}:
        try:
            return int(float(texto))
        except Exception:
            return None

    if tipo in {"double", "float"}:
        try:
            return float(texto.replace(",", "."))
        except Exception:
            return None

    if tipo in {"boolean", "bool"}:
        return texto.lower() in {"true", "1", "sim", "yes"}

    return texto


def montar_mapa_colunas(defs):
    especiais = {
        "Nome": "nome_grafo",
        "Atualizacao-CV": "atualizacao_cv",
        "Nome-em-Citações": "nome_em_citacoes",
        "End_Prof_Instituição": "instituicao",
        "End_Prof_Órgão": "orgao",
        "End_Prof_Unidade": "unidade",
        "End_Prof_Pais": "pais",
        "End_Prof_UF": "uf",
        "End_Prof_Cidade": "cidade",
        "Primeira-Grande-Área": "primeira_grande_area",
        "Primeira-Área": "primeira_area",
    }

    usados = {"id_lattes", "label_grafo"}
    linhas = []
    mapa = {}

    for attr_id in sorted(defs.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
        info = defs[attr_id]
        titulo = info.get("title") or f"atributo_{attr_id}"
        tipo = info.get("type") or "string"

        base = especiais.get(titulo, snake(titulo))
        coluna = nome_unico(base, usados)

        mapa[attr_id] = {
            "id_atributo": attr_id,
            "variavel_original": titulo,
            "tipo_original": tipo,
            "coluna_parquet": coluna,
            "tipo_parquet": str(tipo_arrow(tipo)),
        }

        linhas.append(mapa[attr_id])

    return mapa, linhas


# =============================================================================
# Extração do GEXF
# =============================================================================

def extrair_nos_gexf():
    if not ARQ_GEXF.exists():
        raise FileNotFoundError(f"GEXF não encontrado: {ARQ_GEXF}")

    garantir_pastas()
    remover_se_existir(ARQ_NOS_COMPLETO)

    print_titulo("19 - EXTRAÇÃO COMPLETA DAS VARIÁVEIS DOS NÓS DO GEXF")
    print(f"[INFO] Entrada: {ARQ_GEXF}", flush=True)
    print(f"[INFO] Tamanho: {gb(ARQ_GEXF.stat().st_size)}", flush=True)
    print(f"[INFO] Saída: {ARQ_NOS_COMPLETO}", flush=True)

    inicio = time.time()

    defs = {}
    mapa_colunas = None
    linhas_dicionario = None
    schema = None
    writer = None

    lote = []
    total_nos = 0
    total_lotes = 0
    entrou_em_edges = False

    contexto = etree.iterparse(
        str(ARQ_GEXF),
        events=("start", "end"),
        recover=True,
        huge_tree=True,
    )

    try:
        for evento, elem in contexto:
            tag = tag_local(elem.tag)

            if evento != "end":
                continue

            if tag == "attribute":
                pai = elem.getparent()
                classe = pai.get("class") if pai is not None else None

                if classe == "node":
                    attr_id = elem.get("id")
                    if attr_id is not None:
                        defs[attr_id] = {
                            "title": elem.get("title"),
                            "type": elem.get("type"),
                        }

                limpar_xml(elem)
                continue

            if tag == "node":
                if mapa_colunas is None:
                    mapa_colunas, linhas_dicionario = montar_mapa_colunas(defs)

                    campos = [
                        pa.field("id_lattes", pa.string()),
                        pa.field("label_grafo", pa.string()),
                    ]

                    for item in mapa_colunas.values():
                        campos.append(
                            pa.field(
                                item["coluna_parquet"],
                                tipo_arrow(item["tipo_original"]),
                            )
                        )

                    schema = pa.schema(campos)
                    writer = pq.ParquetWriter(ARQ_NOS_COMPLETO, schema, compression="zstd")

                    print(f"[INFO] Atributos de nós encontrados: {len(mapa_colunas)}", flush=True)
                    print("[INFO] Iniciando escrita do parquet...", flush=True)

                total_nos += 1

                registro = {
                    "id_lattes": limpar_id_lattes(elem.get("id")),
                    "label_grafo": elem.get("label"),
                }

                for item in mapa_colunas.values():
                    registro[item["coluna_parquet"]] = None

                for filho in elem.iter():
                    if tag_local(filho.tag) != "attvalue":
                        continue

                    attr_id = filho.get("for")
                    if attr_id not in mapa_colunas:
                        continue

                    item = mapa_colunas[attr_id]
                    registro[item["coluna_parquet"]] = converter_valor(
                        filho.get("value"),
                        item["tipo_original"],
                    )

                lote.append(registro)

                if len(lote) >= TAM_LOTE:
                    tabela = pa.Table.from_pylist(lote, schema=schema)
                    writer.write_table(tabela)
                    lote.clear()
                    total_lotes += 1

                if total_nos % INTERVALO_STATUS == 0:
                    print(f"[INFO] Nós lidos: {nfmt(total_nos)}", flush=True)

                limpar_xml(elem)
                continue

            # no GEXF os nós vêm antes das arestas.
            # então posso parar no começo das arestas para não percorrer 10 milhões de arestas sem necessidade.
            if tag == "edge":
                entrou_em_edges = True
                limpar_xml(elem)
                break

    finally:
        if writer is not None:
            if lote:
                tabela = pa.Table.from_pylist(lote, schema=schema)
                writer.write_table(tabela)
                lote.clear()
                total_lotes += 1

            writer.close()

    df_dic = pd.DataFrame(linhas_dicionario or [])
    df_dic.to_csv(ARQ_DICIONARIO, index=False, encoding="utf-8-sig")

    print(f"[OK] Nós extraídos: {nfmt(total_nos)}", flush=True)
    print(f"[OK] Lotes escritos: {nfmt(total_lotes)}", flush=True)
    print(f"[OK] Parquet salvo: {ARQ_NOS_COMPLETO}", flush=True)
    print(f"[OK] Dicionário salvo: {ARQ_DICIONARIO}", flush=True)
    print(f"[INFO] Tempo: {(time.time() - inicio) / 60:.1f} min", flush=True)

    return {
        "total_nos": total_nos,
        "total_lotes": total_lotes,
        "total_atributos_gexf": len(mapa_colunas or {}),
        "entrou_em_edges": entrou_em_edges,
        "parquet_nos_completo": str(ARQ_NOS_COMPLETO),
        "dicionario_variaveis": str(ARQ_DICIONARIO),
    }


# =============================================================================
# Junção com a base analítica atual
# =============================================================================

def criar_base_analitica_completa():
    if not ARQ_ANALITICA.exists():
        raise FileNotFoundError(f"Base analítica não encontrada: {ARQ_ANALITICA}")

    if not ARQ_NOS_COMPLETO.exists():
        raise FileNotFoundError(f"Parquet completo dos nós não encontrado: {ARQ_NOS_COMPLETO}")

    remover_se_existir(ARQ_ANALITICA_COMPLETA)

    print_titulo("JUNÇÃO COM A BASE ANALÍTICA DO GCC")
    print(f"[INFO] Base analítica: {ARQ_ANALITICA}", flush=True)
    print(f"[INFO] Nós completos: {ARQ_NOS_COMPLETO}", flush=True)
    print(f"[INFO] Saída: {ARQ_ANALITICA_COMPLETA}", flush=True)

    inicio = time.time()

    cols_analitica = pq.ParquetFile(ARQ_ANALITICA).schema_arrow.names
    cols_nos = pq.ParquetFile(ARQ_NOS_COMPLETO).schema_arrow.names

    cols_extra = [
        col for col in cols_nos
        if col != "id_lattes" and col not in cols_analitica
    ]

    select_extra = ",\n        ".join([f'n."{col}" AS "{col}"' for col in cols_extra])

    if select_extra:
        select_sql = f'a.*,\n        {select_extra}'
    else:
        select_sql = "a.*"

    con = duckdb.connect()
    con.execute("PRAGMA threads=4")

    caminho_analitica = ARQ_ANALITICA.as_posix()
    caminho_nos = ARQ_NOS_COMPLETO.as_posix()
    caminho_saida = ARQ_ANALITICA_COMPLETA.as_posix()

    sql = f"""
    COPY (
        SELECT
            {select_sql}
        FROM read_parquet('{caminho_analitica}') a
        LEFT JOIN read_parquet('{caminho_nos}') n
            ON a.id_lattes = n.id_lattes
    )
    TO '{caminho_saida}'
    (FORMAT PARQUET, COMPRESSION ZSTD)
    """

    con.execute(sql)
    con.close()

    pf = pq.ParquetFile(ARQ_ANALITICA_COMPLETA)

    print(f"[OK] Base criada: {ARQ_ANALITICA_COMPLETA}", flush=True)
    print(f"[OK] Linhas: {nfmt(pf.metadata.num_rows)}", flush=True)
    print(f"[OK] Colunas: {nfmt(len(pf.schema_arrow.names))}", flush=True)
    print(f"[INFO] Tempo: {(time.time() - inicio) / 60:.1f} min", flush=True)

    return {
        "parquet_analitico_completo": str(ARQ_ANALITICA_COMPLETA),
        "total_linhas": pf.metadata.num_rows,
        "total_colunas": len(pf.schema_arrow.names),
        "colunas_extra_adicionadas": len(cols_extra),
    }


# =============================================================================
# Cobertura
# =============================================================================

def contar_true(arr_bool):
    return pc.sum(pc.cast(arr_bool, pa.int64())).as_py()


def cobertura_coluna(parquet_file, coluna, tipo):
    total = parquet_file.metadata.num_rows
    nulos = 0
    sem_info = 0

    for rg in range(parquet_file.num_row_groups):
        tab = parquet_file.read_row_group(rg, columns=[coluna])
        arr = tab[coluna]

        nulos += contar_true(pc.is_null(arr))

        if pa.types.is_string(tipo) or pa.types.is_large_string(tipo):
            s = pc.cast(arr, pa.string())
            s = pc.utf8_lower(pc.utf8_trim_whitespace(s))
            placeholders = pa.array(["", "none", "nan", "null", "sem informação", "sem_informacao"])
            sem_info += contar_true(pc.fill_null(pc.is_in(s, value_set=placeholders), False))

    vazios = nulos + sem_info
    preenchidos = total - vazios
    pct_cobertura = (preenchidos / total) * 100 if total else 0

    if pct_cobertura >= 95:
        status = "boa cobertura"
    elif pct_cobertura >= 70:
        status = "verificar"
    else:
        status = "baixa cobertura"

    return {
        "total_linhas": total,
        "qtd_preenchida": int(preenchidos),
        "qtd_nula": int(nulos),
        "qtd_sem_info": int(sem_info),
        "pct_cobertura": round(float(pct_cobertura), 4),
        "pct_vazio_ou_sem_info": round(float((vazios / total) * 100 if total else 0), 4),
        "status_cobertura": status,
    }


def gerar_cobertura():
    print_titulo("COBERTURA DAS VARIÁVEIS DA BASE ANALÍTICA COMPLETA")

    pf = pq.ParquetFile(ARQ_ANALITICA_COMPLETA)
    schema = pf.schema_arrow

    linhas = []

    for i, field in enumerate(schema, start=1):
        print(f"[INFO] Cobertura {i}/{len(schema)}: {field.name}", flush=True)
        cov = cobertura_coluna(pf, field.name, field.type)

        linhas.append({
            "ordem": i,
            "coluna": field.name,
            "tipo": str(field.type),
            **cov,
        })

    df_cov = pd.DataFrame(linhas)
    df_cov.to_csv(ARQ_COBERTURA_CSV, index=False, encoding="utf-8-sig")

    try:
        with pd.ExcelWriter(ARQ_COBERTURA_XLSX, engine="openpyxl") as writer:
            resumo = pd.DataFrame([
                {"item": "parquet", "valor": str(ARQ_ANALITICA_COMPLETA)},
                {"item": "total_linhas", "valor": pf.metadata.num_rows},
                {"item": "total_colunas", "valor": len(schema)},
                {"item": "data_processamento", "valor": agora()},
                {"item": "observacao", "valor": "Zeros foram tratados como preenchidos."},
            ])

            resumo.to_excel(writer, sheet_name="Resumo", index=False)
            df_cov.to_excel(writer, sheet_name="Cobertura", index=False)

        print(f"[OK] Excel salvo: {ARQ_COBERTURA_XLSX}", flush=True)

    except ModuleNotFoundError:
        print("[AVISO] openpyxl não instalado. O CSV foi salvo normalmente.", flush=True)
        print("[AVISO] Para gerar XLSX: pip install openpyxl", flush=True)

    print(f"[OK] CSV salvo: {ARQ_COBERTURA_CSV}", flush=True)

    return {
        "cobertura_csv": str(ARQ_COBERTURA_CSV),
        "cobertura_xlsx": str(ARQ_COBERTURA_XLSX) if ARQ_COBERTURA_XLSX.exists() else None,
        "variaveis_baixa_cobertura": int((df_cov["status_cobertura"] == "baixa cobertura").sum()),
        "variaveis_verificar": int((df_cov["status_cobertura"] == "verificar").sum()),
        "variaveis_boa_cobertura": int((df_cov["status_cobertura"] == "boa cobertura").sum()),
    }


# =============================================================================
# Relatório final
# =============================================================================

def salvar_relatorio(resultado):
    with ARQ_RELATORIO_JSON.open("w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2, default=str)

    with ARQ_RELATORIO_TXT.open("w", encoding="utf-8") as f:
        f.write("19 - BASE ANALÍTICA COMPLETA DO GCC-INDEX\n")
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

    print(f"[OK] Relatório JSON: {ARQ_RELATORIO_JSON}", flush=True)
    print(f"[OK] Relatório TXT: {ARQ_RELATORIO_TXT}", flush=True)


def main():
    inicio = time.time()
    garantir_pastas()

    resultado = {
        "data_processamento": agora(),
        "entradas": {
            "gexf": str(ARQ_GEXF),
            "base_analitica": str(ARQ_ANALITICA),
        },
    }

    resultado["extracao_gexf"] = extrair_nos_gexf()
    resultado["base_analitica_completa"] = criar_base_analitica_completa()
    resultado["cobertura"] = gerar_cobertura()

    resultado["tempo_total_min"] = round((time.time() - inicio) / 60, 2)

    salvar_relatorio(resultado)

    print_titulo("PROCESSAMENTO FINALIZADO")
    print(f"[OK] Base final: {ARQ_ANALITICA_COMPLETA}", flush=True)
    print(f"[OK] Tempo total: {resultado['tempo_total_min']} min", flush=True)


if __name__ == "__main__":
    main()

from pathlib import Path
import argparse
import time
from lxml import etree
import pyarrow as pa
import pyarrow.parquet as pq

from utils import (
    nfmt,
    gb,
    uso_memoria,
    agora_iso,
    substituir_se_existir,
    salvar_relatorios,
    print_titulo,
    print_linha,
)

# =============================================================================
# Caminhos do projeto
# =============================================================================

raiz = Path(__file__).resolve().parents[1]
arq_gexf = raiz / "dados" / "brutos" / "grafo_original.gexf"
pasta_intermediarios = raiz / "dados" / "intermediarios"
pasta_amostras = raiz / "dados" / "amostras"
pasta_relatorios = raiz / "resultados" / "relatorios"

# =============================================================================
# Estrutura dos Parquets de saída
# =============================================================================

schema_nos = pa.schema(
    [
        ("id_lattes", pa.string()),
        ("label", pa.string()),
        ("nome_grafo", pa.string()),
        ("total_publications", pa.int64()),
        ("atualizacao_cv", pa.string()),
        ("nascimento", pa.string()),
        ("nacionalidade", pa.string()),
        ("nome_em_citacoes", pa.string()),
        ("instituicao", pa.string()),
        ("orgao", pa.string()),
        ("unidade", pa.string()),
        ("pais", pa.string()),
        ("uf", pa.string()),
        ("cidade", pa.string()),
        ("primeira_grande_area", pa.string()),
        ("primeira_area", pa.string()),
    ]
)

schema_arestas = pa.schema(
    [
        ("id_aresta", pa.string()),
        ("source", pa.string()),
        ("target", pa.string()),
        ("weight", pa.float64()),
        ("type", pa.string()),
    ]
)

# O GEXF guarda os atributos por IDs internos. Este mapa traduz o nome original do atributo
# para o nome que será usado no Parquet.
mapa_atributos_nos = {
    "total_publications": "total_publications",
    "Nome": "nome_grafo",
    "Atualizacao-CV": "atualizacao_cv",
    "Nascimento": "nascimento",
    "Nacionalidade": "nacionalidade",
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

# =============================================================================
# Funções auxiliares
# =============================================================================

# remove o namespace XML da tag, porque o GEXF pode vir com tags no formato {namespace}node
def tag_local(tag):
    if "}" in tag:
        return tag.split("}", 1)[1]

    return tag

# libera elementos já processados da árvore XML para não deixar a memória crescer demais
def limpar_elemento(elemento):
    elemento.clear()
    pai = elemento.getparent()

    if pai is not None:
        while elemento.getprevious() is not None:
            del pai[0]

# converte valores numéricos vindos como texto no XML
def converter_int(valor):
    if valor is None:
        return None

    valor = str(valor).strip()

    if not valor:
        return None

    try:
        return int(float(valor))
    except ValueError:
        return None

# converte o peso da aresta para float quando ele existir
def converter_float(valor):
    if valor is None:
        return None

    valor = str(valor).strip()

    if not valor:
        return None

    try:
        return float(valor)
    except ValueError:
        return None

# cria o writer de Parquet e remove uma saída antiga se ela já existir
def criar_writer(caminho, schema):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(caminho)

    return pq.ParquetWriter(caminho, schema, compression="zstd")

# escreve um lote no Parquet; a extração é feita em lotes para segurar o uso de memória
def escrever_lote(writer, registros, schema):
    if not registros:
        return

    tabela = pa.Table.from_pylist(registros, schema=schema)
    writer.write_table(tabela)
    registros.clear()

# extrai os atributos internos de um nó do GEXF e devolve apenas os campos usados no projeto
def extrair_atributos_no(elemento, mapa_id_para_coluna):
    valores = {}

    for filho in elemento.iter():
        if tag_local(filho.tag) != "attvalue":
            continue

        atributo_id = filho.get("for")

        if atributo_id not in mapa_id_para_coluna:
            continue

        coluna = mapa_id_para_coluna[atributo_id]
        valor = filho.get("value")

        if coluna == "total_publications":
            valores[coluna] = converter_int(valor)
        else:
            valores[coluna] = valor

    return valores

# =============================================================================
# Extração do GEXF
# =============================================================================

# A extração usa iterparse para ler o XML incrementalmente.
# Isso é necessário porque o GEXF é grande e não deve ser carregado inteiro em memória.
def extrair_gexf(modo, max_nos_amostra, max_arestas_amostra, tamanho_lote, intervalo_status):
    if not arq_gexf.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_gexf}")

    if modo == "amostra":
        caminho_nos = pasta_amostras / "nos_amostra.parquet"
        caminho_arestas = pasta_amostras / "arestas_amostra.parquet"
    elif modo == "completo":
        caminho_nos = pasta_intermediarios / "nos_brutos.parquet"
        caminho_arestas = pasta_intermediarios / "arestas_brutas.parquet"
    else:
        raise ValueError("Modo inválido. Use 'amostra' ou 'completo'.")

    pasta_relatorios.mkdir(parents=True, exist_ok=True)

    print_titulo("EXTRAÇÃO INCREMENTAL DO GEXF")
    print(f"[INFO] Modo: {modo}", flush=True)
    print(f"[INFO] Entrada: {arq_gexf}", flush=True)
    print(f"[INFO] Tamanho entrada: {gb(arq_gexf.stat().st_size)}", flush=True)
    print(f"[INFO] Saída nós: {caminho_nos}", flush=True)
    print(f"[INFO] Saída arestas: {caminho_arestas}", flush=True)
    print(f"[INFO] Tamanho do lote: {nfmt(tamanho_lote)}", flush=True)
    print(f"[INFO] Intervalo de status: {nfmt(intervalo_status)}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio = time.time()

    mapa_id_para_coluna_no = {}

    total_nos_lidos = 0
    total_nos_escritos = 0
    total_arestas_lidas = 0
    total_arestas_escritas = 0

    buffer_nos = []
    buffer_arestas = []

    writer_nos = criar_writer(caminho_nos, schema_nos)
    writer_arestas = criar_writer(caminho_arestas, schema_arestas)

    contexto = etree.iterparse(
        str(arq_gexf),
        events=("start", "end"),
        recover=True,
        huge_tree=True,
    )

    try:
        for evento, elemento in contexto:
            if evento != "end":
                continue

            tag = tag_local(elemento.tag)

            # Primeiro o GEXF informa quais IDs internos correspondem a cada atributo de nó.
            if tag == "attribute":
                atributo_id = elemento.get("id")
                titulo = elemento.get("title")

                pai = elemento.getparent()
                classe_pai = pai.get("class") if pai is not None else None

                if classe_pai == "node" and atributo_id is not None:
                    if titulo in mapa_atributos_nos:
                        mapa_id_para_coluna_no[atributo_id] = mapa_atributos_nos[titulo]

                limpar_elemento(elemento)
                continue

            if tag == "node":
                total_nos_lidos += 1

                if modo == "completo" or total_nos_escritos < max_nos_amostra:
                    registro_no = {
                        "id_lattes": elemento.get("id"),
                        "label": elemento.get("label"),
                        "nome_grafo": None,
                        "total_publications": None,
                        "atualizacao_cv": None,
                        "nascimento": None,
                        "nacionalidade": None,
                        "nome_em_citacoes": None,
                        "instituicao": None,
                        "orgao": None,
                        "unidade": None,
                        "pais": None,
                        "uf": None,
                        "cidade": None,
                        "primeira_grande_area": None,
                        "primeira_area": None,
                    }

                    registro_no.update(extrair_atributos_no(elemento, mapa_id_para_coluna_no))

                    buffer_nos.append(registro_no)
                    total_nos_escritos += 1

                    if len(buffer_nos) >= tamanho_lote:
                        escrever_lote(writer_nos, buffer_nos, schema_nos)

                if total_nos_lidos % intervalo_status == 0:
                    tempo = time.time() - inicio
                    print(
                        f"[PROGRESSO] Nós lidos: {nfmt(total_nos_lidos)} | "
                        f"Nós escritos: {nfmt(total_nos_escritos)} | "
                        f"Arestas lidas: {nfmt(total_arestas_lidas)} | "
                        f"Tempo: {tempo / 60:.1f} min | "
                        f"{uso_memoria()}",
                        flush=True,
                    )

                limpar_elemento(elemento)
                continue

            if tag == "edge":
                total_arestas_lidas += 1

                if modo == "completo" or total_arestas_escritas < max_arestas_amostra:
                    registro_aresta = {
                        "id_aresta": elemento.get("id"),
                        "source": elemento.get("source"),
                        "target": elemento.get("target"),
                        "weight": converter_float(elemento.get("weight")),
                        "type": elemento.get("type"),
                    }

                    buffer_arestas.append(registro_aresta)
                    total_arestas_escritas += 1

                    if len(buffer_arestas) >= tamanho_lote:
                        escrever_lote(writer_arestas, buffer_arestas, schema_arestas)

                if total_arestas_lidas % intervalo_status == 0:
                    tempo = time.time() - inicio
                    print(
                        f"[PROGRESSO] Nós lidos: {nfmt(total_nos_lidos)} | "
                        f"Arestas lidas: {nfmt(total_arestas_lidas)} | "
                        f"Arestas escritas: {nfmt(total_arestas_escritas)} | "
                        f"Tempo: {tempo / 60:.1f} min | "
                        f"{uso_memoria()}",
                        flush=True,
                    )

                limpar_elemento(elemento)

                if (
                    modo == "amostra"
                    and total_nos_escritos >= max_nos_amostra
                    and total_arestas_escritas >= max_arestas_amostra
                ):
                    print("[INFO] Limite da amostra atingido. Interrompendo leitura.", flush=True)
                    break

    finally:
        escrever_lote(writer_nos, buffer_nos, schema_nos)
        escrever_lote(writer_arestas, buffer_arestas, schema_arestas)

        writer_nos.close()
        writer_arestas.close()

        print("[OK] Arquivos Parquet fechados corretamente.", flush=True)

    tempo_total = time.time() - inicio
    tamanho_nos = caminho_nos.stat().st_size if caminho_nos.exists() else 0
    tamanho_arestas = caminho_arestas.stat().st_size if caminho_arestas.exists() else 0

    resultado = {
        "data_processamento": agora_iso(),
        "modo": modo,
        "arquivo_entrada": str(arq_gexf),
        "arquivo_saida_nos": str(caminho_nos),
        "arquivo_saida_arestas": str(caminho_arestas),
        "total_nos_lidos": total_nos_lidos,
        "total_nos_escritos": total_nos_escritos,
        "total_arestas_lidas": total_arestas_lidas,
        "total_arestas_escritas": total_arestas_escritas,
        "tamanho_saida_nos_gb": gb(tamanho_nos),
        "tamanho_saida_arestas_gb": gb(tamanho_arestas),
        "tempo_total_segundos": round(tempo_total, 2),
        "atributos_nos_extraidos": mapa_atributos_nos,
    }

    print_titulo("RESUMO DA EXTRAÇÃO")
    print(f"Nós lidos:          {nfmt(total_nos_lidos)}", flush=True)
    print(f"Nós escritos:       {nfmt(total_nos_escritos)}", flush=True)
    print(f"Arestas lidas:      {nfmt(total_arestas_lidas)}", flush=True)
    print(f"Arestas escritas:   {nfmt(total_arestas_escritas)}", flush=True)
    print(f"Tamanho nós:        {gb(tamanho_nos)}", flush=True)
    print(f"Tamanho arestas:    {gb(tamanho_arestas)}", flush=True)
    print(f"Tempo total:        {tempo_total / 60:.1f} min", flush=True)
    print(f"{uso_memoria()}", flush=True)

    return resultado


# =============================================================================
# Relatórios e argumentos
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    sufixo = resultado["modo"]

    caminho_json = pasta_relatorios / f"extracao_gexf_{sufixo}.json"
    caminho_txt = pasta_relatorios / f"extracao_gexf_{sufixo}.txt"

    resumo = {
        "Data": resultado["data_processamento"],
        "Modo": resultado["modo"],
        "Entrada": resultado["arquivo_entrada"],
        "Saída nós": resultado["arquivo_saida_nos"],
        "Saída arestas": resultado["arquivo_saida_arestas"],
        "Nós lidos": resultado["total_nos_lidos"],
        "Nós escritos": resultado["total_nos_escritos"],
        "Arestas lidas": resultado["total_arestas_lidas"],
        "Arestas escritas": resultado["total_arestas_escritas"],
        "Tamanho nós": resultado["tamanho_saida_nos_gb"],
        "Tamanho arestas": resultado["tamanho_saida_arestas_gb"],
        "Tempo total segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("ATRIBUTOS DE NÓS EXTRAÍDOS", resultado["atributos_nos_extraidos"]),
    ]

    salvar_relatorios(
        caminho_txt,
        caminho_json,
        "RELATÓRIO DE EXTRAÇÃO INCREMENTAL DO GEXF",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )


def parse_args():
    parser = argparse.ArgumentParser(
        description="Extrai nós e arestas de um arquivo GEXF grande para Parquet."
    )

    parser.add_argument(
        "--modo",
        choices=["amostra", "completo"],
        required=True,
        help="Modo de execução: amostra ou completo.",
    )

    parser.add_argument(
        "--max-nos-amostra",
        type=int,
        default=5_000,
        help="Quantidade máxima de nós escritos no modo amostra.",
    )

    parser.add_argument(
        "--max-arestas-amostra",
        type=int,
        default=5_000,
        help="Quantidade máxima de arestas escritas no modo amostra.",
    )

    parser.add_argument(
        "--tamanho-lote",
        type=int,
        default=100_000,
        help="Quantidade de registros por lote de escrita em Parquet.",
    )

    parser.add_argument(
        "--intervalo-status",
        type=int,
        default=100_000,
        help="Intervalo de impressão de status.",
    )

    return parser.parse_args()


def main():
    args = parse_args()

    resultado = extrair_gexf(
        modo=args.modo,
        max_nos_amostra=args.max_nos_amostra,
        max_arestas_amostra=args.max_arestas_amostra,
        tamanho_lote=args.tamanho_lote,
        intervalo_status=args.intervalo_status,
    )

    salvar_relatorio_etapa(resultado)
    print_titulo("FIM DA EXTRAÇÃO DO GEXF")


if __name__ == "__main__":
    main()

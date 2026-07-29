from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path
import csv
import json
import math
import os
import shutil
import time

from lxml import etree
import pyarrow as pa
import pyarrow.parquet as pq

from utils import (
    nfmt,
    print_linha,
    print_titulo,
    salvar_relatorios,
    uso_memoria,
)


# =============================================================================
# Etapa 24 — extração temporal das arestas do GEXF
# =============================================================================
#
# O GEXF completo da Rede Lattes é grande demais para ser aberto com NetworkX.
# Por isso, o script usa leitura incremental de XML e grava vários arquivos
# Parquet pequenos dentro de uma pasta de saída.
#
# O modo temporal padrão grava apenas o primeiro ano observado de cada spell, em
# vez de expandir um spell 2010--2020 para 2010, 2011, ..., 2020. Isso reduz
# muito o volume intermediário e é suficiente para a etapa seguinte, porque o
# cálculo acumulado usa o primeiro ano de coautoria de cada par de autores.
#
# Saída principal:
#   dados/intermediarios/arestas_temporais.parquet/
#
# Observação:
#   A saída principal é uma PASTA com arquivos part-*.parquet. O DuckDB lê essa
#   pasta normalmente com read_parquet('dados/intermediarios/arestas_temporais.parquet'),
#   então o script 27 consome a saída sem precisar de tratamento especial.
# =============================================================================

RAIZ = Path(__file__).resolve().parents[1]

ARQ_GEXF = Path(
    os.getenv(
        "GCC24_GEXF",
        str(RAIZ / "dados" / "brutos" / "grafo_original.gexf"),
    )
)

# Pasta de saída. O nome termina em .parquet mesmo sendo pasta, porque o DuckDB
# lê arquivo único e pasta particionada da mesma forma.
ARQ_SAIDA = RAIZ / "dados" / "intermediarios" / "arestas_temporais.parquet"

# Saída em arquivo único, usada antes da escrita em partes. Se existir, é removida
# para não sobrar base duplicada ocupando espaço.
ARQ_RAW_ANTIGO = RAIZ / "dados" / "intermediarios" / "arestas_temporais_raw.parquet"

PASTA_RELATORIOS = RAIZ / "resultados" / "relatorios_numerados"
PASTA_TABELAS = RAIZ / "resultados" / "tabelas" / "24_gcc_temporal"

ARQ_RELATORIO_JSON = PASTA_RELATORIOS / "24_extracao_arestas_temporais_gexf.json"
ARQ_RELATORIO_TXT = PASTA_RELATORIOS / "24_extracao_arestas_temporais_gexf.txt"
ARQ_CHECKPOINT = PASTA_RELATORIOS / "24_extracao_arestas_temporais_checkpoint.json"
ARQ_RELATORIO_23 = PASTA_RELATORIOS / "23_spells_temporais_gexf_original.json"
ARQ_TABELA_ANO = PASTA_TABELAS / "24_01_arestas_temporais_por_ano.csv"

# Lote pequeno de propósito: a extração roda em máquina comum, sem cluster.
TAMANHO_LOTE = int(os.getenv("GCC24_BATCH_SIZE", "50000"))
LOG_A_CADA_ARESTAS = int(os.getenv("GCC24_LOG_EVERY", "100000"))
RETOMAR_EXECUCAO = os.getenv("GCC24_RESUME", "0") == "1"

# "primeiro_ano" salva só o primeiro ano do spell e é o modo usado no trabalho.
# "expandido" conta a aresta como ativa em todos os anos do intervalo, mas gera
# um volume intermediário bem maior.
MODO_TEMPORAL = os.getenv("GCC24_MODO_TEMPORAL", "primeiro_ano").strip().lower()

# Recurso útil para teste rápido. Exemplo no PowerShell:
#   $env:GCC24_MAX_EDGES="100000"
MAX_ARESTAS = os.getenv("GCC24_MAX_EDGES")
MAX_ARESTAS = int(MAX_ARESTAS) if MAX_ARESTAS else None

COMPRESSAO_PARQUET = os.getenv("GCC24_COMPRESSION", "zstd")

SCHEMA_ARESTAS_TEMPORAIS = pa.schema(
    [
        ("id_aresta", pa.string()),
        ("source", pa.string()),
        ("target", pa.string()),
        ("weight", pa.float64()),
        ("ano", pa.int16()),
    ]
)


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def nome_local(tag: str) -> str:
    """Remove namespace XML da tag, quando existir."""
    return tag.split("}", 1)[1] if "}" in tag else tag


def limpar_elemento_xml(elemento) -> None:
    """Libera partes do XML que o parser incremental já terminou de ler."""
    elemento.clear()

    while elemento.getprevious() is not None:
        del elemento.getparent()[0]


def converter_ano(valor) -> int | None:
    """Converte atributo temporal do GEXF para ano inteiro."""
    if valor is None:
        return None

    texto = str(valor).strip()
    if not texto:
        return None

    try:
        numero = float(texto.replace(",", "."))
    except Exception:
        return None

    if not math.isfinite(numero):
        return None

    return int(numero)


def carregar_contagem_esperada_spells() -> int | None:
    """Lê a contagem de spells do relatório 23, quando ele existir."""
    if not ARQ_RELATORIO_23.exists():
        return None

    with ARQ_RELATORIO_23.open("r", encoding="utf-8") as arquivo:
        relatorio = json.load(arquivo)

    return relatorio.get("spell_by_parent", {}).get("edge")


def carregar_checkpoint() -> dict:
    """Carrega o checkpoint de uma execução anterior."""
    if not RETOMAR_EXECUCAO or not ARQ_CHECKPOINT.exists():
        return {}

    with ARQ_CHECKPOINT.open("r", encoding="utf-8") as arquivo:
        return json.load(arquivo)


def salvar_checkpoint(dados: dict) -> None:
    """Salva progresso de forma simples, para permitir retomada manual."""
    tmp = ARQ_CHECKPOINT.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2)
    tmp.replace(ARQ_CHECKPOINT)


def indice_part(caminho: Path) -> int | None:
    """Extrai o número de um arquivo part-000123.parquet."""
    nome = caminho.name
    if not nome.startswith("part-") or not nome.endswith(".parquet"):
        return None

    try:
        return int(nome.removeprefix("part-").removesuffix(".parquet"))
    except ValueError:
        return None


def limpar_partes_nao_confirmadas(proximo_part: int) -> None:
    """Remove arquivos que podem ter sobrado após interrupção da execução."""
    if not ARQ_SAIDA.exists() or not ARQ_SAIDA.is_dir():
        return

    for caminho in ARQ_SAIDA.glob("part-*.parquet"):
        idx = indice_part(caminho)
        if idx is not None and idx >= proximo_part:
            caminho.unlink()

    for caminho in ARQ_SAIDA.glob("_tmp_part-*.parquet"):
        caminho.unlink()


def preparar_saida(checkpoint: dict) -> tuple[int, int]:
    """Prepara pastas de saída e retorna arestas a pular e próximo part."""
    ARQ_SAIDA.parent.mkdir(parents=True, exist_ok=True)
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)
    PASTA_TABELAS.mkdir(parents=True, exist_ok=True)

    if ARQ_RAW_ANTIGO.exists() and not RETOMAR_EXECUCAO:
        ARQ_RAW_ANTIGO.unlink()

    if RETOMAR_EXECUCAO and checkpoint:
        arestas_a_pular = int(checkpoint.get("arestas_lidas", 0))
        proximo_part = int(checkpoint.get("proximo_part", 0))

        if ARQ_SAIDA.exists() and ARQ_SAIDA.is_file():
            raise RuntimeError(
                "A saída atual é um arquivo Parquet único da versão anterior. "
                "Para retomar a execução em partes, apague esse arquivo ou rode sem GCC24_RESUME."
            )

        ARQ_SAIDA.mkdir(parents=True, exist_ok=True)
        limpar_partes_nao_confirmadas(proximo_part)
        return arestas_a_pular, proximo_part

    # Execução nova: remove saídas antigas para evitar mistura de resultados.
    if ARQ_SAIDA.exists():
        if ARQ_SAIDA.is_dir():
            shutil.rmtree(ARQ_SAIDA)
        else:
            ARQ_SAIDA.unlink()

    for caminho in [ARQ_TABELA_ANO, ARQ_RELATORIO_JSON, ARQ_RELATORIO_TXT, ARQ_CHECKPOINT]:
        if caminho.exists():
            caminho.unlink()

    ARQ_SAIDA.mkdir(parents=True, exist_ok=True)
    return 0, 0


def criar_lote_vazio() -> dict[str, list]:
    return {
        "id_aresta": [],
        "source": [],
        "target": [],
        "weight": [],
        "ano": [],
    }


def adicionar_registro(
    lote: dict[str, list],
    id_aresta: str | None,
    source: str | None,
    target: str | None,
    weight: float | None,
    ano: int,
) -> None:
    lote["id_aresta"].append(id_aresta)
    lote["source"].append(source)
    lote["target"].append(target)
    lote["weight"].append(weight)
    lote["ano"].append(ano)


def tamanho_lote(lote: dict[str, list]) -> int:
    return len(lote["ano"])


def limpar_lote(lote: dict[str, list]) -> None:
    for valores in lote.values():
        valores.clear()


def salvar_lote(lote: dict[str, list], proximo_part: int) -> tuple[int, int]:
    """Grava um lote em um arquivo Parquet independente."""
    qtd = tamanho_lote(lote)
    if qtd == 0:
        return 0, proximo_part

    tabela = pa.Table.from_pydict(lote, schema=SCHEMA_ARESTAS_TEMPORAIS)

    tmp = ARQ_SAIDA / f"_tmp_part-{proximo_part:06d}.parquet"
    destino = ARQ_SAIDA / f"part-{proximo_part:06d}.parquet"

    pq.write_table(
        tabela,
        tmp,
        compression=COMPRESSAO_PARQUET,
        use_dictionary=True,
    )
    tmp.replace(destino)

    limpar_lote(lote)
    return qtd, proximo_part + 1


def normalizar_intervalo(ano_inicio: int | None, ano_fim: int | None) -> tuple[int, int] | None:
    """Padroniza o intervalo temporal de um spell."""
    if ano_inicio is None and ano_fim is None:
        return None

    if ano_inicio is None:
        ano_inicio = ano_fim
    if ano_fim is None:
        ano_fim = ano_inicio

    if ano_inicio is None or ano_fim is None:
        return None

    if ano_fim < ano_inicio:
        ano_inicio, ano_fim = ano_fim, ano_inicio

    return ano_inicio, ano_fim


def atributos_temporais(elemento) -> tuple[int | None, int | None]:
    """Obtém início/fim de spell ou edge, aceitando variantes comuns do GEXF."""
    ano_inicio = converter_ano(elemento.get("start"))
    ano_fim = converter_ano(elemento.get("end"))

    # Algumas exportações usam atributos abertos. Para a análise anual, o ano é
    # discretizado; por isso, eles entram como alternativa quando start/end faltam.
    if ano_inicio is None:
        ano_inicio = converter_ano(elemento.get("startopen"))
    if ano_fim is None:
        ano_fim = converter_ano(elemento.get("endopen"))

    return ano_inicio, ano_fim


def extrair_intervalos_aresta(edge) -> tuple[list[tuple[int, int]], int]:
    """Extrai intervalos temporais associados a uma aresta."""
    intervalos = []
    spells_lidos = 0

    for filho in edge.iter():
        if nome_local(filho.tag) != "spell":
            continue

        spells_lidos += 1
        inicio, fim = atributos_temporais(filho)
        intervalo = normalizar_intervalo(inicio, fim)
        if intervalo is not None:
            intervalos.append(intervalo)

    # Fallback: alguns GEXF colocam start/end diretamente na aresta.
    if spells_lidos == 0:
        inicio, fim = atributos_temporais(edge)
        intervalo = normalizar_intervalo(inicio, fim)
        if intervalo is not None:
            intervalos.append(intervalo)

    return intervalos, spells_lidos


def anos_a_gravar(ano_inicio: int, ano_fim: int) -> range:
    """Define quais anos serão materializados no Parquet."""
    if MODO_TEMPORAL == "primeiro_ano":
        return range(ano_inicio, ano_inicio + 1)

    if MODO_TEMPORAL == "expandido":
        return range(ano_inicio, ano_fim + 1)

    raise ValueError(
        "GCC24_MODO_TEMPORAL inválido. Use 'primeiro_ano' ou 'expandido'."
    )


def salvar_tabela_por_ano(contagem_por_ano: Counter) -> list[dict]:
    """Salva uma tabela simples para conferência da extração."""
    linhas = [
        {"ano": ano, "arestas_ano": qtd}
        for ano, qtd in sorted(contagem_por_ano.items())
    ]

    with ARQ_TABELA_ANO.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=["ano", "arestas_ano"])
        escritor.writeheader()
        escritor.writerows(linhas)

    return linhas


def extrair_arestas_temporais() -> None:
    if not ARQ_GEXF.exists():
        raise FileNotFoundError(
            "GEXF não encontrado. Coloque o arquivo completo em "
            f"{ARQ_GEXF} ou defina a variável GCC24_GEXF."
        )

    checkpoint = carregar_checkpoint()
    arestas_a_pular, proximo_part = preparar_saida(checkpoint)

    print_titulo("EXTRAÇÃO TEMPORAL DAS ARESTAS DO GEXF")
    print(f"[INFO] Entrada: {ARQ_GEXF}", flush=True)
    print(f"[INFO] Saída: {ARQ_SAIDA}", flush=True)
    print(f"[INFO] Modo temporal: {MODO_TEMPORAL}", flush=True)
    print(f"[INFO] Tamanho do lote: {nfmt(TAMANHO_LOTE)} linhas", flush=True)
    print(f"[INFO] Retomar execução: {RETOMAR_EXECUCAO}", flush=True)
    if arestas_a_pular:
        print(f"[INFO] Arestas já confirmadas no checkpoint: {nfmt(arestas_a_pular)}", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)

    inicio = time.time()

    lote = criar_lote_vazio()
    contagem_por_ano = Counter()
    amostras = []

    arestas_lidas = 0
    arestas_processadas = 0
    nos_descartados = 0
    total_spells = 0
    total_spells_sem_ano = 0
    total_intervalos = 0
    total_intervalos_com_duracao = 0
    linhas_gravadas = 0
    ano_min = None
    ano_max = None

    contexto = etree.iterparse(
        str(ARQ_GEXF),
        events=("end",),
        recover=True,
        huge_tree=True,
    )

    for _, elemento in contexto:
        local = nome_local(elemento.tag)

        # A seção de nós vem antes da seção de arestas em muitos GEXF. Limpar os
        # nós é importante para não carregar 1,4 milhão de elementos sem uso aqui.
        if local == "node":
            nos_descartados += 1
            limpar_elemento_xml(elemento)
            continue

        if local != "edge":
            continue

        arestas_lidas += 1

        if arestas_lidas <= arestas_a_pular:
            limpar_elemento_xml(elemento)
            continue

        id_aresta = elemento.get("id")
        source = elemento.get("source")
        target = elemento.get("target")

        try:
            weight = float(elemento.get("weight")) if elemento.get("weight") is not None else None
        except Exception:
            weight = None

        intervalos, spells_lidos = extrair_intervalos_aresta(elemento)
        total_spells += spells_lidos

        if not intervalos:
            total_spells_sem_ano += max(spells_lidos, 1)

        for ano_inicio, ano_fim in intervalos:
            total_intervalos += 1

            if ano_inicio != ano_fim:
                total_intervalos_com_duracao += 1

            for ano in anos_a_gravar(ano_inicio, ano_fim):
                adicionar_registro(lote, id_aresta, source, target, weight, ano)
                contagem_por_ano[ano] += 1

                ano_min = ano if ano_min is None else min(ano_min, ano)
                ano_max = ano if ano_max is None else max(ano_max, ano)

                if len(amostras) < 10:
                    amostras.append(
                        {
                            "id_aresta": id_aresta,
                            "source": source,
                            "target": target,
                            "weight": weight,
                            "ano": ano,
                        }
                    )

        arestas_processadas += 1

        if tamanho_lote(lote) >= TAMANHO_LOTE:
            qtd, proximo_part = salvar_lote(lote, proximo_part)
            linhas_gravadas += qtd

            salvar_checkpoint(
                {
                    "status": "em_andamento",
                    "atualizado_em": agora(),
                    "arestas_lidas": arestas_lidas,
                    "arestas_processadas": arestas_processadas,
                    "linhas_gravadas": linhas_gravadas,
                    "proximo_part": proximo_part,
                    "modo_temporal": MODO_TEMPORAL,
                    "saida": str(ARQ_SAIDA),
                }
            )

        if arestas_lidas % LOG_A_CADA_ARESTAS == 0:
            print(
                "[INFO] "
                f"Arestas lidas: {nfmt(arestas_lidas)} | "
                f"processadas nesta execução: {nfmt(arestas_processadas)} | "
                f"linhas gravadas: {nfmt(linhas_gravadas)} | "
                f"parts: {nfmt(proximo_part)} | "
                f"{uso_memoria()}",
                flush=True,
            )

        limpar_elemento_xml(elemento)

        if MAX_ARESTAS is not None and arestas_lidas >= MAX_ARESTAS:
            print(f"[AVISO] Execução interrompida por GCC24_MAX_EDGES={MAX_ARESTAS}.", flush=True)
            break

    qtd, proximo_part = salvar_lote(lote, proximo_part)
    linhas_gravadas += qtd

    distribuicao_por_ano = salvar_tabela_por_ano(contagem_por_ano)
    spells_esperados = carregar_contagem_esperada_spells()

    resultado = {
        "gerado_em": agora(),
        "modo_temporal": MODO_TEMPORAL,
        "observacao_modo_temporal": (
            "No modo primeiro_ano, cada spell gera somente o primeiro ano observado. "
            "Esse modo é suficiente para o cálculo acumulado do script 27."
            if MODO_TEMPORAL == "primeiro_ano"
            else "No modo expandido, cada intervalo é materializado em todos os anos."
        ),
        "entradas": {
            "gexf": str(ARQ_GEXF),
            "relatorio_23": str(ARQ_RELATORIO_23) if ARQ_RELATORIO_23.exists() else None,
        },
        "saidas": {
            "arestas_temporais": str(ARQ_SAIDA),
            "tabela_ano": str(ARQ_TABELA_ANO),
            "checkpoint": str(ARQ_CHECKPOINT),
        },
        "parametros": {
            "tamanho_lote": TAMANHO_LOTE,
            "log_a_cada_arestas": LOG_A_CADA_ARESTAS,
            "retomar_execucao": RETOMAR_EXECUCAO,
            "max_arestas": MAX_ARESTAS,
            "compressao_parquet": COMPRESSAO_PARQUET,
        },
        "contagens": {
            "nos_descartados": nos_descartados,
            "arestas_lidas": arestas_lidas,
            "arestas_processadas_nesta_execucao": arestas_processadas,
            "spells_arestas_observados_nesta_execucao": total_spells,
            "spells_arestas_relatorio_23": spells_esperados,
            "intervalos_temporais_validos": total_intervalos,
            "intervalos_com_duracao_maior_que_um_ano": total_intervalos_com_duracao,
            "spells_sem_ano_nesta_execucao": total_spells_sem_ano,
            "linhas_gravadas_nesta_execucao": linhas_gravadas,
            "arquivos_parquet_gerados": proximo_part,
        },
        "periodo": {
            "ano_min": ano_min,
            "ano_max": ano_max,
        },
        "validacoes": {
            "usa_networkx_read_gexf": False,
            "nao_executa_select_distinct_global": True,
            "saida_em_partes_compativel_com_duckdb": True,
            "modo_primeiro_ano": MODO_TEMPORAL == "primeiro_ano",
            "spells_bate_relatorio_23": (
                None
                if spells_esperados is None or RETOMAR_EXECUCAO
                else total_spells == spells_esperados
            ),
        },
        "distribuicao_por_ano": distribuicao_por_ano,
        "amostras": amostras,
        "tempo_execucao_segundos": round(time.time() - inicio, 1),
    }

    resumo = {
        "Entrada": str(ARQ_GEXF),
        "Saída": str(ARQ_SAIDA),
        "Modo temporal": MODO_TEMPORAL,
        "Arestas lidas": nfmt(arestas_lidas),
        "Linhas gravadas nesta execução": nfmt(linhas_gravadas),
        "Arquivos Parquet": nfmt(proximo_part),
        "Ano mínimo": ano_min,
        "Ano máximo": ano_max,
        "Tempo": f"{resultado['tempo_execucao_segundos']:.1f}s",
    }

    salvar_relatorios(
        ARQ_RELATORIO_TXT,
        ARQ_RELATORIO_JSON,
        "RELATÓRIO 24 — EXTRAÇÃO TEMPORAL DAS ARESTAS DO GEXF",
        resultado,
        resumo,
        [
            ("PARÂMETROS", resultado["parametros"]),
            ("VALIDAÇÕES", resultado["validacoes"]),
            ("DISTRIBUIÇÃO POR ANO", distribuicao_por_ano),
            ("AMOSTRAS", amostras),
        ],
    )

    salvar_checkpoint(
        {
            "status": "finalizado",
            "atualizado_em": agora(),
            "arestas_lidas": arestas_lidas,
            "arestas_processadas": arestas_processadas,
            "linhas_gravadas": linhas_gravadas,
            "proximo_part": proximo_part,
            "modo_temporal": MODO_TEMPORAL,
            "saida": str(ARQ_SAIDA),
        }
    )

    print_linha()
    print("[OK] Extração temporal finalizada.", flush=True)
    print(f"[OK] Saída: {ARQ_SAIDA}", flush=True)
    print("[OK] Próxima etapa: script 27.", flush=True)


if __name__ == "__main__":
    extrair_arestas_temporais()

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime
import json
import re
import time
import unicodedata

import pyarrow as pa
import pyarrow.parquet as pq
import psutil
import gender_guesser.detector as gender
from br_gender.base import br_gender_info


RAIZ_PROJETO = Path(__file__).resolve().parents[1]

CAMINHO_BASE_GENERO_MINIMA = (
    RAIZ_PROJETO / "dados" / "intermediarios" / "base_genero_minima.parquet"
)

CAMINHO_NOMES_INFERIDOS = (
    RAIZ_PROJETO / "dados" / "intermediarios" / "diagnostico_primeiros_nomes_inferidos.parquet"
)

CAMINHO_DIAGNOSTICO_COMPLETO = (
    RAIZ_PROJETO / "dados" / "intermediarios" / "diagnostico_genero_metodo_completo.parquet"
)

CAMINHO_RELATORIO_TXT = (
    RAIZ_PROJETO / "resultados" / "relatorios" / "diagnostico_inferencia_genero_base_completa.txt"
)

CAMINHO_RELATORIO_JSON = (
    RAIZ_PROJETO / "resultados" / "relatorios" / "diagnostico_inferencia_genero_base_completa.json"
)


TAMANHO_LOTE_LEITURA = 250_000
INTERVALO_STATUS = 1_000_000

# Se quiser gerar só o resumo por primeiro nome e não a base linha a linha,
# mude para False.
GERAR_DIAGNOSTICO_COMPLETO = True


SCHEMA_NOMES = pa.schema(
    [
        ("primeiro_nome", pa.string()),
        ("qtd_ocorrencias", pa.int64()),
        ("qtd_original_F", pa.int64()),
        ("qtd_original_M", pa.int64()),
        ("qtd_original_Amb", pa.int64()),
        ("qtd_original_NI", pa.int64()),
        ("genero_br", pa.string()),
        ("resultado_br_raw", pa.string()),
        ("genero_internacional", pa.string()),
        ("resultado_internacional_raw", pa.string()),
        ("genero_metodo_cascata", pa.string()),
        ("metodo_cascata", pa.string()),
    ]
)


SCHEMA_DIAGNOSTICO = pa.schema(
    [
        ("id_lattes", pa.string()),
        ("nome_base_genero", pa.string()),
        ("primeiro_nome", pa.string()),
        ("genero_original", pa.string()),
        ("genero_raw", pa.string()),
        ("genero_br", pa.string()),
        ("resultado_br_raw", pa.string()),
        ("genero_internacional", pa.string()),
        ("resultado_internacional_raw", pa.string()),
        ("genero_metodo_cascata", pa.string()),
        ("metodo_cascata", pa.string()),
        ("comparacao_original_vs_metodo", pa.string()),
    ]
)


def formatar_numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def formatar_gb(valor_bytes: int) -> str:
    return f"{valor_bytes / (1024 ** 3):.2f} GB"


def status_memoria() -> str:
    memoria = psutil.virtual_memory()
    return (
        f"RAM usada: {memoria.percent:.1f}% | "
        f"RAM disponivel: {formatar_gb(memoria.available)}"
    )


def remover_acentos(texto: str) -> str:
    texto_norm = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in texto_norm if not unicodedata.combining(c))


def extrair_primeiro_nome(nome_completo: str | None) -> str:
    if nome_completo is None:
        return ""

    nome = str(nome_completo).strip()
    nome = re.sub(r"\s+", " ", nome)
    nome = nome.strip(" '\".,;:-_")

    if not nome:
        return ""

    primeiro_nome = nome.split(" ")[0]
    primeiro_nome = primeiro_nome.strip(" '\".,;:-_")

    return primeiro_nome


def normalizar_nome_para_inferencia(nome: str) -> str:
    nome = str(nome).strip()
    nome = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", nome)
    return nome


def mapear_br_gender(resultado: str | None) -> str:
    if resultado is None:
        return "NI"

    valor = str(resultado).strip().lower()

    if valor in {"female", "famele"}:
        return "F"

    if valor == "male":
        return "M"

    if valor == "unisex":
        return "Amb"

    return "NI"


def mapear_gender_guesser(resultado: str | None) -> str:
    if resultado is None:
        return "NI"

    valor = str(resultado).strip().lower()

    if valor in {"female", "mostly_female"}:
        return "F"

    if valor in {"male", "mostly_male"}:
        return "M"

    if valor == "andy":
        return "Amb"

    return "NI"


def inferir_br_gender(primeiro_nome: str) -> tuple[str, str]:
    if not primeiro_nome:
        return "NI", "vazio"

    nome = normalizar_nome_para_inferencia(primeiro_nome)

    if not nome:
        return "NI", "vazio"

    resultado_raw = br_gender_info.get_gender(nome)
    genero = mapear_br_gender(resultado_raw)

    if genero != "NI":
        return genero, str(resultado_raw)

    nome_sem_acento = remover_acentos(nome)

    if nome_sem_acento != nome:
        resultado_raw = br_gender_info.get_gender(nome_sem_acento)
        genero = mapear_br_gender(resultado_raw)

        if genero != "NI":
            return genero, str(resultado_raw)

    return "NI", str(resultado_raw)


def inferir_gender_guesser(
    primeiro_nome: str,
    detector: gender.Detector,
) -> tuple[str, str]:
    if not primeiro_nome:
        return "NI", "vazio"

    nome = normalizar_nome_para_inferencia(primeiro_nome)

    if not nome:
        return "NI", "vazio"

    resultado_raw = detector.get_gender(nome)
    genero = mapear_gender_guesser(resultado_raw)

    if genero != "NI":
        return genero, str(resultado_raw)

    nome_sem_acento = remover_acentos(nome)

    if nome_sem_acento != nome:
        resultado_raw = detector.get_gender(nome_sem_acento)
        genero = mapear_gender_guesser(resultado_raw)

        if genero != "NI":
            return genero, str(resultado_raw)

    return "NI", str(resultado_raw)


def classificar_metodo_cascata(
    genero_br: str,
    genero_internacional: str,
) -> tuple[str, str]:
    if genero_br in {"F", "M"}:
        return genero_br, "br_gender"

    if genero_br == "Amb":
        return "Amb", "br_gender_unisex"

    if genero_internacional in {"F", "M"}:
        return genero_internacional, "gender_guesser"

    if genero_internacional == "Amb":
        return "Amb", "gender_guesser_ambiguous"

    return "NI", "nao_identificado"


def classificar_comparacao(genero_original: str, genero_metodo: str) -> str:
    original = genero_original or "NI"
    metodo = genero_metodo or "NI"
    return f"original_{original}_metodo_{metodo}"


def coletar_primeiros_nomes() -> tuple[dict, dict]:
    """
    Primeira passagem pela base:
    - extrai primeiro nome;
    - conta ocorrências;
    - conta distribuição do gênero original por primeiro nome.
    """
    if not CAMINHO_BASE_GENERO_MINIMA.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {CAMINHO_BASE_GENERO_MINIMA}")

    print("=" * 80, flush=True)
    print("DIAGNOSTICO DE INFERENCIA DE GENERO NA BASE COMPLETA", flush=True)
    print("=" * 80, flush=True)
    print(f"[INFO] Entrada: {CAMINHO_BASE_GENERO_MINIMA}", flush=True)
    print(f"[INFO] {status_memoria()}", flush=True)

    inicio = time.time()

    parquet = pq.ParquetFile(CAMINHO_BASE_GENERO_MINIMA)

    nomes = defaultdict(
        lambda: {
            "qtd_ocorrencias": 0,
            "qtd_original_F": 0,
            "qtd_original_M": 0,
            "qtd_original_Amb": 0,
            "qtd_original_NI": 0,
        }
    )

    contagem_original = Counter()
    total_linhas = 0

    print("[INFO] Coletando primeiros nomes únicos...", flush=True)

    for batch in parquet.iter_batches(
        batch_size=TAMANHO_LOTE_LEITURA,
        columns=["nome_base_genero", "genero", "genero_raw"],
    ):
        dados = batch.to_pydict()

        nomes_completos = dados["nome_base_genero"]
        generos = dados["genero"]

        for nome_completo, genero_original in zip(nomes_completos, generos):
            total_linhas += 1

            primeiro_nome = extrair_primeiro_nome(nome_completo)
            genero_original = genero_original or "NI"

            info = nomes[primeiro_nome]
            info["qtd_ocorrencias"] += 1

            if genero_original == "F":
                info["qtd_original_F"] += 1
            elif genero_original == "M":
                info["qtd_original_M"] += 1
            elif genero_original == "Amb":
                info["qtd_original_Amb"] += 1
            else:
                info["qtd_original_NI"] += 1

            contagem_original[genero_original] += 1

        if total_linhas % INTERVALO_STATUS == 0:
            tempo = time.time() - inicio
            print(
                "[PROGRESSO] "
                f"Linhas lidas: {formatar_numero(total_linhas)} | "
                f"Primeiros nomes únicos: {formatar_numero(len(nomes))} | "
                f"Tempo: {tempo / 60:.1f} min | "
                f"{status_memoria()}",
                flush=True,
            )

    tempo = time.time() - inicio

    print("[OK] Coleta de primeiros nomes concluida.", flush=True)
    print(f"[OK] Linhas lidas: {formatar_numero(total_linhas)}", flush=True)
    print(f"[OK] Primeiros nomes únicos: {formatar_numero(len(nomes))}", flush=True)
    print(f"[OK] Tempo: {tempo / 60:.1f} min", flush=True)
    print(f"[OK] {status_memoria()}", flush=True)

    resumo = {
        "total_linhas": total_linhas,
        "total_primeiros_nomes_unicos": len(nomes),
        "contagem_genero_original": dict(contagem_original),
    }

    return nomes, resumo


def inferir_primeiros_nomes(nomes: dict) -> tuple[dict, dict]:
    """
    Roda br-gender e, quando necessário, gender-guesser para cada primeiro nome único.
    """
    print("\n" + "=" * 80, flush=True)
    print("INFERINDO GENERO POR PRIMEIRO NOME UNICO", flush=True)
    print("=" * 80, flush=True)

    inicio = time.time()

    detector_internacional = gender.Detector(case_sensitive=False)

    lookup = {}

    contagem_br_por_nome = Counter()
    contagem_internacional_por_nome = Counter()
    contagem_metodo_por_nome = Counter()
    contagem_final_por_nome = Counter()

    total_nomes = len(nomes)

    for i, primeiro_nome in enumerate(nomes.keys(), start=1):
        genero_br, resultado_br_raw = inferir_br_gender(primeiro_nome)

        genero_internacional = "NA"
        resultado_internacional_raw = "NA"

        if genero_br == "NI":
            genero_internacional, resultado_internacional_raw = inferir_gender_guesser(
                primeiro_nome,
                detector_internacional,
            )

        genero_metodo, metodo_cascata = classificar_metodo_cascata(
            genero_br,
            genero_internacional,
        )

        lookup[primeiro_nome] = {
            "genero_br": genero_br,
            "resultado_br_raw": resultado_br_raw,
            "genero_internacional": genero_internacional,
            "resultado_internacional_raw": resultado_internacional_raw,
            "genero_metodo_cascata": genero_metodo,
            "metodo_cascata": metodo_cascata,
        }

        contagem_br_por_nome[genero_br] += 1
        contagem_internacional_por_nome[genero_internacional] += 1
        contagem_metodo_por_nome[metodo_cascata] += 1
        contagem_final_por_nome[genero_metodo] += 1

        if i % 10_000 == 0:
            tempo = time.time() - inicio
            print(
                "[PROGRESSO] "
                f"Nomes inferidos: {formatar_numero(i)} / {formatar_numero(total_nomes)} | "
                f"Tempo: {tempo / 60:.1f} min | "
                f"{status_memoria()}",
                flush=True,
            )

    tempo = time.time() - inicio

    print("[OK] Inferencia por primeiro nome concluida.", flush=True)
    print(f"[OK] Nomes inferidos: {formatar_numero(total_nomes)}", flush=True)
    print(f"[OK] Tempo: {tempo / 60:.1f} min", flush=True)

    resumo = {
        "contagem_br_por_nome": dict(contagem_br_por_nome),
        "contagem_internacional_por_nome": dict(contagem_internacional_por_nome),
        "contagem_final_por_nome": dict(contagem_final_por_nome),
        "contagem_metodo_por_nome": dict(contagem_metodo_por_nome),
    }

    return lookup, resumo


def salvar_primeiros_nomes_inferidos(nomes: dict, lookup: dict) -> None:
    print("\n[INFO] Salvando diagnóstico por primeiro nome...", flush=True)

    registros = []

    for primeiro_nome, info_nome in nomes.items():
        info_inferencia = lookup[primeiro_nome]

        registros.append(
            {
                "primeiro_nome": primeiro_nome,
                "qtd_ocorrencias": info_nome["qtd_ocorrencias"],
                "qtd_original_F": info_nome["qtd_original_F"],
                "qtd_original_M": info_nome["qtd_original_M"],
                "qtd_original_Amb": info_nome["qtd_original_Amb"],
                "qtd_original_NI": info_nome["qtd_original_NI"],
                "genero_br": info_inferencia["genero_br"],
                "resultado_br_raw": info_inferencia["resultado_br_raw"],
                "genero_internacional": info_inferencia["genero_internacional"],
                "resultado_internacional_raw": info_inferencia[
                    "resultado_internacional_raw"
                ],
                "genero_metodo_cascata": info_inferencia["genero_metodo_cascata"],
                "metodo_cascata": info_inferencia["metodo_cascata"],
            }
        )

    tabela = pa.Table.from_pylist(registros, schema=SCHEMA_NOMES)
    pq.write_table(
        tabela,
        CAMINHO_NOMES_INFERIDOS,
        compression="zstd",
    )

    print(f"[OK] Arquivo salvo: {CAMINHO_NOMES_INFERIDOS}", flush=True)


def gerar_diagnostico_completo(lookup: dict) -> dict:
    """
    Segunda passagem pela base:
    - aplica a inferência por primeiro nome em cada linha;
    - salva uma base diagnóstica completa;
    - calcula matriz de comparação.
    """
    print("\n" + "=" * 80, flush=True)
    print("GERANDO DIAGNOSTICO COMPLETO LINHA A LINHA", flush=True)
    print("=" * 80, flush=True)

    inicio = time.time()

    parquet = pq.ParquetFile(CAMINHO_BASE_GENERO_MINIMA)

    writer = None

    total_linhas = 0

    contagem_original = Counter()
    contagem_br = Counter()
    contagem_internacional = Counter()
    contagem_metodo = Counter()
    contagem_final = Counter()
    contagem_comparacao = Counter()

    try:
        for batch in parquet.iter_batches(
            batch_size=TAMANHO_LOTE_LEITURA,
            columns=[
                "id_lattes",
                "nome_base_genero",
                "genero",
                "genero_raw",
            ],
        ):
            dados = batch.to_pydict()

            registros = []

            for id_lattes, nome_completo, genero_original, genero_raw in zip(
                dados["id_lattes"],
                dados["nome_base_genero"],
                dados["genero"],
                dados["genero_raw"],
            ):
                total_linhas += 1

                primeiro_nome = extrair_primeiro_nome(nome_completo)
                genero_original = genero_original or "NI"

                info = lookup.get(
                    primeiro_nome,
                    {
                        "genero_br": "NI",
                        "resultado_br_raw": "sem_lookup",
                        "genero_internacional": "NI",
                        "resultado_internacional_raw": "sem_lookup",
                        "genero_metodo_cascata": "NI",
                        "metodo_cascata": "sem_lookup",
                    },
                )

                genero_metodo = info["genero_metodo_cascata"]
                comparacao = classificar_comparacao(genero_original, genero_metodo)

                contagem_original[genero_original] += 1
                contagem_br[info["genero_br"]] += 1
                contagem_internacional[info["genero_internacional"]] += 1
                contagem_metodo[info["metodo_cascata"]] += 1
                contagem_final[genero_metodo] += 1
                contagem_comparacao[comparacao] += 1

                registros.append(
                    {
                        "id_lattes": id_lattes,
                        "nome_base_genero": nome_completo,
                        "primeiro_nome": primeiro_nome,
                        "genero_original": genero_original,
                        "genero_raw": genero_raw,
                        "genero_br": info["genero_br"],
                        "resultado_br_raw": info["resultado_br_raw"],
                        "genero_internacional": info["genero_internacional"],
                        "resultado_internacional_raw": info[
                            "resultado_internacional_raw"
                        ],
                        "genero_metodo_cascata": genero_metodo,
                        "metodo_cascata": info["metodo_cascata"],
                        "comparacao_original_vs_metodo": comparacao,
                    }
                )

            tabela = pa.Table.from_pylist(registros, schema=SCHEMA_DIAGNOSTICO)

            if writer is None:
                writer = pq.ParquetWriter(
                    CAMINHO_DIAGNOSTICO_COMPLETO,
                    SCHEMA_DIAGNOSTICO,
                    compression="zstd",
                )

            writer.write_table(tabela)

            if total_linhas % INTERVALO_STATUS == 0:
                tempo = time.time() - inicio
                print(
                    "[PROGRESSO] "
                    f"Linhas processadas: {formatar_numero(total_linhas)} | "
                    f"Tempo: {tempo / 60:.1f} min | "
                    f"{status_memoria()}",
                    flush=True,
                )

    finally:
        if writer is not None:
            writer.close()

    tempo = time.time() - inicio

    tamanho_saida = (
        CAMINHO_DIAGNOSTICO_COMPLETO.stat().st_size
        if CAMINHO_DIAGNOSTICO_COMPLETO.exists()
        else 0
    )

    print("[OK] Diagnostico completo gerado.", flush=True)
    print(f"[OK] Linhas processadas: {formatar_numero(total_linhas)}", flush=True)
    print(f"[OK] Saida: {CAMINHO_DIAGNOSTICO_COMPLETO}", flush=True)
    print(f"[OK] Tamanho saida: {formatar_gb(tamanho_saida)}", flush=True)
    print(f"[OK] Tempo: {tempo / 60:.1f} min", flush=True)

    return {
        "total_linhas_diagnostico": total_linhas,
        "arquivo_diagnostico_completo": str(CAMINHO_DIAGNOSTICO_COMPLETO),
        "tamanho_diagnostico_completo_gb": formatar_gb(tamanho_saida),
        "contagem_original_linha": dict(contagem_original),
        "contagem_br_linha": dict(contagem_br),
        "contagem_internacional_linha": dict(contagem_internacional),
        "contagem_metodo_linha": dict(contagem_metodo),
        "contagem_metodo_cascata_linha": dict(contagem_final),
        "contagem_comparacao_original_vs_metodo": dict(contagem_comparacao),
        "tempo_diagnostico_completo_segundos": round(tempo, 2),
    }


def calcular_metricas_sintese(resultado_completo: dict | None) -> dict:
    if resultado_completo is None:
        return {}

    comparacao = resultado_completo["contagem_comparacao_original_vs_metodo"]

    concorda_f = comparacao.get("original_F_metodo_F", 0)
    concorda_m = comparacao.get("original_M_metodo_M", 0)

    original_f_metodo_m = comparacao.get("original_F_metodo_M", 0)
    original_m_metodo_f = comparacao.get("original_M_metodo_F", 0)

    original_f_metodo_amb = comparacao.get("original_F_metodo_Amb", 0)
    original_m_metodo_amb = comparacao.get("original_M_metodo_Amb", 0)

    original_f_metodo_ni = comparacao.get("original_F_metodo_NI", 0)
    original_m_metodo_ni = comparacao.get("original_M_metodo_NI", 0)

    original_ni_metodo_f = comparacao.get("original_NI_metodo_F", 0)
    original_ni_metodo_m = comparacao.get("original_NI_metodo_M", 0)
    original_ni_metodo_amb = comparacao.get("original_NI_metodo_Amb", 0)
    original_ni_metodo_ni = comparacao.get("original_NI_metodo_NI", 0)

    total_original_fm = (
        concorda_f
        + concorda_m
        + original_f_metodo_m
        + original_m_metodo_f
        + original_f_metodo_amb
        + original_m_metodo_amb
        + original_f_metodo_ni
        + original_m_metodo_ni
    )

    total_concordancia_fm = concorda_f + concorda_m

    taxa_concordancia_fm = (
        total_concordancia_fm / total_original_fm
        if total_original_fm > 0
        else None
    )

    return {
        "concorda_F": concorda_f,
        "concorda_M": concorda_m,
        "original_F_metodo_M": original_f_metodo_m,
        "original_M_metodo_F": original_m_metodo_f,
        "original_F_metodo_Amb": original_f_metodo_amb,
        "original_M_metodo_Amb": original_m_metodo_amb,
        "original_F_metodo_NI": original_f_metodo_ni,
        "original_M_metodo_NI": original_m_metodo_ni,
        "original_NI_metodo_F": original_ni_metodo_f,
        "original_NI_metodo_M": original_ni_metodo_m,
        "original_NI_metodo_Amb": original_ni_metodo_amb,
        "original_NI_metodo_NI": original_ni_metodo_ni,
        "total_original_FM_avaliado": total_original_fm,
        "total_concordancia_FM": total_concordancia_fm,
        "taxa_concordancia_FM": taxa_concordancia_fm,
    }


def salvar_relatorio(resultado: dict) -> None:
    CAMINHO_RELATORIO_TXT.parent.mkdir(parents=True, exist_ok=True)

    with CAMINHO_RELATORIO_JSON.open("w", encoding="utf-8") as arquivo:
        json.dump(resultado, arquivo, ensure_ascii=False, indent=2)

    with CAMINHO_RELATORIO_TXT.open("w", encoding="utf-8") as arquivo:
        arquivo.write("RELATORIO DE DIAGNOSTICO DE INFERENCIA DE GENERO NA BASE COMPLETA\n")
        arquivo.write("=" * 80 + "\n\n")

        arquivo.write("ARQUIVOS\n")
        arquivo.write("-" * 80 + "\n")
        arquivo.write(f"Base minima: {resultado['base_minima']}\n")
        arquivo.write(f"Primeiros nomes inferidos: {resultado['arquivo_primeiros_nomes']}\n")

        if resultado.get("arquivo_diagnostico_completo"):
            arquivo.write(
                f"Diagnostico completo: {resultado['arquivo_diagnostico_completo']}\n"
            )

        arquivo.write("\nRESUMO GERAL\n")
        arquivo.write("-" * 80 + "\n")
        arquivo.write(f"Data: {resultado['data_processamento']}\n")
        arquivo.write(f"Total de linhas: {resultado['coleta']['total_linhas']}\n")
        arquivo.write(
            "Primeiros nomes unicos: "
            f"{resultado['coleta']['total_primeiros_nomes_unicos']}\n"
        )

        arquivo.write("\nCONTAGEM GENERO ORIGINAL\n")
        arquivo.write("-" * 80 + "\n")
        for chave, valor in resultado["coleta"]["contagem_genero_original"].items():
            arquivo.write(f"{chave}: {valor}\n")

        arquivo.write("\nCONTAGEM POR PRIMEIRO NOME - BR-GENDER\n")
        arquivo.write("-" * 80 + "\n")
        for chave, valor in resultado["inferencia_nomes"]["contagem_br_por_nome"].items():
            arquivo.write(f"{chave}: {valor}\n")

        arquivo.write("\nCONTAGEM POR PRIMEIRO NOME - METODO CASCATA\n")
        arquivo.write("-" * 80 + "\n")
        for chave, valor in resultado["inferencia_nomes"][
            "contagem_final_por_nome"
        ].items():
            arquivo.write(f"{chave}: {valor}\n")

        if resultado.get("diagnostico_completo"):
            arquivo.write("\nCONTAGEM LINHA A LINHA - METODO CASCATA\n")
            arquivo.write("-" * 80 + "\n")
            for chave, valor in resultado["diagnostico_completo"][
                "contagem_metodo_cascata_linha"
            ].items():
                arquivo.write(f"{chave}: {valor}\n")

            arquivo.write("\nCOMPARACAO ORIGINAL VS METODO\n")
            arquivo.write("-" * 80 + "\n")
            comparacao = resultado["diagnostico_completo"][
                "contagem_comparacao_original_vs_metodo"
            ]
            for chave, valor in sorted(comparacao.items()):
                arquivo.write(f"{chave}: {valor}\n")

            arquivo.write("\nMETRICAS DE SINTESE\n")
            arquivo.write("-" * 80 + "\n")
            for chave, valor in resultado["metricas_sintese"].items():
                arquivo.write(f"{chave}: {valor}\n")

    print(f"[OK] Relatorio TXT salvo em: {CAMINHO_RELATORIO_TXT}", flush=True)
    print(f"[OK] Relatorio JSON salvo em: {CAMINHO_RELATORIO_JSON}", flush=True)


def main() -> None:
    inicio_total = time.time()

    nomes, resumo_coleta = coletar_primeiros_nomes()
    lookup, resumo_inferencia_nomes = inferir_primeiros_nomes(nomes)

    salvar_primeiros_nomes_inferidos(nomes, lookup)

    resultado_diagnostico_completo = None

    if GERAR_DIAGNOSTICO_COMPLETO:
        resultado_diagnostico_completo = gerar_diagnostico_completo(lookup)

    metricas_sintese = calcular_metricas_sintese(resultado_diagnostico_completo)

    tempo_total = time.time() - inicio_total

    resultado = {
        "data_processamento": datetime.now().isoformat(timespec="seconds"),
        "base_minima": str(CAMINHO_BASE_GENERO_MINIMA),
        "arquivo_primeiros_nomes": str(CAMINHO_NOMES_INFERIDOS),
        "arquivo_diagnostico_completo": (
            str(CAMINHO_DIAGNOSTICO_COMPLETO)
            if resultado_diagnostico_completo is not None
            else None
        ),
        "gerou_diagnostico_completo": GERAR_DIAGNOSTICO_COMPLETO,
        "coleta": resumo_coleta,
        "inferencia_nomes": resumo_inferencia_nomes,
        "diagnostico_completo": resultado_diagnostico_completo,
        "metricas_sintese": metricas_sintese,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    salvar_relatorio(resultado)

    print("=" * 80, flush=True)
    print("FIM DO DIAGNOSTICO DA BASE COMPLETA", flush=True)
    print("=" * 80, flush=True)
    print(f"[OK] Tempo total: {tempo_total / 60:.1f} min", flush=True)
    print(f"[SAIDA] {CAMINHO_NOMES_INFERIDOS}", flush=True)

    if GERAR_DIAGNOSTICO_COMPLETO:
        print(f"[SAIDA] {CAMINHO_DIAGNOSTICO_COMPLETO}", flush=True)


if __name__ == "__main__":
    main()
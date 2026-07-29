from pathlib import Path
from collections import Counter
from datetime import datetime
import csv
import gzip
import json
import re
import time
import psutil

RAIZ_PROJETO = Path(__file__).resolve().parents[1]
CAMINHO_BASE_GENERO = RAIZ_PROJETO / "dados" / "brutos" / "base_genero.csv.gz"
PASTA_RELATORIOS = RAIZ_PROJETO / "resultados" / "relatorios"
CAMINHO_RELATORIO_TXT = PASTA_RELATORIOS / "verificacao_duplicidade_base_genero.txt"
CAMINHO_RELATORIO_JSON = PASTA_RELATORIOS / "verificacao_duplicidade_base_genero.json"


def formatar_numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def formatar_gb(valor_bytes: int) -> str:
    return f"{valor_bytes / (1024 ** 3):.2f} GB"


def limpar_id_lattes(valor: str | None) -> str | None:
    """
    Normaliza o ID Lattes.

    Exemplo:
    "'0000000403000690" -> "0000000403000690"

    Importante:
    - Mantem os zeros a esquerda.
    - Nao converte para inteiro.
    """
    if valor is None:
        return None

    valor = str(valor).strip()

    if not valor:
        return None

    apenas_digitos = re.sub(r"\D", "", valor)

    if not apenas_digitos:
        return None

    if len(apenas_digitos) < 16:
        apenas_digitos = apenas_digitos.zfill(16)

    return apenas_digitos


def normalizar_genero(valor: str | None) -> str:
    """
    Padroniza genero em categorias simples para verificar conflitos.
    """
    if valor is None:
        return "NI"

    texto = str(valor).strip().lower()

    if texto in {"feminino", "f", "female", "mulher"}:
        return "F"

    if texto in {"masculino", "m", "male", "homem"}:
        return "M"

    if texto in {"amb", "ambiguo", "ambíguo", "ambigua", "ambígua"}:
        return "Amb"

    if texto in {"", "none", "null", "na", "nan", "ni", "nao identificado", "não identificado"}:
        return "NI"

    return "NI"


def status_memoria() -> str:
    memoria = psutil.virtual_memory()
    return (
        f"RAM usada: {memoria.percent:.1f}% | "
        f"RAM disponivel: {formatar_gb(memoria.available)}"
    )


def verificar_duplicidade(intervalo_status: int = 500_000) -> dict:
    """
    Verifica:
    - total de linhas;
    - total de IDs validos;
    - total de IDs unicos;
    - IDs duplicados;
    - conflitos de genero para o mesmo ID.

    Estrategia:
    - leitura incremental do .csv.gz;
    - mantem um dicionario id_lattes -> informacoes resumidas;
    - nao carrega a base inteira como tabela.
    """
    if not CAMINHO_BASE_GENERO.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {CAMINHO_BASE_GENERO}")

    print("=" * 80, flush=True)
    print("VERIFICACAO DE DUPLICIDADE NA BASE DE GENERO", flush=True)
    print("=" * 80, flush=True)
    print(f"[INFO] Arquivo: {CAMINHO_BASE_GENERO}", flush=True)
    print(f"[INFO] Tamanho compactado: {formatar_gb(CAMINHO_BASE_GENERO.stat().st_size)}", flush=True)
    print(f"[INFO] {status_memoria()}", flush=True)

    inicio = time.time()
    total_linhas = 0
    total_ids_validos = 0
    total_ids_invalidos = 0
    contagem_genero_raw = Counter()
    contagem_genero_norm = Counter()

    ids = {}

    exemplos_ids_duplicados = []
    exemplos_ids_conflito_genero = []

    with gzip.open(
        CAMINHO_BASE_GENERO,
        mode="rt",
        encoding="utf-8",
        errors="replace",
        newline="",
    ) as arquivo:
        leitor = csv.DictReader(arquivo, delimiter="\t")

        colunas = leitor.fieldnames or []

        colunas_necessarias = {"ID-Lattes", "Genero", "Nome", "Ordem"}
        faltantes = colunas_necessarias - set(colunas)

        if faltantes:
            raise ValueError(
                "Colunas obrigatorias ausentes: "
                + ", ".join(sorted(faltantes))
            )

        for linha in leitor:
            total_linhas += 1

            id_lattes = limpar_id_lattes(linha.get("ID-Lattes"))
            genero_raw = (linha.get("Genero") or "").strip()
            genero_norm = normalizar_genero(genero_raw)
            nome = (linha.get("Nome") or "").strip()
            ordem = (linha.get("Ordem") or "").strip()

            contagem_genero_raw[genero_raw or ""] += 1
            contagem_genero_norm[genero_norm] += 1

            if id_lattes is None:
                total_ids_invalidos += 1
                continue

            total_ids_validos += 1

            if id_lattes not in ids:
                ids[id_lattes] = {
                    "qtd": 1,
                    "generos": {genero_norm},
                    "nomes": {nome} if nome else set(),
                    "ordens": {ordem} if ordem else set(),
                }
            else:
                info = ids[id_lattes]
                info["qtd"] += 1
                info["generos"].add(genero_norm)

                if nome:
                    info["nomes"].add(nome)

                if ordem:
                    info["ordens"].add(ordem)

            if total_linhas % intervalo_status == 0:
                tempo = time.time() - inicio
                print(
                    "[PROGRESSO] "
                    f"Linhas lidas: {formatar_numero(total_linhas)} | "
                    f"IDs unicos ate agora: {formatar_numero(len(ids))} | "
                    f"Tempo: {tempo / 60:.1f} min | "
                    f"{status_memoria()}",
                    flush=True,
                )

    print("[INFO] Calculando estatisticas finais...", flush=True)

    total_ids_unicos = len(ids)
    total_ocorrencias_excedentes = total_ids_validos - total_ids_unicos

    total_ids_duplicados = 0
    total_ids_com_conflito_genero = 0
    total_ids_com_multiplos_nomes = 0

    distribuicao_qtd_por_id = Counter()
    distribuicao_generos_por_id = Counter()

    for id_lattes, info in ids.items():
        qtd = info["qtd"]
        generos = info["generos"]
        nomes = info["nomes"]

        distribuicao_qtd_por_id[qtd] += 1
        distribuicao_generos_por_id[len(generos)] += 1

        if qtd > 1:
            total_ids_duplicados += 1

            if len(exemplos_ids_duplicados) < 20:
                exemplos_ids_duplicados.append(
                    {
                        "id_lattes": id_lattes,
                        "qtd": qtd,
                        "generos": sorted(generos),
                        "nomes": sorted(nomes)[:5],
                        "ordens": sorted(info["ordens"])[:5],
                    }
                )

        tem_f = "F" in generos
        tem_m = "M" in generos

        if tem_f and tem_m:
            total_ids_com_conflito_genero += 1

            if len(exemplos_ids_conflito_genero) < 20:
                exemplos_ids_conflito_genero.append(
                    {
                        "id_lattes": id_lattes,
                        "qtd": qtd,
                        "generos": sorted(generos),
                        "nomes": sorted(nomes)[:5],
                        "ordens": sorted(info["ordens"])[:5],
                    }
                )

        if len(nomes) > 1:
            total_ids_com_multiplos_nomes += 1

    tempo_total = time.time() - inicio

    resultado = {
        "arquivo": str(CAMINHO_BASE_GENERO),
        "data_verificacao": datetime.now().isoformat(timespec="seconds"),
        "total_linhas": total_linhas,
        "total_ids_validos": total_ids_validos,
        "total_ids_invalidos": total_ids_invalidos,
        "total_ids_unicos": total_ids_unicos,
        "total_ocorrencias_excedentes": total_ocorrencias_excedentes,
        "total_ids_duplicados": total_ids_duplicados,
        "total_ids_com_conflito_genero_F_M": total_ids_com_conflito_genero,
        "total_ids_com_multiplos_nomes": total_ids_com_multiplos_nomes,
        "contagem_genero_raw": dict(contagem_genero_raw),
        "contagem_genero_norm": dict(contagem_genero_norm),
        "distribuicao_qtd_por_id": dict(distribuicao_qtd_por_id),
        "distribuicao_generos_por_id": dict(distribuicao_generos_por_id),
        "exemplos_ids_duplicados": exemplos_ids_duplicados,
        "exemplos_ids_conflito_genero": exemplos_ids_conflito_genero,
        "tempo_total_segundos": round(tempo_total, 2),
    }

    print("[OK] Verificacao concluida.", flush=True)
    print(f"[OK] Total de linhas: {formatar_numero(total_linhas)}", flush=True)
    print(f"[OK] IDs validos: {formatar_numero(total_ids_validos)}", flush=True)
    print(f"[OK] IDs unicos: {formatar_numero(total_ids_unicos)}", flush=True)
    print(f"[OK] IDs duplicados: {formatar_numero(total_ids_duplicados)}", flush=True)
    print(
        "[OK] Ocorrencias excedentes: "
        f"{formatar_numero(total_ocorrencias_excedentes)}",
        flush=True,
    )
    print(
        "[OK] IDs com conflito F/M: "
        f"{formatar_numero(total_ids_com_conflito_genero)}",
        flush=True,
    )
    print(f"[OK] Tempo total: {tempo_total / 60:.1f} min", flush=True)
    print(f"[OK] {status_memoria()}", flush=True)

    return resultado


def salvar_relatorio(resultado: dict) -> None:
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)

    # Converter chaves inteiras dos Counters para string no JSON/TXT.
    resultado_json = json.loads(json.dumps(resultado, ensure_ascii=False, default=str))

    with CAMINHO_RELATORIO_JSON.open("w", encoding="utf-8") as arquivo:
        json.dump(resultado_json, arquivo, ensure_ascii=False, indent=2)

    with CAMINHO_RELATORIO_TXT.open("w", encoding="utf-8") as arquivo:
        arquivo.write("RELATORIO DE VERIFICACAO DE DUPLICIDADE DA BASE DE GENERO\n")
        arquivo.write("=" * 80 + "\n\n")

        arquivo.write("RESUMO\n")
        arquivo.write("-" * 80 + "\n")
        arquivo.write(f"Arquivo: {resultado['arquivo']}\n")
        arquivo.write(f"Data: {resultado['data_verificacao']}\n")
        arquivo.write(f"Total de linhas: {resultado['total_linhas']}\n")
        arquivo.write(f"IDs validos: {resultado['total_ids_validos']}\n")
        arquivo.write(f"IDs invalidos: {resultado['total_ids_invalidos']}\n")
        arquivo.write(f"IDs unicos: {resultado['total_ids_unicos']}\n")
        arquivo.write(f"Ocorrencias excedentes: {resultado['total_ocorrencias_excedentes']}\n")
        arquivo.write(f"IDs duplicados: {resultado['total_ids_duplicados']}\n")
        arquivo.write(
            "IDs com conflito F/M: "
            f"{resultado['total_ids_com_conflito_genero_F_M']}\n"
        )
        arquivo.write(
            "IDs com multiplos nomes: "
            f"{resultado['total_ids_com_multiplos_nomes']}\n"
        )
        arquivo.write(f"Tempo total segundos: {resultado['tempo_total_segundos']}\n\n")

        arquivo.write("CONTAGEM GENERO RAW\n")
        arquivo.write("-" * 80 + "\n")
        for genero, qtd in resultado["contagem_genero_raw"].items():
            arquivo.write(f"{genero}: {qtd}\n")

        arquivo.write("\nCONTAGEM GENERO NORMALIZADO\n")
        arquivo.write("-" * 80 + "\n")
        for genero, qtd in resultado["contagem_genero_norm"].items():
            arquivo.write(f"{genero}: {qtd}\n")

        arquivo.write("\nDISTRIBUICAO DE QUANTIDADE DE LINHAS POR ID\n")
        arquivo.write("-" * 80 + "\n")
        for qtd_linhas, qtd_ids in sorted(resultado["distribuicao_qtd_por_id"].items()):
            arquivo.write(f"{qtd_linhas} linha(s): {qtd_ids} ID(s)\n")

        arquivo.write("\nEXEMPLOS DE IDS DUPLICADOS\n")
        arquivo.write("-" * 80 + "\n")
        for exemplo in resultado["exemplos_ids_duplicados"]:
            arquivo.write(json.dumps(exemplo, ensure_ascii=False) + "\n")

        arquivo.write("\nEXEMPLOS DE IDS COM CONFLITO F/M\n")
        arquivo.write("-" * 80 + "\n")
        for exemplo in resultado["exemplos_ids_conflito_genero"]:
            arquivo.write(json.dumps(exemplo, ensure_ascii=False) + "\n")

    print(f"[OK] Relatorio TXT salvo em: {CAMINHO_RELATORIO_TXT}", flush=True)
    print(f"[OK] Relatorio JSON salvo em: {CAMINHO_RELATORIO_JSON}", flush=True)


def main() -> None:
    resultado = verificar_duplicidade(intervalo_status=500_000)
    salvar_relatorio(resultado)

    print("=" * 80, flush=True)
    print("FIM DA VERIFICACAO", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()
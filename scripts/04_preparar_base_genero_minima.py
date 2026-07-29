from pathlib import Path
from collections import Counter
import csv
import gzip
import re
import time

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
arq_entrada = raiz / "dados" / "brutos" / "base_genero.csv.gz"
arq_saida = raiz / "dados" / "intermediarios" / "base_genero_minima.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "preparacao_base_genero_minima.txt"
relatorio_json = pasta_relatorios / "preparacao_base_genero_minima.json"

# =============================================================================
# Colunas que serão usadas da base original e schema do Parquet final
# =============================================================================

colunas_usadas = ["ID-Lattes", "Genero", "Nome", "Ordem", "Maior_Titulacao"]

# schema fixo do parquet final, com os tipos de dados definidos explicitamente para evitar problemas de inferência e garantir consistência
schema = pa.schema(
    [
        ("id_lattes", pa.string()),
        ("genero", pa.string()),
        ("genero_raw", pa.string()),
        ("nome_base_genero", pa.string()),
        ("ordem_inferencia", pa.string()),
        ("maior_titulacao", pa.string()),
    ]
)

# =============================================================================
# Funções auxiliares específicas desta etapa
# =============================================================================

# Lê uma coluna do CSV e devolve texto sem espaços extras. Se a coluna estiver ausente ou for None, retorna string vazia
def valor_linha(linha, coluna):
    valor = linha.get(coluna, "")

    if valor is None:
        return ""

    return str(valor).strip()

# padroniza o ID Lattes: o ID precisa ficar como texto porque pode ter zeros à esquerda. Por isso, não pode ser convertido para inteiro.
def limpar_id_lattes(valor):
    if valor is None:
        return None

    valor = str(valor).strip()

    if not valor:
        return None

    id_limpo = re.sub(r"\D", "", valor)

    if not id_limpo:
        return None

    if len(id_limpo) < 16:
        id_limpo = id_limpo.zfill(16)

    return id_limpo

# Padroniza a coluna de gênero para as categorias definidas abaixo. Qualquer valor que não se encaixe nas categorias será classificado como "NI" (não identificado).
# F   = feminino
# M   = masculino
# Amb = ambíguo
def normalizar_genero(valor):
    if valor is None:
        return "NI"

    texto = str(valor).strip().lower()

    if texto in {"feminino", "f", "female", "mulher"}:
        return "F"

    if texto in {"masculino", "m", "male", "homem"}:
        return "M"

    if texto in {"amb", "ambiguo", "ambíguo", "ambigua", "ambígua"}:
        return "Amb"

    return "NI"

# escreve um lote de registros no arquivo Parquet, evitando carregar a base inteira em memória
# a função recebe o writer do Parquet, a lista de registros e o contador de lotes
def escrever_lote(writer, registros, total_lotes):
    if not registros:
        return total_lotes

    tabela = pa.Table.from_pylist(registros, schema=schema)
    writer.write_table(tabela)
    registros.clear()

    return total_lotes + 1

# =============================================================================
# Processamento principal
# =============================================================================

# A função prepara uma versão mínima da base de gênero.
# Ela lê o .csv.gz linha a linha, padroniza o ID Lattes e o gênero,
# guarda apenas as colunas necessárias e escreve a saída em Parquet por lotes.
def preparar_base(tam_lote=100_000, intervalo=500_000):
    if not arq_entrada.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_entrada}")

    arq_saida.parent.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    tamanho_entrada = arq_entrada.stat().st_size

    print_titulo("PREPARAÇÃO DA BASE MÍNIMA DE GÊNERO")
    print(f"[INFO] Entrada: {arq_entrada}", flush=True)
    print(f"[INFO] Tamanho entrada: {gb(tamanho_entrada)}", flush=True)
    print(f"[INFO] Saída: {arq_saida}", flush=True)
    print(f"[INFO] Tamanho do lote: {nfmt(tam_lote)} registros", flush=True)
    print(f"[INFO] Intervalo de status: a cada {nfmt(intervalo)} linhas", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio = time.time()

    total_linhas = 0
    total_validos = 0
    total_ids_invalidos = 0
    total_lotes = 0

    cont_genero_raw = Counter()
    cont_genero = Counter()
    cont_titulacao = Counter()
    cont_ordem = Counter()

    exemplos_invalidos = []
    lote = []

    print("[INFO] Abrindo arquivo .csv.gz...", flush=True)

    writer = pq.ParquetWriter(
        arq_saida,
        schema,
        compression="zstd",
    )

    try:
        with gzip.open(
            arq_entrada,
            mode="rt",
            encoding="utf-8",
            errors="replace",
            newline="",
        ) as arquivo:
            leitor = csv.DictReader(arquivo, delimiter="\t")  # leitura linha a linha, sem carregar a base inteira em memória

            colunas_arquivo = leitor.fieldnames or []

            print("[INFO] Cabeçalho lido com sucesso.", flush=True)
            print(f"[INFO] Total de colunas no arquivo original: {len(colunas_arquivo)}", flush=True)

            faltantes = [col for col in colunas_usadas if col not in colunas_arquivo]

            if faltantes:
                raise ValueError("Colunas ausentes: " + ", ".join(faltantes))

            print("[OK] Todas as colunas necessárias foram encontradas.", flush=True)
            print("[INFO] Iniciando leitura linha a linha...", flush=True)
            print_linha()

            for linha in leitor:
                total_linhas += 1

                id_lattes = limpar_id_lattes(valor_linha(linha, "ID-Lattes"))
                genero_raw = valor_linha(linha, "Genero")
                genero = normalizar_genero(genero_raw)

                nome = valor_linha(linha, "Nome")
                ordem = valor_linha(linha, "Ordem")
                titulacao = valor_linha(linha, "Maior_Titulacao")

                cont_genero_raw[genero_raw or ""] += 1
                cont_genero[genero] += 1
                cont_titulacao[titulacao or ""] += 1
                cont_ordem[ordem or ""] += 1

                if id_lattes is None:
                    total_ids_invalidos += 1

                    if len(exemplos_invalidos) < 20:
                        exemplos_invalidos.append(
                            {
                                "ID-Lattes": valor_linha(linha, "ID-Lattes"),
                                "Nome": nome,
                                "Genero": genero_raw,
                            }
                        )
                    continue

                lote.append(
                    {
                        "id_lattes": id_lattes,
                        "genero": genero,
                        "genero_raw": genero_raw,
                        "nome_base_genero": nome,
                        "ordem_inferencia": ordem,
                        "maior_titulacao": titulacao,
                    }
                )

                total_validos += 1

                if len(lote) >= tam_lote:
                    total_lotes = escrever_lote(writer, lote, total_lotes)

                if total_linhas % intervalo == 0:
                    tempo = time.time() - inicio
                    velocidade = total_linhas / tempo if tempo > 0 else 0

                    print(
                        f"[PROGRESSO] Linhas lidas: {nfmt(total_linhas)} | "
                        f"Registros válidos: {nfmt(total_validos)} | "
                        f"IDs inválidos: {nfmt(total_ids_invalidos)} | "
                        f"Lotes escritos: {nfmt(total_lotes)} | "
                        f"Velocidade: {nfmt(int(velocidade))} linhas/s | "
                        f"Tempo: {tempo / 60:.1f} min | "
                        f"{uso_memoria()}",
                        flush=True,
                    )

            print_linha()
            print("[INFO] Fim da leitura do CSV.", flush=True)

        if lote:
            print(f"[INFO] Escrevendo lote final com {nfmt(len(lote))} registros...", flush=True)
            total_lotes = escrever_lote(writer, lote, total_lotes)

    finally:
        writer.close()
        print("[OK] Arquivo Parquet fechado corretamente.", flush=True)

    tempo_total = time.time() - inicio
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    resultado = {
        "arquivo_entrada": str(arq_entrada),
        "arquivo_saida": str(arq_saida),
        "data_processamento": agora_iso(),
        "total_linhas_lidas": total_linhas,
        "total_registros_validos": total_validos,
        "total_ids_invalidos": total_ids_invalidos,
        "total_lotes_escritos": total_lotes,
        "tamanho_saida_gb": gb(tamanho_saida),
        "tempo_total_segundos": round(tempo_total, 2),
        "contagem_genero_raw": dict(cont_genero_raw),
        "contagem_genero": dict(cont_genero),
        "contagem_maior_titulacao": dict(cont_titulacao),
        "contagem_ordem_inferencia": dict(cont_ordem),
        "exemplos_ids_invalidos": exemplos_invalidos,
    }

    print_titulo("RESUMO DA PREPARAÇÃO")
    print(f"Linhas lidas:       {nfmt(total_linhas)}", flush=True)
    print(f"Registros válidos:  {nfmt(total_validos)}", flush=True)
    print(f"IDs inválidos:      {nfmt(total_ids_invalidos)}", flush=True)
    print(f"Lotes escritos:     {nfmt(total_lotes)}", flush=True)
    print(f"Tamanho da saída:   {gb(tamanho_saida)}", flush=True)
    print(f"Tempo total:        {tempo_total / 60:.1f} min", flush=True)
    print(f"{uso_memoria()}", flush=True)
    print("\nDistribuição do gênero padronizado:", flush=True)

    for chave, qtd in cont_genero.items():
        print(f"- {chave}: {nfmt(qtd)}", flush=True)

    return resultado

# =============================================================================
# Relatórios
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    resumo = {
        "Entrada": resultado["arquivo_entrada"],
        "Saída": resultado["arquivo_saida"],
        "Data": resultado["data_processamento"],
        "Linhas lidas": resultado["total_linhas_lidas"],
        "Registros válidos": resultado["total_registros_validos"],
        "IDs inválidos": resultado["total_ids_invalidos"],
        "Lotes escritos": resultado["total_lotes_escritos"],
        "Tamanho da saída": resultado["tamanho_saida_gb"],
        "Tempo total segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("CONTAGEM GÊNERO ORIGINAL", resultado["contagem_genero_raw"]),
        ("CONTAGEM GÊNERO PADRONIZADO", resultado["contagem_genero"]),
        ("CONTAGEM MAIOR TITULAÇÃO", resultado["contagem_maior_titulacao"]),
        ("CONTAGEM ORDEM INFERÊNCIA", resultado["contagem_ordem_inferencia"]),
        ("EXEMPLOS DE IDS INVÁLIDOS", resultado["exemplos_ids_invalidos"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE PREPARAÇÃO DA BASE MÍNIMA DE GÊNERO",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )

# função principal que executa o processo de preparação da base e salva os relatórios
def main():
    resultado = preparar_base(
        tam_lote=100_000,
        intervalo=500_000,
    )
    salvar_relatorio_etapa(resultado)
    print_titulo("FIM DA PREPARAÇÃO DA BASE MÍNIMA DE GÊNERO")

if __name__ == "__main__":
    main()
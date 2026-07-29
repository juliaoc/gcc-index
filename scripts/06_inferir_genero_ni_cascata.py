from pathlib import Path
from collections import Counter
import re
import time
import unicodedata
import polars as pl
import gender_guesser.detector as gender
from br_gender.base import br_gender_info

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
arq_entrada = raiz / "dados" / "intermediarios" / "base_genero_minima.parquet"
arq_saida = raiz / "dados" / "intermediarios" / "base_genero_ni_inferida.parquet"
pasta_relatorios = raiz / "resultados" / "relatorios"
relatorio_txt = pasta_relatorios / "segunda_inferencia_genero_ni.txt"
relatorio_json = pasta_relatorios / "segunda_inferencia_genero_ni.json"

# =============================================================================
# Funções auxiliares específicas desta etapa
# =============================================================================

# remove acentos do nome para uma segunda tentativa de inferência quando a primeira falhar
def remover_acentos(texto):
    texto_norm = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in texto_norm if not unicodedata.combining(c))

# extrai o primeiro nome a partir do nome completo, porque as bibliotecas de inferência usam primeiro nome
def extrair_primeiro_nome(nome_completo):
    if nome_completo is None:
        return ""

    nome = str(nome_completo).strip()

    if not nome:
        return ""

    nome = re.sub(r"\s+", " ", nome)
    nome = nome.strip(" '\".,;:-_")

    if not nome:
        return ""

    primeiro_nome = nome.split(" ")[0]
    primeiro_nome = primeiro_nome.strip(" '\".,;:-_")

    return primeiro_nome

# deixa o nome em um formato mais adequado para consulta nas bibliotecas
# mantém letras acentuadas neste primeiro momento, porque alguns nomes brasileiros podem depender disso
def normalizar_para_inferencia(nome):
    nome = str(nome).strip()
    nome = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", nome)

    return nome

# converte a saída da biblioteca br-gender para as categorias usadas no projeto
# a biblioteca retorna valores como Male, Female, Unisex e Unk
def mapear_br_gender(resultado):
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

# converte a saída da biblioteca gender-guesser para as categorias usadas no projeto
# considerei mostly_female e mostly_male como F/M porque são classificações prováveis
def mapear_gender_guesser(resultado):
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

# primeira tentativa de inferência: usa a biblioteca brasileira br-gender
# se a consulta com o nome original não resolver, tenta novamente sem acento
def inferir_br_gender(primeiro_nome):
    if not primeiro_nome:
        return "NI", "vazio"

    nome = normalizar_para_inferencia(primeiro_nome)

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

# segunda tentativa de inferência: usa gender-guesser apenas quando a br-gender não classifica
# a ideia é priorizar a base brasileira e usar a internacional só como fallback
def inferir_gender_guesser(primeiro_nome, detector):
    if not primeiro_nome:
        return "NI", "vazio"

    nome = normalizar_para_inferencia(primeiro_nome)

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

# =============================================================================
# Processamento principal
# =============================================================================

# O objetivo desta etapa é tentar reclassificar apenas os registros que ficaram como NI na base mínima.
# A inferência é feita em cascata:
# 1) tenta br-gender;
# 2) se continuar NI, tenta gender-guesser;
# 3) se nenhuma biblioteca resolver, mantém NI.
def inferir_genero_ni(intervalo=10_000):
    if not arq_entrada.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {arq_entrada}")

    arq_saida.parent.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)
    substituir_se_existir(arq_saida)

    print_titulo("SEGUNDA INFERÊNCIA DE GÊNERO PARA REGISTROS NI")
    print(f"[INFO] Entrada: {arq_entrada}", flush=True)
    print(f"[INFO] Saída: {arq_saida}", flush=True)
    print(f"[INFO] Intervalo de status: a cada {nfmt(intervalo)} registros", flush=True)
    print(f"[INFO] {uso_memoria()}", flush=True)
    print_linha()

    inicio = time.time()

    print("[INFO] Lendo somente registros com gênero = 'NI'...", flush=True)

    # scan_parquet faz leitura lazy. O collect só acontece depois do filtro e da seleção de colunas, evitando carregar colunas desnecessárias na memória
    base_ni = (
        pl.scan_parquet(arq_entrada)
        .filter(pl.col("genero") == "NI")
        .select(
            [
                "id_lattes",
                "nome_base_genero",
                "genero",
                "genero_raw",
                "ordem_inferencia",
                "maior_titulacao",
            ]
        )
        .collect()
    )

    total_ni = base_ni.height
    print(f"[OK] Registros NI encontrados: {nfmt(total_ni)}", flush=True)
    detector_internacional = gender.Detector(case_sensitive=False)
    registros_saida = []
    cont_br = Counter()
    cont_internacional = Counter()
    cont_final = Counter()
    cont_metodo = Counter()

    # caches para evitar consultar o mesmo primeiro nome milhares de vezes
    cache_br = {}
    cache_internacional = {}

    print("[INFO] Iniciando inferência em cascata...", flush=True)
    print_linha()

    for i, linha in enumerate(base_ni.iter_rows(named=True), start=1):
        nome_completo = linha["nome_base_genero"]
        primeiro_nome = extrair_primeiro_nome(nome_completo)

        # Primeiro tenta a biblioteca brasileira. Se o primeiro nome já apareceu antes, reutiliza o resultado salvo no cache.
        if primeiro_nome not in cache_br:
            genero_br, raw_br = inferir_br_gender(primeiro_nome)
            cache_br[primeiro_nome] = (genero_br, raw_br)
        else:
            genero_br, raw_br = cache_br[primeiro_nome]

        cont_br[genero_br] += 1

        genero_internacional = "NA"
        raw_internacional = "NA"

        # O fallback internacional só é usado quando a br-gender retorna NI.
        if genero_br == "NI":
            if primeiro_nome not in cache_internacional:
                genero_internacional, raw_internacional = inferir_gender_guesser(
                    primeiro_nome,
                    detector_internacional,
                )
                cache_internacional[primeiro_nome] = (
                    genero_internacional,
                    raw_internacional,
                )
            else:
                genero_internacional, raw_internacional = cache_internacional[primeiro_nome]

            cont_internacional[genero_internacional] += 1

        # Regra final da cascata:
        # - F/M/Amb da br-gender têm prioridade;
        # - se br-gender não classificar, usa o resultado internacional;
        # - se nenhuma classificar, permanece NI.
        if genero_br in {"F", "M"}:
            genero_final = genero_br
            metodo_final = "br_gender"

        elif genero_br == "Amb":
            genero_final = "Amb"
            metodo_final = "br_gender_unisex"

        elif genero_internacional in {"F", "M"}:
            genero_final = genero_internacional
            metodo_final = "gender_guesser"

        elif genero_internacional == "Amb":
            genero_final = "Amb"
            metodo_final = "gender_guesser_ambiguous"

        else:
            genero_final = "NI"
            metodo_final = "nao_identificado"

        cont_final[genero_final] += 1
        cont_metodo[metodo_final] += 1

        registros_saida.append(
            {
                "id_lattes": linha["id_lattes"],
                "nome_base_genero": nome_completo,
                "primeiro_nome": primeiro_nome,
                "genero_original": linha["genero"],
                "genero_raw_original": linha["genero_raw"],
                "genero_br": genero_br,
                "resultado_br_raw": raw_br,
                "genero_internacional": genero_internacional,
                "resultado_internacional_raw": raw_internacional,
                "genero_final_ni": genero_final,
                "metodo_genero_final_ni": metodo_final,
                "ordem_inferencia": linha["ordem_inferencia"],
                "maior_titulacao": linha["maior_titulacao"],
            }
        )

        if i % intervalo == 0:
            tempo = time.time() - inicio
            velocidade = i / tempo if tempo > 0 else 0

            print(
                f"[PROGRESSO] Registros processados: {nfmt(i)} / {nfmt(total_ni)} | "
                f"Nomes únicos br-gender: {nfmt(len(cache_br))} | "
                f"Nomes únicos fallback: {nfmt(len(cache_internacional))} | "
                f"Velocidade: {nfmt(int(velocidade))} registros/s | "
                f"Tempo: {tempo / 60:.1f} min | "
                f"{uso_memoria()}",
                flush=True,
            )

    print_linha()
    print("[INFO] Inferência concluída. Salvando resultado em Parquet...", flush=True)

    # O resultado desta etapa é pequeno o suficiente para ser montado em memória. Mesmo assim, a saída fica em Parquet para manter o padrão do projeto.
    saida = pl.DataFrame(registros_saida)
    saida.write_parquet(arq_saida, compression="zstd")

    tempo_total = time.time() - inicio
    tamanho_saida = arq_saida.stat().st_size if arq_saida.exists() else 0

    resultado = {
        "entrada": str(arq_entrada),
        "saida": str(arq_saida),
        "data_processamento": agora_iso(),
        "total_ni_processados": total_ni,
        "nomes_unicos_br": len(cache_br),
        "nomes_unicos_fallback_internacional": len(cache_internacional),
        "tamanho_saida_gb": gb(tamanho_saida),
        "contagem_br": dict(cont_br),
        "contagem_internacional": dict(cont_internacional),
        "contagem_final": dict(cont_final),
        "contagem_metodo_final": dict(cont_metodo),
        "tempo_total_segundos": round(tempo_total, 2),
    }

    print_titulo("RESUMO DA SEGUNDA INFERÊNCIA")
    print(f"Registros NI processados:        {nfmt(total_ni)}", flush=True)
    print(f"Nomes únicos testados br-gender: {nfmt(len(cache_br))}", flush=True)
    print(f"Nomes únicos fallback:           {nfmt(len(cache_internacional))}", flush=True)
    print(f"Tamanho da saída:                {gb(tamanho_saida)}", flush=True)
    print(f"Tempo total:                     {tempo_total / 60:.1f} min", flush=True)
    print(f"{uso_memoria()}", flush=True)

    print("\nDistribuição final dos registros originalmente NI:", flush=True)
    for chave, qtd in cont_final.items():
        print(f"- {chave}: {nfmt(qtd)}", flush=True)

    print("\nMétodo final usado:", flush=True)
    for chave, qtd in cont_metodo.items():
        print(f"- {chave}: {nfmt(qtd)}", flush=True)

    return resultado

# =============================================================================
# Relatórios
# =============================================================================

# monta as seções do relatório e chama a função comum do utils.py
def salvar_relatorio_etapa(resultado):
    resumo = {
        "Entrada": resultado["entrada"],
        "Saída": resultado["saida"],
        "Data": resultado["data_processamento"],
        "Total NI processados": resultado["total_ni_processados"],
        "Nomes únicos br-gender": resultado["nomes_unicos_br"],
        "Nomes únicos fallback internacional": resultado["nomes_unicos_fallback_internacional"],
        "Tamanho da saída": resultado["tamanho_saida_gb"],
        "Tempo total segundos": resultado["tempo_total_segundos"],
    }

    secoes = [
        ("CONTAGEM BR-GENDER", resultado["contagem_br"]),
        ("CONTAGEM FALLBACK INTERNACIONAL", resultado["contagem_internacional"]),
        ("CONTAGEM FINAL DOS REGISTROS ORIGINALMENTE NI", resultado["contagem_final"]),
        ("CONTAGEM MÉTODO FINAL", resultado["contagem_metodo_final"]),
    ]

    salvar_relatorios(
        relatorio_txt,
        relatorio_json,
        "RELATÓRIO DE SEGUNDA INFERÊNCIA DE GÊNERO PARA NI",
        resultado,
        resumo=resumo,
        secoes=secoes,
    )

# função principal que executa a segunda inferência e salva os relatórios
def main():
    resultado = inferir_genero_ni(intervalo=10_000)
    salvar_relatorio_etapa(resultado)

    print_titulo("FIM DA SEGUNDA INFERÊNCIA DE GÊNERO")

if __name__ == "__main__":
    main()
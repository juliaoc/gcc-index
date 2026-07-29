from pathlib import Path
from datetime import datetime
import json
import time

import psutil


# =============================================================================
# Formatação e status
# =============================================================================

# formata números grandes para leitura no CMD, usando ponto como separador de milhar
def nfmt(valor):
    if valor is None:
        return "None"

    if isinstance(valor, float):
        return f"{valor:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".")

    return f"{int(valor):,}".replace(",", ".")


# converte bytes para GB, formatando com 2 casas decimais
def gb(valor):
    return f"{valor / (1024 ** 3):.2f} GB"


# mostra o uso atual de RAM em porcentagem e o total disponível em GB
def uso_memoria():
    mem = psutil.virtual_memory()
    return f"RAM usada: {mem.percent:.1f}% | RAM disponível: {gb(mem.available)}"


# data e hora no formato usado nos relatórios
def agora_iso():
    return datetime.now().isoformat(timespec="seconds")


# =============================================================================
# Caminhos e arquivos
# =============================================================================

# cria uma pasta caso ela ainda não exista
def garantir_pasta(caminho):
    Path(caminho).mkdir(parents=True, exist_ok=True)


# remove um arquivo antigo quando a etapa será reprocessada
def substituir_se_existir(caminho):
    caminho = Path(caminho)

    if caminho.exists():
        print(f"[AVISO] Arquivo de saída já existe e será substituído: {caminho}", flush=True)
        caminho.unlink()


# ajusta caminhos do Windows para o formato aceito pelo DuckDB
def caminho_duckdb(caminho):
    return str(caminho).replace("\\", "/")


# =============================================================================
# Prints auxiliares
# =============================================================================

def print_titulo(titulo):
    print("=" * 80, flush=True)
    print(titulo, flush=True)
    print("=" * 80, flush=True)


def print_linha():
    print("-" * 80, flush=True)


# =============================================================================
# Consultas DuckDB com status no CMD
# =============================================================================

# executa uma consulta que retorna só um valor
def consulta_valor(con, descricao, sql):
    print(f"[INFO] {descricao}...", flush=True)
    inicio = time.time()
    resultado = con.execute(sql).fetchone()[0]
    print(f"[OK] {descricao}: {nfmt(resultado)} ({time.time() - inicio:.1f}s)", flush=True)

    return resultado


# executa uma consulta que deve retornar uma linha
def consulta_linha(con, descricao, sql):
    print(f"[INFO] {descricao}...", flush=True)
    inicio = time.time()
    df = con.execute(sql).fetchdf()
    print(f"[OK] {descricao} concluído ({time.time() - inicio:.1f}s)", flush=True)

    if df.empty:
        return {}

    return df.iloc[0].to_dict()


# executa uma consulta que retorna uma tabela pequena para relatório
def consulta_tabela(con, descricao, sql):
    print(f"[INFO] {descricao}...", flush=True)
    inicio = time.time()
    df = con.execute(sql).fetchdf()
    print(f"[OK] {descricao}: {len(df)} linha(s) ({time.time() - inicio:.1f}s)", flush=True)

    return df.to_dict(orient="records")


# =============================================================================
# Relatórios
# =============================================================================

# salva um dicionário em JSON
def salvar_json(caminho, dados):
    caminho = Path(caminho)
    garantir_pasta(caminho.parent)

    with caminho.open("w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2, default=str)


# escreve uma seção do relatório TXT
# aceita dicionário, lista ou texto simples
def escrever_secao_txt(arquivo, titulo, conteudo):
    arquivo.write(titulo + "\n")
    arquivo.write("-" * 80 + "\n")

    if isinstance(conteudo, dict):
        for chave, valor in conteudo.items():
            arquivo.write(f"{chave}: {valor}\n")

    elif isinstance(conteudo, list):
        for item in conteudo:
            if isinstance(item, dict):
                arquivo.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
            else:
                arquivo.write(f"{item}\n")

    else:
        arquivo.write(f"{conteudo}\n")

    arquivo.write("\n")


# salva um relatório TXT com resumo e seções adicionais
def salvar_txt(caminho, titulo, resumo=None, secoes=None):
    caminho = Path(caminho)
    garantir_pasta(caminho.parent)

    resumo = resumo or {}
    secoes = secoes or []

    with caminho.open("w", encoding="utf-8") as arquivo:
        arquivo.write(titulo + "\n")
        arquivo.write("=" * 80 + "\n\n")

        if resumo:
            escrever_secao_txt(arquivo, "RESUMO", resumo)

        for titulo_secao, conteudo in secoes:
            escrever_secao_txt(arquivo, titulo_secao, conteudo)


# salva os dois relatórios usados em quase todas as etapas: JSON e TXT
def salvar_relatorios(caminho_txt, caminho_json, titulo, resultado, resumo=None, secoes=None):
    print_linha()
    print("[INFO] Salvando relatórios...", flush=True)

    salvar_json(caminho_json, resultado)
    salvar_txt(caminho_txt, titulo, resumo=resumo, secoes=secoes)

    print(f"[OK] Relatório TXT salvo em: {caminho_txt}", flush=True)
    print(f"[OK] Relatório JSON salvo em: {caminho_json}", flush=True)

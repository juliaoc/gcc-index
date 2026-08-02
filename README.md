# GCC-Index

Código do pipeline do meu TCC em Ciência da Computação, *GCC-Index: Um Indicador
de Coautoria por Gênero para Análise da Produção Científica*.

Aqui está só o código. Os dados brutos, as figuras, os relatórios e o texto em
LaTeX ficam de fora: são pesados, envolvem informação identificável de autores da
Plataforma Lattes e não fazem sentido separados do trabalho completo.

## Cálculo do GCC-Index

O cálculo fica todo em [`scripts/12_calcular_gcc_index.py`](scripts/12_calcular_gcc_index.py).
O script monta a vizinhança direta de cada autor a partir da lista de arestas,
conta quantos desses coautores foram inferidos como mulheres e como homens, e
grava um Parquet com uma linha por autor: as contagens, o GCC-Index e a cobertura
da inferência. Autores sem nenhum coautor `F` ou `M` saem com o indicador nulo e
`gcc_calculavel = 0`.

O indicador descreve a composição de gênero inferido entre os coautores diretos
distintos de um autor, numa rede de coautoria derivada da Plataforma Lattes:

```
GCC(a)       = (n_F - n_M) / (n_F + n_M)      exige n_F + n_M > 0
Cobertura(a) = (n_F + n_M) / total_coautores
```

`n_F` e `n_M` são as quantidades de coautores diretos distintos inferidos como
mulheres e como homens. O valor vai de -1 (só coautores inferidos como homens) a
+1 (só coautoras inferidas como mulheres). A cobertura diz que fração da
vizinhança direta entrou no denominador do indicador.

**Conta coautor distinto, não coautoria repetida.** Dois autores que publicaram
uma vez juntos pesam o mesmo que dois autores com vinte publicações em parceria:
o peso da aresta não entra em lugar nenhum do cálculo. É o `DISTINCT` no SQL que
garante isso.

No SQL do script, as duas fórmulas aparecem assim:

```sql
CASE
    WHEN COALESCE(c.n_f, 0) + COALESCE(c.n_m, 0) > 0
    THEN
        (CAST(COALESCE(c.n_f, 0) AS DOUBLE) - CAST(COALESCE(c.n_m, 0) AS DOUBLE))
        /
        (CAST(COALESCE(c.n_f, 0) AS DOUBLE) + CAST(COALESCE(c.n_m, 0) AS DOUBLE))
    ELSE NULL
END AS gcc_index,

CASE
    WHEN COALESCE(c.total_coautores, 0) > 0
    THEN CAST(COALESCE(c.n_coautores_genero_calculavel, 0) AS DOUBLE)
         / CAST(c.total_coautores AS DOUBLE)
    ELSE NULL
END AS cobertura_genero_coautores
```

`n_coautores_genero_calculavel` conta só `F` e `M`, então `Amb` e `NI` ficam no
denominador da cobertura sem entrar no numerador — na prática, `Amb` é tratado
como `NI`.

### Entradas, saídas e execução

| | |
|---|---|
| Entradas | `dados/intermediarios/arestas_brutas.parquet`, `dados/tratados/autores_com_genero.parquet` |
| Saída | `dados/tratados/gcc_index_autores.parquet` |
| Relatórios | `resultados/relatorios/calculo_gcc_index.txt` e `.json` |
| Posição no pipeline | depois do cruzamento com gênero (`11`), antes da classificação por limiar (`16`) |

```bash
python scripts/12_calcular_gcc_index.py
```

O script cria as pastas de saída se não existirem e substitui o Parquet anterior.
O agregado roda em DuckDB, configurado com `threads=4` e `memory_limit='12GB'`.

### Interpretação

Para interpretar o resultado uso um limiar de equilíbrio `epsilon = 0,10`: acima
de 0,10 é predomínio feminino, abaixo de -0,10 é predomínio masculino, e o
intervalo entre os dois é tratado como equilíbrio aproximado. A classificação em
si é aplicada pelo script `16`; a escolha do valor está no notebook 15.

O indicador descreve composição de vizinhança e nada além disso. Ele não mede
produtividade, impacto, qualidade da produção, posição de autoria, força ou
recorrência da parceria, preferência individual nem discriminação, e não permite
leitura causal.

O gênero é **inferido a partir do nome**, não é autodeclarado. A inferência roda
em cascata (biblioteca brasileira primeiro, internacional como reforço) e erra em
nomes ambíguos ou pouco frequentes. As categorias são `F`, `M`, `Amb` e `NI`; nas
análises mais recentes `Amb` entra junto com `NI`.

## Organização

```
scripts/          etapas do pipeline, numeradas na ordem de execução
scripts/auxiliares/  verificações de apoio
notebooks/        análises e geração de figuras e tabelas
```

Os números dos scripts seguem a ordem em que as etapas foram feitas, então há
lacunas na sequência — algumas etapas foram descartadas ou reorganizadas ao longo
do trabalho.

A ordem é: preparar a base de gênero (`04`, `06`, `07`, com as verificações em
`auxiliares/`), extrair e validar o grafo (`09`, `10`), cruzar autores com gênero
(`11`), calcular e classificar o indicador (`12`, `16`), montar as bases
analíticas (`17`, `19`, `20`) e, por fim, as extensões: estabilidade da
classificação (`25`), comparação com a área (`26`), recorte temporal (`23`,
`24`, `27`) e alcance temporal da coleta (`28`).

Cada script grava um relatório em `.txt` e `.json` no fim da execução, com as
contagens e validações daquela etapa.

## Rodando

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Os scripts esperam encontrar os dados nesta estrutura, que não vem no
repositório:

```
dados/brutos/grafo_original.gexf
dados/brutos/base_genero.csv.gz
```

As pastas de saída (`dados/intermediarios/`, `dados/tratados/`, `resultados/`)
são criadas automaticamente. Cada etapa depende do Parquet gerado pela anterior,
então a ordem importa.

O GEXF é grande demais para `networkx.read_gexf` — toda leitura do grafo é
incremental, via `iterparse`.

## Licença

MIT, veja [LICENSE](LICENSE). Vale para o código; o texto do TCC, os dados e os
resultados não estão neste repositório.

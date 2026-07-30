# GCC-Index

Código do pipeline do meu TCC em Ciência da Computação, *GCC-Index: Um Indicador
de Coautoria por Gênero para Análise da Produção Científica*.

Aqui está só o código. Os dados brutos, as figuras, os relatórios e o texto em
LaTeX ficam de fora: são pesados, envolvem informação identificável de autores da
Plataforma Lattes e não fazem sentido separados do trabalho completo.

## O indicador

O GCC-Index é calculado por autor e descreve a composição de gênero inferido
entre os coautores diretos distintos daquele autor, numa rede de coautoria
derivada da Plataforma Lattes:

```
GCC = (n_F - n_M) / (n_F + n_M)
```

`n_F` e `n_M` são as quantidades de coautores diretos distintos inferidos como
mulheres e como homens. O valor vai de -1 (só coautores inferidos como homens) a
+1 (só coautoras inferidas como mulheres). Conta coautor distinto, não coautoria
repetida — o peso da aresta não entra na conta.

Para interpretar o resultado uso um limiar de equilíbrio `epsilon = 0,10`: acima
de 0,10 é predomínio feminino, abaixo de -0,10 é predomínio masculino, e o
intervalo entre os dois é tratado como equilíbrio aproximado. A escolha desse
valor está no notebook 15.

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

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
23_inspecionar_spells_temporais_gexf.py

Inspeciona especificamente os elementos <spells> e <spell> do GEXF original,
sem carregar o grafo inteiro em memória.

Por que este script existe:
- O cabeçalho do GEXF declara graph mode="dynamic" e o arquivo tem muitos <spell>.
- Falta confirmar se esses <spell> pertencem a nós, arestas ou ambos, e quais
  atributos temporais aparecem neles: start, end, startopen, endopen etc.

Uso, a partir da raiz do projeto:

.venv\Scripts\python.exe scripts\23_inspecionar_spells_temporais_gexf.py --gexf "dados\brutos\grafo_original.gexf"

Saídas:

resultados\relatorios_numerados\23_spells_temporais_gexf_original.txt
resultados\relatorios_numerados\23_spells_temporais_gexf_original.json

Este script usa apenas a biblioteca padrão do Python.
Não usa NetworkX e não carrega o GEXF inteiro em memória.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import xml.etree.ElementTree as ET


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def clean_key(key: str) -> str:
    return local_name(key)


def open_xml(path: Path):
    if path.suffix.lower() == ".gz":
        return gzip.open(path, "rb")
    return path.open("rb")


def add_sample(bucket: list, value, max_samples: int = 10):
    if len(bucket) >= max_samples:
        return
    if value not in bucket:
        bucket.append(value)


def try_float(value):
    if value is None:
        return None
    try:
        x = float(str(value).strip())
        if math.isfinite(x):
            return x
    except Exception:
        return None
    return None


class NumericSummary:
    def __init__(self):
        self.count = 0
        self.min = None
        self.max = None

    def add(self, value):
        x = try_float(value)
        if x is None:
            return
        self.count += 1
        if self.min is None or x < self.min:
            self.min = x
        if self.max is None or x > self.max:
            self.max = x

    def to_dict(self):
        return {"count_numeric": self.count, "min": self.min, "max": self.max}


def entity_label(entity):
    if entity is None:
        return "unknown"
    return entity["type"]


def inspect_spells(gexf_path: Path, output_dir: Path, progress_every: int = 1_000_000) -> dict:
    if not gexf_path.exists():
        raise FileNotFoundError(f"Arquivo GEXF não encontrado: {gexf_path}")

    output_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()

    graph_attrs = {}
    counts = Counter()

    entity_stack = []

    spells_container_by_parent = Counter()
    spell_by_parent = Counter()
    spell_attrs_by_parent = {
        "node": Counter(),
        "edge": Counter(),
        "unknown": Counter(),
    }
    spell_attr_value_samples = {
        "node": defaultdict(list),
        "edge": defaultdict(list),
        "unknown": defaultdict(list),
    }
    spell_samples = {
        "node": [],
        "edge": [],
        "unknown": [],
    }
    numeric_summaries = {
        "node": defaultdict(NumericSummary),
        "edge": defaultdict(NumericSummary),
        "unknown": defaultdict(NumericSummary),
    }

    spell_attr_signatures = {
        "node": Counter(),
        "edge": Counter(),
        "unknown": Counter(),
    }

    with open_xml(gexf_path) as fh:
        context = ET.iterparse(fh, events=("start", "end"))

        for event, elem in context:
            tag = local_name(elem.tag)

            if event == "start":
                if tag == "graph":
                    graph_attrs.update({clean_key(k): v for k, v in elem.attrib.items()})

                elif tag == "node":
                    counts["nodes_seen"] += 1
                    entity_stack.append(
                        {
                            "type": "node",
                            "id": elem.attrib.get("id"),
                            "label": elem.attrib.get("label"),
                        }
                    )

                elif tag == "edge":
                    counts["edges_seen"] += 1
                    entity_stack.append(
                        {
                            "type": "edge",
                            "id": elem.attrib.get("id"),
                            "source": elem.attrib.get("source"),
                            "target": elem.attrib.get("target"),
                            "weight": elem.attrib.get("weight"),
                        }
                    )

                elif tag == "spells":
                    parent = entity_stack[-1] if entity_stack else None
                    parent_type = entity_label(parent)
                    spells_container_by_parent[parent_type] += 1

                elif tag == "spell":
                    parent = entity_stack[-1] if entity_stack else None
                    parent_type = entity_label(parent)
                    attrs = {clean_key(k): v for k, v in elem.attrib.items()}

                    spell_by_parent[parent_type] += 1

                    signature = tuple(sorted(attrs.keys())) if attrs else tuple()
                    spell_attr_signatures[parent_type][signature] += 1

                    for k, v in attrs.items():
                        spell_attrs_by_parent[parent_type][k] += 1
                        add_sample(spell_attr_value_samples[parent_type][k], v)
                        numeric_summaries[parent_type][k].add(v)

                    if len(spell_samples[parent_type]) < 20:
                        sample = {"spell_attrs": attrs}
                        sample["parent"] = dict(parent) if parent else None
                        spell_samples[parent_type].append(sample)

                total = counts["nodes_seen"] + counts["edges_seen"] + sum(spell_by_parent.values())
                if progress_every > 0 and total > 0 and total % progress_every == 0:
                    elapsed = time.time() - started
                    print(
                        f"[progresso] nós={counts['nodes_seen']:,} "
                        f"arestas={counts['edges_seen']:,} "
                        f"spells={sum(spell_by_parent.values()):,} "
                        f"tempo={elapsed/60:.1f} min",
                        flush=True,
                    )

            else:
                if tag in {"node", "edge"}:
                    if entity_stack:
                        entity_stack.pop()
                elem.clear()

    elapsed = time.time() - started

    def counter_to_dict(c: Counter):
        return {str(k): v for k, v in c.most_common()}

    result = {
        "metadata": {
            "script": Path(__file__).name,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "gexf_path": str(gexf_path),
            "gexf_size_bytes": gexf_path.stat().st_size,
            "elapsed_seconds": round(elapsed, 3),
            "note": "Inspeção incremental de <spells>/<spell>; não usa NetworkX.",
        },
        "graph_attrs": graph_attrs,
        "counts": dict(counts),
        "spells_container_by_parent": dict(spells_container_by_parent),
        "spell_by_parent": dict(spell_by_parent),
        "spell_attr_signatures": {
            parent: {str(tuple(k)): v for k, v in counter.most_common()}
            for parent, counter in spell_attr_signatures.items()
        },
        "spell_attrs_by_parent": {
            parent: counter_to_dict(counter)
            for parent, counter in spell_attrs_by_parent.items()
        },
        "spell_attr_value_samples": {
            parent: {k: v for k, v in values.items()}
            for parent, values in spell_attr_value_samples.items()
        },
        "numeric_summaries": {
            parent: {k: summary.to_dict() for k, summary in values.items()}
            for parent, values in numeric_summaries.items()
        },
        "spell_samples": spell_samples,
    }

    return result


def write_reports(result: dict, output_dir: Path) -> tuple[Path, Path]:
    json_path = output_dir / "23_spells_temporais_gexf_original.json"
    txt_path = output_dir / "23_spells_temporais_gexf_original.txt"

    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = []
    meta = result["metadata"]

    lines.append("RELATÓRIO 23 — INSPEÇÃO TEMPORAL DE <spells>/<spell> DO GEXF")
    lines.append("=" * 78)
    lines.append(f"Gerado em: {meta['generated_at']}")
    lines.append(f"Arquivo: {meta['gexf_path']}")
    lines.append(f"Tamanho: {meta['gexf_size_bytes']:,} bytes")
    lines.append(f"Tempo de execução: {meta['elapsed_seconds']:.1f} s")
    lines.append("")

    lines.append("1. ATRIBUTOS DO ELEMENTO <graph>")
    lines.append("-" * 78)
    for k, v in result["graph_attrs"].items():
        lines.append(f"- {k}: {v}")
    lines.append("")

    lines.append("2. CONTAGENS GERAIS")
    lines.append("-" * 78)
    lines.append(f"- Nós observados: {result['counts'].get('nodes_seen', 0):,}")
    lines.append(f"- Arestas observadas: {result['counts'].get('edges_seen', 0):,}")
    lines.append("")

    lines.append("3. CONTÊINERES <spells> POR TIPO DE ENTIDADE")
    lines.append("-" * 78)
    for parent, count in result["spells_container_by_parent"].items():
        lines.append(f"- {parent}: {count:,}")
    lines.append("")

    lines.append("4. ELEMENTOS <spell> POR TIPO DE ENTIDADE")
    lines.append("-" * 78)
    for parent, count in result["spell_by_parent"].items():
        lines.append(f"- {parent}: {count:,}")
    lines.append("")

    lines.append("5. ATRIBUTOS OBSERVADOS NOS <spell>")
    lines.append("-" * 78)
    for parent, attrs in result["spell_attrs_by_parent"].items():
        lines.append(f"[{parent}]")
        if not attrs:
            lines.append("- nenhum atributo observado")
            lines.append("")
            continue
        for attr, count in attrs.items():
            samples = result["spell_attr_value_samples"].get(parent, {}).get(attr, [])
            numeric = result["numeric_summaries"].get(parent, {}).get(attr, {})
            lines.append(
                f"- {attr}: count={count:,} | samples={samples} | "
                f"numeric={numeric}"
            )
        lines.append("")

    lines.append("6. ASSINATURAS DE ATRIBUTOS DOS <spell>")
    lines.append("-" * 78)
    for parent, signatures in result["spell_attr_signatures"].items():
        lines.append(f"[{parent}]")
        if not signatures:
            lines.append("- nenhuma")
            lines.append("")
            continue
        for signature, count in signatures.items():
            lines.append(f"- {signature}: {count:,}")
        lines.append("")

    lines.append("7. AMOSTRAS DE <spell> EM NÓS")
    lines.append("-" * 78)
    for sample in result["spell_samples"].get("node", []):
        lines.append(json.dumps(sample, ensure_ascii=False))
    if not result["spell_samples"].get("node"):
        lines.append("- nenhuma")
    lines.append("")

    lines.append("8. AMOSTRAS DE <spell> EM ARESTAS")
    lines.append("-" * 78)
    for sample in result["spell_samples"].get("edge", []):
        lines.append(json.dumps(sample, ensure_ascii=False))
    if not result["spell_samples"].get("edge"):
        lines.append("- nenhuma")
    lines.append("")

    lines.append("9. INTERPRETAÇÃO RÁPIDA")
    lines.append("-" * 78)
    edge_attrs = result["spell_attrs_by_parent"].get("edge", {})
    node_attrs = result["spell_attrs_by_parent"].get("node", {})

    has_edge_start = any(k.lower() in {"start", "startopen"} for k in edge_attrs)
    has_edge_end = any(k.lower() in {"end", "endopen"} for k in edge_attrs)
    has_node_start = any(k.lower() in {"start", "startopen"} for k in node_attrs)
    has_node_end = any(k.lower() in {"end", "endopen"} for k in node_attrs)

    if has_edge_start or has_edge_end:
        lines.append(
            "Foram encontrados atributos temporais em <spell> de arestas. "
            "Isso indica que o GEXF contém informação temporal associada às relações de coautoria. "
            "Verifique se os valores numéricos correspondem a anos."
        )
    elif has_node_start or has_node_end:
        lines.append(
            "Foram encontrados atributos temporais apenas em <spell> de nós. "
            "Isso indica temporalidade dos autores no grafo, mas não necessariamente ano da coautoria."
        )
    else:
        lines.append(
            "Não foram encontrados atributos start/end/startopen/endopen nos <spell>. "
            "Apesar de existirem elementos <spell>, é necessário inspecionar manualmente amostras do GEXF."
        )

    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return txt_path, json_path


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Inspeciona atributos temporais em <spells>/<spell> de um GEXF grande."
    )
    parser.add_argument(
        "--gexf",
        type=Path,
        default=Path("dados/brutos/grafo_original.gexf"),
        help="Caminho do arquivo GEXF original.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("resultados/relatorios_numerados"),
        help="Pasta de saída para TXT e JSON.",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=1_000_000,
        help="Mostrar progresso a cada N eventos principais. Use 0 para desativar.",
    )
    return parser.parse_args(argv)


def main(argv):
    args = parse_args(argv)

    print("[início] Inspecionando <spells>/<spell> do GEXF sem carregar o grafo inteiro...")
    print(f"[entrada] {args.gexf}")
    print(f"[saída]   {args.output_dir}")

    try:
        result = inspect_spells(args.gexf, args.output_dir, args.progress_every)
        txt_path, json_path = write_reports(result, args.output_dir)
    except Exception as exc:
        print(f"[erro] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print("[fim] Inspeção concluída.")
    print(f"[relatório TXT]  {txt_path}")
    print(f"[relatório JSON] {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

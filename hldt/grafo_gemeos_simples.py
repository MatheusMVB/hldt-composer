#!/usr/bin/env python3
"""Exporta um grafo básico Gêmeo -> Feature -> Propriedade, sem usar IA.

Lê --entrada (snapshot JSON) ou coleta do Ditto. O JSON inclui o snapshot para
ser passado ao hldt_simple_to_complex-grafo.py com --grafo-simples.
"""

import argparse
import copy
import json
import math
import os
from pathlib import Path
import sys
from urllib.parse import quote

import exec4_grafo as kg


FORMATO = "grafo_gemeos_simples_v1"


def construir_catalogo(itens, foco=""):
    """Mantém IDs de fontes compatíveis com a AST e explicita as features."""
    itens = kg.normalizar_itens(itens)
    grafo, fontes, aliases = kg.construir_grafo(itens, foco)
    por_id = {t["thingId"]: t for t in itens}
    simples = [n for n in grafo["nos"] if n["tipo"] == "GemeoSimples"]
    # As arestas diretas antigas são substituídas pela hierarquia das features.
    grafo["arestas"] = []
    for no in simples:
        thing = por_id[no["thingId"]]
        for nome, feature in sorted((thing.get("features") or {}).items()):
            if feature is None:
                continue
            if not isinstance(feature, dict):
                raise ValueError(f"Feature inválida: {no['thingId']}/{nome}.")
            fid = no["thingId"] + "#" + quote(kg.ponteiro(["features", nome]), safe="/~")
            grafo["nos"].append({
                "id": fid, "tipo": "Feature", "thingId": no["thingId"], "nome": nome,
                "caminho": ["features", nome],
                "metadados": copy.deepcopy({k: v for k, v in feature.items() if k != "properties"}),
            })
            grafo["arestas"].append({"origem": no["id"], "relacao": "tem_feature", "destino": fid})
            for ref, fonte in fontes.items():
                if fonte["thingId"] == no["thingId"] and fonte["feature"] == nome:
                    grafo["arestas"].append({"origem": fid, "relacao": "possui", "destino": ref})
    grafo["formato"] = FORMATO
    grafo["semantica"] = {
        "tem_feature": "Gêmeo simples contém uma feature do Ditto.",
        "possui": "Feature contém uma propriedade escalar identificada por JSON Pointer.",
        "metadados": "Attributes da Thing e campos da feature são preservados sem inferir unidades ou relações.",
    }
    return grafo, fontes, aliases


def exportar_grafo(itens):
    itens = kg.normalizar_itens(itens)
    grafo, _, _ = construir_catalogo(itens)
    ids = {n["thingId"] for n in grafo["nos"] if n["tipo"] == "GemeoSimples"}
    grafo["snapshot"] = copy.deepcopy(sorted((t for t in itens if t["thingId"] in ids),
                                             key=lambda t: t["thingId"]))
    return grafo


def ler_grafo(caminho, foco=""):
    """Confere o grafo exportado contra seu snapshot; não aceita fontes inventadas."""
    dados = kg.ler_json(caminho)
    if not isinstance(dados, dict) or dados.get("formato") != FORMATO or dados.get("versao") != 1:
        raise ValueError("Formato de grafo inválido. Gere o arquivo com grafo_gemeos_simples.py.")
    itens = kg.normalizar_itens(dados.get("snapshot"))
    esperado = exportar_grafo(itens)
    for campo in ("nos", "arestas", "semantica"):
        if dados.get(campo) != esperado[campo]:
            raise ValueError(f"Grafo inconsistente com o snapshot: {campo}.")
    return itens, construir_catalogo(itens, foco)


def main(argv=None):
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().with_name(".env"))
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except ImportError:
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entrada", type=Path, help="Snapshot local de Things; sem esta opção, coleta do Ditto.")
    parser.add_argument("--saida", type=Path, help="Arquivo JSON de saída; omitido: imprime em stdout.")
    parser.add_argument("--ditto-url", default=os.getenv("DITTO_URL", "http://127.0.0.1:8080/api/2/things"))
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout deve ser positivo e finito.")
    try:
        itens = kg.ler_json(args.entrada) if args.entrada else kg.coletar_ditto(
            args.ditto_url, os.getenv("DITTO_USER", "ditto"), os.getenv("DITTO_PASSWORD", "ditto"), args.timeout)
        grafo = exportar_grafo(itens)
        if args.saida:
            args.saida.parent.mkdir(parents=True, exist_ok=True)
            kg.salvar_json(args.saida, grafo)
            print(f"[+] Grafo salvo: {args.saida.resolve()}", file=sys.stderr)
        else:
            print(json.dumps(grafo, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except Exception as exc:
        print(f"[!] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

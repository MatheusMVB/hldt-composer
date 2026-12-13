#!/usr/bin/env python3
"""
Arquivador de Testes e Saídas de Gêmeos Digitais (HLDT + Ditto)
===============================================================
Salva os gêmeos digitais atuais do Eclipse Ditto (Gêmeos Simples e HLDTs),
extrai os contratos AST (.ast.json) para validação determinística posterior e,
opcionalmente, copia os logs/saídas da última bateria de execução para uma
pasta padronizada por data:

  Testes/Testes-DD-MM-AAAA
  Testes/Testes-DD-MM-AAAA-2
  Testes/Testes-DD-MM-AAAA-3
  ...
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sys

try:
    import requests
except ImportError:
    requests = None

import gerenciar_gemeos_simples as ggs

BASE_DIR = Path(__file__).resolve().parent
PASTA_TESTES_PADRAO = BASE_DIR / "Testes"
PASTA_BATERIAS_PADRAO = BASE_DIR / "saidas_baterias_validadas"


def criar_pasta_teste_datada(pasta_base: Path, data_str: str = None) -> Path:
    """Cria e retorna o caminho Testes-DD-MM-AAAA (ou -2, -3, ... se já existir)."""
    pasta_base.mkdir(parents=True, exist_ok=True)
    if not data_str:
        data_str = datetime.now().strftime("%d-%m-%Y")

    nome_base = f"Testes-{data_str}"
    candidato = pasta_base / nome_base
    if not candidato.exists():
        candidato.mkdir(parents=True, exist_ok=False)
        return candidato

    indice = 2
    while True:
        candidato = pasta_base / f"{nome_base}-{indice}"
        if not candidato.exists():
            candidato.mkdir(parents=True, exist_ok=False)
            return candidato
        indice += 1


def localizar_ultima_bateria(pasta_baterias: Path) -> Path:
    """Retorna a subpasta de bateria mais recente em saidas_baterias_validadas/, se existir."""
    if not pasta_baterias.is_dir():
        return None
    subpastas = sorted(
        [d for d in pasta_baterias.iterdir() if d.is_dir() and d.name.startswith("bateria_")],
        key=lambda d: d.stat().st_mtime,
    )
    return subpastas[-1] if subpastas else None


def extrair_ast_de_thing_hldt(thing: dict) -> dict:
    """Extrai o contrato AST de um Thing HLDT do Ditto, caso possua attributes.hldt_config."""
    attrs = thing.get("attributes") or {}
    if isinstance(attrs, dict) and "hldt_config" in attrs:
        ast_obj = {
            "tipo_arquitetura": attrs.get("arquitetura_modelada", attrs.get("tipo", "Complexo")),
            "foco_aplicado": attrs.get("foco", ""),
            "hldt_config": attrs["hldt_config"],
        }
        ast_obj["hldt_config"].setdefault("id", thing.get("thingId", "HLDT"))
        return ast_obj
    return None


def salvar_json(caminho: Path, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.write("\n")


def copiar_saidas_de_origem(pasta_origem: Path, pasta_destino: Path, pasta_asts: Path, pasta_logs: Path) -> dict:
    """Copia logs, ASTs e relatórios de uma pasta de bateria/execução para a pasta Testes-DD-MM-AAAA."""
    resumo = {"logs_copiados": 0, "asts_copiadas": 0, "relatorios_copiados": 0}
    if not pasta_origem or not pasta_origem.exists():
        return resumo

    # 1. Copiar ASTs da subpasta asts/ ou da raiz da origem
    fontes_ast = []
    if (pasta_origem / "asts").is_dir():
        fontes_ast.extend(sorted((pasta_origem / "asts").glob("*.ast.json")))
    fontes_ast.extend(sorted(pasta_origem.glob("*.ast.json")))
    for arq in ("ast.json", "config_hldt.json"):
        if (pasta_origem / arq).is_file():
            fontes_ast.append(pasta_origem / arq)

    for arq_ast in fontes_ast:
        pasta_asts.mkdir(parents=True, exist_ok=True)
        destino_ast = pasta_asts / arq_ast.name
        shutil.copy2(arq_ast, destino_ast)
        resumo["asts_copiadas"] += 1

    # 2. Copiar logs (subpasta logs/ ou execucao_*.txt na raiz)
    fontes_log = []
    if (pasta_origem / "logs").is_dir():
        fontes_log.extend(sorted((pasta_origem / "logs").glob("*.txt")))
    fontes_log.extend(sorted(pasta_origem.glob("*execucao_*.txt")))

    for idx, arq_log in enumerate(fontes_log, 1):
        pasta_logs.mkdir(parents=True, exist_ok=True)
        shutil.copy2(arq_log, pasta_logs / arq_log.name)
        # Também cria cópia padronizada execucao_XX.txt na raiz da pasta de teste para compatibilidade total
        nome_curto = f"execucao_{idx:02d}.txt"
        if not (pasta_destino / nome_curto).exists():
            shutil.copy2(arq_log, pasta_destino / nome_curto)
        resumo["logs_copiados"] += 1

    # 3. Copiar relatórios existentes (se houver)
    for nome_rel in ("relatorio_validacao.md", "relatorio_validacao.json", "tabela_hldts.md", "relatorio.md"):
        if (pasta_origem / nome_rel).is_file():
            shutil.copy2(pasta_origem / nome_rel, pasta_destino / nome_rel)
            resumo["relatorios_copiados"] += 1

    return resumo


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Salva os gêmeos do Ditto e suas saídas em uma pasta Testes/Testes-DD-MM-AAAA(-N) para validação posterior."
    )
    parser.add_argument(
        "--pasta-base",
        type=Path,
        default=PASTA_TESTES_PADRAO,
        help=f"Diretório raiz onde as pastas Testes-DD-MM-AAAA serão criadas (padrão: {PASTA_TESTES_PADRAO})",
    )
    parser.add_argument(
        "--data",
        help="Força uma data específica no formato DD-MM-AAAA (padrão: data de hoje).",
    )
    parser.add_argument(
        "--origem-saidas",
        type=Path,
        help="Pasta de bateria ou execução para copiar os logs/ASTs junto com os gêmeos do Ditto.",
    )
    parser.add_argument(
        "--incluir-ultima-bateria",
        action="store_true",
        help="Copia automaticamente os logs e ASTs da bateria mais recente de saidas_baterias_validadas/.",
    )
    parser.add_argument(
        "--apenas-com-ast",
        action="store_true",
        help="Salva apenas os HLDTs do Ditto que possuem attributes.hldt_config (ignora HLDTs legados sem AST).",
    )
    parser.add_argument(
        "--ditto-url",
        default=ggs.DEFAULT_DITTO_URL,
        help=f"URL do Eclipse Ditto (padrão: {ggs.DEFAULT_DITTO_URL})",
    )
    parser.add_argument("--user", default=ggs.DEFAULT_DITTO_USER, help="Usuário do Ditto (padrão: ditto)")
    parser.add_argument("--password", default=ggs.DEFAULT_DITTO_PASS, help="Senha do Ditto (padrão: ditto)")
    parser.add_argument("--descricao", default="", help="Nota ou descrição opcional sobre este teste.")
    args = parser.parse_args(argv)

    base_url = ggs.normalizar_url_base(args.ditto_url)
    auth = (args.user, args.password)

    # 1. Buscar todas as Things atuais no Ditto
    todas_things = ggs.buscar_todas_things(base_url, auth)
    simples = sorted([t for t in todas_things if not ggs.eh_hldt(t)], key=lambda x: x.get("thingId", ""))
    hldts = sorted([t for t in todas_things if ggs.eh_hldt(t)], key=lambda x: x.get("thingId", ""))

    if args.apenas_com_ast:
        hldts = [t for t in hldts if extrair_ast_de_thing_hldt(t) is not None]

    # Determina se há uma pasta de bateria de origem
    pasta_origem = args.origem_saidas
    if not pasta_origem and args.incluir_ultima_bateria:
        pasta_origem = localizar_ultima_bateria(PASTA_BATERIAS_PADRAO)

    if not todas_things and not pasta_origem:
        print("[!] Nenhuma Thing encontrada no Ditto e nenhuma --origem-saidas informada.")
        return 1

    # 2. Criar pasta Testes-DD-MM-AAAA (ou -2, -3...)
    pasta_teste = criar_pasta_teste_datada(args.pasta_base, args.data)
    pasta_asts = pasta_teste / "asts"
    pasta_logs = pasta_teste / "logs"

    print("=" * 75)
    print(f"   SALVANDO TESTE E SAÍDAS EM: {pasta_teste.name}")
    print("=" * 75)
    print(f"Caminho completo: {pasta_teste}")

    # 3. Salvar snapshots JSON do Ditto
    if todas_things:
        things_para_salvar = simples + hldts
        salvar_json(pasta_teste / "things.json", things_para_salvar)
        salvar_json(pasta_teste / "gemeos_simples.json", simples)
        salvar_json(pasta_teste / "hldts_ditto.json", hldts)
        print(f"[+] Snapshot do Ditto salvo: {len(simples)} gêmeo(s) simples e {len(hldts)} HLDT(s).")

    # 4. Extrair ASTs diretamente dos HLDTs do Ditto para a subpasta asts/
    asts_extraidas_ditto = 0
    for thing in hldts:
        ast_obj = extrair_ast_de_thing_hldt(thing)
        if ast_obj:
            pasta_asts.mkdir(parents=True, exist_ok=True)
            tid_limpo = re.sub(r"[^A-Za-z0-9_.-]+", "_", thing.get("thingId", "HLDT")).strip("_")
            salvar_json(pasta_asts / f"{tid_limpo}.ast.json", ast_obj)
            asts_extraidas_ditto += 1

    if asts_extraidas_ditto > 0:
        print(f"[+] {asts_extraidas_ditto} contrato(s) AST extraído(s) do Ditto em: {pasta_asts.relative_to(pasta_teste)}/")

    # 5. Copiar saídas/logs de uma bateria se solicitado
    resumo_copia = {"logs_copiados": 0, "asts_copiadas": 0, "relatorios_copiados": 0}
    if pasta_origem:
        resumo_copia = copiar_saidas_de_origem(pasta_origem, pasta_teste, pasta_asts, pasta_logs)
        print(
            f"[+] Saídas copiadas de '{pasta_origem.name}': "
            f"{resumo_copia['logs_copiados']} log(s), {resumo_copia['asts_copiadas']} AST(s)."
        )

    # 6. Salvar metadados do teste (manifesto_teste.json)
    manifesto = {
        "nome_pasta": pasta_teste.name,
        "criado_em": datetime.now().isoformat(),
        "descricao": args.descricao,
        "ditto_url": base_url,
        "total_things_ditto": len(simples) + len(hldts),
        "gemeos_simples_ids": [t.get("thingId") for t in simples],
        "hldts_ids": [t.get("thingId") for t in hldts],
        "asts_extraidas_do_ditto": asts_extraidas_ditto,
        "origem_saidas_copiada": str(pasta_origem) if pasta_origem else None,
        "resumo_arquivos_copiados": resumo_copia,
        "comando_para_validar": f"python3 validador_ast_deterministico.py {pasta_teste}",
    }
    salvar_json(pasta_teste / "manifesto_teste.json", manifesto)

    print("-" * 75)
    print("[✓] Teste salvo com sucesso! Para validar posteriormente, execute:")
    print(f"    python3 validador_ast_deterministico.py {pasta_teste.relative_to(BASE_DIR) if pasta_teste.is_relative_to(BASE_DIR) else pasta_teste}")
    print("=" * 75)
    return 0


if __name__ == "__main__":
    sys.exit(main())

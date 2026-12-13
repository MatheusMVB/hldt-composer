#!/usr/bin/env python3
"""
Gerenciador de Gêmeos Simples e Ambientes no Eclipse Ditto
==========================================================
Permite salvar (backup), restaurar/trocar perfis de gêmeos digitais simples
e gerenciar o estado do Eclipse Ditto sem perder dados antigos.

Funcionalidades:
  - listar-perfis: Lista os perfis de gêmeos simples salvos em perfis_gemeos_simples.json
  - status: Mostra todos os gêmeos simples e HLDTs que estão atualmente no Ditto
  - salvar: Faz backup dos gêmeos atualmente no Ditto para um novo perfil ou arquivo JSON
  - carregar: Insere/atualiza no Ditto os gêmeos simples de um perfil ou snapshot JSON
  - trocar: Faz backup opcional, remove os gêmeos simples antigos (e opcionalmente os HLDTs)
            e carrega o novo perfil de gêmeos simples no Ditto
  - limpar-simples: Remove apenas os gêmeos simples atuais do Ditto (mantendo HLDTs)
  - limpar-hldts: Remove apenas os HLDTs atuais do Ditto (mantendo gêmeos simples)
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import requests

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# ─── CONFIGURAÇÕES PADRÃO DO DITTO ───────────────────────────────
DEFAULT_DITTO_URL = os.getenv("DITTO_URL", "http://localhost:8080")
DEFAULT_DITTO_USER = os.getenv("DITTO_USER", "ditto")
DEFAULT_DITTO_PASS = os.getenv("DITTO_PASSWORD") or os.getenv("DITTO_PASS", "ditto")

BASE_DIR = Path(__file__).resolve().parent
ARQUIVO_PERFIS_PADRAO = BASE_DIR / "perfis_gemeos_simples.json"
PASTA_BACKUPS_PADRAO = BASE_DIR / "backups_ditto"

POLICY_PADRAO = {
    "policyId": "sensores:policy",
    "entries": {
        "owner": {
            "subjects": {
                "nginx:ditto": {
                    "type": "nginx basic auth user"
                }
            },
            "resources": {
                "thing:/": {
                    "grant": ["READ", "WRITE"],
                    "revoke": []
                },
                "policy:/": {
                    "grant": ["READ", "WRITE"],
                    "revoke": []
                }
            }
        }
    }
}


def normalizar_url_base(ditto_url: str) -> str:
    """Garante que a URL aponte para a raiz do Ditto (ex: http://localhost:8080)."""
    url = ditto_url.rstrip("/")
    for sufixo in ("/api/2/things", "/api/2/search/things", "/api/2"):
        if url.endswith(sufixo):
            url = url[: -len(sufixo)]
            break
    return url.rstrip("/")


def eh_hldt(thing: dict) -> bool:
    """Identifica se uma Thing é um Gêmeo de Alto Nível (HLDT / complexo / composto)."""
    thing_id = str(thing.get("thingId", ""))
    if "HLDT" in thing_id.upper():
        return True
    attrs = thing.get("attributes") or {}
    if isinstance(attrs, dict):
        tipo = str(attrs.get("tipo", "")).lower()
        if tipo in ("complexo", "composto", "complexo_composto"):
            return True
        if "hldt_config" in attrs or "motor_execucao" in attrs:
            return True
    return False


def buscar_todas_things(base_url: str, auth: tuple, timeout: int = 10) -> list:
    """Busca todas as Things cadastradas no Ditto via /api/2/search/things."""
    endpoint = f"{base_url}/api/2/search/things"
    headers = {"Accept": "application/json"}
    params = {"option": "size(200)"}

    try:
        resp = requests.get(endpoint, auth=auth, headers=headers, params=params, timeout=timeout)
        if resp.status_code == 200:
            dados = resp.json()
            if isinstance(dados, dict) and "items" in dados:
                return dados["items"]
            if isinstance(dados, list):
                return dados
            return []
        print(f"[!] Erro ao consultar Things no Ditto (HTTP {resp.status_code}): {resp.text}")
        return []
    except requests.exceptions.RequestException as exc:
        print(f"[!] Falha de conexão com o Ditto em {base_url}: {exc}")
        print(
            "[DICA] Verifique se os containers do Eclipse Ditto estão rodando no Docker:\n"
            "       cd docker/ditto && docker compose up -d\n"
            "       (ou passe --ditto-url http://<IP_OU_HOST>:<PORTA> se estiver em outra máquina/porta)"
        )
        return []


def garantir_policy(base_url: str, auth: tuple, policy_data: dict = None, dry_run: bool = False) -> bool:
    """Cria ou atualiza a policy padrão (sensores:policy) no Ditto."""
    policy = policy_data or POLICY_PADRAO
    policy_id = policy.get("policyId", "sensores:policy")
    endpoint = f"{base_url}/api/2/policies/{policy_id}"

    if dry_run:
        print(f"  [SIMULAÇÃO] Garantiria policy: {policy_id}")
        return True

    try:
        # Verifica se já existe
        check = requests.get(endpoint, auth=auth, timeout=5)
        if check.status_code == 200:
            print(f"  [✓] Policy '{policy_id}' já existe.")
            return True

        resp = requests.put(
            endpoint,
            auth=auth,
            headers={"Content-Type": "application/json"},
            json=policy,
            timeout=10,
        )
        if resp.status_code in (200, 201, 204):
            print(f"  [✓] Policy '{policy_id}' criada/atualizada com sucesso.")
            return True
        print(f"  [!] Aviso ao configurar policy '{policy_id}' (HTTP {resp.status_code}): {resp.text}")
        return False
    except requests.exceptions.RequestException as exc:
        print(f"  [✗] Erro ao configurar policy '{policy_id}': {exc}")
        return False


def inserir_thing(base_url: str, auth: tuple, thing: dict, dry_run: bool = False) -> bool:
    """Insere ou atualiza (PUT) uma Thing no Ditto."""
    thing_id = thing.get("thingId")
    if not thing_id:
        print("  [✗] Thing ignorada: campo 'thingId' ausente.")
        return False

    payload = {
        "thingId": thing_id,
        "policyId": thing.get("policyId", "sensores:policy"),
        "attributes": thing.get("attributes", {}),
        "features": thing.get("features", {"environment": {"properties": {}}}),
    }

    if dry_run:
        props = list(payload.get("features", {}).get("environment", {}).get("properties", {}).keys())
        print(f"  [SIMULAÇÃO] Inseriria PUT {thing_id} (propriedades: {props})")
        return True

    endpoint = f"{base_url}/api/2/things/{thing_id}"
    try:
        resp = requests.put(
            endpoint,
            auth=auth,
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=10,
        )
        if resp.status_code in (200, 201, 204):
            status_txt = "Criado" if resp.status_code == 201 else "Atualizado"
            print(f"  [✓] {status_txt}: {thing_id}")
            return True
        print(f"  [✗] Falha ao inserir {thing_id} (HTTP {resp.status_code}): {resp.text}")
        return False
    except requests.exceptions.RequestException as exc:
        print(f"  [✗] Erro na requisição para {thing_id}: {exc}")
        return False


def deletar_thing(base_url: str, auth: tuple, thing_id: str, dry_run: bool = False) -> bool:
    """Remove (DELETE) uma Thing do Ditto."""
    if dry_run:
        print(f"  [SIMULAÇÃO] Deletaria: {thing_id}")
        return True

    endpoint = f"{base_url}/api/2/things/{thing_id}"
    try:
        resp = requests.delete(endpoint, auth=auth, timeout=5)
        if resp.status_code in (200, 204, 404):
            print(f"  [✓] Removido: {thing_id}")
            return True
        print(f"  [✗] Falha ao remover {thing_id} (HTTP {resp.status_code}): {resp.text}")
        return False
    except requests.exceptions.RequestException as exc:
        print(f"  [✗] Erro ao remover {thing_id}: {exc}")
        return False


def carregar_arquivo_perfis(caminho: Path) -> dict:
    if not caminho.exists():
        return {}
    with open(caminho, "r", encoding="utf-8") as f:
        return json.load(f)


def salvar_arquivo_perfis(caminho: Path, perfis: dict):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(perfis, f, ensure_ascii=False, indent=2)


def extrair_twins_de_json(dados, apenas_simples: bool = True) -> list:
    """Extrai uma lista de Things de diferentes formatos de snapshot do projeto."""
    lista = []
    if isinstance(dados, list):
        lista = dados
    elif isinstance(dados, dict):
        if "twins" in dados and isinstance(dados["twins"], list):
            lista = dados["twins"]
        elif "items" in dados and isinstance(dados["items"], list):
            lista = dados["items"]
        elif "snapshot" in dados and isinstance(dados["snapshot"], list):
            lista = dados["snapshot"]
        elif "thingId" in dados:
            lista = [dados]

    twins_validos = [t for t in lista if isinstance(t, dict) and "thingId" in t]
    if apenas_simples:
        return [t for t in twins_validos if not eh_hldt(t)]
    return twins_validos


# ─── COMANDOS CLI ────────────────────────────────────────────────

def cmd_listar_perfis(args):
    perfis = carregar_arquivo_perfis(args.arquivo_perfis)
    if not perfis:
        print(f"[!] Nenhum perfil encontrado em {args.arquivo_perfis}")
        return 1

    print("=" * 70)
    print(f"   PERFIS DE GÊMEOS SIMPLES DISPONÍVEIS ({args.arquivo_perfis.name})")
    print("=" * 70)
    for nome, info in perfis.items():
        desc = info.get("descricao", "Sem descrição")
        twins = info.get("twins", [])
        ids = [t.get("thingId") for t in twins]
        print(f"\n• Perfil: {nome}")
        print(f"  Descrição: {desc}")
        print(f"  Gêmeos ({len(ids)}): {', '.join(ids)}")
    print("\n" + "=" * 70)
    return 0


def cmd_status(args, base_url: str, auth: tuple):
    things = buscar_todas_things(base_url, auth)
    simples = [t for t in things if not eh_hldt(t)]
    hldts = [t for t in things if eh_hldt(t)]

    print("=" * 70)
    print(f"   STATUS ATUAL DO ECLIPSE DITTO ({base_url})")
    print("=" * 70)
    print(f"Total de Things: {len(things)} | Gêmeos Simples: {len(simples)} | HLDTs: {len(hldts)}")
    print("-" * 70)

    print("\n[Gêmeos Simples Ativos]:")
    if not simples:
        print("  (nenhum gêmeo simples encontrado)")
    for t in sorted(simples, key=lambda x: x.get("thingId", "")):
        tid = t.get("thingId")
        props = list(t.get("features", {}).get("environment", {}).get("properties", {}).keys())
        attrs = list((t.get("attributes") or {}).keys())
        print(f"  • {tid}")
        print(f"    - attributes ({len(attrs)}): {attrs}")
        print(f"    - properties ({len(props)}): {props}")

    print("\n[Gêmeos Complexos / HLDTs Ativos]:")
    if not hldts:
        print("  (nenhum HLDT encontrado)")
    for t in sorted(hldts, key=lambda x: x.get("thingId", "")):
        tid = t.get("thingId")
        tipo = (t.get("attributes") or {}).get("tipo", "HLDT")
        print(f"  • {tid} (tipo: {tipo})")

    print("=" * 70)
    return 0


def cmd_salvar(args, base_url: str, auth: tuple):
    things = buscar_todas_things(base_url, auth)
    if not things:
        print("[!] Nenhuma Thing encontrada no Ditto para salvar.")
        return 1

    filtradas = things if args.incluir_hldts else [t for t in things if not eh_hldt(t)]
    if not filtradas:
        print("[!] Nenhum gêmeo simples encontrado no Ditto para salvar.")
        return 1

    # 1. Salvar em arquivo JSON se solicitado (ou backup automático)
    if args.saida:
        caminho_saida = Path(args.saida)
        caminho_saida.parent.mkdir(parents=True, exist_ok=True)
        with open(caminho_saida, "w", encoding="utf-8") as f:
            json.dump(filtradas, f, ensure_ascii=False, indent=2)
        print(f"[✓] {len(filtradas)} gêmeo(s) salvo(s) no arquivo: {caminho_saida}")

    # 2. Salvar dentro do catálogo de perfis se --perfil foi informado
    if args.perfil:
        perfis = carregar_arquivo_perfis(args.arquivo_perfis)
        perfis[args.perfil] = {
            "descricao": args.descricao or f"Perfil salvo do Ditto em {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "policy": POLICY_PADRAO,
            "twins": filtradas,
        }
        salvar_arquivo_perfis(args.arquivo_perfis, perfis)
        ids = [t.get("thingId") for t in filtradas]
        print(f"[✓] Perfil '{args.perfil}' salvo em {args.arquivo_perfis} com {len(ids)} gêmeos: {ids}")

    if not args.saida and not args.perfil:
        PASTA_BACKUPS_PADRAO.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        caminho_auto = PASTA_BACKUPS_PADRAO / f"backup_simples_{ts}.json"
        with open(caminho_auto, "w", encoding="utf-8") as f:
            json.dump(filtradas, f, ensure_ascii=False, indent=2)
        print(f"[✓] Backup automático de {len(filtradas)} gêmeo(s) salvo em: {caminho_auto}")

    return 0


def obter_twins_para_carregar(args) -> tuple:
    """Retorna (lista_de_twins, policy_dict, nome_origem)."""
    if args.arquivo:
        caminho = Path(args.arquivo)
        if not caminho.exists():
            raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")
        with open(caminho, "r", encoding="utf-8") as f:
            dados = json.load(f)
        twins = extrair_twins_de_json(dados, apenas_simples=not args.incluir_hldts)
        return twins, POLICY_PADRAO, f"arquivo '{caminho}'"

    if args.perfil:
        perfis = carregar_arquivo_perfis(args.arquivo_perfis)
        if args.perfil not in perfis:
            disponiveis = ", ".join(perfis.keys())
            raise KeyError(f"Perfil '{args.perfil}' não existe. Disponíveis: {disponiveis}")
        bloco = perfis[args.perfil]
        twins = extrair_twins_de_json(bloco, apenas_simples=not args.incluir_hldts)
        policy = bloco.get("policy", POLICY_PADRAO)
        return twins, policy, f"perfil '{args.perfil}'"

    raise ValueError("Informe --perfil <nome> ou --arquivo <caminho.json>.")


def cmd_carregar(args, base_url: str, auth: tuple):
    try:
        twins, policy, origem = obter_twins_para_carregar(args)
    except Exception as exc:
        print(f"[!] {exc}")
        return 1

    if not twins:
        print(f"[!] Nenhum gêmeo encontrado para carregar em {origem}.")
        return 1

    print("=" * 70)
    print(f"   CARREGANDO GÊMEOS NO DITTO ({origem})")
    print("=" * 70)
    garantir_policy(base_url, auth, policy, dry_run=args.dry_run)

    sucesso = 0
    for twin in twins:
        if inserir_thing(base_url, auth, twin, dry_run=args.dry_run):
            sucesso += 1

    print("-" * 70)
    print(f"[✓] Concluído: {sucesso}/{len(twins)} gêmeos carregados no Ditto.")
    print("=" * 70)
    return 0 if sucesso == len(twins) else 1


def cmd_trocar(args, base_url: str, auth: tuple):
    """Salva backup dos atuais (se houver), limpa os simples antigos e insere o novo perfil."""
    try:
        novos_twins, policy, origem = obter_twins_para_carregar(args)
    except Exception as exc:
        print(f"[!] {exc}")
        return 1

    if not novos_twins:
        print(f"[!] Nenhum gêmeo encontrado em {origem}.")
        return 1

    print("=" * 70)
    print(f"   TROCA DE CENÁRIO DE GÊMEOS SIMPLES -> {origem}")
    print("=" * 70)

    atuais = buscar_todas_things(base_url, auth)
    simples_atuais = [t for t in atuais if not eh_hldt(t)]
    hldts_atuais = [t for t in atuais if eh_hldt(t)]

    # 1. Backup automático antes de remover
    if simples_atuais and not args.sem_backup and not args.dry_run:
        PASTA_BACKUPS_PADRAO.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        arq_bkp = PASTA_BACKUPS_PADRAO / f"backup_antes_troca_{ts}.json"
        with open(arq_bkp, "w", encoding="utf-8") as f:
            json.dump(simples_atuais, f, ensure_ascii=False, indent=2)
        print(f"[1/4] Backup dos {len(simples_atuais)} gêmeos simples atuais salvo em: {arq_bkp.name}")
    else:
        print("[1/4] Backup automático ignorado ou sem gêmeos simples ativos.")

    # 2. Remover gêmeos simples antigos
    print(f"[2/4] Removendo {len(simples_atuais)} gêmeo(s) simples antigo(s)...")
    for t in simples_atuais:
        deletar_thing(base_url, auth, t["thingId"], dry_run=args.dry_run)

    # 3. Remover HLDTs se --limpar-hldts foi passado
    if args.limpar_hldts and hldts_atuais:
        print(f"[3/4] Removendo {len(hldts_atuais)} HLDT(s) antigo(s)...")
        for t in hldts_atuais:
            deletar_thing(base_url, auth, t["thingId"], dry_run=args.dry_run)
    else:
        print(f"[3/4] Mantendo {len(hldts_atuais)} HLDT(s) existente(s) no Ditto.")

    # 4. Inserir novos gêmeos simples
    print(f"[4/4] Inserindo {len(novos_twins)} gêmeo(s) de {origem}...")
    garantir_policy(base_url, auth, policy, dry_run=args.dry_run)
    sucesso = 0
    for twin in novos_twins:
        if inserir_thing(base_url, auth, twin, dry_run=args.dry_run):
            sucesso += 1

    print("-" * 70)
    print(f"[✓] Cenário trocado com sucesso! {sucesso}/{len(novos_twins)} gêmeos ativos.")
    print("=" * 70)
    return 0 if sucesso == len(novos_twins) else 1


def cmd_limpar(args, base_url: str, auth: tuple, apenas_hldts: bool):
    atuais = buscar_todas_things(base_url, auth)
    alvos = [t for t in atuais if eh_hldt(t)] if apenas_hldts else [t for t in atuais if not eh_hldt(t)]
    tipo_str = "HLDTs" if apenas_hldts else "Gêmeos Simples"

    if not alvos:
        print(f"[*] Nenhum {tipo_str} encontrado no Ditto para remover.")
        return 0

    print(f"[*] Removendo {len(alvos)} {tipo_str} do Ditto...")
    sucesso = 0
    for t in alvos:
        if deletar_thing(base_url, auth, t["thingId"], dry_run=args.dry_run):
            sucesso += 1
    print(f"[✓] {sucesso}/{len(alvos)} {tipo_str} removidos.")
    return 0


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Gerenciador de perfis e backup/restauração de Gêmeos Simples no Eclipse Ditto."
    )
    parser.add_argument("--ditto-url", default=DEFAULT_DITTO_URL, help=f"URL do Ditto (padrão: {DEFAULT_DITTO_URL})")
    parser.add_argument("--user", default=DEFAULT_DITTO_USER, help="Usuário do Ditto (padrão: ditto)")
    parser.add_argument("--password", default=DEFAULT_DITTO_PASS, help="Senha do Ditto (padrão: ditto)")
    parser.add_argument(
        "--arquivo-perfis",
        type=Path,
        default=ARQUIVO_PERFIS_PADRAO,
        help=f"Arquivo JSON com catálogo de perfis (padrão: {ARQUIVO_PERFIS_PADRAO.name})",
    )
    parser.add_argument("--dry-run", action="store_true", help="Apenas simula as operações sem alterar o Ditto")

    sub = parser.add_subparsers(dest="comando", required=True)

    # listar-perfis
    sub.add_parser("listar-perfis", help="Lista todos os perfis de gêmeos simples salvos no catálogo")

    # status
    sub.add_parser("status", help="Exibe os gêmeos simples e HLDTs atualmente cadastrados no Ditto")

    # salvar
    p_salvar = sub.add_parser("salvar", help="Salva os gêmeos simples que estão atualmente no Ditto")
    p_salvar.add_argument("--perfil", help="Nome do perfil para salvar/atualizar no catálogo perfis_gemeos_simples.json")
    p_salvar.add_argument("--descricao", help="Descrição opcional para o perfil salvo")
    p_salvar.add_argument("--saida", help="Caminho de um arquivo .json avulso para exportar o snapshot")
    p_salvar.add_argument("--incluir-hldts", action="store_true", help="Inclui também os HLDTs no backup")

    # carregar
    p_carregar = sub.add_parser("carregar", help="Insere/atualiza no Ditto os gêmeos simples de um perfil ou arquivo (sem apagar outros)")
    p_carregar.add_argument("--perfil", help="Nome do perfil em perfis_gemeos_simples.json (ex: seguranca_humano_ambiente, custo_fabrica)")
    p_carregar.add_argument("--arquivo", help="Caminho de qualquer arquivo JSON de Things/snapshot para restaurar")
    p_carregar.add_argument("--incluir-hldts", action="store_true", help="Carrega também os HLDTs se existirem no arquivo")

    # trocar
    p_trocar = sub.add_parser("trocar", help="Faz backup automático dos simples atuais, limpa-os e carrega um novo perfil de gêmeos simples")
    p_trocar.add_argument("--perfil", help="Nome do perfil em perfis_gemeos_simples.json")
    p_trocar.add_argument("--arquivo", help="Caminho de arquivo JSON com os novos gêmeos simples")
    p_trocar.add_argument("--limpar-hldts", action="store_true", help="Remove também os HLDTs antigos ao trocar de cenário")
    p_trocar.add_argument("--sem-backup", action="store_true", help="Não gera arquivo de backup automático antes de remover os antigos")
    p_trocar.add_argument("--incluir-hldts", action="store_true", help="Carrega também HLDTs do arquivo de entrada, se houver")

    # limpar-simples
    sub.add_parser("limpar-simples", help="Remove apenas os gêmeos simples atuais do Ditto (preserva os HLDTs)")

    # limpar-hldts
    sub.add_parser("limpar-hldts", help="Remove apenas os HLDTs atuais do Ditto (preserva os gêmeos simples)")

    return parser


def main(argv=None) -> int:
    parser = construir_parser()
    args = parser.parse_args(argv)

    if args.comando == "listar-perfis":
        return cmd_listar_perfis(args)

    base_url = normalizar_url_base(args.ditto_url)
    auth = (args.user, args.password)

    if args.comando == "status":
        return cmd_status(args, base_url, auth)
    if args.comando == "salvar":
        return cmd_salvar(args, base_url, auth)
    if args.comando == "carregar":
        return cmd_carregar(args, base_url, auth)
    if args.comando == "trocar":
        return cmd_trocar(args, base_url, auth)
    if args.comando == "limpar-simples":
        return cmd_limpar(args, base_url, auth, apenas_hldts=False)
    if args.comando == "limpar-hldts":
        return cmd_limpar(args, base_url, auth, apenas_hldts=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())

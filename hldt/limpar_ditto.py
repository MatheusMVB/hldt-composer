#!/usr/bin/env python3
"""
Script de Limpeza de HLDTs no Eclipse Ditto
============================================
Busca e remove entidades HLDT do Eclipse Ditto via API REST v2.
"""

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


def _normalizar_url_base(ditto_url: str) -> str:
    url = ditto_url.rstrip("/")
    for sufixo in ("/api/2/things", "/api/2/search/things", "/api/2"):
        if url.endswith(sufixo):
            url = url[: -len(sufixo)]
            break
    return url.rstrip("/")


# ─── CONFIGURAÇÕES DO DITTO ──────────────────────────────────────
DITTO_URL = _normalizar_url_base(os.getenv("DITTO_URL", "http://localhost:8080"))
DITTO_USER = os.getenv("DITTO_USER", "ditto")
DITTO_PASS = os.getenv("DITTO_PASSWORD") or os.getenv("DITTO_PASS", "ditto")
AUTH = (DITTO_USER, DITTO_PASS)

# Filtro de ID (deleta coisas que contenham 'HLDT_')
FILTRO_PREFIXO = "HLDT_"

# Quantidade de HLDTs mais recentes para MANTER (0 = deleta TODOS)
MANTER_ULTIMOS = 0

# Se True, apenas simula e mostra o que seria deletado sem apagar de fato
DRY_RUN = False


def buscar_hldts(ditto_url, auth):
    """Consulta a API do Ditto e retorna a lista de IDs de HLDTs encontrados."""
    endpoint = f"{ditto_url.rstrip('/')}/api/2/search/things"
    headers = {"Accept": "application/json"}
    
    # Busca coisas que tenham HLDT_ no ID
    params = {
        "filter": f'like(thingId,"*{FILTRO_PREFIXO}*")',
        "option": "size(100)"
    }

    try:
        response = requests.get(endpoint, auth=auth, headers=headers, params=params, timeout=10)
        
        if response.status_code == 200:
            dados = response.json()
            items = dados.get("items", [])
            # Extrai os IDs das entidades
            hldt_ids = [item["thingId"] for item in items if "thingId" in item]
            return hldt_ids
        else:
            print(f"[!] Erro ao buscar HLDTs no Ditto ({response.status_code}): {response.text}")
            return []
            
    except requests.exceptions.RequestException as e:
        print(f"[!] Falha na conexão com a API do Ditto: {e}")
        return []


def deletar_thing(ditto_url, auth, thing_id):
    """Envia requisição DELETE para remover um Thing no Ditto."""
    endpoint = f"{ditto_url.rstrip('/')}/api/2/things/{thing_id}"
    
    try:
        response = requests.delete(endpoint, auth=auth, timeout=5)
        if response.status_code in [200, 204]:
            print(f"  [✓] Removido com sucesso: {thing_id}")
            return True
        elif response.status_code == 404:
            print(f"  [-] Já não existe: {thing_id}")
            return True
        else:
            print(f"  [✗] Falha ao remover {thing_id} ({response.status_code}): {response.text}")
            return False
    except requests.exceptions.RequestException as e:
        print(f"  [✗] Erro na requisição para {thing_id}: {e}")
        return False


def main():
    print("=" * 60)
    print("   LIMPEZA DE HLDTS NO ECLIPSE DITTO")
    print("=" * 60)
    print(f"URL Ditto:      {DITTO_URL}")
    print(f"Filtro ID:      *{FILTRO_PREFIXO}*")
    print(f"Manter últimos: {MANTER_ULTIMOS}")
    print(f"Modo de teste:  {'SIM (DRY_RUN)' if DRY_RUN else 'NÃO (Remoção Real)'}")
    print("-" * 60)

    hldts = buscar_hldts(DITTO_URL, AUTH)

    if not hldts:
        print("[*] Nenhum HLDT encontrado para remoção.")
        return

    print(f"[+] Total de HLDTs encontrados: {len(hldts)}")

    # Ordena os IDs para definir a ordem de remoção (preservando os últimos se configurado)
    hldts_ordenados = sorted(hldts)
    
    if MANTER_ULTIMOS > 0 and len(hldts_ordenados) > MANTER_ULTIMOS:
        para_deletar = hldts_ordenados[:-MANTER_ULTIMOS]
        preservados = hldts_ordenados[-MANTER_ULTIMOS:]
        print(f"[*] Preservando os últimos {MANTER_ULTIMOS}: {preservados}")
    else:
        para_deletar = hldts_ordenados

    print(f"[*] Serão removidos {len(para_deletar)} HLDTs.\n")

    sucessos = 0
    falhas = 0

    for hid in para_deletar:
        if DRY_RUN:
            print(f"  [SIMULAÇÃO] Deletaria: {hid}")
            sucessos += 1
        else:
            if deletar_thing(DITTO_URL, AUTH, hid):
                sucessos += 1
            else:
                falhas += 1

    print("\n" + "=" * 60)
    print(f"   RESUMO DA LIMPEZA: {sucessos} removidos | {falhas} falhas")
    print("=" * 60)


if __name__ == "__main__":
    main()

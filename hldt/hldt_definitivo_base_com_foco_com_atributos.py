#!/usr/bin/env python3
"""Versão definitiva base com foco e com leitura dos atributos (attributes) das Things.

Modela e sincroniza o gêmeo digital de alto nível (HLDT) usando os valores das
propriedades (features), os metadados semânticos presentes em 'attributes' de cada
gêmeo simples e o FOCO estipulado pelo usuário (via argumento --foco ou input).
"""

import argparse
import json
import os
from pathlib import Path
import re
import statistics
import sys
import time
import base64
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

try:
    import requests
except ImportError:
    requests = None

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

# --- CONFIGURAÇÕES ---

DITTO_URL_BASE = os.getenv("DITTO_URL", "http://127.0.0.1:8080/api/2/things")
DITTO_AUTH = (os.getenv("DITTO_USER", "ditto"), os.getenv("DITTO_PASSWORD", "ditto"))
DITTO_POLICY = os.getenv("DITTO_POLICY", "sensores:policy")
GEMINI_API_KEY = os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY")
POLLING_INTERVAL = 10

FOCO_PADRAO = (
    "Gêmeo digital finaceiro com foco no custo operacional da fabrica"
)


# --- 1. BIBLIOTECA DE FUNÇÕES AST ---

def _achatar_tudo(args):
    plana = []
    for item in args:
        if isinstance(item, list):
            plana.extend(_achatar_tudo(item))
        elif isinstance(item, bool):
            plana.append(1.0 if item else 0.0)
        elif isinstance(item, (int, float)):
            plana.append(item)
    return plana


def media(*args):
    nums = _achatar_tudo(args)
    return round(statistics.mean(nums), 4) if nums else 0.0


def maximo(*args):
    nums = _achatar_tudo(args)
    return max(nums) if nums else 0.0


def minimo(*args):
    nums = _achatar_tudo(args)
    return min(nums) if nums else 0.0


def soma_agregada(*args):
    nums = _achatar_tudo(args)
    return sum(nums) if nums else 0.0


def ultimo_valor(*args):
    plana = []
    def _achatar_qualquer(itens):
        for i in itens:
            if isinstance(i, list):
                _achatar_qualquer(i)
            elif i is not None and i != "":
                plana.append(i)
    _achatar_qualquer(args)
    if not plana:
        return 0.0
    ultimo = plana[-1]
    if isinstance(ultimo, bool):
        return 1.0 if ultimo else 0.0
    return ultimo


def soma(*args):
    return sum(_achatar_tudo(args))


def subtracao(*args):
    nums = _achatar_tudo(args)
    if not nums:
        return 0.0
    res = nums[0]
    for v in nums[1:]:
        res -= v
    return res


def multiplicacao(*args):
    nums = _achatar_tudo(args)
    if not nums:
        return 0.0
    res = 1
    for v in nums:
        res *= v
    return res


def divisao(*args):
    nums = _achatar_tudo(args)
    if not nums or len(nums) < 2:
        return nums[0] if nums else 0.0
    res = nums[0]
    for v in nums[1:]:
        if v == 0:
            return 0.0
        res /= v
    return round(res, 4)


def tempo_atual(*args):
    """Retorna o timestamp exato do momento da execução do nó da AST."""
    return time.time()


def e_logico(*args):
    nums = _achatar_tudo(args)
    if not nums:
        return 0.0
    return 1.0 if all(v > 0 for v in nums) else 0.0


def ou_logico(*args):
    nums = _achatar_tudo(args)
    if not nums:
        return 0.0
    return 1.0 if any(v > 0 for v in nums) else 0.0


def nao_logico(*args):
    nums = _achatar_tudo(args)
    if not nums:
        return 1.0
    return 1.0 if nums[0] == 0 else 0.0


def maior_que(*args):
    nums = _achatar_tudo(args)
    if len(nums) >= 2:
        return 1.0 if nums[0] > nums[1] else 0.0
    return 0.0


def menor_que(*args):
    nums = _achatar_tudo(args)
    if len(nums) >= 2:
        return 1.0 if nums[0] < nums[1] else 0.0
    return 0.0


def igual_a(*args):
    if len(args) < 2:
        return 0.0
    val1 = args[0][0] if isinstance(args[0], list) and args[0] else args[0]
    val2 = args[1][0] if isinstance(args[1], list) and args[1] else args[1]
    return 1.0 if val1 == val2 else 0.0


def concatenar(*args):
    plana = []
    def _achatar_str(itens):
        for i in itens:
            if isinstance(i, list):
                _achatar_str(i)
            else:
                plana.append(str(i))
    _achatar_str(args)
    return " ".join(plana)


def condicional(*args):
    if len(args) < 3:
        return ""
    condicao, verdadeiro, falso = args[0], args[1], args[2]
    cond_val = condicao[0] if isinstance(condicao, list) and condicao else condicao
    verdadeiro_val = verdadeiro[0] if isinstance(verdadeiro, list) and verdadeiro else verdadeiro
    falso_val = falso[0] if isinstance(falso, list) and falso else falso

    is_true = False
    if isinstance(cond_val, (int, float)) and cond_val > 0:
        is_true = True
    elif isinstance(cond_val, str) and cond_val.lower() == "true":
        is_true = True
    elif isinstance(cond_val, bool) and cond_val:
        is_true = True

    return verdadeiro_val if is_true else falso_val


OPERACOES_MAP = {
    "media": media,
    "maximo": maximo,
    "minimo": minimo,
    "soma_agregada": soma_agregada,
    "ultimo_valor": ultimo_valor,
    "soma": soma,
    "subtracao": subtracao,
    "multiplicacao": multiplicacao,
    "divisao": divisao,
    "tempo_atual": tempo_atual,
    "e_logico": e_logico,
    "ou_logico": ou_logico,
    "nao_logico": nao_logico,
    "maior_que": maior_que,
    "menor_que": menor_que,
    "igual_a": igual_a,
    "concatenar": concatenar,
    "condicional": condicional,
}


# --- 2. LÓGICA DE AUTO-INCREMENTO ---

def get_next_hldt_id(all_items):
    max_idx = 0
    pattern = re.compile(r"HLDT_(\d+)")
    for item in all_items:
        thing_id = item.get("thingId", "")
        clean_id = thing_id.split(":")[-1] if ":" in thing_id else thing_id
        match = pattern.match(clean_id)
        if match:
            idx = int(match.group(1))
            if idx > max_idx:
                max_idx = idx
    return f"HLDT_{max_idx + 1}"


# --- 3. COMUNICAÇÃO COM DITTO ---

def fetch_data_from_ditto(url_base=DITTO_URL_BASE, auth=DITTO_AUTH):
    try:
        if requests is not None:
            response = requests.get(url_base, auth=auth, timeout=10)
            if response.status_code == 200:
                data = response.json()
                return data.get("items", []) if isinstance(data, dict) else data
            return []
        token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
        req = Request(url_base, headers={"Authorization": f"Basic {token}", "Accept": "application/json"})
        with urlopen(req, timeout=10) as resposta:
            data = json.load(resposta)
            return data.get("items", []) if isinstance(data, dict) else data
    except Exception as e:
        print(f"[Erro Fetch] {e}")
        return []


def filter_simple_twins(all_items):
    sdts = []
    for thing in all_items:
        thing_id = thing.get("thingId", "")
        if "HLDT" in thing_id.upper():
            continue
        tipo = str(thing.get("attributes", {}).get("tipo", "")).lower()
        if tipo in ["complexo", "composto", "gerado_por_ia", "complexo_composto"]:
            continue
        sdts.append(thing)
    return sdts


# --- 4. COMUNICAÇÃO COM NUVEM (IA) - COM FOCO E COM ATRIBUTOS ---

def extrair_valores_limpos(thing):
    features = thing.get("features", {}).get("environment", {}).get("properties", {})
    if not features:
        for f in thing.get("features", {}).values():
            if isinstance(f, dict):
                features.update(f.get("properties", {}))
    features_limpas = {}
    for k, v in features.items():
        if "timestamp" in k.lower() or v in [None, ""]:
            continue
        if isinstance(v, bool):
            features_limpas[k] = 1.0 if v else 0.0
        elif isinstance(v, str) and v.lower() in ["true", "false"]:
            features_limpas[k] = 1.0 if v.lower() == "true" else 0.0
        else:
            features_limpas[k] = v
    return features_limpas


def extrair_atributos_limpos(thing):
    atributos = thing.get("attributes", {}) or {}
    return {k: v for k, v in atributos.items() if v not in [None, ""]}


def analyze_with_cloud_ai(twins_puros, next_id, foco, modelo="gemini-2.5-flash"):
    if not foco or not foco.strip():
        raise ValueError("A versão com foco exige um foco não vazio.")

    resumo_twins = []
    for t in twins_puros:
        features_limpas = extrair_valores_limpos(t)
        atributos_limpos = extrair_atributos_limpos(t)
        if features_limpas:
            resumo_twins.append({
                "id": t.get("thingId"),
                "valores": features_limpas,
                "metadados": atributos_limpos,
            })

    prompt = f"""
    CONTEXTO: Criação de Gêmeos Digitais de Alto Nível (Complexos ou Compostos) via Árvore de Sintaxe Abstrata (AST).
    MODO DE OPERAÇÃO: Base Com Foco e Com Leitura dos Atributos (attributes) das Things.
    DADOS REAIS DISPONÍVEIS (VALORES E METADADOS/ATTRIBUTES): {json.dumps(resumo_twins, ensure_ascii=False)}

    FOCO DO USUÁRIO: {foco.strip()}

    LEIA OS ATRIBUTOS ('metadados') DAS THINGS PARA ENTENDER A DESCRIÇÃO DE CADA ATRIBUTO.
    USE A DESCRIÇÃO DOS ATRIBUTOS PARA ENTENDER COMO AGREGAR CADA ATRIBUTO.
    CRIE UMA PROPRIEDADE VIRTUAL DEDICADA PARA ARMAZENAR O MOMENTO DA ATUALIZAÇÃO USANDO A FUNÇÃO 'tempo_atual'.
    OS ATTRIBUTES NO DITTO FORNECEM UMA DESCRIÇÃO DE CADA ATRIBUTO DOS GÊMEOS UTILIZADOS.
    TAREFA: Defina a estratégia de fusão (Composto ou Complexo) e mapeie os atributos direcionados especificamente ao FOCO DO USUÁRIO.

    REGRAS DA AST E DE NEGÓCIO:
    1. Utilize os 'valores' para realizar os cálculos matemáticos. Para booleanos use 0.0 como False e 1.0 como True.
    2. Utilize os 'metadados' contidos em 'attributes' para entender a semântica e a finalidade de cada sensor, garantindo que o seu mapeamento de propriedades virtuais seja tecnicamente correto.
    3. Agregadores: 'media', 'maximo', 'minimo', 'soma_agregada', 'ultimo_valor'. Transformam arrays em números.
    4. Matemática: 'soma', 'subtracao', 'multiplicacao', 'divisao'. Operam sobre agregados.
    5. PROFUNDIDADE EXIGIDA: O Gêmeo deve detalhar o foco estipulado de forma analítica. A análise dos atributos e o foco do usuário devem guiar toda a modelagem.
    6. DEFINA ATRIBUTOS RELEVANTES PARA A ANÁLISE DO FOCO.
    7. NÃO INVENTE nomes de sensores primários. Use EXATAMENTE as chaves presentes nos 'DADOS REAIS DISPONÍVEIS' (preferencialmente no formato 'thingId.valores.propriedade' ou o nome exato da chave).
    8. ENCADEAMENTO DE VARIÁVEIS: Você PODE e DEVE criar propriedades de alto nível que dependem de outras propriedades virtuais que você acabou de criar. Respeite a ordem cronológica.
    9. Funções Lógicas e de Comparação: 'e_logico', 'ou_logico', 'nao_logico', 'maior_que', 'menor_que', 'igual_a'. Retornam 1.0 (Verdadeiro) ou 0.0 (Falso).
    10. Funções de Texto: 'concatenar' (junta strings ou valores com espaços), 'condicional' (recebe 3 argumentos: [condição, valor_se_verdadeiro, valor_se_falso]).
    11. Para passar textos literais na AST, escreva-os como strings no array de argumentos.

    ID OBRIGATÓRIO: {next_id}

    RETORNO ESPERADO (ESTRITAMENTE O JSON ABAIXO):
    {{
      "tipo_arquitetura": "Complexo",
      "foco_aplicado": {json.dumps(foco.strip(), ensure_ascii=False)},
      "hldt_config": {{
          "id": "{next_id}",
          "propriedades_virtuais": [
              {{
                  "nome": "momento_atualizacao",
                  "categoria": "Metadado",
                  "descricao_semantica": "Timestamp do momento de avaliação da AST",
                  "expressao": {{ "funcao": "tempo_atual", "argumentos": [] }}
              }},
              {{
                  "nome": "metrica_parcial_1",
                  "categoria": "Analitica",
                  "descricao_semantica": "Descricao do calculo base...",
                  "expressao": {{ "funcao": "media", "argumentos": [ "sensor_raw_1" ] }}
              }},
              {{
                  "nome": "status_operacional",
                  "categoria": "Sintese Textual",
                  "descricao_semantica": "Define se está em estado de alerta segundo o foco",
                  "expressao": {{ "funcao": "condicional", "argumentos": [ {{ "funcao": "maior_que", "argumentos": [ "metrica_parcial_1", "85" ] }}, "ALERTA", "NORMAL" ] }}
              }}
          ]
      }}
    }}
    """

    try:
        client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(api_version="v1beta"))
        response = client.models.generate_content(
            model=modelo,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
        )
        return json.loads(response.text)
    except Exception as e:
        print(f"[Erro Cloud IA - {modelo}] {e}")
        return None


# --- 5. MOTOR DE PROCESSAMENTO AST ---

def montar_payload_hldt(thing_id, propriedades_calculadas, config_ia, foco, policy_id=DITTO_POLICY):
    namespace = policy_id.split(":")[0]
    full_id = f"{namespace}:{thing_id}" if ":" not in thing_id else thing_id

    metadados_propriedades = {}
    for prop in config_ia["hldt_config"]["propriedades_virtuais"]:
        nome_prop = prop.get("nome")
        if nome_prop:
            metadados_propriedades[nome_prop] = {
                "categoria": prop.get("categoria", "Analitica"),
                "descricao": prop.get("descricao_semantica", ""),
            }

    propriedades_limpas = {k: v for k, v in propriedades_calculadas.items() if v is not None and v != ""}

    return {
        "thingId": full_id,
        "policyId": policy_id,
        "attributes": {
            "tipo": config_ia.get("tipo_arquitetura", "complexo_composto").lower(),
            "modo_geracao": "base_com_foco_com_atributos",
            "leitura_atributos": True,
            "foco": foco,
            "motor_execucao": "AST_Agregada",
            "dicionario_metadados": metadados_propriedades,
            "hldt_config": config_ia["hldt_config"],
        },
        "features": {
            "environment": {
                "properties": propriedades_limpas,
            }
        },
    }


def update_hldt(thing_id, propriedades_calculadas, config_ia, foco="", url_base=DITTO_URL_BASE, auth=DITTO_AUTH, policy_id=DITTO_POLICY):
    foco_efetivo = foco or config_ia.get("foco_aplicado", "")
    payload = montar_payload_hldt(thing_id, propriedades_calculadas, config_ia, foco_efetivo, policy_id)
    full_id = payload["thingId"]
    url = f"{url_base.rstrip('/')}/{full_id}"

    try:
        if requests is not None:
            response = requests.put(url, auth=auth, json=payload, timeout=10)
            if response.status_code in [200, 201, 204]:
                print(f"[+] Gêmeo {full_id} sincronizado! Valores: {payload['features']['environment']['properties']}")
                return True
            print(f"[-] Erro HTTP {response.status_code} ao atualizar {full_id}: {response.text}")
            return False
        token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
        req = Request(
            url,
            method="PUT",
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"},
        )
        with urlopen(req, timeout=10) as resposta:
            if resposta.status in [200, 201, 204]:
                print(f"[+] Gêmeo {full_id} sincronizado! Valores: {payload['features']['environment']['properties']}")
                return True
            return False
    except Exception as e:
        print(f"[!] Falha ao atualizar o HLDT: {e}")
        return False


def construir_contexto(twins):
    contexto = {}
    short_id_namespaces = {}
    for t in twins:
        thing_id = t.get("thingId", "")
        if "HLDT" in thing_id.upper():
            continue
        short_id = thing_id.split(":")[-1] if ":" in thing_id else thing_id
        short_id_namespaces.setdefault(short_id, set()).add(thing_id)
        props = extrair_valores_limpos(t)

        for chave, valor in props.items():
            if chave not in contexto:
                contexto[chave] = []
            contexto[chave].append(valor)

            contexto[f"{thing_id}.valores.{chave}"] = [valor]
            contexto[f"{thing_id}.{chave}"] = [valor]
            if len(short_id_namespaces[short_id]) == 1:
                contexto[f"{short_id}.{chave}"] = [valor]
            else:
                contexto.pop(f"{short_id}.{chave}", None)

        # Indexa caminhos JSON Pointer completos preservando exatamente o nome de cada feature real
        for feat_name, feat_obj in (t.get("features") or {}).items():
            if not isinstance(feat_obj, dict):
                continue
            for chave, valor in (feat_obj.get("properties") or {}).items():
                if "timestamp" in chave.lower() or valor in [None, ""]:
                    continue
                if isinstance(valor, bool):
                    val_limpo = 1.0 if valor else 0.0
                elif isinstance(valor, str) and valor.lower() in ["true", "false"]:
                    val_limpo = 1.0 if valor.lower() == "true" else 0.0
                else:
                    val_limpo = valor
                contexto[f"{thing_id}#/features/{feat_name}/properties/{chave}"] = [val_limpo]

    return contexto


def avaliar_expressao(expressao, contexto):
    if isinstance(expressao, dict) and "funcao" in expressao:
        func_name = expressao["funcao"]
        args = [avaliar_expressao(arg, contexto) for arg in expressao.get("argumentos", [])]

        if func_name in OPERACOES_MAP:
            resultado = OPERACOES_MAP[func_name](*args)
            if isinstance(resultado, str):
                return resultado
            return float(resultado) if resultado is not None else 0.0
        raise ValueError(f"Função desconhecida na AST: '{func_name}'")

    elif isinstance(expressao, str):
        if expressao in contexto:
            valores = contexto[expressao]
            return valores[0] if isinstance(valores, list) and len(valores) == 1 else valores

        if ":" in expressao:
            # Referências JSON Pointer (#/features/<feature>/properties/<prop>) exigem correspondência exata do caminho completo
            if "#/features/" in expressao:
                raise KeyError(f"Referência qualificada de sensor não encontrada no contexto: '{expressao}'")

            # Preserva estritamente o namespace explícito (incluindo namespaces com ponto como org.example)
            prefixo_ns, resto = expressao.split(":", 1)
            partes_ns = resto.split(".")
            chave_ns = f"{prefixo_ns}:{partes_ns[0]}.{partes_ns[-1]}" if len(partes_ns) >= 2 else ""
            if chave_ns and chave_ns in contexto:
                valores = contexto[chave_ns]
                return valores[0] if isinstance(valores, list) and len(valores) == 1 else valores
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*:[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+", expressao):
                raise KeyError(f"Referência qualificada de sensor não encontrada no contexto: '{expressao}'")
            return expressao

        partes = expressao.split(".")
        if len(partes) >= 2:
            chave_composta = f"{partes[0]}.{partes[-1]}"
            if chave_composta in contexto:
                valores = contexto[chave_composta]
                return valores[0] if isinstance(valores, list) and len(valores) == 1 else valores

        try:
            return float(expressao)
        except ValueError:
            if len(partes) >= 2 and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", p) for p in partes):
                raise KeyError(f"Referência qualificada de sensor não encontrada no contexto: '{expressao}'")
            return expressao

    if isinstance(expressao, bool):
        return 1.0 if expressao else 0.0
    return float(expressao) if isinstance(expressao, (int, float)) else expressao


def executar_fusao(config, twins):
    novas_props = {}
    contexto_atual = construir_contexto(twins)

    for prop in config["hldt_config"]["propriedades_virtuais"]:
        nome = prop["nome"]
        expressao = prop["expressao"]
        try:
            resultado = avaliar_expressao(expressao, contexto_atual)
            valor_final = round(resultado, 4) if isinstance(resultado, float) else resultado
            if valor_final is None:
                valor_final = 0.0
            novas_props[nome] = valor_final
            contexto_atual[nome] = [valor_final]
        except Exception as e:
            raise RuntimeError(f"Erro ao avaliar a propriedade '{nome}': {e}") from e

    novas_props["timestamp_geracao"] = time.time()
    return novas_props


# --- 6. MAIN ---

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--foco", help="Foco da análise; se omitido, solicita via terminal ou usa o foco padrão.")
    parser.add_argument("--entrada", type=Path, help="Snapshot JSON local de Things para execução offline.")
    parser.add_argument("--config", type=Path, help="Configuração AST JSON local para evitar chamada à IA.")
    parser.add_argument("--uma-vez", action="store_true", help="Executa apenas um ciclo de cálculo e encerra.")
    parser.add_argument("--publicar", action="store_true", help="Publica no Ditto mesmo quando usado com --uma-vez.")
    parser.add_argument("--intervalo", type=float, default=POLLING_INTERVAL, help="Intervalo entre ciclos (segundos).")
    parser.add_argument("--modelo", default=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"), help="Modelo Gemini.")
    parser.add_argument("--salvar-ast", type=Path, help="Salva o contrato AST gerado em um arquivo JSON.")
    args = parser.parse_args(argv)

    print("=" * 65)
    print("   MOTOR HLDT DEFINITIVO - BASE COM FOCO E COM ATRIBUTOS (AST)   ")
    print("=" * 65)

    config_importada = None
    if args.config:
        config_importada = json.loads(args.config.read_text(encoding="utf-8"))

    if args.foco is not None:
        foco_usuario = args.foco.strip()
    elif config_importada and config_importada.get("foco_aplicado"):
        foco_usuario = str(config_importada["foco_aplicado"]).strip()
    else:
        try:
            entrada_foco = input("\n[?] Especifique o foco (ou ENTER para o foco padrão de segurança): ").strip()
        except EOFError:
            entrada_foco = ""
        foco_usuario = entrada_foco if entrada_foco else FOCO_PADRAO

    if not foco_usuario:
        print("[!] Esta versão exige um foco válido.")
        return 1

    print(f"[*] Foco aplicado: {foco_usuario}")
    print("[*] Leitura de attributes: ATIVADA")
    print("[*] Iniciando coleta inicial de dados...")

    if args.entrada:
        dados = json.loads(args.entrada.read_text(encoding="utf-8"))
        todos_os_itens = dados.get("items", []) if isinstance(dados, dict) and "items" in dados else (
            [dados] if isinstance(dados, dict) else dados
        )
    else:
        todos_os_itens = fetch_data_from_ditto()

    proximo_id = get_next_hldt_id(todos_os_itens) if todos_os_itens else "HLDT_1"
    sensores_puros = filter_simple_twins(todos_os_itens)
    if not sensores_puros:
        print("[!] Nenhum sensor base disponível.")
        return 1

    config = None
    if config_importada is not None:
        config = config_importada
        config.setdefault("hldt_config", {})["id"] = proximo_id
        config["foco_aplicado"] = foco_usuario
    else:
        modelos_prioridade = [args.modelo, "gemini-1.5-flash"] if args.modelo != "gemini-1.5-flash" else [args.modelo]
        max_tentativas_por_modelo = 3
        for modelo in modelos_prioridade:
            print(f"\n[*] Iniciando pipeline de abstração com o modelo: {modelo}")
            for tentativa in range(max_tentativas_por_modelo):
                print(f"[*] Tentativa {tentativa + 1}/{max_tentativas_por_modelo}...")
                config = analyze_with_cloud_ai(sensores_puros, proximo_id, foco_usuario, modelo=modelo)
                if config and "hldt_config" in config:
                    print(f"[+] Abstração gerada com sucesso via {modelo}!")
                    break
                tempo_espera = (tentativa + 1) * 5
                print(f"[!] Falha ou instabilidade. Aguardando {tempo_espera}s...")
                time.sleep(tempo_espera)
            if config and "hldt_config" in config:
                break

    if not config or "hldt_config" not in config:
        print("[-] Falha crítica: Não foi possível obter uma configuração AST válida. Encerrando.")
        return 1

    print("\n[+] Estrutura AST Recebida:")
    print(json.dumps(config, indent=2, ensure_ascii=False))

    if args.salvar_ast:
        args.salvar_ast.parent.mkdir(parents=True, exist_ok=True)
        args.salvar_ast.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[+] Contrato AST salvo em: {args.salvar_ast}")

    hldt_id_final = config["hldt_config"]["id"]

    if args.uma_vez:
        try:
            resultado = executar_fusao(config, sensores_puros)
        except Exception as e:
            print(f"[-] Falha na avaliação da AST: {e}", file=sys.stderr)
            return 1
        if args.publicar:
            ok = update_hldt(hldt_id_final, resultado, config, foco=foco_usuario)
            return 0 if ok else 1
        else:
            payload = montar_payload_hldt(hldt_id_final, resultado, config, foco_usuario)
            print(f"[+] Gêmeo {payload['thingId']} calculado (modo local)! Valores: {resultado}")
        return 0

    print(f"\n[*] Iniciando Middleware ({args.intervalo}s)...")
    try:
        while True:
            itens_atualizados = fetch_data_from_ditto()
            twins_operacionais = filter_simple_twins(itens_atualizados)
            if twins_operacionais:
                try:
                    resultado = executar_fusao(config, twins_operacionais)
                    update_hldt(hldt_id_final, resultado, config, foco=foco_usuario)
                except Exception as e:
                    print(f"[!] Ciclo ignorado por erro na avaliação da AST: {e}", file=sys.stderr)
            time.sleep(args.intervalo)
    except KeyboardInterrupt:
        print("\n[*] Middleware finalizado.")
        return 0


if __name__ == "__main__":
    sys.exit(main())

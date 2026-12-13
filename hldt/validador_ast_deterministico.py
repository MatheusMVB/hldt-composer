#!/usr/bin/env python3
"""Validador Determinístico de Equivalência e Similaridade de AST para Gêmeos Digitais (HLDT).

Compara configurações AST geradas por IA (a partir de arquivos JSON, pastas de
execução ou logs textuais) contra uma AST Gabarito Manual (Ground Truth),
sem utilizar IA no processo de validação.

Etapas do método determinístico:
1. Extração e Normalização de Folhas (unifica formatos legado e explícito ref/virtual/literal).
2. Expansão de Variáveis Virtuais (AST Inlining / Unfolding): substitui referências a
   propriedades virtuais intermediárias por suas sub-árvores até que todas as folhas
   sejam sensores físicos ou constantes literais.
3. Canonicalização Algébrica e Lógica:
   - Remove agregadores unitários redundantes (media(x) -> x, ultimo_valor(x) -> x);
   - Normaliza comparações espelhadas (maior_que(17, x) -> menor_que(x, 17));
   - Desempacota cascas de apresentação textual (condicional(regra, "ALERTA", "OK") -> nucleo logico);
   - Ordena operandos de funções comutativas (soma, multiplicacao, e_logico, ou_logico, igual_a).
4. Análise Estrutural (Percorrimento da Árvore):
   - Cobertura de Sensores nas Folhas;
   - Similaridade de Caminhos Raiz -> Folha (Jaccard sobre caminhos de operadores até os sensores).
5. Verificação de Equivalência Funcional Determinística (Property-Based AST Testing):
   - Avalia a árvore do gabarito e as árvores candidatas da IA sobre uma bateria fixa
     de cenários de teste determinísticos;
   - Verifica igualdade numérica (dentro de tolerância) ou isomorfismo de partição
     lógica/simbólica (invariante a rótulos textuais ou polaridade booleana invertida).
"""

import argparse
import base64
import copy
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import time
from urllib.request import Request, urlopen

try:
    import requests
except ImportError:
    requests = None

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass


# ─── 1. OPERAÇÕES DO MOTOR AST (DETERMINÍSTICAS) ─────────────────────────────

OPERACOES_COMUTATIVAS = {"soma", "soma_agregada", "multiplicacao", "e_logico", "ou_logico", "igual_a"}
AGREGADORES_UNITARIOS = {"media", "maximo", "minimo", "soma_agregada", "ultimo_valor", "soma", "multiplicacao"}

# Mapeamento de sensores equivalentes (ex.: smartwatch e sensor humano medindo o mesmo operador)
ALIASES_SENSORES_EQUIVALENTES = {
    "sensores:human_smart_watch.valores.heart_rate": "sensores:humano.valores.batimento_cardiaco",
    "sensores:human_smart_watch.valores.temperature": "sensores:humano.valores.temperatura_corporal",
    "sensores:human_smart_watch.valores.oxygen_saturation": "sensores:humano.valores.oximetria",
}


def _achatar_numeros(args):
    plana = []
    for item in args:
        if isinstance(item, list):
            plana.extend(_achatar_numeros(item))
        elif isinstance(item, bool):
            plana.append(1.0 if item else 0.0)
        elif isinstance(item, (int, float)) and math.isfinite(item):
            plana.append(float(item))
        elif isinstance(item, str):
            if item.lower() in {"true", "false"}:
                plana.append(1.0 if item.lower() == "true" else 0.0)
            else:
                try:
                    val = float(item)
                    if math.isfinite(val):
                        plana.append(val)
                except ValueError:
                    pass
    return plana


def _eh_verdadeiro(val):
    if isinstance(val, list) and val:
        val = val[0]
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val > 0
    if isinstance(val, str):
        return val.lower() == "true"
    return False


def executar_funcao_ast(funcao, args, instante=1700000000.0):
    """Executa uma das 18 funções AST de forma determinística."""
    if funcao == "tempo_atual":
        return instante
    if funcao == "concatenar":
        partes = []
        def _flat_str(itens):
            for i in itens:
                if isinstance(i, list):
                    _flat_str(i)
                else:
                    partes.append(str(i))
        _flat_str(args)
        return " ".join(partes)
    if funcao == "ultimo_valor":
        plana = []
        def _flat_any(itens):
            for i in itens:
                if isinstance(i, list):
                    _flat_any(i)
                elif i is not None and i != "":
                    plana.append(i)
        _flat_any(args)
        if not plana:
            return 0.0
        ult = plana[-1]
        if isinstance(ult, bool):
            return 1.0 if ult else 0.0
        return ult
    if funcao == "igual_a":
        if len(args) < 2:
            return 0.0
        v1 = args[0][0] if isinstance(args[0], list) and args[0] else args[0]
        v2 = args[1][0] if isinstance(args[1], list) and args[1] else args[1]
        if isinstance(v1, (int, float)) or isinstance(v2, (int, float)):
            n1 = _achatar_numeros([v1])
            n2 = _achatar_numeros([v2])
            if n1 and n2:
                return 1.0 if abs(n1[0] - n2[0]) < 1e-6 else 0.0
        return 1.0 if str(v1).strip() == str(v2).strip() else 0.0
    if funcao == "condicional":
        if len(args) < 3:
            return ""
        cond = _eh_verdadeiro(args[0])
        escolhido = args[1] if cond else args[2]
        return escolhido[0] if isinstance(escolhido, list) and len(escolhido) == 1 else escolhido

    nums = _achatar_numeros(args)
    if not nums:
        return 0.0 if funcao != "nao_logico" else 1.0
    if funcao == "media":
        return round(statistics.mean(nums), 4)
    if funcao == "maximo":
        return max(nums)
    if funcao == "minimo":
        return min(nums)
    if funcao in {"soma", "soma_agregada"}:
        return sum(nums)
    if funcao == "subtracao":
        res = nums[0]
        for v in nums[1:]:
            res -= v
        return res
    if funcao == "multiplicacao":
        res = 1.0
        for v in nums:
            res *= v
        return res
    if funcao == "divisao":
        if len(nums) < 2:
            return nums[0]
        res = nums[0]
        for v in nums[1:]:
            if v == 0:
                return 0.0
            res /= v
        return round(res, 4)
    if funcao == "e_logico":
        return 1.0 if all(v > 0 for v in nums) else 0.0
    if funcao == "ou_logico":
        return 1.0 if any(v > 0 for v in nums) else 0.0
    if funcao == "nao_logico":
        return 1.0 if nums[0] == 0 else 0.0
    if funcao == "maior_que":
        return 1.0 if len(nums) >= 2 and nums[0] > nums[1] else 0.0
    if funcao == "menor_que":
        return 1.0 if len(nums) >= 2 and nums[0] < nums[1] else 0.0
    return 0.0


# ─── 2. EXTRAÇÃO DE AST DE ARQUIVOS JSON OU LOGS DE EXECUÇÃO ─────────────────

def extrair_ast_de_texto(conteudo_texto):
    """Extrai o objeto JSON da AST de um arquivo de texto/log de execução."""
    try:
        dados = json.loads(conteudo_texto)
        if isinstance(dados, dict):
            if "hldt_config" in dados:
                return dados
            if "ast" in dados and isinstance(dados["ast"], dict) and "hldt_config" in dados["ast"]:
                return dados["ast"]
            if "attributes" in dados and isinstance(dados["attributes"], dict):
                if "hldt_config" in dados["attributes"]:
                    return {
                        "tipo_arquitetura": dados["attributes"].get("arquitetura_modelada", "Composto"),
                        "foco_aplicado": dados["attributes"].get("foco", ""),
                        "hldt_config": dados["attributes"]["hldt_config"],
                    }
    except json.JSONDecodeError:
        pass

    # Procura bloco JSON contendo "hldt_config" dentro de log textual
    for match in re.finditer(r'"hldt_config"\s*:', conteudo_texto):
        pos_chave = match.start()
        trecho_anterior = conteudo_texto[:pos_chave]
        # Testa chaves '{' anteriores da mais próxima para a mais externa
        indices_abre = [m.start() for m in re.finditer(r"\{", trecho_anterior)]
        for inicio in reversed(indices_abre):
            texto_json = conteudo_texto[inicio:]
            pilha = 0
            em_string = False
            escape = False
            for i, ch in enumerate(texto_json):
                if escape:
                    escape = False
                    continue
                if ch == "\\":
                    escape = True
                    continue
                if ch == '"':
                    em_string = not em_string
                    continue
                if not em_string:
                    if ch == "{":
                        pilha += 1
                    elif ch == "}":
                        pilha -= 1
                        if pilha == 0:
                            candidato = texto_json[: i + 1]
                            try:
                                obj = json.loads(candidato)
                                if isinstance(obj, dict) and "hldt_config" in obj:
                                    return obj
                            except json.JSONDecodeError:
                                break
                            break
    return None


def carregar_ast_de_caminho(caminho):
    """Carrega uma AST a partir de um arquivo (.json ou .txt) ou pasta de execução."""
    p = Path(caminho)
    if p.is_dir():
        for candidato in ("ast.json", "config_hldt.json", "composicao.json", "gemeo_composto.json", "config_recebida.json"):
            arq = p / candidato
            if arq.is_file():
                ast_obj = extrair_ast_de_texto(arq.read_text(encoding="utf-8"))
                if ast_obj:
                    return ast_obj
        return None
    if p.is_file():
        return extrair_ast_de_texto(p.read_text(encoding="utf-8", errors="replace"))
    return None


# ─── 3. NORMALIZAÇÃO DE SENSORES, EXPANSÃO E CANONICALIZAÇÃO DA AST ──────────

def canonizar_id_sensor(ref_str, mapa_curto_para_longo=None):
    """Normaliza qualquer referência de sensor para 'namespace:thing.valores.propriedade'."""
    s = str(ref_str).strip()
    # Formato URI JSON Pointer: sensores:ambiente#/features/environment/properties/temperatura_c
    if "#/" in s:
        tid, ptr = s.split("#/", 1)
        partes = [p.replace("~1", "/").replace("~0", "~") for p in ptr.split("/") if p]
        prop = partes[-1] if partes else ""
        tid_norm = tid if ":" in tid else f"sensores:{tid}"
        chave = f"{tid_norm}.valores.{prop}"
        return ALIASES_SENSORES_EQUIVALENTES.get(chave, chave)

    # Formato thingId.valores.prop ou shortId.prop
    if ".valores." in s:
        tid, prop = s.split(".valores.", 1)
        tid_norm = tid if ":" in tid else f"sensores:{tid}"
        chave = f"{tid_norm}.valores.{prop}"
        return ALIASES_SENSORES_EQUIVALENTES.get(chave, chave)

    if "." in s and not s.replace(".", "", 1).isdigit():
        prefixo, prop = s.split(".", 1)
        prop_final = prop.split(".")[-1]
        tid_norm = prefixo if ":" in prefixo else f"sensores:{prefixo}"
        chave = f"{tid_norm}.valores.{prop_final}"
        return ALIASES_SENSORES_EQUIVALENTES.get(chave, chave)

    if mapa_curto_para_longo and s in mapa_curto_para_longo:
        escolhido = mapa_curto_para_longo[s]
        if isinstance(escolhido, list):
            if len(escolhido) == 1:
                return ALIASES_SENSORES_EQUIVALENTES.get(escolhido[0], escolhido[0])
            return {"funcao": "vetor_sensores", "argumentos": [{"sensor": e} for e in sorted(escolhido)]}
        return ALIASES_SENSORES_EQUIVALENTES.get(escolhido, escolhido)

    return ALIASES_SENSORES_EQUIVALENTES.get(s, s)


def construir_mapa_sensores_do_cenario(twins):
    """Cria mapa de nomes curtos de propriedades para caminhos completos a partir dos twins."""
    mapa = {}
    for t in twins:
        tid = t.get("thingId", "")
        if "HLDT" in tid.upper():
            continue
        props = t.get("features", {}).get("environment", {}).get("properties", {})
        for k in props:
            if "timestamp" in k.lower():
                continue
            caminho = f"{tid}.valores.{k}"
            caminho_canon = ALIASES_SENSORES_EQUIVALENTES.get(caminho, caminho)
            mapa.setdefault(k, [])
            if caminho_canon not in mapa[k]:
                mapa[k].append(caminho_canon)
    return mapa


def expandir_e_normalizar_expressao(expr, props_por_nome, mapa_sensores=None, visitados=None):
    """Passo 1 e 2: Faz o Inlining (expansão) das propriedades virtuais e normaliza folhas."""
    if visitados is None:
        visitados = set()

    if isinstance(expr, dict):
        if "funcao" in expr:
            func = expr["funcao"]
            args = []
            def _expandir_arg(a):
                if isinstance(a, list):
                    for sub in a:
                        _expandir_arg(sub)
                else:
                    args.append(expandir_e_normalizar_expressao(a, props_por_nome, mapa_sensores, visitados))
            for a in expr.get("argumentos", []):
                _expandir_arg(a)
            return canonicalizar_no({"funcao": func, "argumentos": args})
        if "virtual" in expr:
            nome_v = expr["virtual"]
            if nome_v in props_por_nome and nome_v not in visitados:
                return expandir_e_normalizar_expressao(
                    props_por_nome[nome_v], props_por_nome, mapa_sensores, visitados | {nome_v}
                )
            return {"virtual_nao_resolvida": nome_v}
        if "ref" in expr:
            canon = canonizar_id_sensor(expr["ref"], mapa_sensores)
            return canon if isinstance(canon, dict) else {"sensor": canon}
        if "literal" in expr:
            val = expr["literal"]
            if isinstance(val, bool):
                return {"literal": 1.0 if val else 0.0}
            if isinstance(val, (int, float)):
                return {"literal": round(float(val), 4)}
            if isinstance(val, str):
                try:
                    return {"literal": round(float(val), 4)}
                except ValueError:
                    return {"literal": val}
            return {"literal": val}

    if isinstance(expr, list):
        return [
            expandir_e_normalizar_expressao(item, props_por_nome, mapa_sensores, visitados)
            for item in expr
        ]

    if isinstance(expr, str):
        s = expr.strip()
        # 1. É outra propriedade virtual?
        if s in props_por_nome and s not in visitados:
            return expandir_e_normalizar_expressao(
                props_por_nome[s], props_por_nome, mapa_sensores, visitados | {s}
            )
        # 2. É um número em string?
        try:
            return {"literal": round(float(s), 4)}
        except ValueError:
            pass
        # 3. É uma referência de sensor explícita ou no mapa?
        if "#/" in s or ".valores." in s or (mapa_sensores and s in mapa_sensores):
            canon = canonizar_id_sensor(s, mapa_sensores)
            return canon if isinstance(canon, dict) else {"sensor": canon}
        if ":" in s or ("." in s and any(s.startswith(p) for p in ("machine", "ambiente", "humano", "custo"))):
            canon = canonizar_id_sensor(s, mapa_sensores)
            return canon if isinstance(canon, dict) else {"sensor": canon}
        # 4. Caso contrário, é literal textual
        return {"literal": s}

    if isinstance(expr, bool):
        return {"literal": 1.0 if expr else 0.0}
    if isinstance(expr, (int, float)):
        return {"literal": round(float(expr), 4)}
    return {"literal": expr}


def canonicalizar_no(no):
    """Passo 2: Normalização algébrica e lógica da árvore."""
    if not isinstance(no, dict) or "funcao" not in no:
        return no

    func = no["funcao"]
    args = no.get("argumentos", [])

    # 2.1 Remove agregador unitário sobre único escalar/sensor (ex: ultimo_valor(sensor) -> sensor)
    if func in AGREGADORES_UNITARIOS and len(args) == 1:
        unico = args[0]
        if isinstance(unico, dict) and ("sensor" in unico or "literal" in unico or "funcao" in unico):
            if unico.get("funcao") != "vetor_sensores":
                return unico

    # 2.2 Achatamento de operações associativas aninhadas: soma(soma(a, b), c) -> soma(a, b, c)
    if func in {"soma", "soma_agregada", "multiplicacao", "e_logico", "ou_logico"}:
        func_canon = "soma" if func == "soma_agregada" else func
        novos_args = []
        for a in args:
            a_func = "soma" if isinstance(a, dict) and a.get("funcao") == "soma_agregada" else (
                a.get("funcao") if isinstance(a, dict) else None
            )
            if a_func == func_canon:
                novos_args.extend(a.get("argumentos", []))
            else:
                novos_args.append(a)
        func = func_canon
        args = novos_args

    # 2.3 Espelhamento de desigualdades com literal à esquerda: maior_que(17, X) -> menor_que(X, 17)
    if func in {"maior_que", "menor_que"} and len(args) == 2:
        esq, dir_ = args[0], args[1]
        if isinstance(esq, dict) and "literal" in esq and not (isinstance(dir_, dict) and "literal" in dir_):
            func = "menor_que" if func == "maior_que" else "maior_que"
            args = [dir_, esq]

    # 2.4 Simplificação de igual_a(condicional(C, "A", "B"), "A") -> C (ou nao_logico(C))
    if func == "igual_a" and len(args) == 2:
        a0, a1 = args[0], args[1]
        if isinstance(a1, dict) and a1.get("funcao") == "condicional" and isinstance(a0, dict) and "literal" in a0:
            a0, a1 = a1, a0
        if isinstance(a0, dict) and a0.get("funcao") == "condicional" and isinstance(a1, dict) and "literal" in a1:
            c_args = a0.get("argumentos", [])
            if len(c_args) == 3:
                cond, v_true, v_false = c_args
                alvo = a1["literal"]
                if isinstance(v_true, dict) and v_true.get("literal") == alvo:
                    return cond
                if isinstance(v_false, dict) and v_false.get("literal") == alvo:
                    return canonicalizar_no({"funcao": "nao_logico", "argumentos": [cond]})

    # 2.5 Dupla negação: nao_logico(nao_logico(X)) -> X
    if func == "nao_logico" and len(args) == 1:
        interno = args[0]
        if isinstance(interno, dict) and interno.get("funcao") == "nao_logico" and len(interno.get("argumentos", [])) == 1:
            return interno["argumentos"][0]

    # 2.6 Ordenação canônica de argumentos em funções comutativas
    if func in OPERACOES_COMUTATIVAS:
        args = sorted(args, key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))

    return {"funcao": func, "argumentos": args}


def extrair_nucleo_logico(arvore_canon):
    """Remove casca textual externa (condicional/concatenar) para expor a árvore lógica/matemática."""
    if not isinstance(arvore_canon, dict) or "funcao" not in arvore_canon:
        return arvore_canon
    func = arvore_canon["funcao"]
    args = arvore_canon.get("argumentos", [])
    if func == "condicional" and len(args) == 3:
        cond, v_true, v_false = args
        # Se os ramos são literais (textos ou 0/1) ou concatenações textuais, o núcleo decisório é 'cond'
        ramos_textuais = all(
            (isinstance(r, dict) and ("literal" in r or r.get("funcao") in {"concatenar", "condicional"}))
            for r in (v_true, v_false)
        )
        if ramos_textuais:
            return extrair_nucleo_logico(cond)
    return arvore_canon


# ─── 4. EXTRAÇÃO DE SENSORES E CAMINHOS DA ÁRVORE (MÉTRICAS ESTRUTURAIS) ─────

def extrair_sensores_da_arvore(no):
    """Retorna o conjunto de todos os sensores nas folhas da árvore expandida."""
    sensores = set()
    if isinstance(no, dict):
        if "sensor" in no:
            sensores.add(no["sensor"])
        elif "funcao" in no:
            for arg in no.get("argumentos", []):
                sensores.update(extrair_sensores_da_arvore(arg))
    return sensores


def extrair_caminhos_raiz_folha(no, prefixo=()):
    """Extrai todos os caminhos de funções da raiz até cada sensor/literal."""
    caminhos = set()
    if isinstance(no, dict):
        if "sensor" in no:
            caminhos.add((*prefixo, f"SENSOR:{no['sensor']}"))
        elif "literal" in no:
            if isinstance(no["literal"], (int, float)):
                caminhos.add((*prefixo, f"LIT:{round(float(no['literal']), 2)}"))
        elif "funcao" in no:
            func = no["funcao"]
            # Ignora vetor_sensores intermediário no rótulo do caminho
            novo_prefixo = prefixo if func == "vetor_sensores" else (*prefixo, func)
            for arg in no.get("argumentos", []):
                caminhos.update(extrair_caminhos_raiz_folha(arg, novo_prefixo))
    return caminhos


def extrair_assinaturas_sensor_operador(no, op_pai=None):
    """Extrai pares (operador_imediato, sensor) para medir fidelidade operacional mesmo com De Morgan."""
    pares = set()
    if isinstance(no, dict):
        if "sensor" in no and op_pai:
            # Normaliza maior_que/menor_que como 'comparacao_limiar' para invariância a De Morgan (seguro vs alerta)
            op_norm = "comparacao_limiar" if op_pai in {"maior_que", "menor_que"} else op_pai
            pares.add((op_norm, no["sensor"]))
        elif "funcao" in no:
            func = no["funcao"]
            proximo_pai = op_pai if func == "vetor_sensores" else func
            for arg in no.get("argumentos", []):
                pares.update(extrair_assinaturas_sensor_operador(arg, proximo_pai))
    return pares


def calcular_similaridade_estrutural(arvore_cand, arvore_gab, sensores_obrigatorios=None):
    """Calcula métricas determinísticas de estrutura entre duas árvores AST."""
    nucleo_cand = extrair_nucleo_logico(arvore_cand)
    nucleo_gab = extrair_nucleo_logico(arvore_gab)

    sens_cand = extrair_sensores_da_arvore(arvore_cand) | extrair_sensores_da_arvore(nucleo_cand)
    sens_gab = set(sensores_obrigatorios) if sensores_obrigatorios else extrair_sensores_da_arvore(nucleo_gab)
    sens_gab = {ALIASES_SENSORES_EQUIVALENTES.get(s, s) for s in sens_gab}

    cobertura_sensores = len(sens_cand & sens_gab) / len(sens_gab) if sens_gab else 1.0
    precisao_sensores = len(sens_cand & sens_gab) / len(sens_cand) if sens_cand else 0.0

    caminhos_cand = extrair_caminhos_raiz_folha(nucleo_cand)
    caminhos_gab = extrair_caminhos_raiz_folha(nucleo_gab)
    uniao_cam = caminhos_cand | caminhos_gab
    jaccard_caminhos = len(caminhos_cand & caminhos_gab) / len(uniao_cam) if uniao_cam else 1.0

    pares_cand = extrair_assinaturas_sensor_operador(nucleo_cand)
    pares_gab = extrair_assinaturas_sensor_operador(nucleo_gab)
    uniao_pares = pares_cand | pares_gab
    similaridade_operacional = len(pares_cand & pares_gab) / len(uniao_pares) if uniao_pares else 1.0

    # Score estrutural composto: 50% cobertura de sensores + 30% assinatura operacional + 20% caminhos exatos
    score_estrutural = round(
        0.50 * cobertura_sensores + 0.30 * similaridade_operacional + 0.20 * jaccard_caminhos,
        4,
    )

    return {
        "cobertura_sensores": round(cobertura_sensores, 4),
        "precisao_sensores": round(precisao_sensores, 4),
        "similaridade_operacional": round(similaridade_operacional, 4),
        "jaccard_caminhos": round(jaccard_caminhos, 4),
        "score_estrutural": score_estrutural,
        "sensores_encontrados": sorted(sens_cand & sens_gab),
        "sensores_faltantes": sorted(sens_gab - sens_cand),
    }


# ─── 5. AVALIAÇÃO FUNCIONAL DETERMINÍSTICA NOS CENÁRIOS DE TESTE ─────────────

def construir_contexto_cenario(twins):
    """Monta o dicionário de leituras de um cenário de teste suportando todos os formatos de chave."""
    contexto = {}
    for t in twins:
        tid = t.get("thingId", "")
        if "HLDT" in tid.upper():
            continue
        short_id = tid.split(":")[-1] if ":" in tid else tid
        for feat_name, feat_obj in (t.get("features") or {}).items():
            props = (feat_obj or {}).get("properties") or {}
            for k, v in props.items():
                if "timestamp" in k.lower() or v is None or v == "":
                    continue
                val = (1.0 if v else 0.0) if isinstance(v, bool) else (
                    (1.0 if v.lower() == "true" else 0.0) if isinstance(v, str) and v.lower() in {"true", "false"} else v
                )
                contexto.setdefault(k, []).append(val)
                contexto[f"{tid}.valores.{k}"] = [val]
                contexto[f"{short_id}.{k}"] = [val]
                contexto[f"{tid}#/features/{feat_name}/properties/{k}"] = [val]
    return contexto


def avaliar_expressao_em_contexto(expr, contexto, instante=1700000000.0):
    """Avalia uma expressão AST (formato legado ou formato grafo) em um contexto determinístico."""
    if isinstance(expr, dict):
        if "funcao" in expr:
            func = expr["funcao"]
            raw_args = expr.get("argumentos", [])
            if func == "condicional" and len(raw_args) >= 3:
                cond_val = avaliar_expressao_em_contexto(raw_args[0], contexto, instante)
                ramo = raw_args[1] if _eh_verdadeiro(cond_val) else raw_args[2]
                return avaliar_expressao_em_contexto(ramo, contexto, instante)
            args = [avaliar_expressao_em_contexto(a, contexto, instante) for a in raw_args]
            return executar_funcao_ast(func, args, instante)
        if "ref" in expr:
            ref = expr["ref"]
            if ref in contexto:
                vals = contexto[ref]
                return vals[0] if len(vals) == 1 else vals
            canon = canonizar_id_sensor(ref)
            if isinstance(canon, str) and canon in contexto:
                vals = contexto[canon]
                return vals[0] if len(vals) == 1 else vals
            raise KeyError(f"Sensor ausente no cenário: {ref}")
        if "virtual" in expr:
            v = expr["virtual"]
            if v in contexto:
                vals = contexto[v]
                return vals[0] if len(vals) == 1 else vals
            raise KeyError(f"Propriedade virtual ausente: {v}")
        if "literal" in expr:
            val = expr["literal"]
            if isinstance(val, bool):
                return 1.0 if val else 0.0
            return val
        if "sensor" in expr:
            s = expr["sensor"]
            if s in contexto:
                vals = contexto[s]
                return vals[0] if len(vals) == 1 else vals
            prop_curta = s.split(".")[-1]
            if prop_curta in contexto:
                vals = contexto[prop_curta]
                return vals[0] if len(vals) == 1 else vals
            raise KeyError(f"Sensor canônico ausente: {s}")

    if isinstance(expr, list):
        return [avaliar_expressao_em_contexto(item, contexto, instante) for item in expr]

    if isinstance(expr, str):
        if expr in contexto:
            vals = contexto[expr]
            return vals[0] if isinstance(vals, list) and len(vals) == 1 else vals
        canon = canonizar_id_sensor(expr)
        if isinstance(canon, str) and canon in contexto:
            vals = contexto[canon]
            return vals[0] if isinstance(vals, list) and len(vals) == 1 else vals
        id_sem_ns = expr.split(":")[-1]
        partes = id_sem_ns.split(".")
        if len(partes) >= 2:
            composta = f"{partes[0]}.{partes[-1]}"
            if composta in contexto:
                vals = contexto[composta]
                return vals[0] if isinstance(vals, list) and len(vals) == 1 else vals
        chave_curta = partes[-1]
        if chave_curta in contexto:
            vals = contexto[chave_curta]
            return vals[0] if isinstance(vals, list) and len(vals) == 1 else vals
        try:
            return float(expr)
        except ValueError:
            return expr

    if isinstance(expr, bool):
        return 1.0 if expr else 0.0
    return expr


def executar_ast_completa_no_cenario(ast_config, twins, instante=1700000000.0):
    """Executa todas as propriedades virtuais da AST em ordem topológica/sequencial sobre um cenário."""
    contexto = construir_contexto_cenario(twins)
    props = ast_config.get("hldt_config", {}).get("propriedades_virtuais", [])
    resultados = {}
    pendentes = list(props)
    # Permite até N passadas para resolver mesmo quando a ordem no arquivo não é topológica
    for _ in range(len(props) + 1):
        ainda_pendentes = []
        progresso = False
        for prop in pendentes:
            nome = prop.get("nome")
            expr = prop.get("expressao")
            try:
                val = avaliar_expressao_em_contexto(expr, contexto, instante)
                if isinstance(val, float):
                    val = round(val, 4)
                resultados[nome] = val
                contexto[nome] = [val]
                progresso = True
            except Exception:
                ainda_pendentes.append(prop)
        pendentes = ainda_pendentes
        if not pendentes or not progresso:
            break
    # Se sobrou alguma pendente por erro, avalia com fallback 0.0
    for prop in pendentes:
        nome = prop.get("nome", "desconhecida")
        resultados[nome] = 0.0
        contexto[nome] = [0.0]
    return resultados


def _extrair_limiares_por_sensor(arvore, destino=None):
    """Coleta pares (sensor_canonico, limiar_numerico) em comparações da árvore canônica."""
    if destino is None:
        destino = {}
    if not isinstance(arvore, dict) or "funcao" not in arvore:
        return destino
    op = arvore["funcao"]
    args = arvore.get("argumentos", [])
    if op in {"maior_que", "menor_que", "igual_a"} and len(args) == 2:
        a, b = args
        if isinstance(a, dict) and "sensor" in a and isinstance(b, dict) and isinstance(b.get("literal"), (int, float)):
            destino.setdefault(a["sensor"], set()).add(float(b["literal"]))
        elif isinstance(b, dict) and "sensor" in b and isinstance(a, dict) and isinstance(a.get("literal"), (int, float)):
            destino.setdefault(b["sensor"], set()).add(float(a["literal"]))
    for arg in args:
        _extrair_limiares_por_sensor(arg, destino)
    return destino


def _aplicar_valor_sensor_em_twins(twins, sensor_canonico, valor):
    """Atualiza o valor do sensor (e aliases equivalentes) em uma cópia da lista de Things."""
    alvos = {sensor_canonico}
    for alias, canon in ALIASES_SENSORES_EQUIVALENTES.items():
        if canon == sensor_canonico:
            alvos.add(alias)
        elif alias == sensor_canonico:
            alvos.add(canon)

    alterou = False
    for alvo in alvos:
        if ".valores." not in alvo:
            continue
        thing_id, prop = alvo.split(".valores.", 1)
        for t in twins:
            if t.get("thingId") == thing_id:
                props = t.get("features", {}).get("environment", {}).get("properties", {})
                if prop in props:
                    props[prop] = valor
                    alterou = True
    return alterou


def gerar_cenarios_fronteira_automaticos(cenarios_base, arvore_gab, arvores_cand):
    """Gera cenários determinísticos de fronteira em torno de todos os limiares do gabarito e da candidata."""
    if not cenarios_base:
        return []

    # Escolhe o cenário base "normal/seguro" (cenário 0) como ponto de partida
    twins_base = cenarios_base[0]["twins"]
    limiares_por_sensor = _extrair_limiares_por_sensor(arvore_gab)
    for arvore_c in arvores_cand.values():
        _extrair_limiares_por_sensor(arvore_c, limiares_por_sensor)

    cenarios_extras = []
    vistos = set()

    for sensor in sorted(limiares_por_sensor.keys()):
        limiares = sorted(limiares_por_sensor[sensor])
        pontos = set()
        for t in limiares:
            eps = 0.5 if abs(t) >= 20 else (0.1 if abs(t) >= 2 else 0.05)
            pontos.add(round(t - eps, 4))
            pontos.add(round(t, 4))
            pontos.add(round(t + eps, 4))
        for t1, t2 in zip(limiares, limiares[1:]):
            pontos.add(round((t1 + t2) / 2.0, 4))

        for val_teste in sorted(pontos):
            chave = (sensor, val_teste)
            if chave in vistos:
                continue
            vistos.add(chave)
            twins_clone = copy.deepcopy(twins_base)
            if _aplicar_valor_sensor_em_twins(twins_clone, sensor, val_teste):
                cenarios_extras.append({
                    "nome": f"Fronteira {sensor.split('.')[-1]}={val_teste}",
                    "twins": twins_clone,
                })

    return cenarios_extras


def verificar_equivalencia_funcional(vetores_cand, vetores_gab, dominio, tolerancia=0.01):
    """Compara o vetor de saídas da propriedade candidata com o do gabarito nos cenários de teste."""
    if not vetores_gab or len(vetores_cand) != len(vetores_gab):
        return {"equivalente": False, "taxa_acerto_cenarios": 0.0, "modo_equivalencia": "incompativel"}

    n = len(vetores_gab)

    # Caso 1: Domínio Numérico Contínuo (ex.: Custo Operacional)
    if dominio == "custo_operacional":
        acertos = 0
        for vc, vg in zip(vetores_cand, vetores_gab):
            if isinstance(vc, (int, float)) and isinstance(vg, (int, float)):
                if abs(float(vc) - float(vg)) <= tolerancia:
                    acertos += 1
        taxa = round(acertos / n, 4)
        return {
            "equivalente": acertos == n,
            "taxa_acerto_cenarios": taxa,
            "modo_equivalencia": "igualdade_numerica_exata" if acertos == n else "divergencia_numerica",
        }

    # Caso 2: Domínio Lógico / Classificação de Segurança (suporta 0/1, invertido 1/0, ou textos simbólicos)
    idx_seguros = [i for i, v in enumerate(vetores_gab) if str(v).upper() in {"SEGURO", "NORMAL", "0", "0.0"}]
    idx_alertas = [i for i in range(n) if i not in idx_seguros]

    valores_seguros = {str(vetores_cand[i]).strip() for i in idx_seguros}
    valores_alertas = {str(vetores_cand[i]).strip() for i in idx_alertas}

    # Para ser funcionalmente equivalente, o valor produzido em todos os cenários seguros
    # deve ser único e estritamente disjunto dos valores produzidos em todos os cenários de alerta!
    if len(valores_seguros) == 1 and valores_alertas and valores_seguros.isdisjoint(valores_alertas):
        val_seg = next(iter(valores_seguros))
        modo = "particao_booleana_ou_textual_exata"
        if val_seg in {"1", "1.0", "True"}:
            modo = "logica_booleana_positiva_seguro_1"
        elif val_seg in {"0", "0.0", "False"}:
            modo = "logica_booleana_alerta_1"
        else:
            modo = "sintese_textual_isomorfica"
        return {
            "equivalente": True,
            "taxa_acerto_cenarios": 1.0,
            "modo_equivalencia": modo,
        }

    # Calcula taxa de acerto consistente sobre cenários seguros e de alerta
    if idx_seguros:
        val_seg_ref = str(vetores_cand[idx_seguros[0]]).strip()
        acertos_seg = sum(1 for i in idx_seguros if str(vetores_cand[i]).strip() == val_seg_ref)
        acertos_alerta = sum(1 for i in idx_alertas if str(vetores_cand[i]).strip() != val_seg_ref)
        taxa = round((acertos_seg + acertos_alerta) / n, 4)
    else:
        taxa = 0.0

    return {
        "equivalente": False,
        "taxa_acerto_cenarios": taxa,
        "modo_equivalencia": "particao_incompleta",
    }


# ─── 6. VALIDAÇÃO COMPLETA DE UMA AST CONTRA O GABARITO ──────────────────────

def validar_ast_contra_gabarito(ast_candidata, gabarito):
    """Percorre todas as propriedades da AST gerada pela IA e encontra a melhor correspondência com o gabarito."""
    if not ast_candidata or "hldt_config" not in ast_candidata:
        return {
            "veredito": "INVALIDO",
            "motivo": "Estrutura JSON não contém hldt_config.",
            "propriedade_principal_detectada": None,
            "score_final": 0.0,
        }

    props_cand = ast_candidata["hldt_config"].get("propriedades_virtuais", [])
    if not props_cand:
        return {
            "veredito": "INVALIDO",
            "motivo": "Lista propriedades_virtuais vazia.",
            "propriedade_principal_detectada": None,
            "score_final": 0.0,
        }

    cenarios = gabarito["cenarios_teste"]
    mapa_sensores = construir_mapa_sensores_do_cenario(cenarios[0]["twins"])

    # 1. Prepara a árvore canônica da propriedade principal do gabarito
    props_gab_map = {
        p["nome"]: p["expressao"]
        for p in gabarito["ast_padrao"]["hldt_config"]["propriedades_virtuais"]
    }
    nome_alvo_gab = gabarito["propriedade_principal"]
    arvore_gab_principal = expandir_e_normalizar_expressao(
        props_gab_map[nome_alvo_gab], props_gab_map, mapa_sensores
    )

    # 2. Expande todas as propriedades da AST candidata e prepara cenários (base + fronteira)
    props_cand_map = {p["nome"]: p.get("expressao") for p in props_cand if "nome" in p}
    arvores_cand = {
        nome: expandir_e_normalizar_expressao(expr, props_cand_map, mapa_sensores)
        for nome, expr in props_cand_map.items()
    }

    cenarios_efetivos = list(cenarios)
    if gabarito.get("dominio") != "custo_operacional":
        cenarios_efetivos.extend(
            gerar_cenarios_fronteira_automaticos(cenarios, arvore_gab_principal, arvores_cand)
        )

    # Executa o gabarito em todos os cenários (base + fronteira)
    vetores_gab_por_prop = {}
    for cenario in cenarios_efetivos:
        res_gab = executar_ast_completa_no_cenario(gabarito["ast_padrao"], cenario["twins"])
        for k, v in res_gab.items():
            vetores_gab_por_prop.setdefault(k, []).append(v)
    vetor_gab_principal = vetores_gab_por_prop[nome_alvo_gab]

    vetores_cand_por_prop = {}
    for cenario in cenarios_efetivos:
        res_cand = executar_ast_completa_no_cenario(ast_candidata, cenario["twins"])
        for k, v in res_cand.items():
            vetores_cand_por_prop.setdefault(k, []).append(v)

    # 3. Avalia cada propriedade candidata para encontrar a função principal equivalente
    melhor_cand = None
    melhor_score = -1.0

    for nome, arvore_c in arvores_cand.items():
        if "tempo_atual" in json.dumps(arvore_c):
            continue
        est = calcular_similaridade_estrutural(
            arvore_c, arvore_gab_principal, gabarito.get("sensores_obrigatorios")
        )
        func = verificar_equivalencia_funcional(
            vetores_cand_por_prop.get(nome, []),
            vetor_gab_principal,
            gabarito["dominio"],
            gabarito.get("tolerancia_numerica", 0.01),
        )
        # Score combinado: 60% equivalência funcional nos cenários + 40% estrutura/caminhos da árvore
        score_combinado = round(0.60 * func["taxa_acerto_cenarios"] + 0.40 * est["score_estrutural"], 4)
        # Uma propriedade de síntese principal deve agregar múltiplos sensores (cobertura >= 40%)
        eh_sintese_multissensor = est["cobertura_sensores"] >= 0.40
        chave_desempate = (
            eh_sintese_multissensor and func["equivalente"],
            eh_sintese_multissensor,
            score_combinado,
            est["cobertura_sensores"],
        )
        if melhor_cand is None or chave_desempate > melhor_cand["_chave"]:
            melhor_cand = {
                "_chave": chave_desempate,
                "nome": nome,
                "estrutural": est,
                "funcional": func,
                "score_combinado": score_combinado,
                "valores_cenarios": vetores_cand_por_prop.get(nome, []),
                "arvore_canonica": arvore_c,
            }
            melhor_score = score_combinado

    if melhor_cand is None:
        return {
            "veredito": "INVALIDO",
            "motivo": "Nenhuma propriedade analítica/síntese encontrada na AST.",
            "propriedade_principal_detectada": None,
            "score_final": 0.0,
        }

    melhor_cand.pop("_chave", None)
    est = melhor_cand["estrutural"]
    func = melhor_cand["funcional"]

    # 4. Critério Determinístico de Veredito
    if func["equivalente"] and est["cobertura_sensores"] >= 0.85:
        veredito = "VALIDO"
        motivo = (
            f"Equivalência funcional 100% ({func['modo_equivalencia']}) e "
            f"cobertura de sensores de {est['cobertura_sensores']*100:.1f}% na propriedade '{melhor_cand['nome']}'."
        )
    elif func["equivalente"] and est["cobertura_sensores"] >= 0.50:
        veredito = "VALIDO_COM_OMISSAO_PARCIAL"
        motivo = (
            f"Acertou 100% dos cenários de teste ({func['modo_equivalencia']}) em '{melhor_cand['nome']}', "
            f"mas omitiu sensores secundários ({', '.join(s.split('.')[-1] for s in est['sensores_faltantes'])})."
        )
    elif func["taxa_acerto_cenarios"] >= 0.70 or est["cobertura_sensores"] >= 0.75:
        veredito = "PARCIAL"
        faltantes_curtos = [s.split(".")[-1] for s in est["sensores_faltantes"]]
        detalhe_faltantes = f" Sensores ausentes: {', '.join(faltantes_curtos)}." if faltantes_curtos else ""
        motivo = (
            f"Estrutura compatível ({est['cobertura_sensores']*100:.1f}% dos sensores em '{melhor_cand['nome']}'), "
            f"porém divergência em {(1 - func['taxa_acerto_cenarios'])*100:.1f}% dos cenários ({func['modo_equivalencia']})."
            + detalhe_faltantes
        )
    else:
        veredito = "INVALIDO"
        faltantes_curtos = [s.split(".")[-1] for s in est["sensores_faltantes"]]
        motivo = (
            f"Fórmula ou limiares incorretos em '{melhor_cand['nome']}' "
            f"(acerto funcional: {func['taxa_acerto_cenarios']*100:.1f}%, cobertura de sensores: {est['cobertura_sensores']*100:.1f}%)."
        )

    return {
        "id_hldt": ast_candidata.get("hldt_config", {}).get("id", "N/A"),
        "veredito": veredito,
        "motivo": motivo,
        "propriedade_principal_detectada": melhor_cand["nome"],
        "score_final": melhor_score,
        "metricas_estruturais": est,
        "metricas_funcionais": func,
        "valores_nos_cenarios": melhor_cand["valores_cenarios"],
        "total_propriedades_ast": len(props_cand),
    }


def detectar_gabarito_automatico(ast_candidata, gabaritos_disponiveis):
    """Detecta automaticamente qual gabarito (custo ou segurança) se aplica à AST."""
    texto = json.dumps(ast_candidata, ensure_ascii=False).lower()
    if any(p in texto for p in ("valor_kwh", "machine1", "preco_hora_maquina", "bandeira")):
        return gabaritos_disponiveis["custo"]
    return gabaritos_disponiveis["seguranca"]


def gerar_relatorio_markdown(resultados_validacao, titulo="Relatório de Validação Determinística por AST"):
    total = len(resultados_validacao)
    validos = sum(1 for r in resultados_validacao if r["veredito"].startswith("VALIDO"))
    parciais = sum(1 for r in resultados_validacao if r["veredito"] == "PARCIAL")
    invalidos = sum(1 for r in resultados_validacao if r["veredito"] == "INVALIDO")
    taxa_sucesso = (validos / total * 100) if total else 0.0

    linhas = [
        f"# {titulo}",
        "",
        f"- **Total de ASTs avaliadas:** {total}",
        f"- **Válidas (`VALIDO` / `VALIDO_COM_OMISSAO_PARCIAL`):** {validos} ({taxa_sucesso:.2f}%)",
        f"- **Parciais (`PARCIAL`):** {parciais}",
        f"- **Inválidas (`INVALIDO`):** {invalidos}",
        "",
        "| Arquivo / Execução | ID HLDT | Propriedade Principal Detectada | Cobertura Sensores | Sim. Operacional | Acerto Cenários | Score Final | Veredito | Motivo Determinístico |",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    for item in resultados_validacao:
        est = item.get("metricas_estruturais") or {}
        func = item.get("metricas_funcionais") or {}
        cob = f"{est.get('cobertura_sensores', 0)*100:.1f}%"
        sim_op = f"{est.get('similaridade_operacional', 0)*100:.1f}%"
        acerto = f"{func.get('taxa_acerto_cenarios', 0)*100:.1f}%"
        score = f"{item.get('score_final', 0)*100:.1f}%"
        linhas.append(
            f"| `{item['origem']}` | `{item.get('id_hldt', 'N/A')}` | `{item.get('propriedade_principal_detectada') or '—'}` "
            f"| {cob} | {sim_op} | {acerto} | **{score}** | **{item['veredito']}** | {item['motivo']} |"
        )

    linhas.append("")
    return "\n".join(linhas)


def extrair_asts_de_lista_things(itens, origem_prefixo="ditto"):
    """Extrai múltiplos pares (origem, thing_id, ast_obj) de uma lista de Things do Ditto."""
    encontrados = []
    for thing in itens:
        if not isinstance(thing, dict):
            continue
        tid = thing.get("thingId", "")
        attrs = thing.get("attributes") or {}
        eh_hldt = (
            "HLDT" in str(tid).upper()
            or str(attrs.get("tipo", "")).lower() in ("complexo", "composto", "complexo_composto")
            or "hldt_config" in attrs
            or "motor_execucao" in attrs
        )
        if not eh_hldt:
            continue
        if isinstance(attrs, dict) and "hldt_config" in attrs:
            ast_obj = {
                "tipo_arquitetura": attrs.get("arquitetura_modelada", attrs.get("tipo", "Composto")),
                "foco_aplicado": attrs.get("foco", ""),
                "hldt_config": attrs["hldt_config"],
            }
            ast_obj["hldt_config"].setdefault("id", tid)
            encontrados.append((f"{origem_prefixo}:{tid}", tid, ast_obj))
        else:
            encontrados.append((f"{origem_prefixo}:{tid}", tid, None))
    return encontrados


def buscar_things_do_ditto(ditto_url, user="ditto", password="ditto", timeout=10):
    """Busca todas as Things atualmente cadastradas no Eclipse Ditto."""
    url = ditto_url.rstrip("/")
    for sufixo in ("/api/2/things", "/api/2/search/things", "/api/2"):
        if url.endswith(sufixo):
            url = url[: -len(sufixo)]
            break
    endpoint = f"{url}/api/2/search/things?option=size(200)"
    try:
        if requests is not None:
            resp = requests.get(endpoint, auth=(user, password), headers={"Accept": "application/json"}, timeout=timeout)
            if resp.status_code == 200:
                dados = resp.json()
                return dados.get("items", []) if isinstance(dados, dict) else dados
            print(f"[!] Erro HTTP {resp.status_code} ao consultar o Ditto: {resp.text}", file=sys.stderr)
            return []
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        req = Request(endpoint, headers={"Authorization": f"Basic {token}", "Accept": "application/json"})
        with urlopen(req, timeout=timeout) as resp:
            dados = json.load(resp)
            return dados.get("items", []) if isinstance(dados, dict) else dados
    except Exception as exc:
        print(f"[!] Falha ao conectar ao Ditto em {url}: {exc}", file=sys.stderr)
        return []


def coletar_alvos(caminhos_entrada):
    """Expande arquivos e diretórios em uma lista ordenada de arquivos/pastas com AST."""
    alvos = []
    for caminho in caminhos_entrada:
        p = Path(caminho)
        if p.is_file():
            alvos.append(p)
        elif p.is_dir():
            # Se a própria pasta é uma execução de grafo
            if any((p / arq).is_file() for arq in ("ast.json", "config_hldt.json", "composicao.json")):
                alvos.append(p)
                continue
            # Se a pasta possui subpasta 'asts/' com arquivos *.ast.json (ex.: bateria ou Testes-DD-MM-AAAA)
            if (p / "asts").is_dir():
                arqs_ast = sorted((p / "asts").glob("*.ast.json"))
                if arqs_ast:
                    alvos.extend(arqs_ast)
                    continue
            # Se a própria pasta possui arquivos *.ast.json diretamente
            arqs_ast_diretos = sorted(p.glob("*.ast.json"))
            if arqs_ast_diretos:
                alvos.extend(arqs_ast_diretos)
                continue
            # Caso contrário, busca subpastas de grafo ou logs execucao_*.txt / 2execucao_*.txt
            subpastas_grafo = sorted(
                d for d in p.iterdir()
                if d.is_dir() and any((d / a).is_file() for a in ("ast.json", "config_hldt.json", "composicao.json"))
            )
            if subpastas_grafo:
                alvos.extend(subpastas_grafo)
            arquivos_log = sorted(
                f for f in p.iterdir()
                if f.is_file() and (
                    re.match(r".*execucao_\d+.*\.txt$", f.name)
                    or re.match(r"tentativa_\d+\.txt$", f.name)
                    or f.name in {"ast.json", "config_hldt.json"}
                )
            )
            if arquivos_log:
                alvos.extend(arquivos_log)
                continue
            # Se tiver subpasta 'logs/' com execucao_*.txt
            if (p / "logs").is_dir():
                logs_sub = sorted((p / "logs").glob("*execucao_*.txt"))
                if logs_sub:
                    alvos.extend(logs_sub)
                    continue
            # Fallback: snapshot de Things do Ditto (hldts_ditto.json / things.json / localhost.json)
            for snap_nome in ("hldts_ditto.json", "things.json", "localhost.json", "Twins.json"):
                if (p / snap_nome).is_file():
                    alvos.append(p / snap_nome)
                    break
    return alvos


def main(argv=None):
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "entradas",
        nargs="*",
        help="Arquivos (.json, .txt) ou pastas de execuções para validar.",
    )
    parser.add_argument(
        "--gabarito",
        choices=["auto", "custo", "seguranca"],
        default="auto",
        help="Gabarito a utilizar (padrão: auto).",
    )
    parser.add_argument(
        "--arquivo-gabarito",
        type=Path,
        help="Caminho para um arquivo JSON de gabarito customizado.",
    )
    parser.add_argument(
        "--saida-md",
        type=Path,
        help="Salva o relatório consolidado em Markdown no caminho indicado.",
    )
    parser.add_argument(
        "--saida-json",
        type=Path,
        help="Salva os resultados detalhados da validação em JSON.",
    )
    parser.add_argument(
        "--salvar-asts-extraidas",
        type=Path,
        help="Diretório opcional para salvar cada contrato AST extraído dos logs em formato .json.",
    )
    parser.add_argument(
        "--ditto",
        action="store_true",
        help="Valida diretamente os gêmeos digitais (HLDTs) que estão ativos agora no Eclipse Ditto.",
    )
    parser.add_argument(
        "--ditto-url",
        default=os.getenv("DITTO_URL", "http://localhost:8080"),
        help="URL do Eclipse Ditto quando usado com --ditto (padrão: http://localhost:8080).",
    )
    parser.add_argument(
        "--user",
        default=os.getenv("DITTO_USER", "ditto"),
        help="Usuário do Ditto (padrão: ditto).",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("DITTO_PASSWORD") or os.getenv("DITTO_PASS", "ditto"),
        help="Senha do Ditto (padrão: ditto).",
    )
    args = parser.parse_args(argv)

    gabaritos = {
        "custo": json.loads((base_dir / "gabaritos/gabarito_custo.json").read_text(encoding="utf-8")),
        "seguranca": json.loads((base_dir / "gabaritos/gabarito_seguranca.json").read_text(encoding="utf-8")),
    }
    gabarito_custom = (
        json.loads(args.arquivo_gabarito.read_text(encoding="utf-8"))
        if args.arquivo_gabarito
        else None
    )

    if args.salvar_asts_extraidas:
        args.salvar_asts_extraidas.mkdir(parents=True, exist_ok=True)

    resultados = []

    if args.ditto:
        itens_ditto = buscar_things_do_ditto(args.ditto_url, args.user, args.password)
        pares_ditto = extrair_asts_de_lista_things(itens_ditto, origem_prefixo="ditto")
        if not pares_ditto:
            print("[!] Nenhum HLDT encontrado atualmente no Eclipse Ditto.", file=sys.stderr)
            return 1
        for origem_rel, tid, ast_obj in pares_ditto:
            if ast_obj is None:
                resultados.append({
                    "origem": origem_rel,
                    "id_hldt": tid,
                    "veredito": "INVALIDO",
                    "motivo": (
                        "Este HLDT no Ditto não possui 'attributes.hldt_config' salvo "
                        "(foi publicado por uma versão antiga sem persistir a AST no Thing)."
                    ),
                    "propriedade_principal_detectada": None,
                    "score_final": 0.0,
                })
                continue
            if args.salvar_asts_extraidas:
                nome_arq = re.sub(r"[^A-Za-z0-9_.-]+", "_", origem_rel).strip("_") + ".ast.json"
                (args.salvar_asts_extraidas / nome_arq).write_text(
                    json.dumps(ast_obj, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            if gabarito_custom:
                gab = gabarito_custom
            elif args.gabarito == "auto":
                gab = detectar_gabarito_automatico(ast_obj, gabaritos)
            else:
                gab = gabaritos[args.gabarito]
            avaliacao = validar_ast_contra_gabarito(ast_obj, gab)
            avaliacao["origem"] = origem_rel
            avaliacao["id_hldt"] = tid
            avaliacao["dominio_gabarito"] = gab["dominio"]
            resultados.append(avaliacao)
    else:
        entradas = args.entradas or [
            str(base_dir / "Saidas/Teste-02-08"),
            str(base_dir / "Saidas/25-08"),
            str(base_dir / "saidas_composicoes_2"),
        ]
        alvos = coletar_alvos(entradas)
        if not alvos:
            print("[!] Nenhum arquivo ou pasta com AST encontrado nas entradas informadas.", file=sys.stderr)
            return 1

        for idx, alvo in enumerate(alvos, 1):
            try:
                origem_rel = str(alvo.resolve().relative_to(base_dir))
            except ValueError:
                origem_rel = str(alvo)

            # Verifica se o arquivo é uma lista JSON de Things (como um snapshot do Ditto)
            pares_lista = []
            if alvo.is_file() and alvo.suffix.lower() == ".json":
                try:
                    dados_arq = json.loads(alvo.read_text(encoding="utf-8"))
                    lista_cand = dados_arq.get("items") if isinstance(dados_arq, dict) and "items" in dados_arq else dados_arq
                    if isinstance(lista_cand, list):
                        pares_lista = extrair_asts_de_lista_things(lista_cand, origem_prefixo=origem_rel)
                except Exception:
                    pass

            if pares_lista:
                for orig_item, tid, ast_obj in pares_lista:
                    if ast_obj is None:
                        resultados.append({
                            "origem": orig_item,
                            "id_hldt": tid,
                            "veredito": "INVALIDO",
                            "motivo": "HLDT no snapshot não possui 'attributes.hldt_config'.",
                            "propriedade_principal_detectada": None,
                            "score_final": 0.0,
                        })
                        continue
                    if args.salvar_asts_extraidas:
                        nome_arq = re.sub(r"[^A-Za-z0-9_.-]+", "_", orig_item).strip("_") + ".ast.json"
                        (args.salvar_asts_extraidas / nome_arq).write_text(
                            json.dumps(ast_obj, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                    if gabarito_custom:
                        gab = gabarito_custom
                    elif args.gabarito == "auto":
                        gab = detectar_gabarito_automatico(ast_obj, gabaritos)
                    else:
                        gab = gabaritos[args.gabarito]
                    avaliacao = validar_ast_contra_gabarito(ast_obj, gab)
                    avaliacao["origem"] = orig_item
                    avaliacao["id_hldt"] = tid
                    avaliacao["dominio_gabarito"] = gab["dominio"]
                    resultados.append(avaliacao)
                continue

            ast_obj = carregar_ast_de_caminho(alvo)

            if ast_obj is None:
                resultados.append({
                    "origem": origem_rel,
                    "id_hldt": "N/A",
                    "veredito": "INVALIDO",
                    "motivo": "Nenhuma AST JSON encontrada no log/arquivo (falha de geração ou timeout).",
                    "propriedade_principal_detectada": None,
                    "score_final": 0.0,
                })
                continue

            if args.salvar_asts_extraidas:
                nome_arq = re.sub(r"[^A-Za-z0-9_.-]+", "_", origem_rel).strip("_") + ".ast.json"
                (args.salvar_asts_extraidas / nome_arq).write_text(
                    json.dumps(ast_obj, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

            if gabarito_custom:
                gab = gabarito_custom
            elif args.gabarito == "auto":
                gab = detectar_gabarito_automatico(ast_obj, gabaritos)
            else:
                gab = gabaritos[args.gabarito]

            avaliacao = validar_ast_contra_gabarito(ast_obj, gab)
            avaliacao["origem"] = origem_rel
            avaliacao["dominio_gabarito"] = gab["dominio"]
            resultados.append(avaliacao)

    relatorio_md = gerar_relatorio_markdown(resultados)
    print(relatorio_md)

    if args.saida_md:
        args.saida_md.parent.mkdir(parents=True, exist_ok=True)
        args.saida_md.write_text(relatorio_md, encoding="utf-8")
        print(f"[+] Relatório Markdown salvo em: {args.saida_md}")

    if args.saida_json:
        args.saida_json.parent.mkdir(parents=True, exist_ok=True)
        args.saida_json.write_text(
            json.dumps(resultados, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[+] Resultado JSON salvo em: {args.saida_json}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

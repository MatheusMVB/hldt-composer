#!/usr/bin/env python3
"""Versão definitiva que recebe o grafo de conhecimento da versão simples.

Recebe obrigatoriamente (ou constrói a partir de grafo_gemeos_simples.py) o
grafo básico hierárquico GêmeoSimples -> Feature -> PropriedadeFonte (--grafo-simples)
e compõe o gêmeo digital composto/complexo, validando a consistência do grafo
com o snapshot, executando a AST sobre o grafo e sincronizando no Ditto.
"""

import argparse
import base64
import copy
from datetime import datetime, timezone
from graphlib import CycleError, TopologicalSorter
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import exec4_grafo as kg
import grafo_gemeos_simples as gs


def numero(valor):
    """Conversão estrita: erro de entrada nunca se transforma em zero."""
    if isinstance(valor, str) and valor.lower() in {"true", "false"}:
        valor = valor.lower() == "true"
    if not isinstance(valor, (str, int, float, bool)):
        raise ValueError(f"Esperado número, recebido {valor!r}.")
    try:
        resultado = float(valor)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Valor não numérico: {valor!r}.") from exc
    if not math.isfinite(resultado):
        raise ValueError("Número não finito na avaliação da AST.")
    return resultado


def achatar(args):
    for valor in args:
        if isinstance(valor, list):
            yield from achatar(valor)
        else:
            yield valor


def numeros(args):
    return [numero(valor) for valor in achatar(args)]


def verdadeiro(valor):
    if isinstance(valor, str) and valor.lower() in {"true", "false"}:
        return valor.lower() == "true"
    return numero(valor) > 0


def operar(funcao, args, instante):
    """As 18 operações da base, sem eval, com erros explícitos e escalar finito."""
    if funcao not in kg.OPERACOES:
        raise ValueError(f"Operação não permitida: {funcao}.")
    minimo, maximo = kg.OPERACOES[funcao]
    if len(args) < minimo or (maximo is not None and len(args) > maximo):
        raise ValueError(f"Aridade inválida em {funcao}.")
    if funcao == "tempo_atual":
        return instante
    if funcao == "concatenar":
        return " ".join(str(valor) for valor in achatar(args))
    if funcao == "ultimo_valor":
        valores = list(achatar(args))
        if not valores:
            raise ValueError("ultimo_valor: não há valores.")
        return valores[-1] if isinstance(valores[-1], str) else numero(valores[-1])
    if funcao == "igual_a":
        return float(args[0] == args[1])
    if funcao == "condicional":
        return args[1] if verdadeiro(args[0]) else args[2]
    vals = numeros(args)
    if not vals:
        raise ValueError(f"{funcao}: não há valores numéricos.")
    if funcao == "media":
        resultado = round(statistics.mean(vals), 4)
    elif funcao == "maximo":
        resultado = max(vals)
    elif funcao == "minimo":
        resultado = min(vals)
    elif funcao in {"soma", "soma_agregada"}:
        resultado = sum(vals)
    elif funcao == "subtracao":
        resultado = vals[0]
        for valor in vals[1:]:
            resultado -= valor
    elif funcao == "multiplicacao":
        resultado = math.prod(vals)
    elif funcao == "divisao":
        resultado = vals[0]
        for valor in vals[1:]:
            if valor == 0:
                raise ValueError("Divisão por zero na AST.")
            resultado /= valor
        resultado = round(resultado, 4)
    elif funcao == "e_logico":
        resultado = float(all(v > 0 for v in vals))
    elif funcao == "ou_logico":
        resultado = float(any(v > 0 for v in vals))
    elif funcao == "nao_logico":
        resultado = float(vals[0] == 0)
    elif funcao == "maior_que":
        resultado = float(vals[0] > vals[1])
    elif funcao == "menor_que":
        resultado = float(vals[0] < vals[1])
    else:
        raise ValueError(f"Operação sem implementação: {funcao}.")
    return numero(resultado)


def executar_grafo(grafo, itens, instante=None):
    """Executa os nós da AST e anota valores no próprio grafo."""
    instante = numero(time.time() if instante is None else instante)
    por_id = {t["thingId"]: t for t in kg.normalizar_itens(itens)}
    nos = {n["id"]: n for n in grafo["nos"]}
    if len(nos) != len(grafo["nos"]):
        raise ValueError("Grafo contém IDs de nós duplicados.")
    for no in nos.values():
        no.pop("valor_calculado", None)
        no.pop("valor_utilizado", None)
    grafo.pop("avaliado_em", None)
    virtuais = {nid: n for nid, n in nos.items() if n["tipo"] == "PropriedadeVirtual"}
    deps = {nid: set() for nid in virtuais}
    raizes = {}
    argumentos = {}
    for aresta in grafo["arestas"]:
        origem, destino = aresta["origem"], aresta["destino"]
        if origem not in nos or destino not in nos:
            raise ValueError("Grafo contém aresta com nó inexistente.")
        relacao = aresta["relacao"]
        if relacao == "depende_de" and origem in virtuais and destino in virtuais:
            deps[origem].add(destino)
        elif relacao == "calculada_por":
            if origem in raizes:
                raise ValueError("Propriedade virtual possui mais de uma expressão raiz.")
            raizes[origem] = destino
        elif relacao == "tem_argumento":
            argumentos.setdefault(origem, []).append((aresta["posicao"], destino))
    if set(raizes) != set(virtuais):
        raise ValueError("Toda propriedade virtual precisa de uma expressão raiz.")
    for nid, args in argumentos.items():
        args.sort()
        if [p for p, _ in args] != list(range(len(args))):
            raise ValueError(f"Posições de argumentos inválidas no nó {nid}.")
    try:
        ordem_ids = list(TopologicalSorter(deps).static_order())
    except CycleError as exc:
        raise ValueError("Ciclo entre propriedades virtuais do grafo.") from exc
    calculados = {}

    def avaliar(nid, ativos):
        if nid in ativos:
            raise ValueError(f"Ciclo na expressão: {nid}.")
        if len(ativos) > 100:
            raise ValueError("Expressão do grafo excede profundidade máxima de 100.")
        no = nos[nid]
        tipo = no["tipo"]
        if tipo == "PropriedadeFonte":
            try:
                valor = por_id[no["thingId"]]
                for segmento in no["caminho"]:
                    valor = valor[segmento]
            except (KeyError, TypeError) as exc:
                raise ValueError(f"Fonte ausente no snapshot de execução: {nid}.") from exc
            if valor is None or valor == "" or not isinstance(valor, (str, int, float, bool)):
                raise ValueError(f"Fonte sem valor escalar válido: {nid}.")
            if isinstance(valor, (int, float)):
                numero(valor)
            if isinstance(valor, bool) or (isinstance(valor, str) and valor.lower() in {"true", "false"}):
                valor = numero(valor)
            no["valor_utilizado"] = valor
            return valor
        if tipo == "PropriedadeVirtual":
            if nid not in calculados:
                raise ValueError(f"Dependência virtual não calculada: {no['nome']}.")
            return calculados[nid]
        if tipo == "Literal":
            return no["valor"]
        if tipo != "Operacao":
            raise ValueError(f"Tipo de nó não executável: {tipo}.")
        funcao = no["funcao"]
        filhos = [destino for _, destino in argumentos.get(nid, [])]
        if funcao not in kg.OPERACOES:
            raise ValueError(f"Operação não permitida: {funcao}.")
        minimo, maximo = kg.OPERACOES[funcao]
        if len(filhos) < minimo or (maximo is not None and len(filhos) > maximo):
            raise ValueError(f"Aridade inválida em {funcao}.")
        proximos = ativos | {nid}
        if funcao == "condicional":
            condicao = avaliar(filhos[0], proximos)
            resultado = avaliar(filhos[1 if verdadeiro(condicao) else 2], proximos)
        else:
            resultado = operar(funcao, [avaliar(f, proximos) for f in filhos], instante)
        no["valor_calculado"] = resultado
        return resultado

    for nid in ordem_ids:
        no = nos[nid]
        try:
            valor = avaliar(raizes[nid], set())
            if isinstance(valor, (int, float)):
                numero(valor)
                valor = round(valor, 4) if isinstance(valor, float) else valor
            calculados[nid] = valor
            no["valor_calculado"] = valor
        except ValueError as exc:
            raise ValueError(f"Propriedade '{no['nome']}': {exc}") from exc
    valores = {virtuais[nid]["nome"]: calculados[nid] for nid in ordem_ids}
    valores.setdefault("timestamp_geracao", instante)
    grafo["avaliado_em"] = datetime.fromtimestamp(instante, timezone.utc).isoformat()
    return valores, [virtuais[nid]["nome"] for nid in ordem_ids]


def validar_cobertura(config, fontes, aliases, thing_id, foco):
    """Valida a seleção semântica explícita e sua cobertura pelas referências."""
    validada = kg.validar_config(config, fontes, aliases, thing_id, foco)
    sensores = validada[3]
    disponiveis = {fonte["thingId"] for fonte in fontes.values()}
    usados = {fontes[ref]["thingId"] for refs in sensores.values() for ref in refs}
    obrigatorios = disponiveis
    if foco and foco.strip():
        selecao = config.get("selecao_gemeos")
        if not isinstance(selecao, list):
            raise ValueError("Com foco, informe selecao_gemeos para justificar a inclusão ou exclusão de cada gêmeo.")
        classificados = {}
        for item in selecao:
            if not isinstance(item, dict):
                raise ValueError("Cada seleção deve ser um objeto com thingId, relacionado_ao_foco e justificativa.")
            tid = item.get("thingId")
            if not isinstance(tid, str) or tid not in disponiveis or tid in classificados:
                raise ValueError(f"Gêmeo desconhecido ou duplicado na seleção: {tid!r}.")
            if not isinstance(item.get("relacionado_ao_foco"), bool):
                raise ValueError(f"{tid}: relacionado_ao_foco deve ser booleano.")
            justificativa = item.get("justificativa")
            if not isinstance(justificativa, str) or not justificativa.strip():
                raise ValueError(f"{tid}: justifique a relação ou ausência de relação com o foco.")
            classificados[tid] = item["relacionado_ao_foco"]
        nao_classificados = sorted(disponiveis - classificados.keys())
        if nao_classificados:
            raise ValueError("Classifique todos os gêmeos disponíveis: " + ", ".join(nao_classificados))
        obrigatorios = {tid for tid, relacionado in classificados.items() if relacionado}
        indevidos = sorted(usados - obrigatorios)
        if indevidos:
            raise ValueError("A AST utiliza gêmeos classificados sem relação com o foco: " + ", ".join(indevidos))
    ausentes = sorted(obrigatorios - usados)
    if ausentes:
        raise ValueError(
            "A AST deve utilizar todos os gêmeos selecionados pelo foco; sem foco, todos os elegíveis. "
            "Gêmeos sem referência: " + ", ".join(ausentes) + ". "
            "Inclua pelo menos uma propriedade real de cada um em uma expressão da AST."
        )
    if len(usados) < 2:
        raise ValueError(
            "Um composto deve utilizar propriedades de pelo menos dois gêmeos simples relacionados "
            "ao foco, quando informado. Não inclua gêmeos sem relação apenas para atingir o mínimo."
        )
    return validada


def gerar_prompt_completo(catalogo, thing_id):
    grafo, fontes, _ = catalogo
    ids = sorted({fonte["thingId"] for fonte in fontes.values()})
    foco = grafo.get("foco")
    if foco and foco.strip():
        regra = (
            "\nSelecione TODOS e APENAS os gêmeos simples com relação semântica com o FOCO. "
            "Analise nomes, propriedades e metadados de cada gêmeo, inclusive medidas semelhantes "
            "às de outros. Não exclua uma fonte relacionada só porque outra mede a mesma grandeza. "
            "Não inclua gêmeos sem relação com o foco. No JSON de resposta, inclua o campo de topo "
            "selecao_gemeos: uma lista com um objeto por gêmeo disponível, no formato "
            '{"thingId":"namespace:id","relacionado_ao_foco":true,"justificativa":"relação com o foco"}. '
            "Use false e explique o motivo para cada gêmeo sem relação. "
            "A AST deve referenciar pelo menos uma propriedade real de CADA gêmeo marcado true "
            "e nenhuma dos marcados false. A justificativa não substitui a referência na AST.\n"
            "Gêmeos a classificar: " + json.dumps(ids, ensure_ascii=False) + "\n"
        )
    else:
        regra = (
            "\nNenhum foco foi selecionado. A composição deve utilizar TODOS os gêmeos simples "
            "elegíveis, com pelo menos uma propriedade real de CADA um na AST. "
            "Não descarte um gêmeo por ter medidas semelhantes às de outro.\n"
            "Gêmeos obrigatórios: " + json.dumps(ids, ensure_ascii=False) + "\n"
        )
    return kg.gerar_prompt(grafo, thing_id) + (
        "\nANÁLISE INICIAL DO GRAFO BÁSICO RECEBIDO DOS GÊMEOS SIMPLES: percorra as relações "
        "tem_feature e possui para identificar quais propriedades pertencem a cada feature e gêmeo simples. "
        "Considere os metadados da Thing e da feature para interpretar o significado das "
        "propriedades antes de selecionar fontes e definir as expressões. Feature é um "
        "agrupamento; somente nós PropriedadeFonte podem ser folhas ref da AST. "
        "Nomes semelhantes não provam identidade de pessoa, unidade ou relação física.\n"
        + regra
        + "Mantenha a proveniência separada; não suponha que pertencem à mesma pessoa. "
        "Se não houver regra fundamentada para combinar uma leitura, exponha-a em uma "
        "propriedade virtual própria usando ultimo_valor, sem inventar regras. "
        "Apenas mencionar o ID em observações ou metadados não conta como uso.\n"
        "A composição continua exigindo pelo menos dois gêmeos simples distintos.\n"
    )


def gerar_config_completa(prompt, catalogo, thing_id, foco, modelo, timeout):
    """Até três tentativas para obter seleção e AST consistentes."""
    _, fontes, aliases = catalogo
    pedido = prompt
    for tentativa in range(1, 4):
        config = kg.chamar_ia(pedido, modelo, timeout)
        try:
            validar_cobertura(config, fontes, aliases, thing_id, foco)
            return config, tentativa
        except ValueError as exc:
            if tentativa == 3:
                raise ValueError(f"AST inválida após {tentativa} tentativas: {exc}") from exc
            print(f"[!] AST inválida: {exc} Solicitando correção ({tentativa + 1}/3).", file=sys.stderr)
            pedido = (
                prompt
                + "\nCorrija a configuração anterior e retorne o JSON completo. "
                "Erro de validação: "
                + str(exc)
                + "\nConfiguração anterior:\n"
                + json.dumps(config, ensure_ascii=False)
            )


def compor_por_grafo_simples(grafo_simples_dados, config, thing_id, politica, foco="", instante=None):
    """Recebe o objeto ou arquivo de grafo simples e compõe o gêmeo complexo/composto."""
    if isinstance(grafo_simples_dados, (str, Path)):
        itens, catalogo = gs.ler_grafo(grafo_simples_dados, foco)
    elif isinstance(grafo_simples_dados, dict):
        if grafo_simples_dados.get("formato") != gs.FORMATO or grafo_simples_dados.get("versao") != 1:
            raise ValueError("Formato de grafo simples inválido.")
        itens = kg.normalizar_itens(grafo_simples_dados.get("snapshot"))
        esperado = gs.exportar_grafo(itens)
        for campo in ("nos", "arestas", "semantica"):
            if grafo_simples_dados.get(campo) != esperado[campo]:
                raise ValueError(f"Grafo inconsistente com o snapshot: {campo}.")
        catalogo = gs.construir_catalogo(itens, foco)
    else:
        raise ValueError("Esperado caminho ou dicionário de grafo simples.")
    return compor_gemeo(itens, config, thing_id, politica, foco, instante=instante, catalogo=catalogo)


def compor_gemeo(itens, config, thing_id, politica, foco, instante=None, catalogo=None):
    itens = kg.normalizar_itens(itens)
    if any(t["thingId"] == thing_id for t in itens):
        raise ValueError(f"ID do composto já existe no snapshot: {thing_id}.")
    grafo, fontes, aliases = catalogo if catalogo is not None else gs.construir_catalogo(itens, foco)
    config, ordem, deps, sensores = validar_cobertura(config, fontes, aliases, thing_id, foco)
    referencias = kg.completar_grafo(grafo, config, ordem, deps, sensores)
    refs_usadas = set().union(*(set(r["sensores_transitivos"]) for r in referencias))
    componentes_ids = sorted({fontes[r]["thingId"] for r in refs_usadas})
    if len(componentes_ids) < 2:
        raise ValueError("Um composto deve utilizar propriedades de pelo menos dois gêmeos simples.")
    componentes = []
    composto_id = "composto:" + thing_id
    for tid in componentes_ids:
        componentes.append({
            "thingId": tid,
            "propriedades_utilizadas": sorted(r for r in refs_usadas if fontes[r]["thingId"] == tid),
        })
        grafo["arestas"].append({"origem": composto_id, "relacao": "composto_por", "destino": "thing:" + tid})
    valores, ordem_execucao = executar_grafo(grafo, itens, instante)
    metadados = {
        p["nome"]: {"categoria": p["categoria"], "descricao": p["descricao_semantica"]}
        for p in config["hldt_config"]["propriedades_virtuais"]
    }
    gemeo = {
        "thingId": thing_id,
        "policyId": politica,
        "attributes": {
            "tipo": "composto",
            "modo_geracao": "a_partir_do_grafo_simples",
            "arquitetura_modelada": config["tipo_arquitetura"],
            "motor_execucao": "Grafo_Conhecimento_AST",
            "foco": foco,
            "gemeos_componentes": componentes_ids,
            "dicionario_metadados": metadados,
            "hldt_config": config["hldt_config"],
        },
        "features": {"environment": {"properties": valores}},
    }
    return {
        "versao": 1,
        "gerado_em": grafo["avaliado_em"],
        "foco": foco,
        "gemeos_componentes": componentes,
        "gemeo_composto": gemeo,
        "ordem_calculo": ordem_execucao,
        "ast": config,
        "referencias": referencias,
        "grafo_conhecimento": grafo,
    }


def publicar_ditto(gemeo, url, usuario, senha, timeout):
    token = base64.b64encode(f"{usuario}:{senha}".encode()).decode()
    destino = url.rstrip("/") + "/" + quote(gemeo["thingId"], safe=":")
    req = Request(
        destino,
        method="PUT",
        data=json.dumps(gemeo, ensure_ascii=False, allow_nan=False).encode(),
        headers={
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "If-None-Match": "*",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resposta:
            if resposta.status not in {200, 201, 204}:
                raise ValueError(f"Ditto retornou HTTP {resposta.status}.")
            return {"status": "publicado", "http_status": resposta.status, "thingId": gemeo["thingId"]}
    except HTTPError as exc:
        exc.close()
        if exc.code == 412:
            raise ValueError("O ID já existe no Ditto; nenhuma Thing foi sobrescrita.") from exc
        raise ValueError(f"Falha na publicação no Ditto: HTTP {exc.code} {exc.reason}.") from exc


def atualizar_ditto(gemeo, url, usuario, senha, timeout):
    token = base64.b64encode(f"{usuario}:{senha}".encode()).decode()
    destino = url.rstrip("/") + "/" + quote(gemeo["thingId"], safe=":") + "/features/environment/properties"
    valores = gemeo["features"]["environment"]["properties"]
    req = Request(
        destino,
        method="PUT",
        data=json.dumps(valores, ensure_ascii=False, allow_nan=False).encode(),
        headers={
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "If-Match": "*",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resposta:
            if resposta.status not in {200, 201, 204}:
                raise ValueError(f"Ditto retornou HTTP {resposta.status}.")
            return {"status": "atualizado", "http_status": resposta.status, "thingId": gemeo["thingId"]}
    except HTTPError as exc:
        exc.close()
        raise ValueError(f"Falha na atualização no Ditto: HTTP {exc.code} {exc.reason}.") from exc


def recalcular_resultado(resultado, itens, instante=None):
    novo = copy.deepcopy(resultado)
    valores, ordem = executar_grafo(novo["grafo_conhecimento"], itens, instante)
    novo["gemeo_composto"]["features"]["environment"]["properties"] = valores
    novo["gerado_em"] = novo["grafo_conhecimento"]["avaliado_em"]
    novo["ordem_calculo"] = ordem
    return novo


def grafo_dot(grafo):
    cores = {
        "GemeoSimples": "#dbeafe",
        "Feature": "#c7d2fe",
        "GemeoComposto": "#bbf7d0",
        "PropriedadeFonte": "#e0f2fe",
        "PropriedadeVirtual": "#fef3c7",
        "Operacao": "#ede9fe",
        "Literal": "#f1f5f9",
    }
    q = lambda valor: json.dumps(str(valor), ensure_ascii=False)
    linhas = ["digraph conhecimento {", "  rankdir=LR;", '  node [shape=box, style="rounded,filled"];']
    for no in grafo["nos"]:
        texto = no.get("nome", no.get("funcao", no.get("thingId", str(no.get("valor", "")))))
        if no["tipo"] == "PropriedadeFonte":
            texto = no["thingId"] + "\n" + no["json_pointer"]
        if "valor_calculado" in no:
            texto += "\n= " + str(no["valor_calculado"])
        linhas.append(f'  {q(no["id"])} [label={q(texto)}, fillcolor={q(cores[no["tipo"]])}];')
    for aresta in grafo["arestas"]:
        label = aresta["relacao"] + (f' [{aresta["posicao"]}]' if "posicao" in aresta else "")
        linhas.append(f'  {q(aresta["origem"])} -> {q(aresta["destino"])} [label={q(label)}];')
    return "\n".join([*linhas, "}", ""])


def relatorio(resultado):
    def esc(valor):
        return str(valor).replace("|", "&#124;").replace("\n", " ").replace("`", "&#96;")

    valores = resultado["gemeo_composto"]["features"]["environment"]["properties"]
    linhas = [
        "# Composição a partir do grafo dos gêmeos simples",
        "",
        f"**ID:** `{resultado['gemeo_composto']['thingId']}`",
        "",
        f"**Foco:** {esc(resultado['foco'])}",
        "",
        "**Componentes utilizados:** " + ", ".join(c["thingId"] for c in resultado["gemeos_componentes"]),
        "",
        "| Ordem | Propriedade | Valor calculado | Dependências virtuais |",
        "|---|---|---|---|",
    ]
    refs = {r["nome"]: r for r in resultado["referencias"]}
    for i, nome in enumerate(resultado["ordem_calculo"], 1):
        linhas.append(
            f"| {i} | {nome} | {esc(valores[nome])} | " + ", ".join(refs[nome]["virtuais_diretas"]) + " |"
        )
    ids = {c["thingId"]: f"c{i}" for i, c in enumerate(resultado["gemeos_componentes"])}
    linhas += ["", "## Grafo de composição", "", "```mermaid", "flowchart LR"]
    for tid, nid in ids.items():
        linhas.append(f'    {nid}["{esc(tid)}"] --> composto["{esc(resultado["gemeo_composto"]["thingId"])}"]')
    linhas += [
        "```",
        "",
        "## AST executada",
        "",
        "```json",
        json.dumps(resultado["ast"], ensure_ascii=False, indent=2),
        "```",
        "",
        "Grafo completo: [JSON](grafo_conhecimento.json) e [Graphviz DOT](grafo.dot).",
        "",
    ]
    return "\n".join(linhas)


def salvar_texto_atomico(caminho, texto):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=caminho.parent, delete=False) as arquivo:
        temporario = Path(arquivo.name)
        try:
            arquivo.write(texto)
            arquivo.close()
            temporario.replace(caminho)
        finally:
            temporario.unlink(missing_ok=True)


def salvar_json_atomico(caminho, valor):
    salvar_texto_atomico(caminho, json.dumps(valor, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def salvar_resultado(pasta, resultado):
    for nome, valor in (
        ("composicao.json", resultado),
        ("gemeo_composto.json", resultado["gemeo_composto"]),
        ("ast.json", resultado["ast"]),
        ("grafo_conhecimento.json", resultado["grafo_conhecimento"]),
    ):
        salvar_json_atomico(pasta / nome, valor)
    salvar_texto_atomico(pasta / "grafo.dot", grafo_dot(resultado["grafo_conhecimento"]))
    salvar_texto_atomico(pasta / "relatorio.md", relatorio(resultado))


def salvar_status(pasta, resultado):
    estado = resultado["execucao"]
    salvar_json_atomico(
        pasta / "status.json",
        {
            "status": estado["status"],
            "thingId": resultado["gemeo_composto"]["thingId"],
            "publicacao": estado["publicacao"],
            "ciclos_sincronizados": estado["ciclos_sincronizados"],
            "tentativas_atualizacao": estado["tentativas_atualizacao"],
            "falhas_consecutivas": estado["falhas_consecutivas"],
            "ultimo_erro": estado.get("ultimo_erro"),
        },
    )


def monitorar_gemeo(resultado, pasta, coletar, atualizar, intervalo):
    print(f"[*] Atualização contínua a cada {intervalo:g}s. Ctrl+C para encerrar.", file=sys.stderr)
    try:
        while True:
            time.sleep(intervalo)
            estado = resultado["execucao"]
            estado["tentativas_atualizacao"] += 1
            etapa = "coleta"
            try:
                itens = coletar()
                etapa = "avaliacao_ast"
                novo = recalcular_resultado(resultado, itens)
                etapa = "publicacao"
                publicacao = atualizar(novo["gemeo_composto"])
                novo["execucao"].update({
                    "publicacao": publicacao,
                    "status": "executando",
                    "falhas_consecutivas": 0,
                    "ciclos_sincronizados": estado["ciclos_sincronizados"] + 1,
                    "ultima_sincronizacao_em": novo["gerado_em"],
                    "ultimo_erro": None,
                })
                resultado = novo
                etapa = "persistencia"
                salvar_json_atomico(pasta / "fontes_atuais.json", itens)
                salvar_resultado(pasta, resultado)
                salvar_status(pasta, resultado)
                print(
                    f"[+] {resultado['gemeo_composto']['thingId']} atualizado "
                    f"(sincronização #{resultado['execucao']['ciclos_sincronizados']}).",
                    file=sys.stderr,
                )
            except Exception as exc:
                estado = resultado["execucao"]
                estado["status"] = "aguardando_nova_tentativa"
                estado["falhas_consecutivas"] += 1
                estado["ultimo_erro"] = {
                    "etapa": etapa,
                    "mensagem": str(exc),
                    "data": datetime.now(timezone.utc).isoformat(),
                }
                salvar_resultado(pasta, resultado)
                salvar_status(pasta, resultado)
                print(f"[!] {etapa}: {exc} Nova tentativa em {intervalo:g}s.", file=sys.stderr)
    except KeyboardInterrupt:
        resultado["execucao"]["status"] = "interrompido"
        salvar_resultado(pasta, resultado)
        salvar_status(pasta, resultado)
        print("\n[*] Atualização contínua encerrada.", file=sys.stderr)
        return resultado


def main(argv=None):
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().with_name(".env"))
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except ImportError:
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grafo-simples", type=Path, help="Grafo JSON exportado por grafo_gemeos_simples.py.")
    parser.add_argument("--entrada", type=Path, help="Snapshot local alternativo (exporta o grafo simples antes de compor).")
    parser.add_argument("--config", type=Path, help="AST salva (config_hldt.json ou ast.json); evita IA.")
    parser.add_argument("--foco", help="Usa apenas gêmeos relacionados ao foco. Ausente ou vazio: usa todos.")
    parser.add_argument("--id", help="ID completo do novo composto: namespace:nome.")
    parser.add_argument("--namespace", default="sensores")
    parser.add_argument("--politica", default=os.getenv("DITTO_POLICY"), help="Policy existente; padrão namespace:policy.")
    parser.add_argument("--modelo", default=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    parser.add_argument("--ditto-url", default=os.getenv("DITTO_URL", "http://127.0.0.1:8080/api/2/things"))
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--saida", type=Path, default=Path(__file__).resolve().parent / "saidas_definitivo_recebe_grafo_simples")
    parser.add_argument("--uma-vez", action="store_true", help="Calcula uma vez e encerra; não publica sem --publicar.")
    parser.add_argument("--intervalo", type=float, default=10, help="Pausa em segundos entre atualizações (padrão: 10).")
    parser.add_argument("--publicar", action="store_true", help="Publica também com --uma-vez; no modo contínuo já é automático.")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout deve ser positivo e finito.")
    if not math.isfinite(args.intervalo) or args.intervalo <= 0:
        parser.error("--intervalo deve ser positivo e finito.")
    if args.entrada and not args.uma_vez:
        parser.error("--entrada requer --uma-vez; o modo contínuo lê as fontes atuais do Ditto.")
    if args.entrada and args.grafo_simples:
        parser.error("Use --grafo-simples ou --entrada, não ambos.")
    deve_publicar = not args.uma_vez or args.publicar
    pasta, resultado = None, None
    etapa = "coleta"
    try:
        config = kg.ler_json(args.config) if args.config else None
        if args.config and not isinstance(config, dict):
            raise ValueError("--config deve conter um objeto JSON de configuração AST.")
        foco = (args.foco or "").strip()
        print("[*] Carregando grafo de conhecimento dos gêmeos simples...", file=sys.stderr)
        usuario, senha = os.getenv("DITTO_USER", "ditto"), os.getenv("DITTO_PASSWORD", "ditto")
        catalogo = None
        if args.grafo_simples:
            itens, catalogo = gs.ler_grafo(args.grafo_simples, foco)
            if not args.uma_vez:
                itens = kg.coletar_ditto(args.ditto_url, usuario, senha, args.timeout)
                atual = gs.construir_catalogo(itens, foco)
                if set(atual[1]) != set(catalogo[1]):
                    raise ValueError("As propriedades disponíveis no Ditto mudaram. Regenere o grafo dos gêmeos simples.")
                catalogo = atual
        else:
            itens_brutos = (
                kg.normalizar_itens(kg.ler_json(args.entrada))
                if args.entrada
                else kg.coletar_ditto(args.ditto_url, usuario, senha, args.timeout)
            )
            grafo_exportado = gs.exportar_grafo(itens_brutos)
            itens = kg.normalizar_itens(grafo_exportado["snapshot"])
            catalogo = gs.construir_catalogo(itens, foco)
        thing_id = args.id or kg.proximo_id(itens, args.namespace)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+", thing_id):
            raise ValueError("--id deve ter formato namespace:nome.")
        if any(t["thingId"] == thing_id for t in itens):
            raise ValueError(f"ID já existe no snapshot: {thing_id}.")
        politica = args.politica or thing_id.split(":")[0] + ":policy"
        args.saida.mkdir(parents=True, exist_ok=True)
        pasta = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d_%H%M%S_"), dir=args.saida))
        kg.salvar_json(pasta / "fontes.json", itens)
        kg.salvar_json(pasta / "grafo_fontes.json", catalogo[0])
        kg.salvar_json(pasta / "grafo_simples.json", gs.exportar_grafo(itens))
        etapa = "modelagem"
        tentativas_ia = 0
        if not args.config:
            prompt = gerar_prompt_completo(catalogo, thing_id)
            (pasta / "prompt.txt").write_text(prompt, encoding="utf-8")
            print(
                "[*] Gerando AST a partir do grafo dos gêmeos simples "
                + ("com seleção por foco..." if foco else "com todos os gêmeos simples..."),
                file=sys.stderr,
            )
            config, tentativas_ia = gerar_config_completa(
                prompt, catalogo, thing_id, foco, args.modelo, args.timeout
            )
        kg.salvar_json(pasta / "config_recebida.json", config)
        etapa = "avaliacao_ast"
        resultado = compor_gemeo(itens, config, thing_id, politica, foco, catalogo=catalogo)
        resultado["execucao"] = {
            "origem_grafo_simples": str(args.grafo_simples.resolve()) if args.grafo_simples else "construido_na_entrada",
            "origem_config": "arquivo local" if args.config else f"IA ({tentativas_ia} chamada(s))",
            "tentativas_ia": tentativas_ia,
            "pasta_saida": str(pasta.resolve()),
            "modo": "uma_vez" if args.uma_vez else "continuo",
            "intervalo_segundos": None if args.uma_vez else args.intervalo,
            "status": "sucesso" if args.uma_vez else "executando",
            "ciclos_sincronizados": 0,
            "tentativas_atualizacao": 0,
            "falhas_consecutivas": 0,
            "publicacao": {"status": "pendente" if deve_publicar else "nao_solicitada"},
        }
        salvar_resultado(pasta, resultado)
        if deve_publicar:
            etapa = "publicacao"
            resultado["execucao"]["publicacao"] = publicar_ditto(
                resultado["gemeo_composto"], args.ditto_url, usuario, senha, args.timeout
            )
            resultado["execucao"].update({
                "ciclos_sincronizados": 1,
                "ultima_sincronizacao_em": resultado["gerado_em"],
            })
            salvar_resultado(pasta, resultado)
        salvar_status(pasta, resultado)
        print(f"[+] Gêmeo composto calculado a partir do grafo simples. Artefatos: {pasta.resolve()}", file=sys.stderr)
        print(json.dumps(resultado, ensure_ascii=False, indent=2, allow_nan=False), flush=True)
        if not args.uma_vez:
            etapa = "monitoramento"
            monitorar_gemeo(
                resultado,
                pasta,
                lambda: kg.coletar_ditto(args.ditto_url, usuario, senha, args.timeout),
                lambda gemeo: atualizar_ditto(gemeo, args.ditto_url, usuario, senha, args.timeout),
                args.intervalo,
            )
        return 0
    except KeyboardInterrupt:
        print("\n[*] Inicialização interrompida.", file=sys.stderr)
        if pasta is not None:
            salvar_json_atomico(pasta / "status.json", {"status": "interrompido", "etapa": etapa})
        return 130
    except Exception as exc:
        if pasta is not None:
            if resultado is not None and etapa == "publicacao":
                resultado["execucao"]["publicacao"] = {"status": "falha", "erro": str(exc)}
                salvar_resultado(pasta, resultado)
            kg.salvar_json(pasta / "status.json", {"status": "falha", "etapa": etapa, "erro": str(exc)})
        print(f"[!] {etapa}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

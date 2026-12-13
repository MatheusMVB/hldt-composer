#!/usr/bin/env python3
"""Executor de Bateria de Testes com Foco Definido e Validação Determinística por AST.

Executa uma das versões definitivas (ou qualquer script HLDT compatível) por uma
quantidade definida de vezes (--quantidade) utilizando um foco definido (--foco),
salva os logs e os contratos AST de cada rodada e, ao final, executa a validação
determinística contra o gabarito, gerando o relatório consolidado em Markdown e JSON.
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import validador_ast_deterministico as validador

BASE_DIR = Path(__file__).resolve().parent

FOCO_PADRAO_SEGURANCA = (
    "Gêmeo digital Humano-ambiente com foco na segurança do trabalho. Gere indicações sobre a segurança. "
    "Leve em conta os limites de temperatura de 17-35 graus, para o ruído de até 90 decibeis, "
    "para a luminosidade de 300 a 1000 lumens, e para a presença de gases, superior a 200 para o ambiente, "
    "para a segurança humana leve em conta os valores padrões"
)

FOCO_PADRAO_CUSTO = "Gêmeo financeiro com base no foco no custo"

PROGRAMAS_DISPONIVEIS = {
    "base_com_foco_com_atributos": "hldt_definitivo_base_com_foco_com_atributos.py",
    "com_foco_grafo_composicao": "hldt_definitivo_com_foco_grafo_composicao.py",
    "recebe_grafo_simples": "hldt_definitivo_recebe_grafo_simples.py",
    "base_sem_foco_com_atributos": "hldt_definitivo_base_sem_foco_com_atributos.py",
    "base_sem_foco_sem_atributos": "hldt_definitivo_base_sem_foco_sem_atributos.py",
}


def _decodificar_saida(valor):
    """Converte stdout/stderr (str, bytes ou None) em str segura para concatenação."""
    if valor is None:
        return ""
    if isinstance(valor, bytes):
        return valor.decode("utf-8", errors="replace")
    return str(valor)


def montar_comando_execucao(script_path, args, pasta_rodada, arquivo_ast_saida):
    """Monta os argumentos de linha de comando adequados para cada versão definitiva."""
    nome_script = script_path.name
    cmd = [sys.executable, "-u", str(script_path), "--uma-vez"]

    if args.publicar:
        cmd.append("--publicar")
    if args.modelo:
        cmd.extend(["--modelo", args.modelo])

    # Verifica se é uma versão de grafo ou versão base
    eh_versao_grafo = "grafo" in nome_script
    aceita_foco = "sem_foco" not in nome_script

    if aceita_foco and args.foco:
        cmd.extend(["--foco", args.foco])

    if eh_versao_grafo:
        cmd.extend(["--saida", str(pasta_rodada)])
        if "recebe_grafo_simples" in nome_script and args.grafo_simples:
            cmd.extend(["--grafo-simples", str(args.grafo_simples)])
        elif args.entrada:
            cmd.extend(["--entrada", str(args.entrada)])
    else:
        cmd.extend(["--salvar-ast", str(arquivo_ast_saida)])
        if args.entrada:
            cmd.extend(["--entrada", str(args.entrada)])

    return cmd, eh_versao_grafo


def localizar_ast_da_rodada(pasta_rodada, arquivo_ast_saida, texto_log):
    """Localiza o arquivo AST gerado na rodada ou extrai do log textual."""
    if arquivo_ast_saida.is_file():
        return validador.carregar_ast_de_caminho(arquivo_ast_saida), arquivo_ast_saida

    # Nas versões de grafo, uma subpasta com timestamp é criada dentro de pasta_rodada
    if pasta_rodada.is_dir():
        for sub in sorted(pasta_rodada.iterdir()):
            if sub.is_dir():
                ast_obj = validador.carregar_ast_de_caminho(sub)
                if ast_obj:
                    # Copia também para arquivo_ast_saida para padronizar
                    arquivo_ast_saida.write_text(
                        json.dumps(ast_obj, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    return ast_obj, arquivo_ast_saida

    # Fallback: extrai diretamente do stdout/stderr capturado
    ast_obj = validador.extrair_ast_de_texto(texto_log)
    if ast_obj:
        arquivo_ast_saida.write_text(
            json.dumps(ast_obj, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return ast_obj, arquivo_ast_saida

    return None, None


def executar_bateria(args):
    script_nome = PROGRAMAS_DISPONIVEIS.get(args.programa, args.programa)
    script_path = (BASE_DIR / script_nome) if not Path(script_nome).is_file() else Path(script_nome)
    if not script_path.is_file():
        raise FileNotFoundError(f"Programa alvo não encontrado: {script_path}")

    timestamp_bateria = datetime.now().strftime("%Y%m%d_%H%M%S")
    pasta_bateria = args.saida / f"bateria_{script_path.stem}_{timestamp_bateria}"
    pasta_logs = pasta_bateria / "logs"
    pasta_asts = pasta_bateria / "asts"
    pasta_artefatos = pasta_bateria / "artefatos_rodadas"
    for p in (pasta_logs, pasta_asts, pasta_artefatos):
        p.mkdir(parents=True, exist_ok=True)

    gabaritos = {
        "custo": json.loads((BASE_DIR / "gabaritos/gabarito_custo.json").read_text(encoding="utf-8")),
        "seguranca": json.loads((BASE_DIR / "gabaritos/gabarito_seguranca.json").read_text(encoding="utf-8")),
    }
    gabarito_custom = (
        json.loads(args.arquivo_gabarito.read_text(encoding="utf-8"))
        if args.arquivo_gabarito
        else None
    )

    print("=" * 75)
    print("   EXECUTOR DE BATERIA COM FOCO E VALIDAÇÃO DETERMINÍSTICA POR AST")
    print("=" * 75)
    print(f"Programa alvo:        {script_path.name}")
    print(f"Foco definido:        {args.foco}")
    print(f"Quantidade desejada:  {args.quantidade} execução(ões)")
    print(f"Máximo de tentativas: {args.max_tentativas}")
    print(f"Entrada / Fonte:      {args.grafo_simples or args.entrada or 'Ditto ao vivo'}")
    print(f"Pasta de saída:       {pasta_bateria}")
    print("=" * 75)

    resultados_validacao = []
    sucessos_geracao = 0
    tentativa_atual = 0

    while sucessos_geracao < args.quantidade and tentativa_atual < args.max_tentativas:
        tentativa_atual += 1
        num_rodada = sucessos_geracao + 1
        print(f"\n[*] Rodada {num_rodada}/{args.quantidade} (Tentativa geral #{tentativa_atual})...")

        pasta_rodada = pasta_artefatos / f"rodada_{num_rodada:02d}_tentativa_{tentativa_atual:02d}"
        pasta_rodada.mkdir(parents=True, exist_ok=True)
        arquivo_ast_tentativa = pasta_rodada / f"execucao_{num_rodada:02d}_tentativa_{tentativa_atual:02d}.ast.json"
        arquivo_ast_final = pasta_asts / f"execucao_{num_rodada:02d}.ast.json"
        arquivo_log = pasta_logs / f"execucao_{num_rodada:02d}_tentativa_{tentativa_atual:02d}.txt"

        cmd, _ = montar_comando_execucao(script_path, args, pasta_rodada, arquivo_ast_tentativa)
        inicio = time.time()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=args.timeout,
                cwd=str(BASE_DIR),
            )
            duracao = time.time() - inicio
            saida_completa = (proc.stdout or "") + ("\n--- STDERR ---\n" + proc.stderr if proc.stderr else "")
            codigo_retorno = proc.returncode
        except subprocess.TimeoutExpired as exc:
            duracao = time.time() - inicio
            stdout_txt = _decodificar_saida(exc.stdout)
            stderr_txt = _decodificar_saida(exc.stderr)
            saida_completa = stdout_txt + "\n[!] TIMEOUT EXPIRADO\n" + stderr_txt
            codigo_retorno = -1

        arquivo_log.write_text(
            saida_completa + f"\n\n--- [EXECUTOR] ---\nReturnCode: {codigo_retorno}\nTempo: {duracao:.2f}s\n",
            encoding="utf-8",
        )

        ast_obj, _ = localizar_ast_da_rodada(pasta_rodada, arquivo_ast_tentativa, saida_completa)

        if codigo_retorno == 0 and ast_obj is not None:
            sucessos_geracao += 1
            arquivo_ast_final.write_text(
                json.dumps(ast_obj, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            arq_ast_salvo = arquivo_ast_final
            if gabarito_custom:
                gab = gabarito_custom
            elif args.gabarito == "auto":
                gab = validador.detectar_gabarito_automatico(ast_obj, gabaritos)
            else:
                gab = gabaritos[args.gabarito]

            avaliacao = validador.validar_ast_contra_gabarito(ast_obj, gab)
            avaliacao["origem"] = f"execucao_{sucessos_geracao:02d} (tentativa #{tentativa_atual})"
            avaliacao["arquivo_ast"] = str(arq_ast_salvo.relative_to(pasta_bateria)) if arq_ast_salvo else None
            avaliacao["arquivo_log"] = str(arquivo_log.relative_to(pasta_bateria))
            avaliacao["tempo_segundos"] = round(duracao, 2)
            avaliacao["dominio_gabarito"] = gab["dominio"]
            resultados_validacao.append(avaliacao)

            print(
                f"[+] Rodada #{sucessos_geracao:02d} concluída em {duracao:.1f}s | "
                f"Propriedade: {avaliacao.get('propriedade_principal_detectada')} | "
                f"Score: {avaliacao.get('score_final', 0)*100:.1f}% | "
                f"Veredito: {avaliacao['veredito']}"
            )
        else:
            if codigo_retorno != 0 and ast_obj is not None:
                print(
                    f"[-] Tentativa #{tentativa_atual} terminou com erro (código {codigo_retorno}), "
                    "apesar de ter gerado AST. Não contabilizada como sucesso."
                )
            else:
                print(f"[-] Tentativa #{tentativa_atual} não produziu uma AST válida (código {codigo_retorno}).")
            if any(erro in saida_completa for erro in ("ApiKeyNotValid", "PERMISSION_DENIED")):
                print("[!] Erro crítico de credencial da API detectado. Interrompendo bateria.")
                break

        if sucessos_geracao < args.quantidade and tentativa_atual < args.max_tentativas and args.pausa > 0:
            time.sleep(args.pausa)

    # Gera os relatórios finais da bateria
    titulo = f"Relatório de Bateria ({script_path.name}) - {len(resultados_validacao)} Execuções"
    relatorio_md = validador.gerar_relatorio_markdown(resultados_validacao, titulo=titulo)
    cabecalho_meta = (
        f"**Programa:** `{script_path.name}`  \n"
        f"**Foco:** {args.foco}  \n"
        f"**Data:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  \n"
        f"**Execuções Concluídas:** {len(resultados_validacao)}/{args.quantidade} "
        f"(em {tentativa_atual} tentativa(s))\n\n"
    )
    relatorio_completo_md = relatorio_md.replace(f"# {titulo}\n\n", f"# {titulo}\n\n{cabecalho_meta}", 1)

    caminho_md = pasta_bateria / "relatorio_validacao.md"
    caminho_json = pasta_bateria / "relatorio_validacao.json"
    caminho_md.write_text(relatorio_completo_md, encoding="utf-8")
    caminho_json.write_text(
        json.dumps(
            {
                "programa": script_path.name,
                "foco": args.foco,
                "quantidade_solicitada": args.quantidade,
                "quantidade_concluida": len(resultados_validacao),
                "tentativas_totais": tentativa_atual,
                "resultados": resultados_validacao,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    if args.saida_md:
        args.saida_md.parent.mkdir(parents=True, exist_ok=True)
        args.saida_md.write_text(relatorio_completo_md, encoding="utf-8")

    print("\n" + relatorio_completo_md)
    print("=" * 75)
    print(f"[+] Relatório Markdown salvo em: {caminho_md}")
    print(f"[+] Relatório JSON salvo em:     {caminho_json}")
    print(f"[+] Contratos AST salvos em:     {pasta_asts}")
    print("=" * 75)
    return 0 if resultados_validacao else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--programa",
        default="com_foco_grafo_composicao",
        help=(
            "Versão a executar: "
            + ", ".join(PROGRAMAS_DISPONIVEIS.keys())
            + " ou caminho de um script .py (padrão: com_foco_grafo_composicao)."
        ),
    )
    parser.add_argument(
        "--foco",
        default=FOCO_PADRAO_SEGURANCA,
        help="Foco a ser enviado em todas as execuções (padrão: foco completo de segurança humano-ambiente).",
    )
    parser.add_argument(
        "-n",
        "--quantidade",
        type=int,
        default=10,
        help="Quantidade de execuções bem-sucedidas desejadas (padrão: 10).",
    )
    parser.add_argument(
        "--max-tentativas",
        type=int,
        default=None,
        help="Limite máximo de tentativas em caso de falhas da API (padrão: 2 * quantidade).",
    )
    parser.add_argument(
        "--entrada",
        type=Path,
        help="Snapshot JSON local de Things (opcional; se omitido, coleta do Ditto ao vivo).",
    )
    parser.add_argument(
        "--grafo-simples",
        type=Path,
        help="Arquivo de grafo simples (usado quando --programa=recebe_grafo_simples).",
    )
    parser.add_argument(
        "--gabarito",
        choices=["auto", "custo", "seguranca"],
        default="auto",
        help="Gabarito de validação determinística (padrão: auto).",
    )
    parser.add_argument(
        "--arquivo-gabarito",
        type=Path,
        help="Arquivo JSON de gabarito customizado.",
    )
    parser.add_argument(
        "--modelo",
        default=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        help="Modelo Gemini a utilizar.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=120,
        help="Timeout máximo em segundos por execução individual (padrão: 120).",
    )
    parser.add_argument(
        "--pausa",
        type=float,
        default=2.0,
        help="Pausa em segundos entre rodadas (padrão: 2.0).",
    )
    parser.add_argument(
        "--publicar",
        action="store_true",
        help="Publica os gêmeos gerados no Ditto durante a bateria.",
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=BASE_DIR / "saidas_baterias_validadas",
        help="Pasta base onde os resultados da bateria serão salvos.",
    )
    parser.add_argument(
        "--saida-md",
        type=Path,
        help="Caminho adicional opcional para salvar uma cópia da tabela Markdown final.",
    )
    args = parser.parse_args(argv)
    if args.quantidade <= 0:
        parser.error("--quantidade deve ser maior que zero.")
    if args.max_tentativas is None:
        args.max_tentativas = max(args.quantidade * 2, args.quantidade + 3)
    return executar_bateria(args)


if __name__ == "__main__":
    sys.exit(main())

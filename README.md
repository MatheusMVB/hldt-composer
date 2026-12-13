# Modelagem e Sincronização de Gêmeos Digitais de Alto Nível (HLDTs) com Eclipse Ditto, InfluxDB e IA

Este repositório reúne os componentes necessários para a execução, simulação, composição cognitiva (via LLM + AST determinística) e validação formal de **Gêmeos Digitais de Alto Nível (*High-Level Digital Twins* — HLDTs)** integrados ao **Eclipse Ditto**, **MQTT** e **InfluxDB**.

---

## Estrutura do Projeto

```text
Projeto_IC/
├── .env.example                 # Modelo de variáveis de ambiente (copiar para .env)
├── .gitignore                   # Protege .env, caches Python e saídas temporárias
├── requirements.txt             # Dependências Python do projeto
├── README.md
│
├── docker/                      # Infraestrutura Docker
│   ├── ditto/                   # Eclipse Ditto (docker-compose.yml + configs Nginx/Swagger)
│   └── influxdb/                # InfluxDB v2 (docker-compose.yaml usando .env)
│
├── hldt/                        # Núcleo HLDT, Executor de Baterias e Validador AST
│   ├── hldt_definitivo_base_com_foco_com_atributos.py
│   ├── hldt_definitivo_base_com_foco_com_atributos_seguranca_trabalho.py
│   ├── hldt_definitivo_base_sem_foco_com_atributos.py
│   ├── hldt_definitivo_base_sem_foco_sem_atributos.py
│   ├── hldt_definitivo_com_foco_grafo_composicao.py
│   ├── hldt_definitivo_recebe_grafo_simples.py
│   ├── grafo_gemeos_simples.py
│   ├── executor_bateria_foco_validacao.py
│   ├── validador_ast_deterministico.py
│   ├── gerenciar_gemeos_simples.py
│   ├── perfis_gemeos_simples.json
│   ├── salvar_teste_ditto.py
│   ├── limpar_ditto.py
│   ├── gabaritos/               # Gabaritos determinísticos (custo e segurança)
│   └── exemplos/                # Snapshots JSON para testes offline e grafos
│
├── ditto_definicoes/            # Scripts de criação de Policies, Connections, Things e ponte InfluxDB
│   ├── policy.sh
│   ├── connection.sh
│   ├── create_enviroment.sh
│   ├── create_human.sh
│   ├── create_twin.sh
│   ├── create_simple_twin.sh
│   ├── complex_case/
│   │   ├── create_simple_twin_cost.sh
│   │   ├── create_simple_twin_energy_price.sh
│   │   └── create_simple_twin_machine.sh
│   ├── bridge_influx.py         # Ponte MQTT (Ditto events) -> InfluxDB
│   └── recuperar_influx.py      # Consulta histórico de telemetria no InfluxDB
│
├── sensores/                    # Sensores físicos (Raspberry Pi GPIO + MQTT Report-by-Exception)
│   ├── sensors.py
│   ├── fotosensor.py
│   ├── termistor.py
│   └── ultrassonic.py
│
└── simuladores/                 # Simuladores de telemetria MQTT para os cenários de teste
    ├── simulador_sensores_humano_ambiente.py
    ├── sensores_complex.py
    └── sensores_simple_dt.py
```

---

## 1. Configuração Inicial

### 1.1. Variáveis de Ambiente (`.env`)
Copie o arquivo `.env.example` para `.env` na raiz do projeto e preencha suas credenciais (API Key do Google Gemini, token do InfluxDB, endereço do broker MQTT e credenciais do Ditto):

```bash
cp .env.example .env
```

> **Segurança:** o arquivo `.env` está listado no `.gitignore` e **nunca** deve ser enviado ao GitHub.

### 1.2. Ambiente Python
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## 2. Subir a Infraestrutura Docker

### Eclipse Ditto (porta `8080`)
```bash
cd docker/ditto
docker compose up -d
```

### InfluxDB v2 (porta `8086`)
```bash
cd docker/influxdb
docker compose up -d
```
*(O `docker-compose.yaml` do InfluxDB carrega automaticamente o token e credenciais definidos no `.env` da raiz).*

---

## 3. Definir Policies, Connections e Gêmeos Simples no Ditto

Você pode configurar o Ditto via scripts individuais em `ditto_definicoes/` ou pelo gerenciador de perfis em `hldt/`:

### Opção A — Via `gerenciar_gemeos_simples.py` (Recomendado)
```bash
cd hldt
python3 gerenciar_gemeos_simples.py listar-perfis

# Cenário Segurança do Trabalho (Humano + Ambiente + Smartwatch)
python3 gerenciar_gemeos_simples.py trocar --perfil seguranca_humano_ambiente --limpar-hldts

# OU cenário Custo Operacional de Fábrica (Máquinas + Energia + Operacional)
python3 gerenciar_gemeos_simples.py trocar --perfil custo_fabrica --limpar-hldts
```

### Opção B — Via scripts shell em `ditto_definicoes/`
```bash
cd ditto_definicoes
./policy.sh
./connection.sh
./create_enviroment.sh
./create_human.sh
```

---

## 4. Executar Simuladores, Sensores e Histórico (InfluxDB)

- **Simulador Humano-Ambiente:** `python3 simuladores/simulador_sensores_humano_ambiente.py`
- **Simulador Fábrica (Custo):** `python3 simuladores/sensores_complex.py`
- **Simulador Salas (`room1`–`room3`):** `python3 simuladores/sensores_simple_dt.py`
- **Sensores Físicos (Raspberry Pi):** `python3 sensores/sensors.py`
- **Ponte Ditto → InfluxDB:** `python3 ditto_definicoes/bridge_influx.py`
- **Consulta ao Histórico InfluxDB:** `python3 ditto_definicoes/recuperar_influx.py`

---

## 5. Executar o Motor HLDT, Baterias e Validador AST

Todos os comandos abaixo são executados a partir da pasta `hldt/`:

### Motor principal (execução única publicando no Ditto)
```bash
cd hldt
python3 hldt_definitivo_base_com_foco_com_atributos.py \
  --foco "Gêmeo financeiro com base no foco no custo" \
  --uma-vez \
  --publicar \
  --salvar-ast ast_custo.json
```

### Teste offline (sem Docker / Ditto)
```bash
python3 hldt_definitivo_base_com_foco_com_atributos.py \
  --entrada exemplos/snapshot_seguranca.json \
  --uma-vez \
  --salvar-ast ast_offline.json
```

### Executor de Baterias com Validação Automática
```bash
python3 executor_bateria_foco_validacao.py \
  --programa base_com_foco_com_atributos \
  --foco "Gêmeo financeiro com base no foco no custo" \
  --gabarito custo \
  -n 10 \
  --publicar
```

### Validador Determinístico AST
```bash
# Validar HLDTs ativos no Ditto
python3 validador_ast_deterministico.py --ditto

# Validar arquivos/pastas locais
python3 validador_ast_deterministico.py ast_custo.json
```

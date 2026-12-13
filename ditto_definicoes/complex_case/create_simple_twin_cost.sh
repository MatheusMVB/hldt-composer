#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/../../.env"
if [ -f "${ENV_FILE}" ]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

DITTO_BASE_URL="${DITTO_BASE_URL:-http://localhost:8080}"
DITTO_USER="${DITTO_USER:-ditto}"
DITTO_PASSWORD="${DITTO_PASSWORD:-ditto}"

curl -sS -u "${DITTO_USER}:${DITTO_PASSWORD}" \
  -X PUT "${DITTO_BASE_URL}/api/2/things/sensores:custo_operacional" \
  -H "Content-Type: application/json" \
  -d '{
  "thingId": "sensores:custo_operacional",
  "policyId": "sensores:policy",
  "attributes": {
    "preco_hora_maquina": "Indica o valor da hora máquina no momento",
    "preco_medio_manutencao": "Indica o valor médio para a realização de manutenção em cada máquina",
    "timestamp": "Indica o momento da captura dos dados"
  },
  "features": {
    "environment": {
      "properties": {}
    }
  }
}'

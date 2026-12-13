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
  -X PUT "${DITTO_BASE_URL}/api/2/things/sensores:machine2" \
  -H "Content-Type: application/json" \
  -d '{
  "thingId": "sensores:machine2",
  "policyId": "sensores:policy",
  "attributes": {
    "temperatura_c": "Indica a temperatura média da máquina no momento",
    "comsumo_de_energia_medio": "Indica o consumo de potencia da máquina",
    "horas_trabalhadas": "Indica a quatidade de tempo da máquina trabalhada",
    "necessiadade_de_manuntencao": "Indica a necessidade de manutencao",
    "timestamp": "Indica o momento da captura dos dados"
  },
  "features": {
    "environment": {
      "properties": {}
    }
  }
}'

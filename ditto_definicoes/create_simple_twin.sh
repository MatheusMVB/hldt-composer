#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/../.env"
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
  -X PUT "${DITTO_BASE_URL}/api/2/things/sensores:room3" \
  -H "Content-Type: application/json" \
  -d '{
  "thingId": "sensores:room3",
  "policyId": "sensores:policy",
  "attributes": {
    "temperatura_c": "Indica a temperatura média da sala no momento",
    "luminosiade": "Indica a luminosidade da sala no momento",
    "humidade_p": "Indica a humidade da sala em porcentagem no momento",
    "qtd_pessoas": "Indica a quantidade de pessoas presentes na sala no momento",
    "ruido_sonoro": "Indica a quantidade de ruido médio na sala no momento",
    "timestamp": "Indica o momento da captura dos dados"
  },
  "features": {
    "environment": {
      "properties": {}
    }
  }
}'

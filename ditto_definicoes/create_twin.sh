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
  -X PUT "${DITTO_BASE_URL}/api/2/things/sensores:human_smart_watch" \
  -H "Content-Type: application/json" \
  -d '{
  "thingId": "sensores:human_smart_watch",
  "policyId": "sensores:policy",
  "attributes": {
    "temperatura": "Indica a temperatura do corpo humano",
    "batimentos": "Indica a frequência cardíaca",
    "Sp02": "Indica a saturação de oxigênio no sangue em relação ao total"
  },
  "features": {
    "environment": {
      "properties": {}
    }
  }
}'

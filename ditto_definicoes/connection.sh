#!/usr/bin/env bash
set -euo pipefail

# Evita interpretação especial de '&' ou '\' em substituições de string (Bash 5.2+)
shopt -u patsub_replacement 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/../.env"
if [ -f "${ENV_FILE}" ]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

DITTO_BASE_URL="${DITTO_BASE_URL:-http://localhost:8080}"
DITTO_DEVOPS_USER="${DITTO_DEVOPS_USER:-devops}"
DITTO_DEVOPS_PASSWORD="${DITTO_DEVOPS_PASSWORD:-foobar}"
MQTT_BROKER="${1:-${MQTT_BROKER:-localhost}}"
MQTT_PORT="${2:-${MQTT_PORT:-1883}}"
CONNECTION_ID="${DITTO_CONNECTION_ID:-mosquitto-connection}"
CONNECTION_NAME="${DITTO_CONNECTION_NAME:-mosquitto-connection}"

# Heredoc entre aspas simples preserva literalmente escapes JSON/JS
read -r -d '' CONNECTION_JSON <<'JSON' || true
{
  "id": "__CONNECTION_ID__",
  "name": "__CONNECTION_NAME__",
  "connectionType": "mqtt",
  "connectionStatus": "open",
  "uri": "tcp://__MQTT_BROKER__:__MQTT_PORT__",
  "sources": [
    {
      "addresses": [
        "sensores/+/telemetry"
      ],
      "consumerCount": 1,
      "qos": 0,
      "authorizationContext": [
        "nginx:ditto"
      ],
      "headerMapping": {},
      "payloadMapping": [
        "incoming"
      ],
      "replyTarget": {
        "address": "{{header:reply-to}}",
        "headerMapping": {},
        "expectedResponseTypes": [
          "response",
          "error"
        ],
        "enabled": true
      }
    }
  ],
  "targets": [
    {
      "address": "ditto/events/{{ thing:id }}",
      "topics": [
        "_/_/things/twin/events"
      ],
      "qos": 0,
      "authorizationContext": [
        "nginx:ditto"
      ],
      "headerMapping": {}
    }
  ],
  "clientCount": 1,
  "failoverEnabled": true,
  "validateCertificates": true,
  "processorPoolSize": 1,
  "mappingDefinitions": {
    "incoming": {
      "mappingEngine": "JavaScript",
      "options": {
        "incomingScript": "function mapToDittoProtocolMsg(headers, textPayload, bytePayload, contentType) { var raw = (textPayload != null && textPayload !== '') ? textPayload : Ditto.arrayBufferToString(bytePayload); var data = JSON.parse(raw); var topic = String(headers['mqtt.topic'] || ''); var parts = topic.split('/'); if (parts.length < 2 || !parts[1]) { return null; } var deviceId = parts[1]; var dittoHeaders = {}; Object.keys(headers).forEach(function (k) { dittoHeaders[k] = headers[k]; }); dittoHeaders['content-type'] = 'application/merge-patch+json'; return Ditto.buildDittoProtocolMsg('sensores', deviceId, 'things', 'twin', 'commands', 'merge', '/features/environment/properties', dittoHeaders, data); }"
      }
    }
  },
  "tags": []
}
JSON

CONNECTION_JSON="${CONNECTION_JSON/__CONNECTION_ID__/${CONNECTION_ID}}"
CONNECTION_JSON="${CONNECTION_JSON/__CONNECTION_NAME__/${CONNECTION_NAME}}"
CONNECTION_JSON="${CONNECTION_JSON/__MQTT_BROKER__/${MQTT_BROKER}}"
CONNECTION_JSON="${CONNECTION_JSON/__MQTT_PORT__/${MQTT_PORT}}"

echo "Criando/atualizando connection: ${CONNECTION_ID}"
echo "Ditto:       ${DITTO_BASE_URL}"
echo "MQTT Broker: tcp://${MQTT_BROKER}:${MQTT_PORT}"
echo "Target:      ditto/events/{{ thing:id }} (para bridge_influx.py)"
echo

HTTP_CODE=$(curl -sS -o /tmp/ditto_conn_main_resp.txt -w "%{http_code}" \
  -u "${DITTO_DEVOPS_USER}:${DITTO_DEVOPS_PASSWORD}" \
  -X PUT \
  "${DITTO_BASE_URL}/api/2/connections/${CONNECTION_ID}" \
  -H "Content-Type: application/json" \
  --data "${CONNECTION_JSON}")

echo "HTTP ${HTTP_CODE}"
cat /tmp/ditto_conn_main_resp.txt
echo
rm -f /tmp/ditto_conn_main_resp.txt

if [ "${HTTP_CODE}" -lt 200 ] || [ "${HTTP_CODE}" -ge 300 ]; then
  echo "Erro ao criar/atualizar connection no Ditto." >&2
  exit 1
fi

echo "Connection '${CONNECTION_ID}' configurada com sucesso."

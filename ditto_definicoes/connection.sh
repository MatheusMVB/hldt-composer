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
DITTO_DEVOPS_USER="${DITTO_DEVOPS_USER:-devops}"
DITTO_DEVOPS_PASSWORD="${DITTO_DEVOPS_PASSWORD:-foobar}"
MQTT_BROKER="${MQTT_BROKER:-localhost}"
MQTT_PORT="${MQTT_PORT:-1883}"

CONNECTION_NAME="mosquitto-connection"

read -r -d '' CONNECTION_JSON <<JSON || true
{
  "name": "${CONNECTION_NAME}",
  "connectionType": "mqtt",
  "connectionStatus": "open",
  "uri": "tcp://${MQTT_BROKER}:${MQTT_PORT}",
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
  "targets": [],
  "clientCount": 1,
  "failoverEnabled": true,
  "validateCertificates": true,
  "processorPoolSize": 1,
  "mappingDefinitions": {
    "incoming": {
      "mappingEngine": "JavaScript",
      "options": {
        "incomingScript": "function mapToDittoProtocolMsg(headers, textPayload, bytePayload, contentType) { var data = JSON.parse(textPayload); var topic = headers['mqtt.topic']; var parts = topic.split('/'); var deviceId = parts[1]; return Ditto.buildDittoProtocolMsg('sensores', deviceId, 'things', 'twin', 'commands', 'modify', '/features/environment/properties', headers, data); }"
      }
    }
  },
  "tags": []
}
JSON

echo "Criando connection: ${CONNECTION_NAME}"
echo "Ditto: ${DITTO_BASE_URL}"
echo "MQTT Broker: tcp://${MQTT_BROKER}:${MQTT_PORT}"
echo

RESPONSE=$(curl -sS \
  -u "${DITTO_DEVOPS_USER}:${DITTO_DEVOPS_PASSWORD}" \
  -X POST \
  "${DITTO_BASE_URL}/api/2/connections" \
  -H "Content-Type: application/json" \
  --data "${CONNECTION_JSON}")

echo "Resposta do Ditto:"
echo "${RESPONSE}"
echo
echo "Connection criada."

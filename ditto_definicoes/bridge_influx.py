import json
import os
from pathlib import Path
import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# --- CONFIGURAÇÕES (via .env / variáveis de ambiente) ---
MQTT_BROKER = os.getenv("MQTT_BROKER", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
INFLUX_URL = os.getenv("INFLUX_URL", "http://localhost:8086")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN") or os.getenv("DOCKER_INFLUXDB_INIT_ADMIN_TOKEN")
INFLUX_ORG = os.getenv("INFLUX_ORG") or os.getenv("DOCKER_INFLUXDB_INIT_ORG", "UFG")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET") or os.getenv("DOCKER_INFLUXDB_INIT_BUCKET", "ditto_history")

if not INFLUX_TOKEN:
    raise RuntimeError("Variável INFLUX_TOKEN não definida. Configure-a no arquivo .env.")

# Setup Influx - Usando SYNCHRONOUS para garantir a escrita imediata no debug
client_influx = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
write_api = client_influx.write_api(write_options=SYNCHRONOUS)

def on_message(client, userdata, msg):
    try:
        payload = msg.payload.decode()
        data = json.loads(payload)
        
        # 1. Extração do ID do Gêmeo (ex: room2)
        # O tópico do Ditto costuma ser: sensores/room2/things/...
        topic_parts = data.get('topic', '').split('/')
        thing_id = topic_parts[1] if len(topic_parts) > 1 else "unknown_device"

        # 2. Extração dos dados reais (Dicionário 'value')
        raw_value = data.get('value', {})

        if isinstance(raw_value, dict):
            point = Point("telemetria").tag("device_id", thing_id)
            
            # Adicionamos todos os campos numéricos encontrados no 'value'
            # Isso salva 'luminosidade', 'temperatura', etc., automaticamente
            has_fields = False
            for field_name, field_value in raw_value.items():
                if field_name != "timestamp" and isinstance(field_value, (int, float)):
                    point.field(field_name, float(field_value))
                    has_fields = True
            
            if has_fields:
                write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point)
                print(f"[Histórico] Sucesso! {thing_id} -> {raw_value}")
            else:
                print(f"DEBUG - Nenhum dado numérico válido em: {raw_value}")

    except Exception as e:
        print(f"Erro ao processar mensagem: {e}")

# Setup MQTT
# Note: Se estiver usando paho-mqtt 2.0+, use CallbackAPIVersion.VERSION1 ou VERSION2
mqtt_c = mqtt.Client() 
mqtt_c.on_message = on_message

print(f"Conectando ao Broker {MQTT_BROKER}:{MQTT_PORT}...")
mqtt_c.connect(MQTT_BROKER, MQTT_PORT)
mqtt_c.subscribe("ditto/events/#") 
mqtt_c.loop_forever()

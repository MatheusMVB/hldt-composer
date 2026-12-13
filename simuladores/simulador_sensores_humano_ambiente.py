import json
import os
from pathlib import Path
import random
import subprocess
import time

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

BROKER = os.getenv("MQTT_BROKER", "localhost")
PORT = str(os.getenv("MQTT_PORT", "1883"))

# Tópicos configurados no seu broker/Ditto Connection
TOPIC_AMBIENTE = "sensores/ambiente/telemetry"
TOPIC_HUMANO = "sensores/humano/telemetry"


class GemeoDigitalAmbiente:

    def __init__(self, id_ambiente="AMB-01"):
        self.id_ambiente = id_ambiente
        self.ruido_sonoro_db = 45.0
        self.luminosidade_lux = 350.0
        self.temperatura_celsius = 23.0
        self.presenca_gases_ppm = 400.0

    def atualizar_telemetria(self):
        self.ruido_sonoro_db = round(
            max(30.0, self.ruido_sonoro_db + random.gauss(0, 1.5)), 2
        )
        self.luminosidade_lux = round(
            max(0.0, self.luminosidade_lux + random.gauss(0, 5.0)), 2
        )
        self.temperatura_celsius = round(
            self.temperatura_celsius + random.gauss(0, 0.1), 2
        )
        self.presenca_gases_ppm = round(
            max(300.0, self.presenca_gases_ppm + random.gauss(0, 2.0)), 2
        )

    def obter_estado(self):
        return {
            "id_ambiente": self.id_ambiente,
            "ruido_sonoro": self.ruido_sonoro_db,
            "luminosidade": self.luminosidade_lux,
            "temperatura_c": self.temperatura_celsius,
            "presenca_gases": self.presenca_gases_ppm,
            "timestamp": time.time(),
        }


class GemeoDigitalHumano:

    def __init__(self, id_usuario="HUM-01"):
        self.id_usuario = id_usuario
        self.batimento_cardiaco_bpm = 72
        self.temperatura_celsius = 36.5
        self.oximetria_porcentagem = 98

    def atualizar_telemetria(self):
        self.batimento_cardiaco_bpm = int(
            max(50, min(180, self.batimento_cardiaco_bpm + random.randint(-2, 2)))
        )
        self.temperatura_celsius = round(
            max(35.0, min(41.0, self.temperatura_celsius + random.gauss(0, 0.02))),
            2,
        )
        self.oximetria_porcentagem = int(
            max(85, min(100, self.oximetria_porcentagem + random.randint(-1, 1)))
        )

    def obter_estado(self):
        return {
            "id_usuario": self.id_usuario,
            "batimento_cardiaco": self.batimento_cardiaco_bpm,
            "temperatura_corporal": self.temperatura_celsius,
            "oximetria": self.oximetria_porcentagem,
            "timestamp": time.time(),
        }


def publicar_mqtt(topico, payload_dict):
    payload = json.dumps(payload_dict)
    subprocess.run(
        ["mosquitto_pub", "-h", BROKER, "-p", PORT, "-t", topico, "-m", payload], check=False
    )


def simular():
    ambiente = GemeoDigitalAmbiente(id_ambiente="ROOM-01")
    humano = GemeoDigitalHumano(id_usuario="OPERADOR-01")

    print(f"=== Publicando Telemetria para o Broker [{BROKER}] ===")
    print("Pressione Ctrl+C para encerrar.\n")

    try:
        while True:
            # 1. Atualizar e publicar telemetria do Ambiente
            ambiente.atualizar_telemetria()
            dados_ambiente = ambiente.obter_estado()
            publicar_mqtt(TOPIC_AMBIENTE, dados_ambiente)
            print(f"[MQTT -> {TOPIC_AMBIENTE}] {dados_ambiente}")

            # 2. Atualizar e publicar telemetria do Humano
            humano.atualizar_telemetria()
            dados_humano = humano.obter_estado()
            publicar_mqtt(TOPIC_HUMANO, dados_humano)
            print(f"[MQTT -> {TOPIC_HUMANO}] {dados_humano}")

            print("-" * 60)
            time.sleep(2)

    except KeyboardInterrupt:
        print("\nEnvio de dados finalizado pelo usuário.")


if __name__ == "__main__":
    simular()

import asyncio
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

# Configurações MQTT (via .env / variáveis de ambiente)
BROKER = os.getenv("MQTT_BROKER", "localhost")
PORT = str(os.getenv("MQTT_PORT", "1883"))
TOPIC_MACHINE1 = "sensores/machine1/telemetry"
TOPIC_MACHINE2 = "sensores/machine2/telemetry"
TOPIC_MACHINE3 = "sensores/machine3/telemetry"
TOPIC_CUSTO_OP = "sensores/custo_operacional/telemetry"
TOPIC_CUSTO_EN = "sensores/custo_energia/telemetry"

# Gerar valores para machines
async def machine(topic):
    while True:
        temperatura = random.uniform(0, 100)
        consumo_energia = random.uniform(0, 1000)
        horas_trabalhas = random.uniform(0,8)
        necessidade_manutencao = random.choice([True, False])
        timestamp = time.time()
        data = {
            "temperatura_c": round(temperatura,2), 
            "consumo_de_energia_medio": round(consumo_energia,2),
            "horas_trabalhas": horas_trabalhas, 
            "necessidade_de_manutencao" : necessidade_manutencao, 
            "timestamp": timestamp
        }
        payload = json.dumps(data)
        subprocess.run([
            "mosquitto_pub", 
            "-h", BROKER,
            "-p", PORT, 
            "-t", topic,
            "-m", payload
        ])
        print(payload)
        await asyncio.sleep(3)
# Gera valores para custo operacional
async def custo_op():
    while True:
        preco_hora_maquina = random.uniform(0, 100)
        preco_medio_manutencao = random.uniform(0, 100)
        timestamp = time.time()
            
        data = {
            "preco_hora_maquina": round(preco_hora_maquina,2),
            "preco_medio_manutencao": round(preco_medio_manutencao,2), 
            "timestamp": timestamp
        }
        #subprocess = f"mosquitto_pub -h {BROKER} -t {TOPIC_CUSTO_OP} -m {data}"
        payload = json.dumps(data)
        subprocess.run([
                    "mosquitto_pub", 
                    "-h", BROKER,
                    "-p", PORT, 
                    "-t", TOPIC_CUSTO_OP,
                    "-m", payload
        ])
        print(payload)
        await asyncio.sleep(10)

# Gera os valores para o custo de energia
async def custo_energia():
    while True:
        valor_kwh_energia = random.uniform(0,1)
        bandeira = random.choice([0, 20, 40, 60])
        timestamp = time.time()

        data = {
            "valor_kwh_energia" : round(valor_kwh_energia,2), 
            "bandeira" : bandeira, 
            "timestamp": timestamp
        }
        print(data, "\n")
        payload = json.dumps(data)
        print(payload)
        subprocess.run([
                    "mosquitto_pub", 
                    "-h", BROKER,
                    "-p", PORT, 
                    "-t", TOPIC_CUSTO_EN,
                    "-m", payload
                ])
        ##subprocess = f"mosquitto_pub -h {BROKER} -t {TOPIC_CUSTO_EN} -m {data}"
        await asyncio.sleep(10)

async def main():
    while True:
        await asyncio.gather(
            machine(TOPIC_MACHINE1), machine(TOPIC_MACHINE2), 
            machine(TOPIC_MACHINE3), custo_energia(), custo_op()
        )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nPrograma encerrado...\n")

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
TOPIC ="sensores/room1/telemetry"
try:
    while True:
        TOPIC ="sensores/room1/telemetry"
        temperatura = random.uniform(0, 30)
        ruido = random.uniform(0, 100)
        luminosidade = random.uniform(0, 1)
        humidade = random.uniform(0, 100)
        pessoas = random.randint(0, 5)
        timestamp = time.time()
        # Sensor 1
        data = {
                "ruido_sonoro": round(ruido,2),
                "temperatura_c": round(temperatura,2),
                "luminosidade": luminosidade,
                "humidade_p": humidade,
                "qtd_pessoas": pessoas,
                "timestamp": timestamp
            }
        payload = json.dumps(data)
        subprocess.run([
            "mosquitto_pub",
            "-h", BROKER,
            "-p", PORT,
            "-t", TOPIC,
            "-m",payload
        ])

        time.sleep(1)

        # Sensor 2
        TOPIC ="sensores/room2/telemetry"
        temperatura = random.uniform(0, 30)
        ruido = random.uniform(0, 100)
        luminosidade = random.uniform(0, 1)
        humidade = random.uniform(0, 100)
        pessoas = random.randint(0, 5)
        timestamp = time.time()

        
        data = {
                "ruido_sonoro": round(ruido,2),
                "temperatura_c": round(temperatura,2),
                "luminosidade": luminosidade,
                "humidade_p": humidade,
                "qtd_pessoas": pessoas,
                "timestamp": timestamp
            }
        payload = json.dumps(data)
        subprocess.run([
            "mosquitto_pub",
            "-h", BROKER,
            "-p", PORT,
            "-t", TOPIC,
            "-m",payload
        ])
        
        time.sleep(3)

        # Sensor 3
        TOPIC ="sensores/room3/telemetry"
        temperatura = random.uniform(0, 30)
        ruido = random.uniform(0, 100)
        luminosidade = random.uniform(0, 1)
        humidade = random.uniform(0, 100)
        pessoas = random.randint(0, 5)
        timestamp = time.time()
        data = {
                "ruido_sonoro": round(ruido,2),
                "temperatura_c": round(temperatura,2),
                "luminosidade": luminosidade,
                "humidade_p": humidade,
                "qtd_pessoas": pessoas,
                "timestamp": timestamp
        }
        payload = json.dumps(data)
        subprocess.run([
            "mosquitto_pub",
            "-h", BROKER,
            "-p", PORT,
            "-t", TOPIC,
            "-m",payload
        ])
        
        time.sleep(1)
except KeyboardInterrupt:
    print("Sensores atualizados")

import asyncio
import json
import os
from pathlib import Path
import time
import paho.mqtt.client as mqtt
from termistor import medir_temperatura
from ultrassonic import medir_distancia
from fotosensor import medir_luz

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

BROKER = os.getenv("MQTT_BROKER", "localhost")
TOPIC = os.getenv("MQTT_TOPIC_ROOM1", "sensores/room1/telemetry")
PORT = int(os.getenv("MQTT_PORT", "1883"))
client = mqtt.Client()
client.connect(BROKER, PORT, 60)

def publicar_sensor(nome_chave, valor):
    payload_dict = {
        nome_chave: round(valor, 2) if isinstance(valor, (float, int)) else valor,
        "timestamp": time.time()
    }
    payload_json = json.dumps(payload_dict)
    
    client.publish(TOPIC, payload_json)
    print(f" TRANSMITIDO -> {nome_chave}: {valor}")

async def loop_sensor(nome, funcao_leitura, intervalo, margem_erro=0.0):
    """
    Loop genérico que só publica se o valor mudar além da margem de erro.
    """
    ultimo_valor = None
    
    while True:
        # 1. Realiza a leitura em thread separada
        valor_atual = await asyncio.to_thread(funcao_leitura)
        
        # 2. Verifica se houve alteração significativa
        # Se for a primeira leitura (None) ou se a diferença for maior que a margem
        houve_mudanca = False
        
        if ultimo_valor is None:
            houve_mudanca = True
        elif isinstance(valor_atual, (int, float)):
            # Só publica se a variação for maior que a margem (ex: 0.5 graus)
            if abs(valor_atual - ultimo_valor) > margem_erro:
                houve_mudanca = True
        else:
            # Para valores não numéricos (strings/bool), comparação direta
            if valor_atual != ultimo_valor:
                houve_mudanca = True

        # 3. Publica apenas se necessário
        if houve_mudanca:
            publicar_sensor(nome, valor_atual)
            ultimo_valor = valor_atual
        else:
            # Opcional: print apenas para debug local
            print(f" [Omitido] {nome}: valor estável ({valor_atual})")

        await asyncio.sleep(intervalo)

async def main():
    print("Iniciando monitoramento inteligente (Report by Exception)...")
    
    # Configuramos cada sensor com sua margem de tolerância
    await asyncio.gather(
        # Nome da chave, função, intervalo de leitura, margem de mudança
        loop_sensor("temperatura_c", medir_temperatura, 2, margem_erro=0.5), # Só envia se mudar > 0.5°C
        loop_sensor("distancia_cm", medir_distancia, 0.5, margem_erro=1.0),   # Só envia se mudar > 1.0cm
        loop_sensor("luminosidade", medir_luz, 0.001, margem_erro=0.0001)              # Só envia se mudar > 5 unidades
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nSistema encerrado.")

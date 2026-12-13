import os
from pathlib import Path
from influxdb_client import InfluxDBClient
import pandas as pd

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# --- CONFIGURAÇÕES (via .env / variáveis de ambiente) ---
INFLUX_URL = os.getenv("INFLUX_URL", "http://localhost:8086")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN") or os.getenv("DOCKER_INFLUXDB_INIT_ADMIN_TOKEN")
INFLUX_ORG = os.getenv("INFLUX_ORG") or os.getenv("DOCKER_INFLUXDB_INIT_ORG", "UFG")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET") or os.getenv("DOCKER_INFLUXDB_INIT_BUCKET", "ditto_history")

if not INFLUX_TOKEN:
    raise RuntimeError("Variável INFLUX_TOKEN não definida. Configure-a no arquivo .env.")

client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
query_api = client.query_api()
def buscar_dados_ambiente(sala, tempo_inicio="-1h"):
    # Ajustado para buscar 'temperatura_c' em vez de 'temperatura'
    flux_query = f'''
    from(bucket: "{INFLUX_BUCKET}")
      |> range(start: {tempo_inicio})
      |> filter(fn: (r) => r["_measurement"] == "telemetria")
      |> filter(fn: (r) => r["device_id"] == "{sala}")
      |> filter(fn: (r) => r["_field"] == "distancia_cm" or r["_field"] == "luminosidade" or r["_field"] == "temperatura_c")
      |> pivot(rowKey:["_time"], columnKey: ["_field"], valueColumn: "_value")
      |> sort(columns: ["_time"], desc: false)
    '''

    try:
        df = query_api.query_data_frame(flux_query)
        if df.empty: return None

        df = df.sort_values('_time')

        # Atualizamos a lista de colunas para o preenchimento (ffill)
        colunas_sensores = ['distancia_cm', 'luminosidade', 'temperatura_c']
        colunas_presentes = [c for c in colunas_sensores if c in df.columns]
        
        df[colunas_presentes] = df[colunas_presentes].ffill()
        df = df.sort_values('_time', ascending=False)
        
        return df[['_time'] + colunas_presentes]
    except Exception as e:
        print(f"Erro: {e}")
        return None

# --- EXEMPLO DE USO ---
if __name__ == "__main__":
    sala_alvo = "room1" # Você pode mudar para room1
    dados = buscar_dados_ambiente(sala_alvo, tempo_inicio="-1h")

    if dados is not None:
        print(f"\n>>> Dados recentes da {sala_alvo}:")
        print(dados.head()) # Mostra as primeiras linhas
        
        # Exemplo: Acessar o valor mais recente
        ultimo_registro = dados.iloc[0]
        print(f"\nÚltima Temperatura: {ultimo_registro.get('temperatura', 'N/A')}°C")



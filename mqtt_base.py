import os
import paho.mqtt.client as mqtt

PREFIXO = "projeto/tomadas"
HOST = os.getenv("MQTT_HOST", "127.0.0.1")
PORTA = int(os.getenv("MQTT_PORT", "18884"))


def cliente(identificador):
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=identificador)


def iniciar(client):
    client.connect_async(HOST, PORTA, keepalive=10)
    client.loop_start()

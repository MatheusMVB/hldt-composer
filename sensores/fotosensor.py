import RPi.GPIO as GPIO
import time

PIN = 18

GPIO.setmode(GPIO.BCM)

def medir_luz():

    # descarrega o capacitor
    GPIO.setup(PIN, GPIO.OUT)
    GPIO.output(PIN, GPIO.LOW)
    time.sleep(0.1)

    # muda para entrada para medir carga
    GPIO.setup(PIN, GPIO.IN)

    inicio = time.perf_counter()

    while GPIO.input(PIN) == GPIO.LOW:
        pass

    fim = time.perf_counter()

    return fim - inicio

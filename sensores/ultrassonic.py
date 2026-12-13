import random
import time


def medir_distancia():
    distancia = random.randint(1,100)
    time.sleep(2)
    return distancia

dist = medir_distancia()
print(dist)

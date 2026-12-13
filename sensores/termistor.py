import random
import time

def medir_temperatura():
    temperatura = random.randint(1, 10)
    time.sleep(3)
    return temperatura

temp = medir_temperatura()
print(temp)
    

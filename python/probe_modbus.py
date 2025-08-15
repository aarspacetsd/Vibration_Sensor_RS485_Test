# probe_modbus.py
import logging
from pymodbus.client import ModbusSerialClient

logging.basicConfig(level=logging.INFO)  # ganti ke DEBUG kalau perlu sangat detail

PORT = "/dev/ttyUSB0"
BAUD = 9600
PARITY = 'N'   # coba 'E' kalau tetap no response
STOPBITS = 1   # coba 2 kalau perlu
TIMEOUT = 2.0

def try_read(client, unit, func, addr, count):
    if func == 3:
        return client.read_holding_registers(address=addr, count=count, unit=unit)
    else:
        return client.read_input_registers(address=addr, count=count, unit=unit)

def main():
    client = ModbusSerialClient(
        port=PORT, baudrate=BAUD, parity=PARITY,
        stopbits=STOPBITS, bytesize=8, timeout=TIMEOUT
    )
    if not client.connect():
        print("Gagal buka port.")
        return

    try:
        for unit in range(1, 6):     # ubah rentang kalau perlu
            print(f"\n== Coba Unit ID {unit} ==")
            for func in (3, 4):      # 3=Holding, 4=Input
                for addr in (0, 1):  # coba 0-based, dan 1 untuk jaga-jaga
                    resp = try_read(client, unit, func, addr, 4)
                    if resp is None:
                        print(f"FC{func} addr{addr}: No response (None)")
                        continue
                    if hasattr(resp, "isError") and resp.isError():
                        print(f"FC{func} addr{addr}: Error -> {resp}")
                    else:
                        print(f"FC{func} addr{addr}: OK -> {getattr(resp, 'registers', [])}")
                        return  # ketemu kombinasi yang bekerja, stop
    finally:
        client.close()

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
import time
import logging
from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusIOException
from pymodbus.framer.rtu_framer import ModbusRtuFramer  # eksplisit RTU

# ----------------- Konfigurasi -----------------
PORT = "/dev/ttyUSB0"
BAUD = 9600
PARITY = "N"
STOPBITS = 1
TIMEOUT = 2.5
UNIT_ID = 1  # default, akan fallback cek via unit spesial 250 jika gagal

# Pastikan bukan broadcast
assert isinstance(UNIT_ID, int) and 1 <= UNIT_ID <= 247, "UNIT_ID harus 1..247"

REG_TEMP = 0x0000
REG_X    = 0x0001
REG_Y    = 0x0002
REG_Z    = 0x0003
REG_UNIT = 0x0006  # register alamat device
# ------------------------------------------------

# Logging untuk debug Modbus
logging.basicConfig(level=logging.INFO)  # ubah ke DEBUG bila perlu

def make_client():
    client = ModbusSerialClient(
        port=PORT,
        baudrate=BAUD,
        parity=PARITY,
        stopbits=STOPBITS,
        bytesize=8,
        timeout=TIMEOUT,
        retries=2,
        retry_on_empty=True,
        framer=ModbusRtuFramer
    )
    if not client.connect():
        raise RuntimeError("Gagal buka /dev/ttyUSB0 (cek ModemManager/screen/fuser).")

    # Aktifkan RS485 auto-direction (kalau dongle mendukung)
    try:
        from serial.rs485 import RS485Settings
        if hasattr(client, "socket") and client.socket:
            try:
                client.socket.reset_input_buffer()
                client.socket.reset_output_buffer()
            except Exception:
                pass
            client.socket.rs485_mode = RS485Settings(
                rts_level_for_tx=True,
                rts_level_for_rx=False,
                delay_before_tx=0,
                delay_before_rx=0
            )
    except Exception:
        pass

    time.sleep(0.05)  # jeda kecil agar transceiver balik ke RX
    return client

def decode_and_print(regs, slave_id):
    """Decode 4 register sensor dan tampilkan"""
    t  = regs[0] / 10.0
    vx = regs[1] / 10.0
    vy = regs[2] / 10.0
    vz = regs[3] / 10.0
    print(f"[Unit {slave_id}] Suhu: {t:.1f} °C | X: {vx:.1f} mm/s | Y: {vy:.1f} mm/s | Z: {vz:.1f} mm/s")

def read_once():
    client = make_client()
    try:
        try:
            client.socket.reset_input_buffer()
            client.socket.reset_output_buffer()
        except Exception:
            pass

        # Coba baca langsung dengan UNIT_ID saat ini (pakai slave= !!!)
        resp = client.read_holding_registers(address=REG_TEMP, count=4, slave=UNIT_ID)
        if resp is None or isinstance(resp, ModbusIOException) or resp.isError():
            # Fallback: cek alamat via "alamat spesial" 250 pada register 0x0006
            r_unit = client.read_holding_registers(address=REG_UNIT, count=1, slave=250)
            if r_unit and not r_unit.isError():
                detected = r_unit.registers[0] & 0xFF
                if 1 <= detected <= 247 and detected != UNIT_ID:
                    resp2 = client.read_holding_registers(address=REG_TEMP, count=4, slave=detected)
                    if resp2 and not resp2.isError() and len(resp2.registers) >= 4:
                        decode_and_print(resp2.registers, detected)
                        return True
            print("Error Modbus:", resp)
            return False

        regs = getattr(resp, "registers", [])
        if len(regs) < 4:
            print("Data tidak lengkap:", regs)
            return False

        decode_and_print(regs, UNIT_ID)
        return True
    finally:
        client.close()
        time.sleep(0.05)

if __name__ == "__main__":
    # pastikan tidak ada yang pegang port:
    #   sudo systemctl stop ModemManager.service
    #   fuser /dev/ttyUSB0  (harus kosong)
    for _ in range(3):
        if read_once():
            break
        time.sleep(0.2)

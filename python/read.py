# probe_sd123_rs485.py
import time, logging, binascii
import serial
from serial.rs485 import RS485Settings

PORT = "/dev/ttyUSB0"
BAUDS = [9600, 19200]                  # tambah 38400 jika perlu
PARITIES = ['N', 'E']                  # 8N1 & 8E1
STOPBITS = [1, 2]                      # coba 1 & 2
TIMEOUT = 2.5

# FC03 read 4 regs from 0x0000 (Unit=1): 01 03 00 00 00 04 44 09
# Kita akan hitung ulang CRC dinamis supaya bisa ganti unit/addr.
def crc16(data: bytes):
    crc = 0xFFFF
    for ch in data:
        crc ^= ch
        for _ in range(8):
            if (crc & 1):
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc

def build_req(unit, func, addr, count):
    pdu = bytes([unit, func, (addr>>8)&0xFF, addr&0xFF, (count>>8)&0xFF, count&0xFF])
    c = crc16(pdu)
    return pdu + bytes([c & 0xFF, (c>>8)&0xFF])

def try_once(baud, parity, stopbits, unit, addr, count):
    ser = serial.Serial(PORT, baudrate=baud, bytesize=8, parity=parity, stopbits=stopbits, timeout=TIMEOUT)
    # Aktifkan rs485_mode (aman meski dongle Anda auto-direction; kalau tidak didukung akan raise)
    try:
        ser.rs485_mode = RS485Settings(rts_level_for_tx=True, rts_level_for_rx=False,
                                       delay_before_tx=0, delay_before_rx=0)
    except Exception:
        pass

    # flush buffers
    ser.reset_input_buffer(); ser.reset_output_buffer()
    req = build_req(unit, 0x03, addr, count)
    ser.write(req)
    # jeda kecil agar transceiver balik ke RX
    time.sleep(0.03)
    resp = ser.read(256)
    ser.close()
    return resp

def main():
    logging.basicConfig(level=logging.INFO)
    print("=== PROBE MULAI ===")
    # 1) Coba alamat spesial 250 → baca 1 register di 0x0006 (alamat perangkat)
    for baud in BAUDS:
        for parity in PARITIES:
            for sb in STOPBITS:
                try:
                    print(f"\n[Try] baud={baud} parity={parity} stopbits={sb}  (unit=250, r=0x0006, c=1)")
                    resp = try_once(baud, parity, sb, unit=250, addr=0x0006, count=1)
                    print("RX(hex):", binascii.hexlify(resp))
                    # Respons OK harus: 0xFA 0x03 0x02 0x00 <addr> <CRClo> <CRChi>
                    if len(resp) >= 7 and resp[0]==250 and resp[1]==3 and resp[2]==2:
                        unit_id = resp[4]
                        print(f"--> DETECTED Unit ID via 250 = {unit_id}")
                        # tes baca 4 register data 0x0000..0x0003
                        resp2 = try_once(baud, parity, sb, unit=unit_id, addr=0x0000, count=4)
                        print("Data 0x0000..0x0003:", binascii.hexlify(resp2))
                        if len(resp2) >= 3 and resp2[1]==3:
                            print("=== SUKSES dengan kombinasi di atas ===")
                            return
                except Exception as e:
                    print("Error:", e)

    # 2) Kalau unit 250 tidak membalas, brute-force Unit ID 1..8 untuk data 0x0000..0x0003
    for baud in BAUDS:
        for parity in PARITIES:
            for sb in STOPBITS:
                for unit in range(1, 9):
                    try:
                        print(f"\n[Try] baud={baud} parity={parity} stopbits={sb}  (unit={unit}, r=0x0000, c=4)")
                        resp = try_once(baud, parity, sb, unit=unit, addr=0x0000, count=4)
                        print("RX(hex):", binascii.hexlify(resp))
                        if len(resp) >= 3 and resp[1]==3:
                            # parsing simple
                            bytecount = resp[2]
                            if len(resp) >= 3+bytecount:
                                regs = []
                                for i in range(0, bytecount, 2):
                                    regs.append((resp[3+i]<<8) | resp[3+i+1])
                                print(f"--> UNIT {unit} OK, regs={regs}")
                                print("=== SUKSES dengan kombinasi di atas ===")
                                return
                    except Exception as e:
                        print("Error:", e)

    print("\n>>> Masih tidak ada respons. Sangat mungkin: A/B terbalik, dongle butuh RTS dan tidak mendukung rs485_mode, atau ada proses lain memegang port.")

if __name__ == "__main__":
    main()

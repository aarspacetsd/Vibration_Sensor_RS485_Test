#!/usr/bin/env python3
import time
import csv
import os
import logging
from collections import deque
from datetime import datetime

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusIOException
from pymodbus.framer.rtu_framer import ModbusRtuFramer

# ----------------- Konfigurasi -----------------
PORT = "/dev/ttyUSB0"
BAUD = 9600
PARITY = "N"
STOPBITS = 1
TIMEOUT = 2.5
UNIT_ID = 1  # PENTING: gunakan 'slave=UNIT_ID' di pymodbus 3.6.9

INTERVAL_S = 0.5   # periode pembacaan (detik)
WINDOW_S   = 120   # durasi jendela grafik (detik)
CSV_PATH   = "logs/vibration_log.csv"

REG_TEMP = 0x0000
REG_X    = 0x0001
REG_Y    = 0x0002
REG_Z    = 0x0003
# ------------------------------------------------

assert isinstance(UNIT_ID, int) and 1 <= UNIT_ID <= 247, "UNIT_ID harus 1..247"

logging.basicConfig(level=logging.INFO)  # ubah ke DEBUG kalau butuh trace frame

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
        raise RuntimeError("Gagal buka port serial. Pastikan tidak dipegang ModemManager/screen.")

    # RS-485 auto-direction (aman jika tidak didukung)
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
    time.sleep(0.05)
    return client

def read_once(client):
    """Baca 4 holding register, return (t, vx, vy, vz) atau raise Exception."""
    resp = client.read_holding_registers(address=REG_TEMP, count=4, slave=UNIT_ID)
    if resp is None or isinstance(resp, ModbusIOException) or resp.isError():
        raise IOError(f"Modbus read error: {resp}")
    regs = getattr(resp, "registers", [])
    if len(regs) < 4:
        raise ValueError(f"Data tidak lengkap: {regs}")
    t  = regs[0] / 10.0
    vx = regs[1] / 10.0
    vy = regs[2] / 10.0
    vz = regs[3] / 10.0
    return t, vx, vy, vz

# --- buffer data untuk grafik (rolling window) ---
maxlen = int(WINDOW_S / INTERVAL_S)
ts_buf = deque(maxlen=maxlen)
tx_buf = deque(maxlen=maxlen)  # suhu
vx_buf = deque(maxlen=maxlen)
vy_buf = deque(maxlen=maxlen)
vz_buf = deque(maxlen=maxlen)

# --- siapkan CSV ---
os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
csv_file = open(CSV_PATH, "a", newline="")
csv_writer = csv.writer(csv_file)
if csv_file.tell() == 0:
    csv_writer.writerow(["timestamp_iso", "temperature_C", "vib_x_mm_s", "vib_y_mm_s", "vib_z_mm_s"])

# --- siapkan grafik ---
plt.figure(figsize=(10, 5))
ax1 = plt.gca()
line_x, = ax1.plot([], [], label="Vib X (mm/s)")
line_y, = ax1.plot([], [], label="Vib Y (mm/s)")
line_z, = ax1.plot([], [], label="Vib Z (mm/s)")
ax1.set_xlabel("Waktu")
ax1.set_ylabel("Vibrasi (mm/s)")
ax1.grid(True)
ax1.legend(loc="upper left")

ax2 = ax1.twinx()
line_t, = ax2.plot([], [], linestyle="--", label="Suhu (°C)")
ax2.set_ylabel("Suhu (°C)")

# gabungkan legend kedua axis
lines = [line_x, line_y, line_z, line_t]
labels = [l.get_label() for l in lines]
ax1.legend(lines, labels, loc="upper left")

client = None
last_reconnect = 0

def ensure_client():
    global client, last_reconnect
    if client is not None:
        return
    # throttle reconnect tiap 1 detik biar tidak spam
    if time.time() - last_reconnect < 1.0:
        return
    last_reconnect = time.time()
    try:
        client = make_client()
        logging.info("Reconnected serial client.")
    except Exception as e:
        logging.warning(f"Gagal connect: {e}")
        client = None

def update(_frame):
    """Dipanggil oleh FuncAnimation tiap ~INTERVAL_S detik."""
    global client
    ensure_client()
    now = datetime.now()

    if client is None:
        # saat belum konek, jangan update data
        return lines

    try:
        tC, vx, vy, vz = read_once(client)
        ts_buf.append(now)
        tx_buf.append(tC)
        vx_buf.append(vx)
        vy_buf.append(vy)
        vz_buf.append(vz)

        # tulis CSV
        csv_writer.writerow([now.isoformat(), f"{tC:.1f}", f"{vx:.1f}", f"{vy:.1f}", f"{vz:.1f}"])
        # flush ringan setiap beberapa detik agar aman jika program dihentikan
        if len(ts_buf) % 10 == 0:
            csv_file.flush()

        # update garis
        # pakai waktu relatif biar sumbu X rapi
        if ts_buf:
            t0 = ts_buf[0]
            xsec = [(ts - t0).total_seconds() for ts in ts_buf]
        else:
            xsec = []

        line_x.set_data(xsec, list(vx_buf))
        line_y.set_data(xsec, list(vy_buf))
        line_z.set_data(xsec, list(vz_buf))
        line_t.set_data(xsec, list(tx_buf))

        # autoscale sumbu
        if xsec:
            ax1.set_xlim(max(0, xsec[0]), xsec[-1] if xsec[-1] > 5 else 5)
        # Vibrasi bisa kecil — beri minimal rentang agar tidak “flat”
        def _ylim(data, pad=0.5, minspan=1.0):
            if not data:
                return (0, 1)
            mn, mx = min(data), max(data)
            if mx - mn < minspan:
                mid = 0.5 * (mx + mn)
                return (mid - 0.5 * minspan, mid + 0.5 * minspan)
            return (mn - pad, mx + pad)

        y1_min, y1_max = _ylim(list(vx_buf) + list(vy_buf) + list(vz_buf), pad=0.3, minspan=1.0)
        ax1.set_ylim(y1_min, y1_max)
        y2_min, y2_max = _ylim(list(tx_buf), pad=0.3, minspan=1.0)
        ax2.set_ylim(y2_min, y2_max)

    except KeyboardInterrupt:
        raise
    except Exception as e:
        logging.warning(f"Read error: {e}")
        # putuskan client agar auto-reconnect di tick berikutnya
        try:
            client.close()
        except Exception:
            pass
        client = None

    return lines

def main():
    print("Mulai baca & tampilkan grafik. Tekan Ctrl+C untuk berhenti.")
    ani = FuncAnimation(plt.gcf(), update, interval=int(INTERVAL_S * 1000))
    try:
        plt.tight_layout()
        plt.show()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if client:
                client.close()
        except Exception:
            pass
        csv_file.flush()
        csv_file.close()
        print(f"Data disimpan ke: {CSV_PATH}")

if __name__ == "__main__":
    main()

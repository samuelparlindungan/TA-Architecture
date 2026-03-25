import paho.mqtt.client as mqtt
import time
import pandas as pd
import os
import json
import warnings
kaokkakao
warnings.filterwarnings("ignore", category=DeprecationWarning)

# ==========================================
# 1. KONFIGURASI MQTT & FILE
# ==========================================
MQTT_BROKER = "192.168.100.10"
MQTT_PORT   = 1883
TOPIC_SENSOR = "hidroponik/sensor"
TOPIC_ACTION = "hidroponik/action"
TOPIC_STATUS = "hidroponik/status"

CSV_FILENAME = "data_transisi_manual.csv"

# ==========================================
# 2. VARIABEL GLOBAL
# ==========================================
buffer_ph_st = []
buffer_ec_st = []
buffer_ph_st1 = []
buffer_ec_st1 = []

fase_st1_aktif = False
pompa_selesai = False

# WAKTU HOMOGENISASI AKTUAL (180 detik / 3 menit) untuk pelarutan kimia
WAKTU_HOMOGENISASI = 180 

# ==========================================
# 3. FUNGSI MQTT
# ==========================================
def on_connect(client, userdata, flags, rc):
    client.subscribe(TOPIC_SENSOR)
    client.subscribe(TOPIC_STATUS)

def on_message(client, userdata, msg):
    global buffer_ph_st, buffer_ec_st, buffer_ph_st1, buffer_ec_st1
    global fase_st1_aktif, pompa_selesai

    try:
        if msg.topic == TOPIC_SENSOR:
            data_sensor = json.loads(msg.payload.decode('utf-8'))
            current_ph = float(data_sensor.get("ph", 0))
            current_ec = float(data_sensor.get("ec", 0))
            
            # Abaikan pembacaan error
            if current_ec > 5000 or current_ec < 0: return 
                
            if not fase_st1_aktif:
                buffer_ph_st.append(current_ph)
                buffer_ec_st.append(current_ec)
            else:
                buffer_ph_st1.append(current_ph)
                buffer_ec_st1.append(current_ec)

        elif msg.topic == TOPIC_STATUS:
            if msg.payload.decode('utf-8') == "DONE":
                pompa_selesai = True
    except Exception:
        pass 

# ==========================================
# 4. INISIALISASI CSV DENGAN HEADER YANG BENAR
# ==========================================
def inisialisasi_csv():
    if not os.path.exists(CSV_FILENAME):
        df = pd.DataFrame(columns=[
            "Sesi_Eksperimen", "Aksi", 
            "pH_St", "EC_St", "pH_St+1", "EC_St+1", 
            "Delta_pH", "Delta_EC"
        ])
        df.to_csv(CSV_FILENAME, index=False)

# ==========================================
# 5. PROGRAM UTAMA
# ==========================================
if __name__ == "__main__":
    print("==================================================")
    print("   PROGRAM PENGUJIAN GANGGUAN (DISTURBANCE TEST)  ")
    print("==================================================")
    sesi_eksperimen = input("Masukkan Nama Sesi (Misal: Normal_15L / Gangguan_1L): ")
    
    # Otomatis membuat file CSV dengan 8 kolom yang benar jika belum ada
    inisialisasi_csv()
    
    client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER, MQTT_PORT, 60)
    client.loop_start()

    try:
        while True:
            fase_st1_aktif = False
            pompa_selesai = False
            
            print("\n" + "="*50)
            print(" Mengumpulkan data State Awal (St)...")
            print(" (Menunggu update data dari ESP32, maks. 60 detik)")
            buffer_ph_st.clear()
            buffer_ec_st.clear()
            
            # --- PENGUNCI 1: Sabar menunggu data St masuk ---
            while len(buffer_ph_st) == 0:
                time.sleep(1)
                
            avg_ph_st = buffer_ph_st[-1]
            avg_ec_st = buffer_ec_st[-1]
            print(f"\n>>> [LOCKED St] pH: {avg_ph_st:.2f} | EC: {avg_ec_st:.0f} <<<")
            
            print("\nPilih Aksi Pompa (0-8):")
            print("1/2: pH Up (S/L)   | 5/6: Nutrisi (S/L)")
            print("3/4: pH Down (S/L) | 7/8: Air Baku (S/L)")
            print("0:   Lewati (Skip)")
            
            try:
                aksi = int(input("Masukkan Angka Aksi: "))
            except ValueError:
                continue
                
            client.publish(TOPIC_ACTION, str(aksi))
            print(f"\n Perintah Aksi {aksi} dikirim. Menunggu eksekusi hardware...")
            
            # Tunggu aktuator selesai menyala
            if aksi != 0:
                while not pompa_selesai:
                    time.sleep(0.5)
                print("    [OK] Aktuator membalas DONE!")
            
            # --- FASE HOMOGENISASI (TUTUP TELINGA) ---
            print(f"\n Memulai Hitung Mundur Homogenisasi {WAKTU_HOMOGENISASI} detik...")
            print(" (Python 'tutup telinga' dan membiarkan air diaduk rata)")
            
            # Hitung mundur tanpa menangkap data
            for sisa in range(WAKTU_HOMOGENISASI, 0, -1):
                if sisa % 30 == 0 or sisa <= 5:
                    print(f"    Waktu tersisa: {sisa} detik...")
                time.sleep(1)
                
            # --- FASE KUNCI St+1 (BUKA TELINGA) ---
            print("    [!] Hitung mundur selesai.")
            print("    [!] Menunggu 1 siklus data terbaru dari ESP32 (Maks 60 dtk)...")
            
            fase_st1_aktif = True
            buffer_ph_st1.clear() # Bersihkan sisa data lama yang numpuk selama 3 menit
            buffer_ec_st1.clear()
            
            # PENGUNCI 2: Python membeku sampai ESP32 melempar data terbarunya
            while len(buffer_ph_st1) == 0:
                time.sleep(0.5) 
                    
            avg_ph_st1 = buffer_ph_st1[-1]
            avg_ec_st1 = buffer_ec_st1[-1]
            
            delta_ph = avg_ph_st1 - avg_ph_st
            delta_ec = avg_ec_st1 - avg_ec_st
            
            print(f"\n>>> [LOCKED St+1] pH: {avg_ph_st1:.2f} | EC: {avg_ec_st1:.0f} <<<")
            print(f"    [HASIL DELTA] ΔpH: {delta_ph:+.2f} | ΔEC: {delta_ec:+.0f}")
            
            # AUTO-SAVE KE CSV
            new_data = pd.DataFrame([{
                "Sesi_Eksperimen": sesi_eksperimen,
                "Aksi": aksi, 
                "pH_St": round(avg_ph_st, 2), "EC_St": round(avg_ec_st, 0),
                "pH_St+1": round(avg_ph_st1, 2), "EC_St+1": round(avg_ec_st1, 0),
                "Delta_pH": round(delta_ph, 2), "Delta_EC": round(delta_ec, 0)
            }])
            new_data.to_csv(CSV_FILENAME, mode='a', header=False, index=False)
            print(f"[*] Berhasil disimpan ke {CSV_FILENAME} dengan label '{sesi_eksperimen}'!\n")
            
            lanjut = input("Ketik 'q' untuk berhenti (saat mau ganti air), atau Enter untuk lanjut koreksi: ")
            if lanjut.lower() == 'q':
                break

    except KeyboardInterrupt:
        print("\n[!] Program dihentikan pengguna.")
    finally:
        client.loop_stop()
        client.disconnect()

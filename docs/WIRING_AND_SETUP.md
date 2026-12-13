# Hardware Wiring & Raspberry Pi Zero 2 W Setup Guide

This guide covers safe wiring, I2C bus configuration, Bluetooth (BLE) preparation, and software installation for the upgraded **VitalGuard** multi-sensor health monitor on a **Raspberry Pi Zero 2 W**.

---

## 1. CRITICAL ELECTRICAL SAFETY WARNING (AD8232 ECG)

> **NEVER power the Raspberry Pi from a wall AC charger, power strip, or a mains-plugged laptop USB port while the AD8232 ECG electrodes are attached to a human body.**
>
> Always run the Raspberry Pi Zero 2 W from a **battery or portable USB power bank** during human ECG measurements. Battery operation protects you from mains AC leakage currents and dramatically reduces 50 Hz electrical hum in the ECG trace.

---

## 2. Bill of Materials

| Component | Interface | Address / Pins | Purpose |
|---|---|---|---|
| **Raspberry Pi Zero 2 W** | Linux SBC (Wi-Fi + BLE 4.2) | 40-pin GPIO header | Edge acquisition, DSP, BLE peripheral, AWS IoT client |
| **GY-MAX30100** (existing) | I2C (`i2c-1`) | `0x57` | Pulse oximetry (PPG BPM + SpO2) |
| **ADS1115 (16-bit 4-ch ADC)** | I2C (`i2c-1`) | `0x48` | Digitizes analog ECG from AD8232 at 250 SPS |
| **AD8232 ECG Kit + Electrodes** | Analog + 2× Digital GPIO | `OUTPUT → ADS1115 A0`, `LO+`, `LO-` | Single-lead ECG waveform & lead-off detection |
| **MPU-6500 (GY-6500)** | I2C (`i2c-1`) | `0x68` | 6-axis accelerometer + gyroscope (fall & posture detection) |
| **MLX90614 (GY-906-BAA)** | I2C (`i2c-3` recommended, or `i2c-1`) | `0x5A` | Non-contact IR body/skin & ambient temperature |
| **100 µF Electrolytic Capacitor** (recommended) | Across `3.3V` and `GND` | Breadboard power rails | Smooths MAX30100 LED current spikes so AD8232 stays quiet |

---

## 3. Pin-by-Pin Wiring Table

All five sensor modules run on **3.3V logic and 3.3V power**. Do **not** feed 5V into any sensor `SDA`/`SCL` or `OUTPUT` pin.

### Power & Ground Rails
| Rail | Raspberry Pi Zero 2 W Header Pin | Notes |
|---|---|---|
| **3.3V** | Pin 1 (and/or Pin 17) | Connect to breadboard `+` rail; place 100 µF cap between `3.3V` and `GND` |
| **GND** | Pin 6, Pin 9, Pin 14, Pin 20 | Connect all sensor `GND` pins to common ground rail |

### Primary Hardware I2C Bus (`i2c-1` — Fast Sensors @ 400 kHz or 100 kHz)
| Module | Module Pin | Connect To | Notes |
|---|---|---|---|
| **MAX30100** | `VIN` / `GND` | `3.3V` / `GND` | Existing module |
| **MAX30100** | `SDA` / `SCL` | **Pin 3 (`GPIO 2`)** / **Pin 5 (`GPIO 3`)** | I2C `0x57` |
| **ADS1115** | `VDD` / `GND` | `3.3V` / `GND` | — |
| **ADS1115** | `SDA` / `SCL` | **Pin 3 (`GPIO 2`)** / **Pin 5 (`GPIO 3`)** | I2C `0x48` |
| **ADS1115** | `ADDR` | **`GND`** | Locks I2C address to `0x48` |
| **ADS1115** | `A0` | **`AD8232 OUTPUT`** | Single-ended analog ECG input (`±4.096V` PGA) |
| **MPU-6500 (GY-6500)** | `VCC` / `GND` | `3.3V` / `GND` | — |
| **MPU-6500 (GY-6500)** | `SDA` / `SCL` | **Pin 3 (`GPIO 2`)** / **Pin 5 (`GPIO 3`)** | I2C `0x68` |
| **MPU-6500 (GY-6500)** | `AD0` | **`GND`** | Locks I2C address to `0x68` |
| **MPU-6500 (GY-6500)** | `NCS` (if broken out) | **`3.3V`** | **Important:** Many GY-6500 breakouts require `NCS` HIGH to enable I2C mode instead of SPI |

### AD8232 ECG Front-End (Analog + GPIO)
| Module Pin | Connect To | BCM GPIO | Notes |
|---|---|---|---|
| `3.3V` / `GND` | `3.3V` / `GND` | — | Powered from battery-backed Pi 3.3V rail |
| `OUTPUT` | `ADS1115 A0` | — | Centered near ~1.65V when electrodes attached |
| `LO+` | **Pin 11** | `GPIO 17` | Reads `HIGH (1)` when positive/RA electrode detaches |
| `LO-` | **Pin 13** | `GPIO 27` | Reads `HIGH (1)` when negative/LA electrode detaches |
| `SDN` | Unconnected (or Pin 15 / `GPIO 22`) | `GPIO 22` | Optional active-low shutdown |

### Secondary Software I2C Bus (`i2c-3` — Recommended for MLX90614)
Why a second bus? The `MLX90614` strictly uses ≤100 kHz SMBus with clock stretching, which can conflict with Raspberry Pi hardware I2C (`i2c-1`) when sharing the bus with a 250 SPS `ADS1115` and 100 Hz `MAX30100`.

| Module | Module Pin | Connect To | BCM GPIO | Notes |
|---|---|---|---|---|
| **MLX90614 (GY-906-BAA)** | `VIN` / `GND` | `3.3V` / `GND` | — | `BAA` variant is natively 3V |
| **MLX90614 (GY-906-BAA)** | `SDA` | **Pin 16** | `GPIO 23` | Software I2C bus `i2c-3` (`0x5A`) |
| **MLX90614 (GY-906-BAA)** | `SCL` | **Pin 18** | `GPIO 24` | Software I2C bus `i2c-3` (`0x5A`) |

*(If you prefer wiring MLX90614 to `i2c-1` Pins 3/5 instead, set `mlx90614.i2c_bus: 1` in `firmware/config.yaml` and keep `i2c-1` baudrate at 100 kHz.)*

---

## 4. AD8232 Electrode Placement (3-Lead Einthoven Lead I / II)

Always check the **printed labels (`RA`, `LA`, `RL`)** on your electrode jack/snaps—cable colors vary between AHA (US) and IEC (Europe) kits:

- **RA (Right Arm)**: Below right collarbone / upper right chest
- **LA (Left Arm)**: Below left collarbone / upper left chest
- **RL (Right Leg / Reference)**: Lower right ribcage or lower right abdomen

Keep still for 5–10 seconds when taking a clean ECG snapshot; skin contact gel pads should sit flat on dry, clean skin.

---

## 5. Raspberry Pi OS Configuration

### Step 1: Enable I2C & Secondary Bus (`i2c-3`)
Run on the Raspberry Pi:
```bash
sudo raspi-config
# Interface Options -> I2C -> Enable
```

Edit `/boot/firmware/config.txt` (or `/boot/config.txt` on older Raspberry Pi OS):
```ini
dtparam=i2c_arm=on,i2c_arm_baudrate=400000
dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=23,i2c_gpio_scl=24,i2c_gpio_delay_us=5
```
Reboot:
```bash
sudo reboot
```

### Step 2: Verify Every I2C Device
```bash
sudo apt update && sudo apt install -y i2c-tools python3-pip python3-venv bluetooth bluez libdbus-1-dev libglib2.0-dev

# Check fast bus (expect 0x48 ADS1115, 0x57 MAX30100, 0x68 MPU-6500):
i2cdetect -y 1

# Check MLX90614 bus (expect 0x5A):
i2cdetect -y 3
```

### Step 3: Enable BlueZ Experimental BLE Peripheral Mode
Verify Bluetooth is powered on:
```bash
sudo systemctl enable --now bluetooth
bluetoothctl power on
bluetoothctl discoverable on
```
*(If using `bless` or `bluezero` without root, grant Python Bluetooth permissions or run via systemd service as described in `firmware/README.md`.)*

### Step 4: Install Python Dependencies on the Pi
```bash
cd ~/heartbeat-reader/firmware
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install -r requirements-rpi.txt
```

### Step 5: Test Hardware Without AWS First
Run in local mode (streams over BLE + local WebSocket):
```bash
python main.py --config config.yaml
```
Or run the built-in multi-sensor simulator on any PC/Pi (no hardware required):
```bash
python main.py --simulate
```

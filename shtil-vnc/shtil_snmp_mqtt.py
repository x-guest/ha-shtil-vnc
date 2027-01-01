#!/usr/bin/env python3
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime
import paho.mqtt.client as mqtt

OPTIONS_FILE = "/data/options.json"
STATE_FILE = "/data/shtil_state.json"
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
NODE_ID = "shtil_instab"
BASE_TOPIC = "shtil_instab"

def load_options():
    if os.path.exists(OPTIONS_FILE):
        with open(OPTIONS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "shtil_ip": "192.168.2.101",
        "snmp_port": 161,
        "snmp_community": "public",
        "scan_interval": 10,
        "usb_device": "/dev/ttyACM1",
        "discovery_prefix": "homeassistant",
    }

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "last_alarm": "Нет аварий",
        "last_alarm_time": "—",
        "day": datetime.now().strftime("%Y-%m-%d"),
        "v_min": None,
        "v_max": None,
    }

def save_state(state):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass

def get_mqtt_config():
    req = urllib.request.Request(
        "http://supervisor/services/mqtt",
        headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))["data"]

def get_ha_host(fallback_ip):
    for endpoint in ("http://supervisor/network/info", "http://supervisor/host/info"):
        try:
            req = urllib.request.Request(
                endpoint,
                headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8")).get("data", {})
                for iface in data.get("interfaces", []):
                    for addr in iface.get("ipv4", {}).get("address", []):
                        ip = addr.split("/")[0]
                        if ip and not ip.startswith("127.") and not ip.startswith("172.30."):
                            return ip
        except Exception:
            pass
    try:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((fallback_ip, 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("172.30."):
                return ip
    except Exception:
        pass
    return fallback_ip

def snmp_get(host, port, community, oid):
    try:
        res = subprocess.run(
            ["snmpget", "-v2c", "-c", community, "-Oqv", "-t", "2", "-r", "1", f"{host}:{port}", oid],
            capture_output=True, text=True, timeout=5
        )
        if res.returncode == 0:
            val = res.stdout.strip().strip('"')
            if "No Such" not in val and val != "":
                return val
    except Exception:
        pass
    return None

def parse_snmp_hex_date(hex_str):
    try:
        parts = [int(x, 16) for x in hex_str.replace('"', '').split() if len(x) == 2]
        if len(parts) >= 7:
            year = (parts[0] << 8) + parts[1]
            return f"{year:04d}-{parts[2]:02d}-{parts[3]:02d} {parts[4]:02d}:{parts[5]:02d}:{parts[6]:02d}"
    except Exception:
        pass
    return hex_str

EVENT_NAMES = {
    "2.5.10.1.15.1": "Питание/Сеть: событие модуля 1",
    "2.5.10.1.15.2": "Питание/Сеть: событие модуля 2",
    "2.5.10.1.12.1": "Входное напряжение L1: выход за норму",
    "2.5.10.1.12.2": "Входное напряжение L2: выход за норму",
    "2.5.10.1.12.3": "Входное напряжение L3: выход за норму",
    "2.5.10.1.12.4": "Входная сеть: отклонение параметров",
    "2.5.10.1.10.1": "Стабилизация / Режим фазы 1",
    "2.5.10.1.10.2": "Стабилизация / Режим фазы 2",
    "2.5.10.1.10.3": "Стабилизация / Режим фазы 3",
    "2.5.10.1.9.1": "Байпас / Ключ фазы 1",
    "2.5.10.1.9.2": "Байпас / Ключ фазы 2",
    "2.5.10.1.7.1": "Инвертор 1: переключение состояния",
    "2.5.10.1.7.2": "Инвертор 2: переключение состояния",
    "2.5.10.1.2.1": "Контроллер 1: системное событие",
    "2.5.10.1.2.2": "Контроллер 2: системное событие",
    "2.5.10.1.2.3": "Контроллер 3: системное событие",
    "2.5.10.1.1.2": "Аварийный статус модуля",
    "2.5.10.10.1": "Общая авария системы",
    "2.5.10.10.2": "Предупреждение системы",
    "2.5.10.11.1": "Журнал: сервисная запись",
    "2.5.7.5.1": "Связь с силовым модулем",
    "2.5.7.2.6": "Датчик температуры / охлаждения",
}

def decode_event_oid(raw_oid):
    clean = raw_oid.replace("iso.", "1.").strip()
    marker = "34498."
    short = clean.split(marker, 1)[1] if marker in clean else clean
    return EVENT_NAMES.get(short, f"Событие ({short})")

def decode_alarms(val):
    code = int(float(val))
    if code == 0:
        return "Нет аварий"
    errors = []
    if code & 1:
        errors.append("Авария инвертора")
    if code & 2:
        errors.append("Перегрев")
    if code & 4:
        errors.append("Перегрузка")
    if code & 8:
        errors.append("Вход вне диапазона")
    if code & 16:
        errors.append("Авария PFC")
    if code & 32:
        errors.append("Короткое замыкание")
    if code & 64:
        errors.append("Ошибка синхронизации")
    return ", ".join(errors) if errors else f"Код аварии: {code}"

def decode_mode(val):
    s = int(float(val))
    modes = {
        3: "Инвертор (Норма)",
        2: "Аварийный Байпас",
        1: "Ручной Байпас",
        0: "Выход Отключен (Авария)",
    }
    return modes.get(s, f"Код режима: {s}")

def decode_type(val):
    t = int(float(val))
    types = {
        10: "Однофазный стабилизатор",
        11: "Трехфазный стабилизатор",
        12: "3-ф вход / 1-ф выход",
    }
    return types.get(t, f"Код: {t}")

def phase_load(val):
    v = round(float(val) / 10.0, 1)
    return 0.0 if v > 100.0 else v

SENSORS = [
    ("v_in_l1", "Штиль Вход Напряжение L1", "1.3.6.1.4.1.34498.2.5.2.4.1.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("v_in_l2", "Штиль Вход Напряжение L2", "1.3.6.1.4.1.34498.2.5.2.4.2.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False, 3),
    ("v_in_l3", "Штиль Вход Напряжение L3", "1.3.6.1.4.1.34498.2.5.2.4.3.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False, 3),
    ("f_in", "Штиль Вход Частота", "1.3.6.1.4.1.34498.2.5.2.4.7.0", "Hz", "frequency", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("v_out", "Штиль Выход Напряжение", "1.3.6.1.4.1.34498.2.5.2.6.1.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("f_out", "Штиль Выход Частота", "1.3.6.1.4.1.34498.2.5.2.6.13.0", "Hz", "frequency", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("load_total", "Штиль Общая Нагрузка", "1.3.6.1.4.1.34498.2.5.2.3.0", "%", None, "measurement", lambda v: round(int(float(v)) / 10, 1), False, 1),
    ("temp_rad", "Штиль Температура радиатора", "1.3.6.1.4.1.34498.2.5.1.6.0", "°C", "temperature", "measurement", lambda v: int(float(v)), False, 1),
    ("temp_ctrl", "Штиль Температура Контроллера", "1.3.6.1.4.1.34498.2.5.1.10.0", "°C", "temperature", "measurement", lambda v: int(float(v)), False, 1),
    ("work_mode", "Штиль Режим Работы", "1.3.6.1.4.1.34498.2.5.2.1.0", None, None, None, decode_mode, False, 1),
    ("active_alarm", "Штиль Код Активной Аварии", "1.3.6.1.4.1.34498.2.5.1.1.0", None, None, None, decode_alarms, False, 1),
    ("general_status", "Штиль Общий Статус", "1.3.6.1.4.1.34498.2.5.1.1.0", None, None, None, lambda v: "Норма" if int(float(v)) == 0 else "Авария!", False, 1),
    ("i_out", "Штиль Выходной Ток", "1.3.6.1.4.1.34498.2.5.2.6.4.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("overload_flag", "Штиль Флаг Перегрузки", "1.3.6.1.4.1.34498.2.5.1.8.0", None, None, None, lambda v: "Перегрузка!" if int(float(v)) == 1 else "Норма", False, 1),
    ("i_in_l1", "Штиль Входной Ток L1", "1.3.6.1.4.1.34498.2.5.2.4.4.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("i_in_l2", "Штиль Входной Ток L2", "1.3.6.1.4.1.34498.2.5.2.4.5.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False, 3),
    ("i_in_l3", "Штиль Входной Ток L3", "1.3.6.1.4.1.34498.2.5.2.4.6.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False, 3),
    ("alarm_present", "Штиль Флаг Наличия Аварий (Общий)", "1.3.6.1.4.1.34498.2.5.1.3.0", None, None, None, lambda v: "Есть авария" if int(float(v)) == 1 else "Норма", False, 1),
    ("board_link", "Штиль Флаг Связи Платы", "1.3.6.1.4.1.34498.2.5.1.2.0", None, None, None, lambda v: "Связь есть" if int(float(v)) == 1 else "НЕТ СВЯЗИ", False, 1),
    ("epo_flag", "Штиль Флаг Ручного Аварийного Отключения", "1.3.6.1.4.1.34498.2.5.1.9.0", None, None, None, lambda v: "Аварийный стоп!" if int(float(v)) == 1 else "Норма", False, 1),
    ("v_in_present", "Штиль Флаг Наличия Входного Напряжения", "1.3.6.1.4.1.34498.2.5.1.4.0", None, None, None, lambda v: "Нет напряжения" if int(float(v)) == 1 else "Есть напряжение", False, 1),
    ("normal_mode_flag", "Штиль Флаг Нормального Режима", "1.3.6.1.4.1.34498.2.5.1.7.0", None, None, None, lambda v: "Байпас/Батарея" if int(float(v)) == 1 else "Норма", False, 1),
    ("load_a", "Штиль Нагрузка Фаза А", "1.3.6.1.4.1.34498.2.5.2.6.10.0", "%", None, "measurement", phase_load, False, 1),
    ("load_b", "Штиль Нагрузка Фаза B", "1.3.6.1.4.1.34498.2.5.2.6.11.0", "%", None, "measurement", phase_load, False, 3),
    ("load_c", "Штиль Нагрузка Фаза C", "1.3.6.1.4.1.34498.2.5.2.6.12.0", "%", None, "measurement", phase_load, False, 3),
    ("i_out_active_a", "Штиль Выходной Активный Ток Фаза A", "1.3.6.1.4.1.34498.2.5.2.6.7.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("i_out_full_a", "Штиль Выходной Полный Ток Фаза A", "1.3.6.1.4.1.34498.2.5.2.6.4.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False, 1),
    ("nom_power", "Штиль Номинальная Полная Мощность", "1.3.6.1.4.1.34498.2.5.4.4.0", "W", "power", None, lambda v: int(float(v)), True, 1),
    ("max_current", "Штиль Максимальный Рабочий Ток", "1.3.6.1.4.1.34498.2.5.4.2.0", "A", "current", None, lambda v: round(float(v) / 10, 1), True, 1),
    ("device_type", "Штиль Тип Устройства", "1.3.6.1.4.1.34498.2.5.4.7.0", None, None, None, decode_type, True, 1),
    ("fw_stabilizer", "Штиль Версия ПО Стабилизатора", "1.3.6.1.4.1.34498.1.7.2.1.3.1", None, None, None, str, True, 1),
    ("fw_snmp", "Штиль Версия ПО SNMP-карты", "1.3.6.1.4.1.34498.1.3.0", None, None, None, str, True, 1),
    ("event_counter", "Штиль Счётчик Событий Журнала", "1.3.6.1.4.1.34498.80.1.1.0", None, None, None, lambda v: int(float(v)), False, 1),
]
def read_board_log(host, port, community, count=5):
    entries = []
    for idx in range(1, count + 1):
        oid_ref = snmp_get(host, port, community, f"1.3.6.1.4.1.34498.80.1.10.1.2.{idx}")
        if not oid_ref:
            break
        dir_val = snmp_get(host, port, community, f"1.3.6.1.4.1.34498.80.1.10.1.4.{idx}")
        hex_dt = snmp_get(host, port, community, f"1.3.6.1.4.1.34498.80.1.10.1.5.{idx}")
        dt_str = parse_snmp_hex_date(hex_dt) if hex_dt else "—"
        ev_name = decode_event_oid(oid_ref)
        status = "Возникло" if str(dir_val) == "2" else "Норма/Снято"
        entries.append(f"[{dt_str}] {ev_name} ({status})")
    return entries

def check_usb_ready(usb_dev):
    dev_exists = os.path.exists(usb_dev) or os.path.exists("/dev/ttyS10") or os.path.exists("/dev/ttyACM0")
    proc = subprocess.run(["ps", "aux"], capture_output=True, text=True)
    java_running = "shtyldevicemanager" in proc.stdout
    return dev_exists and java_running

def on_message(client, userdata, msg):
    if msg.topic == f"{BASE_TOPIC}/cmd/reset_usb" and msg.payload.decode() == "PRESS":
        print("Получена команда сброса USB из Home Assistant...", flush=True)
        subprocess.Popen(["/bin/bash", "-c", "DISPLAY=:1 /root/Desktop/Reset_Shtil"])

def main():
    opts = load_options()
    shtil_ip = opts.get("shtil_ip", "192.168.2.101")
    snmp_port = opts.get("snmp_port", 161)
    community = opts.get("snmp_community", "public")
    scan_interval = int(opts.get("scan_interval", 10))
    usb_dev = opts.get("usb_device", "/dev/ttyACM1")
    prefix = opts.get("discovery_prefix", "homeassistant").strip("/")
    ha_ip = get_ha_host(shtil_ip)
    state = load_state()

    raw_model = snmp_get(shtil_ip, snmp_port, community, "1.3.6.1.4.1.34498.1.2.0") or "ИнСтаб (SNMP + VNC)"
    fw_stab = snmp_get(shtil_ip, snmp_port, community, "1.3.6.1.4.1.34498.1.7.2.1.3.1")
    fw_card = snmp_get(shtil_ip, snmp_port, community, "1.3.6.1.4.1.34498.1.3.0")
    sw_ver = f"ПО {fw_stab} / SNMP {fw_card}" if (fw_stab or fw_card) else "1.2.0"

    raw_type = snmp_get(shtil_ip, snmp_port, community, "1.3.6.1.4.1.34498.2.5.4.7.0")
    is_single_phase = (str(raw_type) == "10") or ("1To1" in raw_model)

    device_info = {
        "identifiers": [NODE_ID],
        "name": "Штиль ИнСтаб",
        "manufacturer": "ГК Штиль",
        "model": raw_model,
        "sw_version": sw_ver,
        "configuration_url": f"http://{shtil_ip}",
    }

    mqtt_cfg = None
    for _ in range(15):
        try:
            mqtt_cfg = get_mqtt_config()
            break
        except Exception as e:
            print(f"Ожидание MQTT брокера: {e}", flush=True)
            time.sleep(3)

    if not mqtt_cfg:
        print("Не удалось получить настройки MQTT от Supervisor!", flush=True)
        return

    client = mqtt.Client()
    if mqtt_cfg.get("username"):
        client.username_pw_set(mqtt_cfg["username"], mqtt_cfg.get("password", ""))
    client.on_message = on_message
    client.connect(mqtt_cfg["host"], int(mqtt_cfg["port"]), 60)
    client.subscribe(f"{BASE_TOPIC}/cmd/reset_usb")
    client.loop_start()

    for key, name, _, unit, dev_class, state_class, _, _, req_phases in SENSORS:
        if is_single_phase and req_phases == 3:
            client.publish(f"{prefix}/sensor/{NODE_ID}/{key}/config", "", retain=True)
            continue
        payload = {
            "name": name,
            "unique_id": f"{NODE_ID}_{key}",
            "state_topic": f"{BASE_TOPIC}/sensor/{key}",
            "availability_topic": f"{BASE_TOPIC}/status",
            "device": device_info,
        }
        if unit:
            payload["unit_of_measurement"] = unit
        if dev_class:
            payload["device_class"] = dev_class
        if state_class:
            payload["state_class"] = state_class
        client.publish(f"{prefix}/sensor/{NODE_ID}/{key}/config", json.dumps(payload, ensure_ascii=False), retain=True)

    extra_sensors = [
        ("last_board_event", "Штиль Последнее Событие Платы", None, None, "mdi:history", True),
        ("last_alarm_mem", "Штиль Память Последней Аварии", None, None, "mdi:alert-circle-check", False),
        ("v_in_min_day", "Штиль Вход Мин за Сутки", "V", "voltage", "mdi:arrow-collapse-down", False),
        ("v_in_max_day", "Штиль Вход Макс за Сутки", "V", "voltage", "mdi:arrow-collapse-up", False),
        ("url_web", "Web-интерфейс Штиль", None, None, "mdi:web", False),
        ("url_vnc", "VNC-менеджер Штиль", None, None, "mdi:monitor-eye", False),
    ]
    for e_key, e_name, e_unit, e_dev, e_icon, has_attrs in extra_sensors:
        ep = {
            "name": e_name,
            "unique_id": f"{NODE_ID}_{e_key}",
            "state_topic": f"{BASE_TOPIC}/sensor/{e_key}",
            "entity_category": "diagnostic",
            "icon": e_icon,
            "device": device_info,
        }
        if e_unit:
            ep["unit_of_measurement"] = e_unit
        if e_dev:
            ep["device_class"] = e_dev
        if has_attrs:
            ep["json_attributes_topic"] = f"{BASE_TOPIC}/sensor/{e_key}_attr"
        client.publish(f"{prefix}/sensor/{NODE_ID}/{e_key}/config", json.dumps(ep, ensure_ascii=False), retain=True)

    client.publish(f"{BASE_TOPIC}/sensor/url_web", f"http://{shtil_ip}", retain=True)
    client.publish(f"{BASE_TOPIC}/sensor/url_vnc", f"http://{ha_ip}:8586", retain=True)
    client.publish(f"{BASE_TOPIC}/sensor/last_alarm_mem", f"{state['last_alarm']} ({state['last_alarm_time']})", retain=True)

    for b_key, b_name, b_dev in [
        ("connectivity", "Штиль: Доступность по сети", "connectivity"),
        ("usb_status", "Штиль: Связь по USB (VNC)", "connectivity"),
    ]:
        client.publish(
            f"{prefix}/binary_sensor/{NODE_ID}/{b_key}/config",
            json.dumps({
                "name": b_name,
                "unique_id": f"{NODE_ID}_{b_key}",
                "state_topic": f"{BASE_TOPIC}/binary_sensor/{b_key}",
                "device_class": b_dev,
                "device": device_info,
            }, ensure_ascii=False),
            retain=True,
        )

    client.publish(
        f"{prefix}/button/{NODE_ID}/reset_usb/config",
        json.dumps({
            "name": "Штиль: Сброс USB (Reset Shtil)",
            "unique_id": f"{NODE_ID}_reset_usb",
            "command_topic": f"{BASE_TOPIC}/cmd/reset_usb",
            "payload_press": "PRESS",
            "icon": "mdi:usb-flash-drive",
            "device": device_info,
        }, ensure_ascii=False),
        retain=True,
    )

    client.publish(f"{BASE_TOPIC}/status", "online", retain=True)
    print(f"SNMP-мост v1.2.0 запущен для {raw_model} ({shtil_ip}:{snmp_port}, префикс {prefix})", flush=True)

    last_static = 0
    last_log_cnt = None
    while True:
        now = time.time()
        today = datetime.now().strftime("%Y-%m-%d")
        if state.get("day") != today:
            state["day"] = today
            state["v_min"] = None
            state["v_max"] = None
            save_state(state)

        do_static = (now - last_static) >= 3600
        online = False
        day_voltages = []

        for key, _, oid, _, _, _, transform, is_static, req_phases in SENSORS:
            if (is_single_phase and req_phases == 3) or (is_static and not do_static):
                continue
            raw = snmp_get(shtil_ip, snmp_port, community, oid)
            if raw is not None:
                online = True
                try:
                    val = transform(raw)
                    client.publish(f"{BASE_TOPIC}/sensor/{key}", str(val), retain=True)
                    if key in ("v_in_l1", "v_in_l2", "v_in_l3") and isinstance(val, (int, float)) and val > 50:
                        day_voltages.append(val)
                    if key == "active_alarm" and val != "Нет аварий":
                        ts = datetime.now().strftime("%d.%m %H:%M:%S")
                        if state.get("last_alarm") != val:
                            state["last_alarm"] = val
                            state["last_alarm_time"] = ts
                            save_state(state)
                            client.publish(f"{BASE_TOPIC}/sensor/last_alarm_mem", f"{val} ({ts})", retain=True)
                    if key == "event_counter" and val != last_log_cnt:
                        last_log_cnt = val
                        logs = read_board_log(shtil_ip, snmp_port, community, count=5)
                        if logs:
                            client.publish(f"{BASE_TOPIC}/sensor/last_board_event", logs[0], retain=True)
                            client.publish(f"{BASE_TOPIC}/sensor/last_board_event_attr", json.dumps({"history": logs}, ensure_ascii=False), retain=True)
                except Exception as e:
                    print(f"Ошибка обработки {key} ({raw}): {e}", flush=True)

        if day_voltages:
            cur_min, cur_max = min(day_voltages), max(day_voltages)
            changed = False
            if state["v_min"] is None or cur_min < state["v_min"]:
                state["v_min"] = cur_min
                changed = True
            if state["v_max"] is None or cur_max > state["v_max"]:
                state["v_max"] = cur_max
                changed = True
            if changed:
                save_state(state)
            client.publish(f"{BASE_TOPIC}/sensor/v_in_min_day", str(state["v_min"]), retain=True)
            client.publish(f"{BASE_TOPIC}/sensor/v_in_max_day", str(state["v_max"]), retain=True)

        if do_static and online:
            last_static = now

        client.publish(f"{BASE_TOPIC}/binary_sensor/connectivity", "ON" if online else "OFF", retain=True)
        client.publish(f"{BASE_TOPIC}/binary_sensor/usb_status", "ON" if check_usb_ready(usb_dev) else "OFF", retain=True)
        time.sleep(scan_interval)

if __name__ == "__main__":
    main()

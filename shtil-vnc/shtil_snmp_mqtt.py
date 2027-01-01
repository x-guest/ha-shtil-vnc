#!/usr/bin/env python3
import json
import os
import subprocess
import time
import urllib.request
import paho.mqtt.client as mqtt

OPTIONS_FILE = "/data/options.json"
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
    }


def get_mqtt_config():
    req = urllib.request.Request(
        "http://supervisor/services/mqtt",
        headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["data"]


def get_ha_host(fallback_ip):
    try:
        req = urllib.request.Request(
            "http://supervisor/network/info",
            headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            for iface in data.get("data", {}).get("interfaces", []):
                if iface.get("primary"):
                    addrs = iface.get("ipv4", {}).get("address", [])
                    if addrs:
                        return addrs[0].split("/")[0]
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
    ("v_in_l1", "Штиль Вход Напряжение L1", "1.3.6.1.4.1.34498.2.5.2.4.1.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("v_in_l2", "Штиль Вход Напряжение L2", "1.3.6.1.4.1.34498.2.5.2.4.2.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("v_in_l3", "Штиль Вход Напряжение L3", "1.3.6.1.4.1.34498.2.5.2.4.3.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("f_in", "Штиль Вход Частота", "1.3.6.1.4.1.34498.2.5.2.4.7.0", "Hz", "frequency", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("v_out", "Штиль Выход Напряжение", "1.3.6.1.4.1.34498.2.5.2.6.1.0", "V", "voltage", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("f_out", "Штиль Выход Частота", "1.3.6.1.4.1.34498.2.5.2.6.13.0", "Hz", "frequency", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("load_total", "Штиль Общая Нагрузка", "1.3.6.1.4.1.34498.2.5.2.3.0", "%", None, "measurement", lambda v: round(int(float(v)) / 10, 1), False),
    ("temp_rad", "Штиль Температура радиатора", "1.3.6.1.4.1.34498.2.5.1.6.0", "°C", "temperature", "measurement", lambda v: int(float(v)), False),
    ("temp_ctrl", "Штиль Температура Контроллера", "1.3.6.1.4.1.34498.2.5.1.10.0", "°C", "temperature", "measurement", lambda v: int(float(v)), False),
    ("work_mode", "Штиль Режим Работы", "1.3.6.1.4.1.34498.2.5.2.1.0", None, None, None, decode_mode, False),
    ("active_alarm", "Штиль Код Активной Аварии", "1.3.6.1.4.1.34498.2.5.1.1.0", None, None, None, decode_alarms, False),
    ("general_status", "Штиль Общий Статус", "1.3.6.1.4.1.34498.2.5.1.1.0", None, None, None, lambda v: "Норма" if int(float(v)) == 0 else "Авария!", False),
    ("i_out", "Штиль Выходной Ток", "1.3.6.1.4.1.34498.2.5.2.6.4.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("overload_flag", "Штиль Флаг Перегрузки", "1.3.6.1.4.1.34498.2.5.1.8.0", None, None, None, lambda v: "Перегрузка!" if int(float(v)) == 1 else "Норма", False),
    ("i_in_l1", "Штиль Входной Ток L1", "1.3.6.1.4.1.34498.2.5.2.4.4.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("i_in_l2", "Штиль Входной Ток L2", "1.3.6.1.4.1.34498.2.5.2.4.5.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("i_in_l3", "Штиль Входной Ток L3", "1.3.6.1.4.1.34498.2.5.2.4.6.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("alarm_present", "Штиль Флаг Наличия Аварий (Общий)", "1.3.6.1.4.1.34498.2.5.1.3.0", None, None, None, lambda v: "Есть авария" if int(float(v)) == 1 else "Норма", False),
    ("board_link", "Штиль Флаг Связи Платы", "1.3.6.1.4.1.34498.2.5.1.2.0", None, None, None, lambda v: "Связь есть" if int(float(v)) == 1 else "НЕТ СВЯЗИ", False),
    ("epo_flag", "Штиль Флаг Ручного Аварийного Отключения", "1.3.6.1.4.1.34498.2.5.1.9.0", None, None, None, lambda v: "Аварийный стоп!" if int(float(v)) == 1 else "Норма", False),
    ("v_in_present", "Штиль Флаг Наличия Входного Напряжения", "1.3.6.1.4.1.34498.2.5.1.4.0", None, None, None, lambda v: "Нет напряжения" if int(float(v)) == 1 else "Есть напряжение", False),
    ("normal_mode_flag", "Штиль Флаг Нормального Режима", "1.3.6.1.4.1.34498.2.5.1.7.0", None, None, None, lambda v: "Байпас/Батарея" if int(float(v)) == 1 else "Норма", False),
    ("load_a", "Штиль Нагрузка Фаза А", "1.3.6.1.4.1.34498.2.5.2.6.10.0", "%", None, "measurement", phase_load, False),
    ("load_b", "Штиль Нагрузка Фаза B", "1.3.6.1.4.1.34498.2.5.2.6.11.0", "%", None, "measurement", phase_load, False),
    ("load_c", "Штиль Нагрузка Фаза C", "1.3.6.1.4.1.34498.2.5.2.6.12.0", "%", None, "measurement", phase_load, False),
    ("i_out_active_a", "Штиль Выходной Активный Ток Фаза A", "1.3.6.1.4.1.34498.2.5.2.6.7.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("i_out_full_a", "Штиль Выходной Полный Ток Фаза A", "1.3.6.1.4.1.34498.2.5.2.6.4.0", "A", "current", "measurement", lambda v: round(float(v) / 10, 1), False),
    ("nom_power", "Штиль Номинальная Полная Мощность", "1.3.6.1.4.1.34498.2.5.4.4.0", "W", "power", None, lambda v: int(float(v)), True),
    ("max_current", "Штиль Максимальный Рабочий Ток", "1.3.6.1.4.1.34498.2.5.4.2.0", "A", "current", None, lambda v: round(float(v) / 10, 1), True),
    ("device_type", "Штиль Тип Устройства", "1.3.6.1.4.1.34498.2.5.4.7.0", None, None, None, decode_type, True),
]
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
    prefix = opts.get("discovery_prefix", "homeassistant").strip("/")
    ha_ip = get_ha_host(shtil_ip)

    device_info = {
        "identifiers": [NODE_ID],
        "name": "Штиль ИнСтаб",
        "manufacturer": "ГК Штиль",
        "model": "ИнСтаб (SNMP + VNC)",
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

    for key, name, _, unit, dev_class, state_class, _, _ in SENSORS:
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
        client.publish(
            f"{prefix}/sensor/{NODE_ID}/{key}/config",
            json.dumps(payload, ensure_ascii=False),
            retain=True,
        )

    client.publish(
        f"{prefix}/binary_sensor/{NODE_ID}/connectivity/config",
        json.dumps({
            "name": "Штиль: Доступность по сети",
            "unique_id": f"{NODE_ID}_connectivity",
            "state_topic": f"{BASE_TOPIC}/binary_sensor/connectivity",
            "device_class": "connectivity",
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

    for link_key, link_name, link_url, icon in [
        ("url_web", "Web-интерфейс Штиль", f"http://{shtil_ip}", "mdi:web"),
        ("url_vnc", "VNC-менеджер Штиль", f"http://{ha_ip}:8586", "mdi:monitor-eye"),
    ]:
        client.publish(
            f"{prefix}/sensor/{NODE_ID}/{link_key}/config",
            json.dumps({
                "name": link_name,
                "unique_id": f"{NODE_ID}_{link_key}",
                "state_topic": f"{BASE_TOPIC}/sensor/{link_key}",
                "entity_category": "diagnostic",
                "icon": icon,
                "device": device_info,
            }, ensure_ascii=False),
            retain=True,
        )
        client.publish(f"{BASE_TOPIC}/sensor/{link_key}", link_url, retain=True)

    client.publish(f"{BASE_TOPIC}/status", "online", retain=True)
    print(f"SNMP-мост запущен для {shtil_ip}:{snmp_port} (интервал {scan_interval}с, префикс {prefix})", flush=True)

    last_static = 0
    while True:
        now = time.time()
        do_static = (now - last_static) >= 3600
        online = False

        for key, _, oid, _, _, _, transform, is_static in SENSORS:
            if is_static and not do_static:
                continue
            raw = snmp_get(shtil_ip, snmp_port, community, oid)
            if raw is not None:
                online = True
                try:
                    val = transform(raw)
                    client.publish(f"{BASE_TOPIC}/sensor/{key}", str(val), retain=True)
                except Exception as e:
                    print(f"Ошибка обработки {key} ({raw}): {e}", flush=True)

        if do_static and online:
            last_static = now

        client.publish(f"{BASE_TOPIC}/binary_sensor/connectivity", "ON" if online else "OFF", retain=True)
        time.sleep(scan_interval)

if __name__ == "__main__":
    main()

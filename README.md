# X-GUEST Home Assistant Add-ons

Авторский репозиторий приложений (add-ons) для Home Assistant.

[![Add Integration](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fx-guest%2Fha-addons)

## Доступные приложения

### 1. Shtyl VNC & SNMP Bridge (`shtyl-vnc`)
Полноценный мониторинг и управление стабилизаторами напряжения **ГК «Штиль» серии ИнСтаб** (1-фазных, 3-фазных и «3 в 1») с картой мониторинга IC-SNMP/WEB:
- Автоматическое создание единого устройства **«Штиль ИнСтаб»** в Home Assistant через MQTT Discovery.
- Мониторинг напряжений, токов, частот, нагрузки, температур, режимов работы и битовой маски аварий.
- Расшифровка журнала событий из памяти платы, память последней аварии и суточные пики напряжений.
- Встроенный рабочий стол noVNC с фирменной утилитой «Менеджер устройств Штиль» для настройки по USB и кнопкой сброса USB из Home Assistant.

### 2. Shtyl WEB Manager (`shtyl-web`)
Прямой веб-интерфейс платы управления стабилизатора **ГК «Штиль» серии ИнСтаб** внутри боковой панели Home Assistant (Ingress) с автоматической Digest-авторизацией.

---

## Установка репозитория
1. Нажмите кнопку **«Открыть в Home Assistant»** выше или добавьте репозиторий вручную в **Настройки → Приложения → Магазин приложений → Троеточие → Репозитории**:
   ```text
   https://github.com/x-guest/ha-addons
   ```
2. Установите нужные приложения из раздела **X-GUEST Home Assistant Add-ons**.

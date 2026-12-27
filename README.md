# RTLAMR WebSocket Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/alex-savin/hassio-integration-rtlamr.svg)](https://github.com/alex-savin/hassio-integration-rtlamr/releases)
[![License](https://img.shields.io/github/license/alex-savin/hassio-integration-rtlamr.svg)](LICENSE)

Home Assistant custom integration for receiving utility meter readings (gas, water, electric) from the RTLAMR WebSocket add-on, from ESPHome boards, or from both, via local push.

## Prerequisites

This integration needs something that receives the meters:

- the **[RTLAMR WebSocket Add-on](https://github.com/alex-savin/hassio-apps/tree/main/rtlamr-ws)**, installed and running, or
- an [ESPHome board](#esphome-boards) that reads a meter by itself, or
- both. They share one sensor for each meter.

The add-on uses an RTL-SDR dongle to receive wireless meter transmissions, decodes them using rtlamr, and exposes the readings via a local WebSocket. This integration then connects to that WebSocket to create Home Assistant sensor entities.

### Add-on Installation

1. Add the add-on repository to Home Assistant:
   - Go to **Settings → Add-ons → Add-on Store**
   - Click the three dots (⋮) in the top right → **Repositories**
   - Add: `https://github.com/alex-savin/hassio-apps`
2. Find and install **RTLAMR WebSocket**
3. Configure the add-on with your meter IDs
4. Start the add-on
5. Note the WebSocket URL (typically `ws://homeassistant.local:8080/ws` or `ws://localhost:8080/ws`)

For detailed add-on configuration, see the [add-on documentation](https://github.com/alex-savin/hassio-apps/tree/main/rtlamr-ws).

## Installation

### HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=alex-savin&repository=hassio-integration-rtlamr&category=integration)

1. Open HACS in Home Assistant
2. Click "Integrations"
3. Click the three dots in the top right corner
4. Select "Custom repositories"
5. Add this repository URL: `https://github.com/alex-savin/hassio-integration-rtlamr`
6. Select "Integration" as the category
7. Click "Add"
8. Search for "RTLAMR WebSocket" and install it
9. Restart Home Assistant

### Manual Installation

Copy the `custom_components/rtlamr_ws` folder to your Home Assistant `config/custom_components/` directory.

```
config/
└── custom_components/
    └── rtlamr_ws/
        ├── __init__.py
        ├── brand/
        ├── config_flow.py
        ├── const.py
        ├── health.py
        ├── manifest.json
        ├── meter.py
        ├── sensor.py
        ├── strings.json
        └── translations/
            ├── de.json
            ├── en.json
            ├── es.json
            └── fr.json
```

## Configuration

1. Restart Home Assistant
2. Go to **Settings → Devices & Services → Add Integration**
3. Search for **RTLAMR WebSocket**
4. Enter the WebSocket URL (default: `ws://homeassistant.local:8080/ws`). Leave it empty if you only use ESPHome boards.

## Features

- Automatic sensor discovery for configured meters
- Known meters and their last readings are back right after a restart
- Readings from ESPHome boards, alone or as a second receiver next to the add-on
- Sensors become unavailable while no receiver is active, or `expire_after` seconds after the last reading
- Full support for `device_class`, `state_class`, `unit_of_measurement`, `icon`, `expire_after` and `force_update` (the last two need a version of the add-on after 1.1.1)
- Multi-language support (English, Spanish, French, German)
- Local push updates (no cloud dependency)

## Entities

Sensors are automatically created for each meter detected:

| Entity | Description |
|--------|-------------|
| `sensor.<name>_meter_<id>` | Current meter reading value |

`<name>` is the name of the meter in the add-on's options. Each sensor includes attributes such as meter type, last update timestamp, and unit of measurement.

A meter that you removed from the add-on's options can be deleted on its device page.

## ESPHome boards

An ESPHome device can send the readings of a meter as `esphome.meter_reading` events. It needs no entry in this integration: add the device to Home Assistant's ESPHome integration, and the sensor appears with the first event.

```yaml
- homeassistant.event:
    event: esphome.meter_reading
    data:
      receiver: water-meter
      meter_id: "12345678"
      reading: !lambda return "99029.5";
      unit_of_measurement: gal
      device_class: water
      meter_name: water
      protocol: r900
```

| Field | |
|-------|---|
| `meter_id`, `reading` | Required. The reading is text with a decimal point, in the unit below |
| `unit_of_measurement`, `device_class`, `meter_name`, `protocol` | Describe the meter. The state class is always `total_increasing` |
| `receiver` | Name of the board, shown as an attribute of the sensor |
| `Leak`, `LeakNow`, `BackFlow` (`r900`), `TamperPhy`, `TamperEnc` (`scm`) | Optional flags, shown as attributes |

If the add-on reads the same meter:

- The sensor stays the same and shows the newest reading. The `receiver` attribute is there when it came from a board.
- Name, icon and the other options come from the add-on.
- The board must use the unit from the add-on's options. Otherwise its readings are ignored, with a warning in the log.
- The sensor stays available while one of the two is active. A board counts as active for two hours after its last reading, because some meters are only heard every 25 minutes.

Home Assistant stores events, so a board should send an unchanged reading only every few minutes.

## Automation Examples

### Notify on high water usage

```yaml
alias: High water usage alert
trigger:
  - platform: numeric_state
    entity_id: sensor.water_meter_12345678
    above: 100
    for: "01:00:00"
action:
  - service: notify.mobile_app_your_phone
    data:
      title: "High Water Usage"
      message: "Water meter reading is unusually high: {{ states('sensor.water_meter_12345678') }}"
```

### Log daily gas consumption

```yaml
alias: Daily gas reading log
trigger:
  - platform: time
    at: "23:59:00"
action:
  - service: logbook.log
    data:
      name: "Gas Meter"
      message: "Daily reading: {{ states('sensor.gas_meter_87654321') }} cubic feet"
```

## Troubleshooting

- **Sensors not appearing**: Ensure the RTLAMR WebSocket add-on is running and the WebSocket URL is correct.
- **Connection errors**: Check that the add-on is reachable from Home Assistant (try `ws://localhost:8080/ws` if running on the same host).
- **Sensors unavailable**: The add-on is not reachable and no ESPHome board has sent a reading for two hours, or the meter was not heard for `expire_after` seconds.
- **No readings**: Verify your RTL-SDR dongle is connected and the add-on logs show meter detections.

## Development

```bash
pip install pytest-homeassistant-custom-component
pip install -r requirements_test.txt mypy ruff
pytest
```

See [lint.yml](.github/workflows/lint.yml) for the pinned installation that CI uses.

## Contributing

Contributions are welcome! Please open an issue or submit a pull request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

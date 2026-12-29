# PowerChute for Home Assistant

Sensors for UPS devices managed by **PowerChute Serial Shutdown** (APC / Schneider Electric), plus an optional
automatic configuration of the shutdown settings. The integration logs in to the local PowerChute web UI the same
way the browser does and reads its pages.

> German version: [README.de.md](README.de.md)

## Use cases

- See the battery charge and runtime of the UPS in Home Assistant.
- Get a notification when the UPS switches to battery power or the battery runs low.
- Keep track of the battery installation date and the result of the last self-test.
- Download diagnostics for a support request, with passwords and the serial number removed.

## Sensors

Names follow the Home Assistant NUT integration where a value has an equivalent there. Entity IDs are built from the device name and the English sensor name, for example `sensor.powerchute_back_ups_xs_700u_battery_charge`.

Only the values for shutdown decisions and the battery test are enabled by default. All other sensors are disabled. Values marked "(device)" are in the diagnostic category, because Home Assistant does not allow sensors in the configuration category.

| Sensor | Unit | Category | Default |
|---|---|---|---|
| UPS status (text) | | – | enabled |
| Input voltage | V | – | enabled |
| Output load | % | – | enabled |
| Battery charge | % | – | enabled |
| Remaining battery runtime | s | – | enabled |
| Battery condition | text | – | enabled |
| Battery voltage | V | – | disabled |
| Last battery self test date | | – | enabled |
| Remaining runtime after last self test | s | – | enabled |
| Calculated runtime limit (target) | s | – | enabled |
| Runtime limit (device) | s | Diagnostic | enabled |
| OS shutdown time (device) | s | Diagnostic | enabled |
| Time on battery before shutdown (device) | s | Diagnostic | enabled |
| Last battery self test result (device) | | Diagnostic | enabled |
| Last command file test / result | timestamp / text | Diagnostic | enabled |
| Measured OS shutdown time | s | Diagnostic | enabled |
| Manufacture date | | Diagnostic | disabled |
| Battery installed on | | Diagnostic | disabled |
| Overload threshold (device) | % | Diagnostic | disabled |
| High transfer voltage (device) | V | Diagnostic | disabled |
| Low transfer voltage (device) | V | Diagnostic | disabled |
| Input power sensitivity (device) | | Diagnostic | disabled |
| Beeper (device) | | Diagnostic | disabled |

Terms:

- **Battery condition**: the battery state as the device reports it. Without an installed battery the sensor shows unavailable.
- **Calculated runtime limit (target)**: not a measured value and not a setting you can change directly. The integration calculates it from the options and the PowerChute values. With automatic apply enabled, differing values are written to the device.
- **Runtime limit (device)**: the value PowerChute actually has set. Compare it with the calculated runtime limit (target).

The integration writes only the shutdown settings: optionally on each poll when automatic apply is enabled (off by default), and on the service call `apply_recommended_shutdown_settings`. Admin services also cover the command file test, battery self test, and OS shutdown measurement. See [Automatic shutdown settings](#automatic-shutdown-settings).

## Actions

All actions take the config entry (`entry_id`). Call them under **Developer tools → Actions** or from automations. Except where noted, only administrators can call these services. Matching buttons on the device are available to anyone who may control the PowerChute entities.

| Action | Effect |
|---|---|
| `powerchute.apply_recommended_shutdown_settings` | Writes the calculated shutdown settings (run limit mode, runtime limit, OS shutdown time, command file, UPS switch-off). Refuses when the OS shutdown time would be a guess. |
| `powerchute.start_os_shutdown_measurement` | On Home Assistant OS, starts a guided measurement from timestamped previous-boot host logs. Without Supervisor, set a ping target; the ping runs until the target is unreachable. Button: **Start OS shutdown measurement**. |
| `powerchute.run_command_file_test` | Runs the command file selected on the PowerChute page once. The file can shut the host down. Button: **Run command file test**. |
| `powerchute.run_battery_selftest` | Runs the UPS battery self-test now. Button: **Run battery self test**. Scheduled runs are opt-in (see [Battery self test](#battery-self-test)). |
| `powerchute.report_tested_device` | Creates a notification with a prefilled GitHub issue form for the supported-devices list. Nothing is uploaded automatically. Button: **Report tested device**. |

## Battery self test

Scheduled battery self tests are **off by default**. Enable **Run scheduled battery self tests** in the options (or the matching switch) to run the UPS self test (PowerChute diagnostics page) once per interval. The option **Battery self test interval (days)** accepts 1 to 365 days (default 30) and only applies when scheduled tests are enabled.

- The first interval starts at the setup, so no test runs right after the installation.
- The test runs only while mains power is present (input voltage above 0). Otherwise it is postponed to a later poll.
- A test counts as done only when PowerChute shows a new self test date. Otherwise the test is retried after one hour, and the problem is logged once.
- After a confirmed test, the remaining runtime that PowerChute shows is stored. The sensors **Last battery self test date**, **Remaining runtime after last self test**, and **Last battery self test result (device)** show the outcome. They survive a restart. A failed device status raises an error in the UI after the button/service finishes.
- Service `run_battery_selftest` (admin only) runs the test now. The button **Run battery self test** does the same.
- During the test the UPS switches to battery power for a short time.
- Open point: the self test checks the battery. The runtime shown afterwards is PowerChute's own estimate, not a full discharge measurement. Check on your device whether this value is useful for you.

## Automatic shutdown settings

The integration calculates the runtime limit from the application delay that PowerChute reports, the time for the operating system to shut down, and a safety margin (options). The limit must be between 120 and 480 seconds, the range of the PowerChute field. Outside that range the sensor shows no value.

- **OS shutdown time**: by default the value that is set on the PowerChute page is used (option **From the device**). You can choose **From measurement**, or a fixed value from 60, 120, 180 or 240 seconds. If the device value cannot be read or is not one of these choices, sensors may still show a calculated estimate, but nothing is written until a usable device value, a measurement, or a fixed option exists.
- **Calculated runtime limit (target)** (sensor): application delay + OS shutdown time (rounded up to the next PowerChute choice) + safety margin.
- **Automatic writing**: off by default. Enable **Write calculated shutdown settings automatically** in the options if you want the integration to write when the device differs. Then every poll can apply changes, and changes made on the PowerChute page are overwritten by the next automatic write. The values are checked after each write.
- **Failed writes**: with automatic writing enabled, the integration retries at the first poll after the wait (at least 30 seconds, then doubling up to 10 minutes). Every retry is calculated again from the values that are current at that time. A limit outside 120 to 480 seconds is never written.
- **Measurement of the OS shutdown time**: on Home Assistant OS the previous boot’s host logs are parsed via the Supervisor when possible. On other setups use **Start OS shutdown measurement** (guided run after reboot, or optional ping of an external target until unreachable — a lower bound only). The diagnostic sensor **Measured OS shutdown time** shows the stored value. Choose **From measurement** in the OS shutdown time option to use it for recommendations and automatic writing.
- Service `start_os_shutdown_measurement` (admin only): starts a guided measurement on Home Assistant OS, or pings the configured target until unreachable. Without Supervisor a ping target is required. The button **Start OS shutdown measurement** does the same for users who may control the entities.
- Service `apply_recommended_shutdown_settings`: writes the run limit mode, the runtime limit, the OS shutdown time, the command file and the UPS switch-off option right away, without enabling automatic writing. It refuses to write when the OS shutdown time would be a guess. It reads the device first, reads the page again after the write and checks the stored values. Only administrators can call it.
- Service `run_command_file_test` (admin only): runs the command file that is selected on the PowerChute page, once. A host shutdown in that file really shuts the host down. The button **Run command file test** does the same. The sensors **Last command file test** and **Last command file test result** show the last successful run. Every user who may control the entities can press that button, so only grant control of the PowerChute entities to users you trust with a host shutdown.
- Options (open the entry and choose **Configure**): automatic writing (default off), safety margin (default 180 s, 60 to 240 s), OS shutdown time (default: from the device; or **From measurement**; or a fixed value 60, 120, 180 or 240 s), switch off the UPS after the OS shutdown (default on), command file (default `host-shutdown.cmd`), optional ping target for OS shutdown measurement, battery self test interval (default 30 days, 1 to 365).
- The switches **Write calculated shutdown settings automatically**, **Switch off the UPS after the OS shutdown** and **Run scheduled battery self tests**, the number entities **Safety margin** and **Battery self test interval**, and the select **Assumed OS shutdown time (setting)** are also configuration entities. **Command file** and **Ping target for OS shutdown measurement** are options-flow only (admin). A change of an option entity reloads the integration and calculates the settings again.

## Data update

The integration reads the PowerChute pages every 60 seconds. Its own login session stays active
because of these requests. If PowerChute ends the session, the integration logs in again
automatically. If PowerChute cannot be reached, the sensors show as unavailable until the next
successful update.

## Setup

1. Open **Settings → Devices & services → Add integration** and choose **PowerChute**.
2. Enter the host (hostname, IP, or PowerChute URL — scheme/path are stripped), the port (`6547`), and a PowerChute user account.
3. Leave **Verify the HTTPS certificate** enabled only if PowerChute has a trusted certificate.
   PowerChute uses a self-signed certificate by default, so the option usually has to be disabled.

If the login fails later (for example after a password change), Home Assistant asks for the new password.
To change the port, the account, or the certificate setting later, open the entry and choose
**Reconfigure**. The host cannot be changed there; for another host, set up a new entry. You do not
need to remove and add the integration again.

## Automation example

Notify when the battery charge falls below 50 %:

```yaml
automation:
  - alias: "UPS battery low"
    triggers:
      - trigger: numeric_state
        # Example for the device "PowerChute Back-UPS XS 700U". Check the entity ID of your UPS
        # under Settings → Devices & services → Entities.
        entity_id: sensor.powerchute_back_ups_xs_700u_battery_charge
        below: 50
    actions:
      - action: notify.mobile_app_phone
        data:
          message: "UPS battery below 50 %"
```

Replace `notify.mobile_app_phone` with your own notification service.

## Supported devices

<!-- supported-devices:start -->
UPS devices managed by **PowerChute Serial Shutdown** (known agent versions: 1.6.x).

| Manufacturer | Model | Agent version | UPS firmware | Hardware | Result | Notes |
|---|---|---|---|---|---|---|
| APC | Back-UPS XS 700U | 1.6.x | — | — | works | — |

Please report other working models with the **Tested device** issue template. New reports are merged into this list automatically.
<!-- supported-devices:end -->


## Requirements

- Home Assistant 2026.12.0 or newer
- PowerChute Serial Shutdown reachable from Home Assistant (default port `6547`)
- A PowerChute user account

## Installation

1. In HACS, search for **PowerChute** and install it from the default catalog.
2. Restart Home Assistant.
3. Add the integration under **Settings → Devices & services** as described in [Setup](#setup).

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=powerchute)

If the integration is not listed yet (or you prefer a pin to this repo), add this repository as a custom repository in HACS (category: Integration), then install **PowerChute** and restart.

## Diagnostics

Download the diagnostics from the integration page. The file contains the settings of the entry and
the last values read from PowerChute. The host, the user name, the password, and the serial number
are removed from the file before it is shown.

## Troubleshooting

| Problem | What to check |
|---|---|
| Cannot connect | The host and port are correct, PowerChute is running, and the firewall allows port 6547. |
| Login failed | The user name and password are correct. Log in to the PowerChute web UI with the same account. |
| Certificate error | Disable **Verify the HTTPS certificate** in Reconfigure, unless PowerChute has a trusted certificate. |
| Sensors unavailable | Home Assistant logs a message when the connection is lost. Check that PowerChute is reachable. |
| A value is missing | The UPS does not report that value to PowerChute. |
| Values stop after a PowerChute update | The web UI page layout may have changed. Open an issue with the diagnostics file. |

## Removal

1. Open **Settings → Devices & services → PowerChute**, choose the entry, and select **Delete**.
2. Optional: uninstall the integration in HACS and restart Home Assistant.

Deleting the entry removes its device and its sensors. The stored password is removed with it.

## Security notes

- The integration stores the password in the Home Assistant config entry. Passwords are never logged.
- Use a dedicated PowerChute account with a strong password.
- Disabling certificate verification removes protection against man-in-the-middle attacks. Only do this
  inside your own network.

## Limitations

- Writes the shutdown settings on the UPS: when automatic apply is enabled and the device differs from the calculated values, and on the service call `apply_recommended_shutdown_settings`. It writes its own options when you change the entities or the options. Besides that it starts the battery self test (diagnostics page), the command file test, and OS shutdown measurement (guided/ping), through the services and the buttons. No other control commands.
- The status texts (for example "Unbekannt, Überlastet") follow the language of the PowerChute web UI.
- The integration reads the HTML pages of the web UI. A PowerChute update may change the page layout.
- Device information is matched by the German and English labels of the web UI. Other languages are not
  matched.
- Not readable via PowerChute (Back-UPS XS 700U): battery thresholds (10 %/50 %), battery type, battery nominal voltage, mains nominal voltage, nominal power, alarm text, timers, and USB IDs. PowerChute only shows values the UPS reports. SNMP is not available for Back-UPS. These values are only reachable via USB HID.
- No automatic discovery: add the integration by its host address.

## Buy me a coffee

Like this integration? Feel free to buy me a coffee! ☕ Your support helps me continue working on cool features.

[![Buy Me A Coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=rosch100&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/rosch100)

## License

Apache License 2.0, see [LICENSE](LICENSE).

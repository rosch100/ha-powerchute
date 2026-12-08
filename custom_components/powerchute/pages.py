"""Read the values of the PowerChute web UI pages (read-only, no form submission).

Each page is parsed by element id, form field name or label text. Ids and field names
are the same in every UI language; device information on `/helpabout` has no ids and
is matched by its label text (German or English).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Final

# Page paths of the web UI (read-only views).
HELPABOUT_PATH: Final = "helpabout"
BATTERYMANAGEMENT_PATH: Final = "batterymanagement"
UPSPOWERSETTINGS_PATH: Final = "upspowersettings"
SHUTDOWNSETTINGS_PATH: Final = "shutdownsettings"
DIAGNOSTICS_PATH: Final = "diagnostics"

# Label text on /helpabout (German and English UI) -> result key.
HELPABOUT_LABELS: Final[dict[str, str]] = {
    "USV-Modell": "ups_model",
    "UPS Model": "ups_model",
    "Firmwareversion": "firmware",
    "Firmware Revision": "firmware",
    "Herstellungsdatum": "manufacture_date",
    "Manufacture Date": "manufacture_date",
    "Seriennummer": "serial",
    "Serial Number": "serial",
    "Agent-Version für PowerChute Serial Shutdown": "agent_version",
    "PowerChute Serial Shutdown Agent Version": "agent_version",
}


@dataclass
class PageValues:
    """Values of one page: element id / field name -> text, and label -> value."""

    fields: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)


# Input types whose value is not a text field (checkboxes, radios, buttons).
_NON_TEXT_INPUTS: Final = ("checkbox", "radio", "submit")


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.result = PageValues()
        self._div_id: str | None = None
        self._div_text: list[str] = []
        self._div_plain = False
        self._label_text: list[str] | None = None
        self._pending_label: str | None = None
        self._select_name: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "label":
            self._label_text = []
        elif tag == "div":
            element_id = values.get("id")
            if element_id:
                self._div_id = element_id
                self._div_text = []
            elif self._pending_label is not None:
                self._div_plain = True
                self._div_text = []
        elif tag == "input":
            name = values.get("name")
            value = values.get("value")
            if (
                name
                and value is not None
                and values.get("type") not in _NON_TEXT_INPUTS
            ):
                self.result.fields[name] = value
        elif tag == "select":
            self._select_name = values.get("name")
        elif tag == "option" and self._select_name and "selected" in values:
            value = values.get("value")
            if value is not None:
                self.result.fields[self._select_name] = value

    def handle_endtag(self, tag: str) -> None:
        if tag == "label" and self._label_text is not None:
            self._pending_label = "".join(self._label_text).strip()
            self._label_text = None
        elif tag == "div":
            if self._div_id is not None:
                self.result.fields[self._div_id] = "".join(self._div_text).strip()
                self._div_id = None
            elif self._div_plain and self._pending_label is not None:
                self.result.labels[self._pending_label] = "".join(
                    self._div_text
                ).strip()
                self._pending_label = None
                self._div_plain = False
        elif tag == "select":
            self._select_name = None

    def handle_data(self, data: str) -> None:
        if self._label_text is not None:
            self._label_text.append(data)
        if self._div_id is not None or self._div_plain:
            self._div_text.append(data)


def parse_page(html: str) -> PageValues:
    """Parse one web UI page into its field values and label values."""
    parser = _PageParser()
    parser.feed(html)
    parser.close()
    return parser.result


def helpabout_values(page: PageValues) -> dict[str, str]:
    """Device information from /helpabout, matched by German or English label text."""
    result: dict[str, str] = {}
    for label, key in HELPABOUT_LABELS.items():
        if label in page.labels:
            result[key] = page.labels[label]
    return result


def battery_install_date(page: PageValues) -> str | None:
    """Battery installation date as YYYY-MM, from the month and year fields."""
    month = page.fields.get("new_value_BatteryInstallationMonth")
    year = page.fields.get("new_value_BatteryInstallationYear")
    if not (month and year):
        return None
    return f"{int(year):04d}-{int(month):02d}"


def batterymanagement_values(page: PageValues) -> dict[str, str]:
    result: dict[str, str] = {}
    if "value_BatteryStatus" in page.fields:
        result["battery_status"] = page.fields["value_BatteryStatus"]
    install = battery_install_date(page)
    if install is not None:
        result["battery_install_date"] = install
    return result


# Field name on the settings page -> result key.
UPSPOWERSETTINGS_FIELDS: Final[dict[str, str]] = {
    "new_value_HighTransferVoltage": "high_transfer_voltage",
    "new_value_LowTransferVoltage": "low_transfer_voltage",
    "new_value_SupportedSensitivitySettings": "sensitivity",
    "new_value_UpsOutputLoadThreshold": "output_load_threshold",
    "new_value_AudibleAlarm": "audible_alarm",
}

SHUTDOWNSETTINGS_FIELDS: Final[dict[str, str]] = {
    "value_LowRuntimeThreshold": "low_runtime_threshold",
    "value_TimeOnBatteryThreshold": "time_on_battery_threshold",
    "turnOffCountdownSetting": "os_shutdown_countdown",
    "osShutdownDelay": "os_shutdown_delay",
    "shutdowntype_select": "shutdown_type",
    # Hidden field with the current mode; the automatic settings need "run_limit".
    "shutdown_setting_name": "shutdown_mode",
}


def fields_from(page: PageValues, mapping: dict[str, str]) -> dict[str, str]:
    """Return the mapped values that exist on the page."""
    return {
        key: page.fields[name] for name, key in mapping.items() if name in page.fields
    }


def diagnostics_values(page: PageValues) -> dict[str, str]:
    result: dict[str, str] = {}
    if "LastReplaceBatteryTestStatus" in page.fields:
        result["last_test_status"] = page.fields["LastReplaceBatteryTestStatus"]
    if "SelfTestDate" in page.fields:
        result["selftest_date"] = page.fields["SelfTestDate"]
    return result

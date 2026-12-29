#!/usr/bin/env python3
"""Maintain docs/supported-devices.json and README Supported-devices sections."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEVICES_PATH = ROOT / "docs" / "supported-devices.json"
MARKER_START = "<!-- supported-devices:start -->"
MARKER_END = "<!-- supported-devices:end -->"
RESULT_VALUES = frozenset({"works", "works-with-limitations"})

README_FILES = (
    (ROOT / "README.md", "en"),
    (ROOT / "README.de.md", "de"),
)


def load_devices() -> dict[str, Any]:
    """Load the supported-devices SSOT."""
    return json.loads(DEVICES_PATH.read_text(encoding="utf-8"))


def save_devices(data: dict[str, Any]) -> None:
    """Write the supported-devices SSOT with a trailing newline."""
    DEVICES_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _cell(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    return text if text else "—"


def _result_label(result: str, lang: str) -> str:
    if result == "works":
        return "works" if lang == "en" else "funktioniert"
    if result == "works-with-limitations":
        return (
            "works with limitations"
            if lang == "en"
            else "funktioniert mit Einschränkungen"
        )
    return result


def render_section(data: dict[str, Any], lang: str) -> str:
    """Render the markdown block between the README markers."""
    software = data["software"]
    devices = data["devices"]
    name = software["name"]
    versions = ", ".join(software.get("versions") or [])

    if lang == "de":
        lines = [
            f"USV-Geräte, die über **{name}** verwaltet werden"
            + (f" (bekannte Agent-Versionen: {versions})." if versions else "."),
            "",
            "| Hersteller | Modell | Agent-Version | USV-Firmware | Hardware | Ergebnis | Hinweise |",
            "|---|---|---|---|---|---|---|",
        ]
    else:
        lines = [
            f"UPS devices managed by **{name}**"
            + (f" (known agent versions: {versions})." if versions else "."),
            "",
            "| Manufacturer | Model | Agent version | UPS firmware | Hardware | Result | Notes |",
            "|---|---|---|---|---|---|---|",
        ]

    for device in devices:
        lines.append(
            "| {manufacturer} | {model} | {software_version} | {firmware} | "
            "{hw_version} | {result} | {notes} |".format(
                manufacturer=_cell(device.get("manufacturer")),
                model=_cell(device.get("model")),
                software_version=_cell(device.get("software_version")),
                firmware=_cell(device.get("firmware")),
                hw_version=_cell(device.get("hw_version")),
                result=_result_label(str(device.get("result") or "works"), lang),
                notes=_cell(device.get("notes")),
            )
        )

    lines.extend(["", _invite(lang)])
    return "\n".join(lines)


def _invite(lang: str) -> str:
    if lang == "de":
        return (
            "Weitere funktionierende Modelle bitte über das Issue-Formular "
            "**Tested device** melden. Neue Meldungen werden automatisch in "
            "diese Liste übernommen."
        )
    return (
        "Please report other working models with the **Tested device** issue "
        "template. New reports are merged into this list automatically."
    )


def update_readme(path: Path, lang: str, data: dict[str, Any]) -> bool:
    """Replace the marked README section. Return True if the file changed."""
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(
        re.escape(MARKER_START) + r".*?" + re.escape(MARKER_END),
        re.DOTALL,
    )
    block = f"{MARKER_START}\n{render_section(data, lang)}\n{MARKER_END}"
    if not pattern.search(text):
        raise SystemExit(f"Missing supported-devices markers in {path}")
    updated = pattern.sub(block, text, count=1)
    if updated == text:
        return False
    path.write_text(updated, encoding="utf-8")
    return True


def render_all(data: dict[str, Any] | None = None) -> list[Path]:
    """Render all README sections. Return paths that changed."""
    payload = data if data is not None else load_devices()
    changed: list[Path] = []
    for path, lang in README_FILES:
        if update_readme(path, lang, payload):
            changed.append(path)
    return changed


def _optional(value: Any) -> str | None:
    """Normalize an issue-form field; unwrap one-element dropdown lists."""
    if value is None:
        return None
    if isinstance(value, list):
        if not value:
            return None
        return _optional(value[0])
    if isinstance(value, dict):
        raise SystemExit(f"Unexpected object field value: {value!r}")
    text = str(value).strip()
    if not text or text in {"---", "n/a", "N/A", "-", "_No response_", "None"}:
        return None
    return text


def collapse_whitespace(text: str) -> str:
    """Collapse internal whitespace and trim."""
    return " ".join(text.split())


def identity_key(manufacturer: str, model: str) -> tuple[str, str]:
    """Return the canonical identity for manufacturer + model."""
    return (
        collapse_whitespace(manufacturer).casefold(),
        collapse_whitespace(model).casefold(),
    )


def normalize_report(raw: dict[str, Any], *, issue: int | None) -> dict[str, Any]:
    """Validate and normalize a parsed issue-form payload."""
    manufacturer = _optional(raw.get("manufacturer"))
    model = _optional(raw.get("model"))
    software_version = _optional(raw.get("software_version"))
    if not manufacturer or not model or not software_version:
        raise SystemExit(
            "manufacturer, model, and software_version are required in the report"
        )

    result = (_optional(raw.get("result")) or "works").replace(" ", "-").lower()
    if result not in RESULT_VALUES:
        raise SystemExit(f"Unsupported result value: {result!r}")

    notes = _optional(raw.get("notes")) or ""
    return {
        "manufacturer": collapse_whitespace(manufacturer),
        "model": collapse_whitespace(model),
        "software_version": software_version,
        "firmware": _optional(raw.get("firmware")),
        "hw_version": _optional(raw.get("hw_version")),
        "result": result,
        "notes": notes,
        "issue": issue,
    }


def merge_device_row(
    existing: dict[str, Any], incoming: dict[str, Any]
) -> dict[str, Any]:
    """Merge an incoming report into an existing device row."""
    merged = dict(existing)
    merged["manufacturer"] = incoming["manufacturer"]
    merged["model"] = incoming["model"]
    merged["software_version"] = incoming["software_version"]
    merged["result"] = incoming["result"]
    for field in ("firmware", "hw_version"):
        value = incoming.get(field)
        if value is not None:
            merged[field] = value
    if incoming.get("notes"):
        merged["notes"] = incoming["notes"]
    elif "notes" not in merged or merged["notes"] is None:
        merged["notes"] = ""
    if incoming.get("issue") is not None:
        merged["issue"] = incoming["issue"]
    return merged


_NATURAL_CHUNK = re.compile(r"(\d+)")


def natural_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Sort key: letters alphabetically (case-insensitive), digit runs numerically."""
    chunks: list[tuple[int, int | str]] = []
    for part in _NATURAL_CHUNK.split(text.casefold()):
        if not part:
            continue
        if part.isdigit():
            chunks.append((0, int(part)))
        else:
            chunks.append((1, part))
    return tuple(chunks)


def _sort_devices(devices: list[dict[str, Any]]) -> None:
    devices.sort(
        key=lambda item: (
            natural_key(str(item.get("manufacturer") or "")),
            natural_key(str(item.get("model") or "")),
            natural_key(str(item.get("software_version") or "")),
        )
    )


def upsert_device(data: dict[str, Any], device: dict[str, Any]) -> str:
    """Insert or merge a device by manufacturer+model. Return add/update/noop."""
    devices: list[dict[str, Any]] = data.setdefault("devices", [])
    key = identity_key(device["manufacturer"], device["model"])
    for index, existing in enumerate(devices):
        existing_key = identity_key(
            str(existing.get("manufacturer") or ""),
            str(existing.get("model") or ""),
        )
        if existing_key != key:
            continue
        merged = merge_device_row(existing, device)
        if merged == existing:
            return "noop"
        devices[index] = merged
        _sort_devices(devices)
        return "update"

    devices.append(device)
    _sort_devices(devices)
    return "add"


def dedupe_devices(data: dict[str, Any]) -> int:
    """Collapse rows that share manufacturer+model. Return removed count."""
    devices: list[dict[str, Any]] = data.setdefault("devices", [])
    merged_list: list[dict[str, Any]] = []
    index_by_key: dict[tuple[str, str], int] = {}
    removed = 0
    for device in devices:
        key = identity_key(
            str(device.get("manufacturer") or ""),
            str(device.get("model") or ""),
        )
        if key in index_by_key:
            index = index_by_key[key]
            merged_list[index] = merge_device_row(merged_list[index], device)
            removed += 1
            continue
        index_by_key[key] = len(merged_list)
        merged_list.append(dict(device))
    _sort_devices(merged_list)
    data["devices"] = merged_list
    return removed


def _snapshot(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


def apply_report(
    raw: dict[str, Any], *, issue: int | None
) -> tuple[str, dict[str, Any]]:
    """Apply one tested-device report and refresh README sections."""
    data = load_devices()
    before = _snapshot(data)
    device = normalize_report(raw, issue=issue)
    mode = upsert_device(data, device)
    versions = data.setdefault("software", {}).setdefault("versions", [])
    version = device["software_version"]
    if version not in versions:
        versions.append(version)
        versions.sort(key=natural_key)
        if mode == "noop":
            mode = "update"
    if _snapshot(data) == before:
        return "noop", device
    save_devices(data)
    render_all(data)
    return mode, device


def run_dedupe() -> int:
    """Dedupe the SSOT and refresh READMEs. Return removed row count."""
    data = load_devices()
    removed = dedupe_devices(data)
    save_devices(data)
    render_all(data)
    return removed


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    render_parser = sub.add_parser("render", help="Render README sections from JSON")
    render_parser.set_defaults(command="render")

    dedupe_parser = sub.add_parser(
        "dedupe", help="Collapse duplicate manufacturer+model rows and render"
    )
    dedupe_parser.set_defaults(command="dedupe")

    apply_parser = sub.add_parser(
        "apply", help="Apply a tested-device JSON report and render READMEs"
    )
    apply_parser.add_argument(
        "--data-file",
        type=Path,
        required=True,
        help="Path to JSON object from the GitHub issue form parser",
    )
    apply_parser.add_argument(
        "--issue",
        type=int,
        default=None,
        help="GitHub issue number that reported the device",
    )

    args = parser.parse_args(argv)
    if args.command == "render":
        changed = render_all()
        for path in changed:
            print(f"updated {path.relative_to(ROOT)}")
        if not changed:
            print("README sections already up to date")
        return 0

    if args.command == "dedupe":
        removed = run_dedupe()
        print(json.dumps({"removed": removed}, ensure_ascii=False))
        return 0

    raw = json.loads(args.data_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise SystemExit("Parsed issue data must be a JSON object")
    mode, device = apply_report(raw, issue=args.issue)
    print(
        json.dumps(
            {
                "mode": mode,
                "manufacturer": device["manufacturer"],
                "model": device["model"],
                "software_version": device["software_version"],
                "result": device["result"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Issue templates

SSOT for GitHub Issue Forms: `.github/ISSUE_TEMPLATE/`
(`bug_report.yml`, `feature_request.yml`, `tested_device.yml`, `config.yml`).

English only. Do not add a German form set.

## Tested devices

Community device reports use the `tested-device` label. Workflow
`.github/workflows/tested-device.yml` parses the form, updates
`docs/supported-devices.json`, regenerates the README sections between the
`supported-devices` markers, opens a pull request, merges it automatically,
and closes the issue.

- New or changed reports get label `tested-device-published`.
- Unchanged duplicates get label `tested-device-duplicate`.

Identity for list rows is manufacturer + model (whitespace/case normalized).
A later report for the same model updates that row instead of adding another.

Local refresh of the README lists:

```bash
python3 scripts/supported_devices.py render
```

Collapse accidental duplicate rows:

```bash
python3 scripts/supported_devices.py dedupe
```

## Labels

Forms apply `bug`, `enhancement`, and `tested-device`. Those labels must
already exist (`gh label list --repo rosch100/ha-powerchute`). GitHub does
not create missing labels from the form YAML. The workflow creates
`tested-device-published` and `tested-device-duplicate` when missing.

## Maintainer reply (secrets or log files)

If a reporter attaches a full `home-assistant.log`, a `.log` file, a backup,
or secrets:

1. Comment on the issue in English asking for **Download diagnostics** (JSON
   drag-and-drop) and/or a short log excerpt as text.
2. Ask the reporter to remove the attachment.
3. Do not redistribute the attachment.

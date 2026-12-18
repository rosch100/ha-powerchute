# Repository rulesets

## Required CI checks

`required-ci.json` – Schutz für **`main`**:

1. **Pull Request erforderlich** (0 Approvals)
2. **Pflicht-Checks** (Reusable-Workflow-Namen): `ci / CI`, `ci / Ruff`, `ci / pytest`, `ci / HACS validate`, `ci / hassfest`, `ci / Shared config drift`, `ci / Marketplace readiness`

Zusätzlich: Repository-Setting `Allow auto-merge` und Workflow `.github/workflows/auto-merge.yml`.

CodeRabbit: `.coderabbit.yaml` + GitHub-App [CodeRabbit](https://github.com/apps/coderabbitai/installations/new).

# Running agents in CI

`rumba.report` writes what a run did to files the CI system can show. It writes nothing when no path is set.

| Variable | What is written there |
|---|---|
| `RUMBA_REPORT_MARKDOWN` | The run summary, as markdown |
| `RUMBA_REPORT_JSON` | The cost of each agent, as JSON |

## GitHub Actions

Set nothing for the summary. GitHub sets `GITHUB_STEP_SUMMARY`, and the summary goes to the job's page.

## GitLab CI

GitLab has no step summary. Name a file in the job and keep it as an artifact:

```yaml
review:
  image: python:3.12
  variables:
    RUMBA_REPORT_MARKDOWN: rumba-summary.md
    RUMBA_REPORT_JSON: rumba-costs.json
  script:
    - uv run examples/17_ci_summary.py
  artifacts:
    paths: [rumba-summary.md, rumba-costs.json]
```

When both are set, `RUMBA_REPORT_MARKDOWN` wins over `GITHUB_STEP_SUMMARY`.

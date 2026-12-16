---
project: "ACME"
key: "ACME-E1"
version: null
session: null
author: "tester"
exported_at: "<ts>"
evisay_version: "<v>"
---

# Execution ACME-E1: Run of ACME-T1

- Status: finished
- Environment: local
- Started: <ts>
- Finished: <ts>

## Tests

| Test | Verdict | First | Final | Runs |
| --- | --- | --- | --- | --- |
| [ACME-T1 v1] | fail | fail | fail | [run-<id8>] |

## Results by test

### ACME-T1 v1: Login works

- Verdict: fail
- Method: agent_browser
- Ran by: tester
- Finished: <ts>
- Observations: the error page has no message
- Result: Login failed with an error page

| # | Action | Expected | Status | Actual / reason |
| --- | --- | --- | --- | --- |
| 1 | Open the login page | The form shows | passed | form shown |
| 2 | Log in | Home is shown | assertion_failed | error page shown — login rejected |

## References

| Kind | Key | Version | Title | Excerpt |
| --- | --- | --- | --- | --- |
| run | run-<id8> |  | ACME-T1 run | fail: Login failed with an error page |
| test | ACME-T1 | 1 | Login works | 1. Open the login page → The form shows; 2. Log in → Home is shown |

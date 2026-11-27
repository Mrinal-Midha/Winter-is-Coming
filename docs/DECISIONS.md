# Decisions log

Integrator decisions made while scaffolding the repo (2026-11-26). Newest at the bottom. Other chats: add yours under a dated heading.

## 2026-11-26: scaffold (integrator)

1. **Repo location.** `C:\coderedeview-pack\SUPERSESSION_LOG.md`. That entry records the version, the dev-eval commit it was built from, the SHA-256 and the status. Pack build scripts refuse to write over an existing file.
    - **Admission:** before this rule, `smoke_S01_review.zip` and `audit_dev_model_records.zip` were rebuilt in place. Version 2 of `audit_dev_model_records.zip` (SHA-256 f8f6f5eb...a052), which the reviewer's report cites, was overwritten and no longer exists; so were `smoke_S01_review.zip` v3 (4821fbce...7fc) and earlier unhashed versions of both.
      - The exact bytes cannot be restored, because zip files embed build timestamps.
      - The content can be regenerated from the dev-eval commit listed in the log.
    - **Current versions (built from 18dbf2e):** `smoke_S01_review_v5.zip` (5c13d224...9873) and `audit_dev_model_records_v4.zip` (7d6045bc...24a5). The overwritten names keep their last versions (v4 and v3) unchanged.

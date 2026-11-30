# 1.4.4 — 2026-11-30

- Use the current shared network and RAW download APIs.
- Read metadata by label so an omitted performer row leaves the other fields in place.
- Read the resolutions from download labels and retain the 720p-to-480p fallback.
- Handle missing videos and optional metadata without indexing errors.

# 1.4.3

Release 1.4.3

Update package build requirements and metadata.

Changes since 1.4.2:

- chore: update uv-build requirement and remove deprecated license classifier
- Update README.md

```text
README.md      |   6 +++
 pyproject.toml |   5 +--
 uv.lock        | 130 +--------------------------------------------------------
 3 files changed, 10 insertions(+), 131 deletions(-)
```


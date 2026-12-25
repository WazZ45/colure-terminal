## Summary

<!-- Describe what this PR changes and why. -->

## Checklist

- [ ] Changes are focused on a single bug fix, improvement, or feature.
- [ ] Local tests pass (`PYTHONPATH=backend CATALYST_DISABLE_WARMUP=1 pytest -q` and `cargo test` if `engine/` changed).
- [ ] No live network calls were added to unit/integration tests.
- [ ] **EN / TR i18n parity** preserved if any UI strings were added or updated in `backend/app/static/js/i18n.js`.
- [ ] No secrets, `.env` files, or local database files (`*.sqlite3`) are included.
- [ ] I agree that my contribution is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**.

# Quickstart: Checking the Provider Interfaces

**Feature**: 003-provider-interfaces | **Date**: 2026-12-05

How to confirm the feature is complete. Everything runs offline.

## Prerequisites

```bash
pip install -r requirements-dev.txt
```

## 1. Nothing changed for the user (US1, US2)

Run the suite before starting and note the count (19 passed at the time of planning). After
the feature:

```bash
python -m pytest -q
```

**Expected**: every earlier test passes. In `tests/test_scandesk.py`, `tests/test_reanalyze.py`,
`tests/test_drive_consistency.py`, and `tests/test_oauth_callback.py`, a diff shows changes
only to imports and to how the classifier result is supplied. No `assert` line changes.

## 2. The boundary holds (US1, US2, FR-017)

```bash
python -m pytest -q tests/test_provider_boundaries.py
```

**Expected**: pass. The test reads every module under `app/` and fails if:

- a Google or Gemini library is imported anywhere except `app/gdrive_service.py` and
  `app/gemini_service.py`;
- either of those two modules is imported anywhere except `app/providers.py`.

**Prove it catches a break**: add `from .gdrive_service import GoogleDriveStorage` to
`app/processor.py`, run the test, see it fail, and remove the line.

## 3. The storage checks (US3)

```bash
python -m pytest -q tests/test_storage_contract.py
```

**Expected**: pass against `FakeStorage`.

**Prove a check catches a break**: in `tests/fakes.py`, make `upload_file` skip the collision
suffix, run the command, see a check fail, and restore it.

The Google provider's own offline tests:

```bash
python -m pytest -q tests/test_gdrive_provider.py
```

## 4. Providers are recorded (US4)

```bash
python -m pytest -q tests/test_provider_settings.py
```

**Expected**: pass. The tests cover:

- a `config.json` written before this feature gains `storage_provider` and `ai_provider`,
  and every other key in it is untouched;
- `GET /api/health` and `GET /api/settings` report both;
- `PUT /api/settings` cannot change them;
- a `config.json` naming an unknown provider raises `UnknownProviderError`, and the message
  names the value and the available ones.

**By hand, on a copy of a real data directory**:

1. Copy an existing `data/` folder and point `SCANDESK_DATA_DIR` at the copy.
2. Start the app. Confirm it starts connected, with the same scans and settings.
3. Open `config.json` and confirm the two new keys are present.
4. Change `storage_provider` to `dropbox` and start again. **Expected**: startup stops with a
   message naming `dropbox` and `google_drive`.

## 5. The guide (US5)

Open `CONTRIBUTING.md`. **Expected**: it lists every operation in
[contracts/storage-provider.md](contracts/storage-provider.md) and
[contracts/classifier.md](contracts/classifier.md), gives the command from step 3, says the
interfaces are internal, and says there is no plugin loading. `README.md` links to it.

## 6. The one behavior change

`tests/test_storage_contract.py` and one HTTP test cover it: with a filed scan whose file has
been removed from the fake, `GET /api/scans/{id}/file` returns 404.

# Contract: Classifier

**Declared in**: `app/classifier.py` | **Checked by**: `tests/test_classifier.py`

Internal interface. It may change. Types are described in
[../data-model.md](../data-model.md).

## Attributes

| Attribute | Gemini's value | Use |
|-----------|----------------|-----|
| `name` | `gemini` | The value of the `ai_provider` setting |
| `display_name` | `Gemini` | Used in the "analysis failed" message |
| `not_configured_note` | "Gemini API key not configured yet — add it in Settings → Gemini & Filing to enable automatic AI naming & filing." | Stored as the reason on a scan that was not analyzed |
| `not_configured_detail` | "Gemini API key is not configured. Add it in Settings → Gemini & Filing first." | The 400 response when re-analyze is asked for without a key |

The two sentences are today's wording and must not change.

## Operations

| Operation | Returns | Required behavior |
|-----------|---------|-------------------|
| `is_configured()` | boolean | True when the provider has what it needs to run (for Gemini, an API key from settings or the environment). Never raises. |
| `classify(request)` | `Classification` | Reads the document and returns a result. Raises on any failure, including an empty reply, an unparseable reply, or a document it cannot accept. |

The provider owns:

- how the request is worded and sent;
- how the reply is parsed into a `Classification`;
- its own limits, such as the largest document it sends inline;
- reading its own settings (`gemini_api_key`, `gemini_model`).

The provider does not validate or clean the result.

## Normalization (applied by the workflow to every result)

`normalize_classification(result, folders, confidence_threshold)` in `app/classifier.py`:

| Rule | Behavior, unchanged from the baseline |
|------|---------------------------------------|
| Folder | Exact match without case; otherwise a folder whose name contains, or is contained in, the answer; otherwise `Personal` if configured, else the last folder. |
| Confidence cap | When the fallback folder was used, confidence is at most the threshold minus 0.15, and not below 0. |
| Date | Keeps a leading `YYYY-MM-DD`; anything else becomes empty. |
| Tags | Trimmed, lowercased, spaces to hyphens, blanks dropped, first 8 kept. |
| Tax year | Cleared unless between 1990 and 2100. |

## Workflow behavior around the classifier

| Situation | Result, unchanged from the baseline |
|-----------|-------------------------------------|
| `is_configured()` is false | The scan is indexed with `not_configured_note` as the reason, confidence 0, status `needs_review`. |
| `classify` raises | The scan is indexed with the error recorded, confidence 0, status `needs_review`. |
| Re-analyze requested and `is_configured()` is false | 400 with `not_configured_detail`. |
| Re-analyze requested and `classify` raises | 502 with "`display_name` analysis failed: …". |

## What the checks cover

`tests/test_classifier.py` tests each normalization rule directly. The existing HTTP tests
cover the workflow rows above using `StubClassifier` from `tests/fakes.py`, which returns a
prepared `Classification` or raises a prepared error.

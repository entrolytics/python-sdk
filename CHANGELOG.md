# Changelog

## Unreleased

### Breaking

- Python 3.11 or newer is required. Python 3.9 and 3.10 are end-of-life.

### Fixed

- `track` and `page_view` (sync and async) generated a new session id per call, so every
  server-side event counted as a new visit. When `ip_address` or `user_agent` is given, as every
  framework integration does, the session id is now derived from them per 30-minute UTC window,
  cookieless like the visitor id. An explicit `session_id` still wins; without visitor context a
  new id per call is kept.

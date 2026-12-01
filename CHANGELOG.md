# Changelog

## Unreleased

### Breaking

- Python 3.11 or newer is required. Python 3.9 and 3.10 are end-of-life.

### Removed

- Automated test suite and the pytest packages in the `dev` extra.

### Fixed

- `track` and `page_view` (sync and async) generated a new session id per call, so every
  server-side event counted as a new visit. When `ip_address` or `user_agent` is given, as every
  framework integration does, the session id is now derived from them per 30-minute UTC window,
  cookieless like the visitor id. An explicit `session_id` still wins; without visitor context a
  new id per call is kept.
- `/collect` events did not say how long their `visitorId` identifies the visitor, so the API's
  retention report, which counts only persistent visitor ids, could not use any server-side
  traffic. `track`, `page_view` and `identify` (sync and async) now send `visitorIdScope`:
  `persistent` for a caller-supplied `visitor_id`, `daily` for the id derived from `ip_address` and
  `user_agent`; it is left out for the client's per-instance fallback id.

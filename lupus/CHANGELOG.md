# Changelog

All notable changes to the library are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The API is unstable (0.x) until 1.0.0.

## [Unreleased]

### Added
- `LupusClient` transport: Basic auth, token and `X-Token`, one request in flight,
  control-character cleanup.
- `python -m lupus.capture`: read-only capture of panel responses with redaction.
- `lupus.testing.FakePanel`: HTTP fake of the panel (read endpoints).

### Fixed
- HTTPS to panels that only offer RSA key exchange failed during the TLS handshake.
- A token request the panel rejects once is repeated; logout no longer logs in first.
- Captures redact Zigbee hardware addresses and move event times to a fixed date.
- The capture tool now says why the panel could not be reached.

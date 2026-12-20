# Middagsro login

REMA 1000's login can ask for a check that only a browser can do. This app is that
browser. Middagsro asks it to log in only when the login without a browser is stopped,
and keeps the session afterwards, so the app is seldom used.

- No settings. Start the app and leave it running.
- E-mail and password come from Middagsro over Home Assistant's internal network for
  each login. The app does not store them, and it has no port on your network.
- If the login fails, the app's log says at which step (no e-mail, password or codes).

On Home Assistant Container the same helper runs as a Docker container of its own,
`ghcr.io/dinnsen/middagsro-login`. See the README's section on REMA 1000's bot check.

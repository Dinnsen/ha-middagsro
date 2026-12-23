# Changelog

## 1.2.0

- Signs in to the REMA app too when Middagsro asks, so digital receipts work again
  behind REMA's bot check. Middagsro sends the app's sign-in address with its own
  PKCE challenge and gets a one-time code back; the verifier never leaves Middagsro.

## 1.1.0

- Also runs as a Docker container of its own for Home Assistant Container:
  `ghcr.io/dinnsen/middagsro-login` (amd64 and aarch64).
- `/health` tells the version, so Middagsro can say when the app needs an update.
- Chromium uses /tmp instead of /dev/shm, which Docker keeps small.

## 1.0.2

- The login no longer stops while the page moves on after the form is sent.

## 1.0.1

- The Playwright package is installed in the app (the image has only the browsers).

## 1.0.0

- First version: logs in to REMA 1000 in a headless browser and gives Middagsro the session.

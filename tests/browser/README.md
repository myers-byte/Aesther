# STOCHASTICA browser smoke test

The CI browser smoke test runs Chromium against the local static suite served over HTTP.

From the repository root, install the runner and browser:

```sh
npm install --no-save playwright@1.55.0
npx playwright install --with-deps chromium
node tests/browser/stochastica-smoke.mjs
```

The test checks that both legacy engine frames publish validated live telemetry, that arm/disarm commands receive acknowledgements from both frames, and that the secure crypto lab can generate bytes through the HARVESTER v2 WebCrypto OS-CSPRNG provider.

A passing headless-browser test does not validate physical sensors, Android permissions, thermals, or device performance.

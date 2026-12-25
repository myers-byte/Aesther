# Browser tests

`console.mjs` uses [the console](../../docs/CONSOLE.md) as people do. Start AETHER with an empty data folder, then:

```sh
AETHER_BASE_URL=http://127.0.0.1:8787 AETHER_SETUP_CODE_FILE=build/setup-code AETHER_SHOTS=/tmp/shots AETHER_MACHINE=alpine node tests/browser/console.mjs
```

`AETHER_MACHINE` also makes a real Linux machine, and needs the internet. `AETHER_REQUIRE_MICROKERNEL=1` insists on the microkernel.

## STOCHASTICA

The CI browser smoke test runs Chromium against the local static suite served over HTTP.

From the repository root, install the runner and browser:

```sh
npm install --no-save playwright@1.55.0
npx playwright install --with-deps chromium
node tests/browser/stochastica-smoke.mjs
```

The test checks that both engine frames publish validated live telemetry, that arm/disarm commands receive acknowledgements from both frames, and that the secure crypto lab can generate bytes through the HARVESTER v2 WebCrypto OS-CSPRNG provider.

A passing headless-browser test does not validate physical sensors, Android permissions, thermals, or device performance.

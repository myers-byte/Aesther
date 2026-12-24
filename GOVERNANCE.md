# How AETHER is run

AETHER has one owner, who decides. This page says how that would change, and what users can rely on now.

## Changes

Every change goes through a pull request and every check must pass on the exact commit that is merged. Anything that crosses a trust boundary says so in the pull request. Whoever sends five accepted changes and wants to help maintain the project may be invited; two maintainers must then approve changes to the files listed in `.github/CODEOWNERS`.

## Versions

- Versions follow `MAJOR.MINOR.PATCH`. Before 1.0, a minor version may break something, and the changelog says so.
- A route, command or job kind is marked deprecated for at least one minor version before it is removed, and keeps working until then.
- `/api/openapi.json` describes the version that is running.
- Only the latest version gets fixes. There is no long-term release until more than one person can support it.

## Security problems

Report them as `SECURITY.md` describes, not in a public issue. The aim is an answer within 7 days and a fix or a plan within 30. Fixed problems are published as GitHub security advisories, with a CVE number where one fits. There is no paid bounty.

## Contributing

1. `make install && make verify`
2. Write a test that fails without your change.
3. Do not claim what the test does not show. New abilities go into `src/aether/program.py` with an honest label.

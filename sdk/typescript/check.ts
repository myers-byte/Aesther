import assert from "node:assert/strict";
import { Aether, ApiError } from "./aether.ts";

const [url, token] = process.argv.slice(2) as [string, string];
const aether = new Aether(token, url);
assert.equal((await aether.guests())[0]?.id, "default");
assert.ok(await aether.runJob("capacity_estimate", {}, 30_000));
await assert.rejects(new Aether("wrong", url).guest("default", "stop"), (e) => e instanceof ApiError && e.status === 401);
console.log("PASS: TypeScript");

/**
 * Node smoke test for the TypeScript SapKbClient. Mirrors regression_check.py
 * but runs the *compiled* extension code, proving the API flow works exactly
 * as the running extension would.
 *
 * Run: node test_client.js
 */
const assert = require("node:assert");
const { performance } = require("node:perf_hooks");
const { SapKbClient, formatResult } = require("./out/sapKbClient.js");

const KNOWN_GOOD = "how to configure approval workflow";

async function check(label, fn) {
  const t0 = performance.now();
  try {
    const info = await fn();
    const dt = performance.now() - t0;
    console.log(`  PASS  ${label.padEnd(50)}  (${dt.toFixed(0).padStart(5)}ms)  ${info}`);
    return true;
  } catch (e) {
    const dt = performance.now() - t0;
    console.log(`  FAIL  ${label.padEnd(50)}  (${dt.toFixed(0).padStart(5)}ms)  ${e.message}`);
    return false;
  }
}

async function main() {
  console.log("VS Code extension TypeScript-client smoke test");
  console.log(`  Node version: ${process.version}`);
  console.log();

  const client = new SapKbClient({ cacheSize: 0 });
  const results = [];

  // 1. Full query — AI answer + sources
  let firstResult = null;
  results.push(
    await check("full query (AI + sources)", async () => {
      const r = await client.query(KNOWN_GOOD, 5, false);
      firstResult = r;
      assert.ok(r.answerMarkdown, "no AI answer");
      assert.ok(r.answerMarkdown.length > 200, `answer too short: ${r.answerMarkdown.length} chars`);
      assert.ok(/##|\n1\./.test(r.answerMarkdown), "answer doesn't look like markdown");
      assert.ok(r.sources.length >= 3, `expected >= 3 sources, got ${r.sources.length}`);
      assert.ok(r.citations.length >= 1, "no citations");
      assert.strictEqual(r.answerGenerated, true);
      return `answer=${r.answerMarkdown.length}ch, sources=${r.sources.length}, citations=${r.citations.length}`;
    }),
  );

  // 2. Search-only — fast, no AI
  results.push(
    await check("search-only (no AI)", async () => {
      const r = await client.query(KNOWN_GOOD, 5, true);
      assert.strictEqual(r.answerMarkdown, null);
      assert.strictEqual(r.declineReason, "search_only_mode");
      assert.ok(r.sources.length >= 3, `expected >= 3 sources, got ${r.sources.length}`);
      return `sources=${r.sources.length}, no AI overhead`;
    }),
  );

  // 3. Off-topic — gqa_id returned but AI declines
  results.push(
    await check("off-topic question (AI declines cleanly)", async () => {
      const r = await client.query("how to bake bread", 3, false);
      assert.strictEqual(r.answerMarkdown, null);
      assert.strictEqual(r.declineReason, "off_topic");
      assert.strictEqual(r.answerGenerated, false);
      return `decline_reason=off_topic, sources=${r.sources.length}`;
    }),
  );

  // 4. formatResult produces the markdown the chat participant streams back
  results.push(
    await check("formatResult renders chat-ready markdown", async () => {
      const md = formatResult(firstResult, 3);
      assert.ok(md.includes("**Question:**"));
      assert.ok(md.includes("## SAP AI Answer"));
      assert.ok(md.includes("## Top"));
      assert.ok(md.includes("### Cited by AI"));
      return `${md.length} chars of markdown`;
    }),
  );

  // 5. Cache hits return same object instance, ~instantly
  results.push(
    await check("cache hit returns same object (<5ms)", async () => {
      const client2 = new SapKbClient({});
      const r1 = await client2.query("approval", 3, true);
      const t0 = performance.now();
      const r2 = await client2.query("approval", 3, true);
      const dt = performance.now() - t0;
      assert.strictEqual(r1, r2, "cache hit should return same object instance");
      assert.ok(dt < 5, `cache hit too slow: ${dt.toFixed(2)}ms`);
      return `cache hit in ${dt.toFixed(2)}ms (same object: ${r1 === r2})`;
    }),
  );

  console.log();
  const ok = results.every((x) => x);
  console.log("=".repeat(70));
  console.log("OVERALL: " + (ok ? "PASS" : "FAIL"));
  process.exit(ok ? 0 : 1);
}

main().catch((e) => {
  console.error("test harness crashed:", e);
  process.exit(2);
});

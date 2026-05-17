/**
 * TypeScript port of sap_kb_client.py.
 *
 * Implements the 4-call flow against SAP's anonymous Built-in Support API:
 *   1. GET  bis/public/api/token?category=refresh           -> session JWT
 *   2. GET  bis/public/api/v2/coveoSearchToken              -> Coveo bearer
 *   3. POST coveo.../rest/search/v2                         -> sources + gqa_id
 *   4. GET  coveo.../machinelearning/streaming/<gqa_id>     -> SSE markdown answer
 *
 * Anonymous tier — no SAP login required. Only returns public docs.
 */

const BIS = "https://main.live.built-in-support.cloud.sap";
const COVEO_ORG = "sapamericaproductiontyfzmfz0";
const COVEO = `https://${COVEO_ORG}.org.coveo.com`;
const UA = "vscode-sap-cpq-knowledge/0.1";

export interface SapKbConfig {
  /** SAP product version, e.g. "2605". */
  productVersion?: string;
  /** SAP PPMS product ID. CPQ = "73555000100800001601". */
  ppmsId?: string;
  /** SAP ACH component code, e.g. "CEC-SAL-CPQ". */
  achComponent?: string;
  /** SAP app name, e.g. "CPQ". */
  appName?: string;
  /**
   * Your SAP CPQ tenant hostname (e.g. `mycompany-prod.cpq.cloud.sap`).
   * OPTIONAL — leave empty to call anonymously without disclosing your tenant.
   * If set, sent as `x-dsx-parent-host` / `x-dsx-system-identifier` for SAP-side
   * analytics. Does NOT affect what data the API returns.
   */
  tenantHost?: string;
  /** Your numeric SAP CPQ tenant ID. OPTIONAL, same caveat as `tenantHost`. */
  tenantId?: string;
  /** LRU cache size (entries). */
  cacheSize?: number;
  /** Cache TTL (seconds). */
  cacheTtlSeconds?: number;
}

export interface SapSource {
  title: string;
  url: string;
  score: number;
  excerpt: string;
  documentType: string;
}

export interface SapCitation {
  title: string;
  url: string;
}

export interface SapKbResult {
  question: string;
  answerMarkdown: string | null;
  answerGenerated: boolean;
  sources: SapSource[];
  citations: SapCitation[];
  declineReason: string | null;
}

export class SapKbClient {
  private readonly productVersion: string;
  private readonly ppmsId: string;
  private readonly achComponent: string;
  private readonly appName: string;
  private readonly tenantHost: string;
  private readonly tenantId: string;
  private readonly cacheSize: number;
  private readonly cacheTtlMs: number;

  private sessionJwt: string | null = null;
  private coveoToken: string | null = null;
  private coveoTokenExpMs = 0;

  private readonly cache = new Map<string, { storedAt: number; value: SapKbResult }>();

  constructor(cfg: SapKbConfig = {}) {
    this.productVersion = cfg.productVersion ?? "2605";
    this.ppmsId = cfg.ppmsId ?? "73555000100800001601";
    this.achComponent = cfg.achComponent ?? "CEC-SAL-CPQ";
    this.appName = cfg.appName ?? "CPQ";
    // Tenant identifiers default to empty so we don't leak the customer's
    // tenant in `x-dsx-*` headers. Set them only if the caller wants
    // SAP-side analytics fidelity for their own tenant.
    this.tenantHost = cfg.tenantHost ?? "";
    this.tenantId = cfg.tenantId ?? "";
    this.cacheSize = cfg.cacheSize ?? 128;
    this.cacheTtlMs = (cfg.cacheTtlSeconds ?? 3600) * 1000;
  }

  /**
   * Run a knowledge query. If `searchOnly` is true, skips the SSE stream
   * (returns ~20x faster, no AI answer).
   */
  async query(question: string, maxSources = 10, searchOnly = false): Promise<SapKbResult> {
    const cacheKey = JSON.stringify([question, maxSources, searchOnly]);
    const cached = this.cacheGet(cacheKey);
    if (cached) {
      return cached;
    }

    const search = await this.coveoSearch(question, maxSources, !searchOnly);
    const sources: SapSource[] = (search.results ?? []).map((r: any) => ({
      title: r.title ?? "",
      url: r.clickUri ?? r.uri ?? "",
      score: Number(r.percentScore ?? 0),
      excerpt: (r.excerpt ?? "").trim(),
      documentType: r.raw?.documenttype ?? "",
    }));

    const gqaId: string | undefined = search.extendedResults?.generativeQuestionAnsweringId;
    let answerMarkdown: string | null = null;
    let citations: SapCitation[] = [];
    let answerGenerated = false;
    let declineReason: string | null = null;

    if (searchOnly) {
      declineReason = "search_only_mode";
    } else if (gqaId) {
      try {
        const r = await this.streamAnswer(gqaId);
        citations = r.citations;
        answerGenerated = r.answerGenerated;
        if (r.answerGenerated && r.text) {
          answerMarkdown = r.text;
        } else {
          declineReason = "off_topic";
        }
      } catch (e: any) {
        declineReason = `stream_error: ${e?.message ?? e}`;
      }
    } else {
      declineReason = "too_vague";
    }

    const result: SapKbResult = {
      question,
      answerMarkdown,
      answerGenerated,
      sources,
      citations,
      declineReason,
    };
    this.cachePut(cacheKey, result);
    return result;
  }

  // ---------- auth ----------

  private async refreshSessionJwt(): Promise<void> {
    const resp = await fetch(`${BIS}/public/api/token?category=refresh`, {
      method: "GET",
      headers: { "User-Agent": UA, Accept: "application/json" },
    });
    if (!resp.ok) {
      throw new Error(`session token fetch failed: HTTP ${resp.status}`);
    }
    const j = (await resp.json()) as { token: string };
    this.sessionJwt = j.token;
  }

  private async refreshCoveoToken(): Promise<void> {
    if (!this.sessionJwt) {
      await this.refreshSessionJwt();
    }
    const headers: Record<string, string> = {
      "User-Agent": UA,
      Accept: "application/json",
      "x-dsx-secured-session": this.sessionJwt ?? "",
      "x-dsx-system-role": "CPQ",
      "x-dsx-app-name": this.appName,
      "x-dsx-ach-component": this.achComponent,
      "x-request-id": crypto.randomUUID(),
    };
    // Only emit tenant headers if the caller explicitly opted in.
    if (this.tenantHost && this.tenantId) {
      headers["x-dsx-system-identifier"] = `CPQ|${this.tenantHost}|${this.tenantId}`;
    }
    if (this.tenantHost) {
      headers["x-dsx-parent-host"] = this.tenantHost;
    }
    let resp = await fetch(`${BIS}/public/api/v2/coveoSearchToken`, { method: "GET", headers });
    if (resp.status === 401) {
      await this.refreshSessionJwt();
      headers["x-dsx-secured-session"] = this.sessionJwt ?? "";
      resp = await fetch(`${BIS}/public/api/v2/coveoSearchToken`, { method: "GET", headers });
    }
    if (!resp.ok) {
      throw new Error(`coveo token fetch failed: HTTP ${resp.status}`);
    }
    const j = (await resp.json()) as { coveoSearchToken: string };
    this.coveoToken = j.coveoSearchToken;
    // Decode JWT exp claim to know when to refresh
    try {
      const payload = this.coveoToken.split(".")[1];
      const padded = payload + "=".repeat((4 - (payload.length % 4)) % 4);
      const claims = JSON.parse(Buffer.from(padded, "base64").toString("utf8"));
      this.coveoTokenExpMs = (claims.exp ?? Date.now() / 1000 + 3600) * 1000;
    } catch {
      this.coveoTokenExpMs = Date.now() + 3600 * 1000;
    }
  }

  private async ensureToken(): Promise<void> {
    if (this.coveoToken && this.coveoTokenExpMs - Date.now() > 60_000) {
      return;
    }
    await this.refreshCoveoToken();
  }

  // ---------- search + stream ----------

  private async coveoSearch(question: string, maxResults: number, includeAiAnswer: boolean): Promise<any> {
    await this.ensureToken();
    const body: any = {
      q: question,
      searchHub: "Built-In-Support",
      numberOfResults: maxResults,
      context: {
        productName: this.productVersion,
        bisProductName: this.productVersion,
        appName: this.appName,
        achComponent: this.achComponent,
        language: "en",
        leadingPpmsid: this.ppmsId,
        PPMSIDs: [this.ppmsId],
        userType: "anonymous",
        userRole: "Anonymous",
        journeyId: crypto.randomUUID(),
      },
    };
    if (includeAiAnswer) {
      body.pipelineRuleParameters = {
        mlGenerativeQuestionAnswering: {
          responseFormat: { contentFormat: ["text/markdown"] },
          citationsFieldToInclude: ["mh_product", "documenttype", "mh_alt_url", "mh_category"],
        },
      };
    }
    let resp = await fetch(`${COVEO}/rest/search/v2?organizationId=${COVEO_ORG}`, {
      method: "POST",
      headers: {
        "User-Agent": UA,
        Authorization: `Bearer ${this.coveoToken}`,
        Accept: "*/*",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    });
    if (resp.status === 401) {
      await this.refreshCoveoToken();
      resp = await fetch(`${COVEO}/rest/search/v2?organizationId=${COVEO_ORG}`, {
        method: "POST",
        headers: {
          "User-Agent": UA,
          Authorization: `Bearer ${this.coveoToken}`,
          Accept: "*/*",
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
      });
    }
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(`search failed (HTTP ${resp.status}): ${txt.slice(0, 300)}`);
    }
    return await resp.json();
  }

  private async streamAnswer(
    gqaId: string,
  ): Promise<{ text: string; citations: SapCitation[]; answerGenerated: boolean }> {
    await this.ensureToken();
    const url = `${COVEO}/rest/organizations/${COVEO_ORG}/machinelearning/streaming/${gqaId}`;
    const resp = await fetch(url, {
      method: "GET",
      headers: {
        "User-Agent": UA,
        Authorization: `Bearer ${this.coveoToken}`,
        Accept: "*/*",
      },
    });
    if (!resp.ok || !resp.body) {
      const txt = !resp.body ? "(no body)" : await resp.text();
      throw new Error(`stream failed (HTTP ${resp.status}): ${txt.slice(0, 200)}`);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    const textParts: string[] = [];
    const citations: SapCitation[] = [];
    let answerGenerated = false;

    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      // SSE events are separated by "\n\n"
      let idx: number;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const eventBlock = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const event = parseSseEvent(eventBlock);
        if (!event.data) {
          continue;
        }
        let msg: any;
        try {
          msg = JSON.parse(event.data);
        } catch {
          continue;
        }
        let payload = msg.payload;
        if (typeof payload === "string") {
          try {
            payload = JSON.parse(payload);
          } catch {
            // leave as string
          }
        }
        const ptype: string | undefined = msg.payloadType;
        if (ptype === "genqa.messageType" && payload && typeof payload.textDelta === "string") {
          textParts.push(payload.textDelta);
        } else if (ptype === "genqa.citationsType" && payload && Array.isArray(payload.citations)) {
          for (const c of payload.citations) {
            citations.push({
              title: c.title ?? "",
              url: c.clickUri ?? c.uri ?? "",
            });
          }
        } else if (ptype === "genqa.endOfStreamType" && payload) {
          answerGenerated = Boolean(payload.answerGenerated);
        }
      }
    }

    return { text: textParts.join("").trim(), citations, answerGenerated };
  }

  // ---------- cache ----------

  private cacheGet(key: string): SapKbResult | undefined {
    const entry = this.cache.get(key);
    if (!entry) {
      return undefined;
    }
    if (Date.now() - entry.storedAt > this.cacheTtlMs) {
      this.cache.delete(key);
      return undefined;
    }
    // Refresh LRU order
    this.cache.delete(key);
    this.cache.set(key, entry);
    return entry.value;
  }

  private cachePut(key: string, value: SapKbResult): void {
    this.cache.set(key, { storedAt: Date.now(), value });
    while (this.cache.size > this.cacheSize) {
      const first = this.cache.keys().next().value;
      if (first === undefined) {
        break;
      }
      this.cache.delete(first);
    }
  }
}

function parseSseEvent(block: string): { event?: string; data?: string } {
  const out: { event?: string; data?: string } = {};
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    const sep = line.indexOf(":");
    if (sep < 0) {
      continue;
    }
    const key = line.slice(0, sep);
    let value = line.slice(sep + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }
    if (key === "data" && out.data !== undefined) {
      out.data += value;
    } else if (key === "data") {
      out.data = value;
    } else if (key === "event") {
      out.event = value;
    }
  }
  return out;
}

/** Format a query result as markdown for display in chat or tool output. */
export function formatResult(r: SapKbResult, maxSources: number): string {
  const lines: string[] = [];
  lines.push(`**Question:** ${r.question}\n`);
  if (r.answerMarkdown) {
    lines.push("## SAP AI Answer\n");
    lines.push(r.answerMarkdown);
    lines.push("");
    if (r.citations.length > 0) {
      lines.push("\n### Cited by AI");
      const seen = new Set<string>();
      for (const c of r.citations) {
        if (!c.url || seen.has(c.url)) {
          continue;
        }
        seen.add(c.url);
        lines.push(`- [${c.title}](${c.url})`);
      }
    }
  } else if (r.declineReason === "too_vague") {
    lines.push(
      "_SAP's AI did not generate an answer — the question may be too vague. Showing top sources only._\n",
    );
  } else if (r.declineReason === "off_topic") {
    lines.push(
      "_SAP's AI declined to answer — the question may be out of scope for SAP CPQ. Showing top sources only._\n",
    );
  } else if (r.declineReason && r.declineReason !== "search_only_mode") {
    lines.push(`_No AI answer (${r.declineReason})._\n`);
  }

  if (r.sources.length > 0) {
    const n = Math.min(r.sources.length, maxSources);
    lines.push(`\n## Top ${n} sources (by relevance)`);
    for (const s of r.sources.slice(0, maxSources)) {
      const doc = s.documentType ? ` — _${s.documentType}_` : "";
      lines.push(`- **[${s.title}](${s.url})** (${s.score.toFixed(0)}%)${doc}`);
      if (s.excerpt) {
        const snippet = s.excerpt.length > 240 ? `${s.excerpt.slice(0, 240)}...` : s.excerpt;
        lines.push(`  > ${snippet}`);
      }
    }
  } else {
    lines.push("\n_No source documents matched._");
  }
  return lines.join("\n");
}

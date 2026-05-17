/**
 * Language Model Tools — invokable by Copilot's agent mode automatically
 * (no `@sap-cpq` prefix needed). Two flavors:
 *
 *   sap_cpq_kb_query  — full AI answer + sources (~5s)
 *   sap_cpq_kb_search — sources only, fast (~250ms)
 */
import * as vscode from "vscode";
import { SapKbClient, formatResult } from "./sapKbClient";

interface QueryInput {
  question: string;
  maxSources?: number;
}

interface SearchInput {
  query: string;
  maxResults?: number;
}

export function registerTools(
  context: vscode.ExtensionContext,
  client: SapKbClient,
): void {
  context.subscriptions.push(
    vscode.lm.registerTool<QueryInput>("sap_cpq_kb_query", {
      async prepareInvocation(options) {
        return {
          invocationMessage: `Asking SAP knowledge base: "${options.input.question.slice(0, 80)}"…`,
        };
      },
      async invoke(options, token) {
        const { question } = options.input;
        const maxSources = clamp(options.input.maxSources ?? 5, 1, 20);
        const result = await client.query(question.trim(), maxSources, false);
        if (token.isCancellationRequested) {
          return new vscode.LanguageModelToolResult([
            new vscode.LanguageModelTextPart("(cancelled)"),
          ]);
        }
        return new vscode.LanguageModelToolResult([
          new vscode.LanguageModelTextPart(formatResult(result, maxSources)),
        ]);
      },
    }),
  );

  context.subscriptions.push(
    vscode.lm.registerTool<SearchInput>("sap_cpq_kb_search", {
      async prepareInvocation(options) {
        return {
          invocationMessage: `Searching SAP docs for "${options.input.query.slice(0, 80)}"…`,
        };
      },
      async invoke(options, token) {
        const { query } = options.input;
        const maxResults = clamp(options.input.maxResults ?? 10, 1, 50);
        const result = await client.query(query.trim(), maxResults, true);
        if (token.isCancellationRequested) {
          return new vscode.LanguageModelToolResult([
            new vscode.LanguageModelTextPart("(cancelled)"),
          ]);
        }
        return new vscode.LanguageModelToolResult([
          new vscode.LanguageModelTextPart(formatResult(result, maxResults)),
        ]);
      },
    }),
  );
}

function clamp(n: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, Math.trunc(n)));
}

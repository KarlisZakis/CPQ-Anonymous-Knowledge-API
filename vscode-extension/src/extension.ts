/**
 * Extension entry point. Builds one shared SapKbClient (so its token cache and
 * query cache are reused across both the chat participant and the language
 * model tools), then registers everything.
 */
import * as vscode from "vscode";
import { SapKbClient } from "./sapKbClient";
import { createChatParticipant } from "./chatParticipant";
import { registerTools } from "./tool";

let client: SapKbClient | undefined;

export function activate(context: vscode.ExtensionContext): void {
  client = buildClient();
  context.subscriptions.push(createChatParticipant(client));
  registerTools(context, client);

  // Reload the client if the user changes scoping settings (e.g. switches to a
  // different SAP product).
  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("sapCpqKnowledge")) {
        client = buildClient();
      }
    }),
  );
}

export function deactivate(): void {
  client = undefined;
}

function buildClient(): SapKbClient {
  const cfg = vscode.workspace.getConfiguration("sapCpqKnowledge");
  return new SapKbClient({
    productVersion: cfg.get<string>("productVersion") || undefined,
    ppmsId: cfg.get<string>("ppmsId") || undefined,
    achComponent: cfg.get<string>("achComponent") || undefined,
    appName: cfg.get<string>("appName") || undefined,
    tenantHost: cfg.get<string>("tenantHost") || undefined,
    tenantId: cfg.get<string>("tenantId") || undefined,
  });
}

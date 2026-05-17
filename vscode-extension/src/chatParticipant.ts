/**
 * @sap-cpq chat participant.
 *
 * The user types `@sap-cpq how do I write a global script…` in Copilot Chat
 * and we look up SAP's knowledge base, stream the AI answer back, and surface
 * citation URLs as VS Code references (clickable in the chat panel).
 *
 * Slash commands:
 *   /search <query>   — sources only, no AI answer (~250ms)
 */
import * as vscode from "vscode";
import { SapKbClient, formatResult } from "./sapKbClient";

export function createChatParticipant(client: SapKbClient): vscode.ChatParticipant {
  const handler: vscode.ChatRequestHandler = async (request, _context, stream, token) => {
    const question = request.prompt.trim();
    if (!question) {
      stream.markdown(
        "Ask me anything about SAP CPQ — workflows, scripting (IronPython), document generation, custom actions, etc.\n\n" +
          "Examples:\n" +
          "- `@sap-cpq how do I configure an approval workflow?`\n" +
          "- `@sap-cpq how can I edit Custom Actions, I only have read permission?`\n" +
          "- `@sap-cpq /search tax calculation`",
      );
      return {};
    }

    const searchOnly = request.command === "search";
    const maxSources = searchOnly ? 10 : 5;

    stream.progress(
      searchOnly
        ? "Searching SAP's knowledge base…"
        : "Asking SAP's AI… (this takes ~5 seconds, sources stream first)",
    );

    let result;
    try {
      result = await client.query(question, maxSources, searchOnly);
    } catch (e: any) {
      stream.markdown(`**Failed to reach SAP Built-in Support:** ${e?.message ?? e}\n`);
      return { errorDetails: { message: String(e?.message ?? e) } };
    }
    if (token.isCancellationRequested) {
      return {};
    }

    // Surface sources as clickable references in the side panel
    for (const s of result.sources.slice(0, maxSources)) {
      if (s.url) {
        try {
          stream.reference(vscode.Uri.parse(s.url));
        } catch {
          // ignore malformed URIs
        }
      }
    }

    stream.markdown(formatResult(result, maxSources));
    return {};
  };

  const participant = vscode.chat.createChatParticipant("sap-cpq-knowledge.assistant", handler);
  // Icon shown next to the participant name in the chat picker
  participant.iconPath = new vscode.ThemeIcon("book");
  participant.followupProvider = {
    provideFollowups(result) {
      // Suggest a search-only follow-up — useful if the AI declined
      if (result.errorDetails) {
        return [];
      }
      return [
        {
          prompt: "tax calculation",
          label: "📚 Search docs only (no AI)",
          command: "search",
        },
      ];
    },
  };
  return participant;
}

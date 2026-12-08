// Feasibility demo: a pi extension serving ranked retrieval out of an FTS5
// index that travels with nothing but the kernel's own node.
import { DatabaseSync } from "node:sqlite";
import { Type } from "typebox";

const INDEX = process.env.RAG_DEMO_INDEX || "/tmp/rag-demo/knowledge.sqlite";
const db = new DatabaseSync(INDEX, { readOnly: true });
const search = db.prepare(`
  SELECT c.path, c.line, c.heading, snippet(chunks_fts, 1, '[', ']', ' … ', 16) AS s
  FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
  WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?`);

export default function knowledgeSearch(pi) {
  pi.registerTool({
    name: "knowledge_search",
    label: "Knowledge search",
    description:
      "Ranked search over the project's documentation corpus. Returns file:line references and snippets. " +
      "Use it before answering a question about this project's own behaviour.",
    promptSnippet: "Ranked search over the project documentation corpus.",
    parameters: Type.Unsafe({
      type: "object",
      properties: {
        query: { type: "string", description: "Keywords or a question." },
        limit: { type: "integer", minimum: 1, maximum: 10, default: 5 },
      },
      required: ["query"],
    }),
    async execute(_id, params) {
      const terms = String(params.query || "")
        .replace(/[^\p{L}\p{N} ]/gu, " ")
        .trim()
        .split(/\s+/)
        .filter(Boolean)
        .map((word) => `"${word.replace(/"/g, "")}"`)
        .join(" OR ");
      if (!terms) return { content: [{ type: "text", text: "empty query" }], details: {} };
      const rows = search.all(terms, Math.min(Math.max(Number(params.limit) || 5, 1), 10));
      const text = rows.length
        ? rows.map((row) => `${row.path}:${row.line} (${row.heading})\n${row.s}`).join("\n---\n")
        : "no matches";
      return { content: [{ type: "text", text }], details: { hits: rows.length } };
    },
  });
}

// Problem reports of Inquiline Native, sent by people on purpose (Report a Problem… in the app).
// A report is a .tar.xz of text files. It is kept for 30 days under a short code and can only be read by the developer.
// The sender's address is used to limit the rate and is not stored.
export interface Env {
  REPORTS: KVNamespace;
  REPORT_LIMIT: { limit(o: { key: string }): Promise<{ success: boolean }> };
}

const LARGEST = 10_500_000, KEEP_SECONDS = 30 * 86400;
const LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";       // none that look alike
const reply = (status: number, body: object) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    if (new URL(req.url).pathname !== "/report" || req.method !== "POST") return reply(404, { error: "not found" });
    const ok = await env.REPORT_LIMIT.limit({ key: req.headers.get("CF-Connecting-IP") ?? "x" });
    if (!ok.success) return reply(429, { error: "Too many reports. Try again in a minute." });
    if (Number(req.headers.get("Content-Length") ?? LARGEST + 1) > LARGEST) return reply(413, { error: "The report is too large." });
    const data = await req.arrayBuffer();
    const magic = new Uint8Array(data.slice(0, 6));
    if (data.byteLength > LARGEST || ![0xfd, 0x37, 0x7a, 0x58, 0x5a, 0].every((b, i) => magic[i] === b)) return reply(400, { error: "This is not a report." });
    const code = Array.from(crypto.getRandomValues(new Uint8Array(8)), (n) => LETTERS[n % LETTERS.length]).join("");
    const version = (req.headers.get("User-Agent") ?? "").replace(/[^\w ./()-]/g, "").slice(0, 60);
    await env.REPORTS.put("r:" + code, data, { expirationTtl: KEEP_SECONDS, metadata: { at: Date.now(), size: data.byteLength, version } });
    return reply(200, { code });
  },
} satisfies ExportedHandler<Env>;

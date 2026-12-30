import { NextResponse } from "next/server";
import { requireDashboardAuth } from "@/lib/admin/requireAdmin.js";

export const dynamic = "force-dynamic";

const RULES = [
  ["GET", /^\/(status|packages|tiers|tiers\/effective|orders|keys|reports)$/],
  ["POST", /^\/keys$/],
  ["PATCH", /^\/packages\/[a-z0-9]{1,20}$/],
  ["PUT", /^\/tiers\/[a-z]{1,10}$/],
  ["POST", /^\/orders\/[0-9]{1,20}\/(approve|reject)$/],
  ["POST", /^\/keys\/[0-9a-f-]{36}\/(extend|delete)$/],
];

const json = (body, status) => NextResponse.json(body, { status });

async function proxy(request, { params }) {
  if (!(await requireDashboardAuth())) return json({ error: "Unauthorized" }, 401);

  const base = process.env.BOT_ADMIN_URL;
  const token = process.env.BOT_ADMIN_TOKEN;
  if (!base || !token) return json({ error: "Bot admin belum dikonfigurasi" }, 503);

  const path = "/" + ((await params).path || []).join("/");
  if (!RULES.some(([method, re]) => method === request.method && re.test(path))) {
    return json({ error: "Not found" }, 404);
  }

  const hasBody = request.method !== "GET";
  try {
    const upstream = await fetch(`${base}${path}${new URL(request.url).search}`, {
      method: request.method,
      headers: { "X-Bot-Admin-Token": token, "Content-Type": "application/json" },
      body: hasBody ? await request.text() : undefined,
      signal: AbortSignal.timeout(20000),
      cache: "no-store",
    });
    const text = await upstream.text();
    return new NextResponse(text, {
      status: upstream.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return json({ error: "Bot tidak bisa dihubungi" }, 502);
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;

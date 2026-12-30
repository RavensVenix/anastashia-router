"use client";

import { useCallback, useEffect, useState } from "react";
import { Card, Button, ConfirmModal } from "@/shared/components";

const TIERS = ["all", "starter", "plus", "pro"];

async function botFetch(path, { method = "GET", body } = {}) {
  const res = await fetch(`/api/admin/bot${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.error || `HTTP ${res.status}`);
  return data;
}

const rupiah = (n) => `Rp${Number(n || 0).toLocaleString("id-ID")}`;
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString() : "-");
const fmtDur = (p) => (p.kind === "unli" ? (p.hours < 24 ? `${p.hours} jam` : `${p.hours / 24} hari`) : `${Number(p.tokens).toLocaleString("id-ID")} token`);
const fmtUptime = (s) => `${Math.floor(s / 3600)}j ${Math.floor((s % 3600) / 60)}m`;
const inputCls = "h-9 w-full rounded-lg border border-border bg-bg px-3 text-sm text-text-main";

export default function BotPanel() {
  const [status, setStatus] = useState(null);
  const [reports, setReports] = useState(null);
  const [effective, setEffective] = useState({});
  const [packages, setPackages] = useState([]);
  const [tiers, setTiers] = useState({});
  const [tierText, setTierText] = useState({});
  const [orders, setOrders] = useState([]);
  const [keys, setKeys] = useState([]);
  const [editId, setEditId] = useState(null);
  const [draft, setDraft] = useState({});
  const [newPkg, setNewPkg] = useState("");
  const [newKey, setNewKey] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(null);

  const loadAll = useCallback(async () => {
    try {
      const [s, p, t, o, k, r, eff] = await Promise.all([
        botFetch("/status"), botFetch("/packages"), botFetch("/tiers"), botFetch("/orders?limit=30"), botFetch("/keys"), botFetch("/reports"), botFetch("/tiers/effective"),
      ]);
      setError("");
      setReports(r);
      setEffective(Object.fromEntries(eff.map((x) => [x.tier, x])));
      setStatus(s);
      setPackages(p);
      setTiers(t);
      setTierText(Object.fromEntries(TIERS.map((x) => [x, (t[x] || []).join("\n")])));
      setOrders(o);
      setKeys(k);
      setNewPkg((cur) => cur || p[0]?.id || "");
    } catch (e) {
      setError(`Bot: ${e.message}`);
    }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { loadAll(); }, [loadAll]);

  async function run(fn, ok) {
    setBusy(true);
    setNotice("");
    try {
      const out = await fn();
      setNotice(ok);
      await loadAll();
      return out;
    } catch (e) {
      setNotice(`Gagal: ${e.message}`);
      return null;
    } finally {
      setBusy(false);
    }
  }

  const startEdit = (p) => {
    setEditId(p.id);
    setDraft({ name: p.name, price: p.price, hours: p.hours ?? "", tokens: p.tokens ?? "", rpm: p.rpm, concurrent: p.concurrent });
  };

  const savePackage = (p) => {
    const body = { name: draft.name, price: Number(draft.price), rpm: Number(draft.rpm), concurrent: Number(draft.concurrent) };
    if (p.kind === "unli") body.hours = Number(draft.hours);
    else body.tokens = Number(draft.tokens);
    setPending({
      title: `Simpan ${p.name}?`,
      message: `Perubahan langsung berlaku untuk pembelian berikutnya. Key yang sudah terbit tidak berubah.`,
      run: async () => {
        await run(() => botFetch(`/packages/${p.id}`, { method: "PATCH", body }), `Paket ${p.name} tersimpan.`);
        setEditId(null);
      },
    });
  };

  const saveTier = (tier) => {
    const models = tierText[tier].split("\n").map((x) => x.trim()).filter(Boolean);
    setPending({
      title: `Simpan model tier ${tier}?`,
      message: `${models.length} model. Model yang tidak ada di router akan ditolak.`,
      run: () => run(() => botFetch(`/tiers/${tier}`, { method: "PUT", body: { models } }), `Tier ${tier} tersimpan.`),
    });
  };

  const orderAction = (o, action) => setPending({
    title: `${action === "approve" ? "Approve" : "Tolak"} order #${o.id}?`,
    message: action === "approve"
      ? `Key akan dibuat dan dikirim ke ${o.username ? "@" + o.username : o.user_id}. Pastikan pembayaran sudah masuk.`
      : `Order akan ditolak dan QRIS-nya dibatalkan.`,
    run: () => run(() => botFetch(`/orders/${o.id}/${action}`, { method: "POST" }), `Order #${o.id} ${action === "approve" ? "di-approve" : "ditolak"}.`),
  });

  const createKey = () => setPending({
    title: "Buat key baru?",
    message: `Key untuk paket ${packages.find((p) => p.id === newPkg)?.name || newPkg} akan dibuat sekarang.`,
    run: async () => {
      const k = await run(() => botFetch("/keys", { method: "POST", body: { pkg: newPkg } }), "Key dibuat.");
      if (k) setNewKey(k);
    },
  });

  const extendKey = (k, hours) => setPending({
    title: `Perpanjang ${k.name}?`,
    message: `Tambah ${hours / 24} hari dari masa aktif sekarang.`,
    run: () => run(() => botFetch(`/keys/${k.id}/extend`, { method: "POST", body: { hours } }), `${k.name} diperpanjang.`),
  });

  const deleteKey = (k) => setPending({
    title: `Hapus ${k.name}?`,
    message: "Key dihapus dari 9router dan dilepas dari akun user. Tidak bisa dibatalkan.",
    run: () => run(() => botFetch(`/keys/${k.id}/delete`, { method: "POST" }), `${k.name} dihapus.`),
  });

  return (
    <section role="tabpanel" id="admin-panel-bot" aria-labelledby="admin-tab-bot" className="flex min-w-0 flex-col gap-4">
      {error && <Card><p className="text-sm text-red-500" role="alert">{error}</p></Card>}
      {notice && <Card><p className="text-sm text-text-main" role="status">{notice}</p></Card>}

      <Card title="Status bot" subtitle="Telegram seller bot di VPS Tencent" action={<Button variant="secondary" size="sm" icon="refresh" onClick={loadAll}>Refresh</Button>}>
        {status ? (
          <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
            <div><p className="text-text-muted">Uptime</p><p className="font-semibold text-text-main">{fmtUptime(status.uptime_s)}</p></div>
            <div><p className="text-text-muted">Terdaftar</p><p className="font-semibold text-text-main">{status.registered}</p></div>
            <div><p className="text-text-muted">Online</p><p className="font-semibold text-text-main">{status.online}</p></div>
            <div><p className="text-text-muted">Request hari ini</p><p className="font-semibold text-text-main">{status.requests_today}</p></div>
            <div><p className="text-text-muted">Order menunggu</p><p className="font-semibold text-text-main">{status.pending_orders}</p></div>
            <div><p className="text-text-muted">Router</p><p className={`font-semibold ${status.router_ok ? "text-green-500" : "text-red-500"}`}>{status.router_ok ? "Terhubung" : "Putus"}</p></div>
          </div>
        ) : <p className="text-sm text-text-muted">Memuat…</p>}
      </Card>

      <Card title="Laporan" subtitle={reports ? `Hari ini (${reports.today_date}, WITA)` : "Memuat…"}>
        {reports ? (
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
              <div><p className="text-text-muted">Pendapatan hari ini</p><p className="font-semibold text-text-main">{rupiah(reports.today.revenue)}</p></div>
              <div><p className="text-text-muted">Transaksi hari ini</p><p className="font-semibold text-text-main">{reports.today.transactions}</p></div>
              <div><p className="text-text-muted">Pembeli hari ini</p><p className="font-semibold text-text-main">{reports.today.buyers}</p></div>
              <div><p className="text-text-muted">Order menunggu</p><p className="font-semibold text-text-main">{reports.pending_orders}</p></div>
              <div><p className="text-text-muted">Total pendapatan</p><p className="font-semibold text-text-main">{rupiah(reports.all_time.revenue)}</p></div>
              <div><p className="text-text-muted">Total transaksi</p><p className="font-semibold text-text-main">{reports.all_time.transactions}</p></div>
              <div><p className="text-text-muted">Total pembeli</p><p className="font-semibold text-text-main">{reports.all_time.buyers}</p></div>
              <div><p className="text-text-muted">Key manual</p><p className="font-semibold text-text-main">{reports.manual_keys_all_time}</p></div>
            </div>

            <div>
              <p className="mb-2 text-xs font-semibold text-text-muted">Status order hari ini</p>
              <p className="text-sm text-text-main">
                {Object.keys(reports.today_status).length
                  ? Object.entries(reports.today_status).map(([st, n]) => `${st} ${n}`).join(" · ")
                  : "Belum ada order hari ini"}
              </p>
            </div>

            <div>
              <p className="mb-2 text-xs font-semibold text-text-muted">Per paket hari ini</p>
              {reports.per_package_today.length === 0 && <p className="text-sm text-text-muted">Belum ada penjualan.</p>}
              {reports.per_package_today.map((x) => (
                <div key={x.pkg} className="flex items-center justify-between border-b border-border-subtle py-2 text-sm last:border-0">
                  <span className="text-text-main">{x.name}</span>
                  <span className="text-text-muted">{x.transactions}x · {rupiah(x.revenue)}</span>
                </div>
              ))}
            </div>

            <div>
              <p className="mb-2 text-xs font-semibold text-text-muted">7 hari terakhir</p>
              <div className="flex flex-col gap-1">
                {reports.last_7_days.map((d) => (
                  <div key={d.date} className="flex items-center justify-between text-sm">
                    <span className="text-text-muted">{d.date}</span>
                    <span className="text-text-main">{rupiah(d.revenue)} · {d.transactions} trx · {d.buyers} pembeli</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : <p className="text-sm text-text-muted">Memuat…</p>}
      </Card>

      <Card title="Paket" subtitle="Harga, durasi, dan FUP per paket">
        <div className="flex flex-col gap-2">
          {packages.map((p) => (
            <div key={p.id} className="rounded-xl border border-border-subtle p-3">
              {editId === p.id ? (
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  <input className={inputCls} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} aria-label="Nama" />
                  <input className={inputCls} type="number" value={draft.price} onChange={(e) => setDraft({ ...draft, price: e.target.value })} aria-label="Harga" />
                  {p.kind === "unli"
                    ? <input className={inputCls} type="number" value={draft.hours} onChange={(e) => setDraft({ ...draft, hours: e.target.value })} aria-label="Jam" />
                    : <input className={inputCls} type="number" value={draft.tokens} onChange={(e) => setDraft({ ...draft, tokens: e.target.value })} aria-label="Token" />}
                  <input className={inputCls} type="number" value={draft.rpm} onChange={(e) => setDraft({ ...draft, rpm: e.target.value })} aria-label="RPM" />
                  <input className={inputCls} type="number" value={draft.concurrent} onChange={(e) => setDraft({ ...draft, concurrent: e.target.value })} aria-label="Concurrent" />
                  <div className="flex gap-2">
                    <Button size="sm" onClick={() => savePackage(p)} disabled={busy}>Simpan</Button>
                    <Button size="sm" variant="secondary" onClick={() => setEditId(null)}>Batal</Button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold text-text-main">{p.name} <span className="text-xs text-text-muted">({p.id})</span></p>
                    <p className="text-xs text-text-muted">{rupiah(p.price)} · {fmtDur(p)} · {p.rpm} RPM · {p.concurrent} concurrent · tier {p.tier}</p>
                  </div>
                  <Button size="sm" variant="secondary" onClick={() => startEdit(p)}>Edit</Button>
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card title="Model per tier" subtitle="Satu model per baris. Tier lain mewarisi tier di bawahnya.">
        <div className="flex flex-col gap-3">
          {TIERS.map((tier) => (
            <div key={tier} className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <p className="text-sm font-semibold text-text-main">{tier} <span className="text-xs text-text-muted">({effective[tier]?.total_names ?? (tiers[tier] || []).length} model di paket)</span></p>
                <Button size="sm" variant="secondary" onClick={() => saveTier(tier)} disabled={busy}>Simpan</Button>
              </div>
              {effective[tier]?.inherited?.length > 0 && (
                <p className="text-xs text-text-muted">Diwarisi dari tier bawah (tidak diedit di sini): {effective[tier].inherited.map((m) => m.split("/").pop()).join(", ")}</p>
              )}
              <textarea
                className="min-h-24 w-full rounded-lg border border-border bg-bg p-2 font-mono text-xs text-text-main"
                value={tierText[tier] ?? ""}
                onChange={(e) => setTierText({ ...tierText, [tier]: e.target.value })}
                aria-label={`Model tier ${tier}`}
              />
            </div>
          ))}
        </div>
      </Card>

      <Card title="Order" subtitle="30 order terakhir">
        <div className="flex flex-col gap-2">
          {orders.length === 0 && <p className="text-sm text-text-muted">Belum ada order.</p>}
          {orders.map((o) => (
            <div key={o.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border-subtle p-3">
              <div className="min-w-0 text-sm">
                <p className="font-semibold text-text-main">#{o.id} · {o.pkg_name} · {rupiah(o.price)}</p>
                <p className="text-xs text-text-muted">{o.username ? "@" + o.username : o.user_id} · {o.status} · {fmtTime(o.created)}</p>
              </div>
              <div className="flex gap-2">
                {o.approvable && <Button size="sm" variant="success" onClick={() => orderAction(o, "approve")} disabled={busy}>Approve</Button>}
                {o.rejectable && <Button size="sm" variant="danger" onClick={() => orderAction(o, "reject")} disabled={busy}>Tolak</Button>}
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card title="Key" subtitle="Buat, perpanjang, atau hapus key">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <select className="h-9 rounded-lg border border-border bg-bg px-3 text-sm text-text-main" value={newPkg} onChange={(e) => setNewPkg(e.target.value)} aria-label="Paket key baru">
            {packages.map((p) => <option key={p.id} value={p.id}>{p.name} · {fmtDur(p)}</option>)}
          </select>
          <Button size="sm" onClick={createKey} disabled={busy || !newPkg}>Buat key</Button>
        </div>
        {newKey && (
          <div className="mb-4 rounded-xl border border-green-500/30 p-3 text-sm">
            <p className="text-text-muted">Key {newKey.name} (tampil sekali):</p>
            <code className="break-all font-mono text-xs text-text-main">{newKey.key}</code>
            <div className="mt-2"><Button size="xs" variant="secondary" onClick={() => setNewKey(null)}>Tutup</Button></div>
          </div>
        )}
        <div className="flex flex-col gap-2">
          {keys.length === 0 && <p className="text-sm text-text-muted">Belum ada key.</p>}
          {keys.map((k) => (
            <div key={k.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border-subtle p-3">
              <div className="min-w-0 text-sm">
                <p className="font-semibold text-text-main">{k.name} <span className={k.isActive ? "text-green-500" : "text-red-500"}>{k.isActive ? "aktif" : "nonaktif"}</span></p>
                <p className="text-xs text-text-muted">
                  {k.quota ? `kuota ${Number(k.quotaUsed || 0).toLocaleString("id-ID")} / ${Number(k.quota).toLocaleString("id-ID")}` : `s/d ${fmtTime(k.expiresAt)}`} · {k.models} model · {k.rpm ?? "-"} RPM
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {!k.quota && (
                  <>
                    <Button size="xs" variant="secondary" onClick={() => extendKey(k, 24)} disabled={busy}>+1 hari</Button>
                    <Button size="xs" variant="secondary" onClick={() => extendKey(k, 168)} disabled={busy}>+7 hari</Button>
                  </>
                )}
                <Button size="xs" variant="danger" onClick={() => deleteKey(k)} disabled={busy}>Hapus</Button>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <ConfirmModal
        isOpen={!!pending}
        onClose={() => setPending(null)}
        onConfirm={async () => {
          const job = pending;
          setPending(null);
          if (job) await job.run();
        }}
        title={pending?.title || "Konfirmasi"}
        message={pending?.message || ""}
        confirmText="Ya, lanjut"
        loading={busy}
      />
    </section>
  );
}

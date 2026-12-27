"use client";

import React, { useCallback, useEffect, useState } from "react";

// --- Section 1: Types & API Base URL ---
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

interface Metrics {
  total_shipments: number;
  contacted: number;
  rescued: number;
  rto: number;
  opted_out: number;
  human_takeover: number;
  rescued_pct: number;
  avg_resolve_seconds: number;
  total_cost_inr: number;
  cost_per_rescued_inr: number;
}

interface Shipment {
  awb: string;
  brand: string;
  reason_code: string;
  courier_remark: string;
  cod_amount: number;
  customer_name: string;
  status: string;
  outcome_action: string | null;
  outcome: Record<string, unknown> | null;
  address: { line1?: string; city?: string; pincode?: string };
  conversation_id: string | null;
  human_takeover: number | null;
  language: string | null;
}

interface Message {
  id: number;
  sender: "agent" | "customer" | "human_ops";
  text: string;
  created_at: string;
}

interface TimelineEvent {
  id: number;
  event_type: string;
  detail: string;
  created_at: string;
}

interface ShipmentDetail {
  shipment: Shipment;
  conversation: {
    id: string;
    status: string;
    human_takeover: number;
    reminder_sent: number;
    language: string;
    cost_inr: number;
  } | null;
  messages: Message[];
  timeline: TimelineEvent[];
}

const STATUS_BADGE: Record<string, string> = {
  open: "bg-amber-100 text-amber-800 border-amber-200",
  rescued: "bg-emerald-100 text-emerald-800 border-emerald-200",
  rto: "bg-rose-100 text-rose-800 border-rose-200",
  opted_out: "bg-slate-200 text-slate-700 border-slate-300",
};

export default function OpsConsolePage() {
  // --- Section 2: Component State & Data Loaders ---
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [selectedAwb, setSelectedAwb] = useState<string | null>(null);
  const [detail, setDetail] = useState<ShipmentDetail | null>(null);

  const [statusFilter, setStatusFilter] = useState<string>("");
  const [reasonFilter, setReasonFilter] = useState<string>("");
  const [languageHint, setLanguageHint] = useState<string>("en");
  const [replyText, setReplyText] = useState<string>("");
  const [loadingSync, setLoadingSync] = useState(false);
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set("status", statusFilter);
      if (reasonFilter) params.set("reason_code", reasonFilter);

      const [mRes, sRes] = await Promise.all([
        fetch(`${API_BASE}/api/ops/metrics`),
        fetch(`${API_BASE}/api/ops/shipments?${params.toString()}`),
      ]);
      if (mRes.ok) setMetrics(await mRes.json());
      if (sRes.ok) {
        const data = await sRes.json();
        setShipments(data.shipments || []);
      }
    } catch {
      setErrorMsg("Cannot reach backend API. Make sure FastAPI is running.");
    }
  }, [statusFilter, reasonFilter]);

  const loadDetail = useCallback(async (awb: string) => {
    const res = await fetch(`${API_BASE}/api/ops/shipments/${awb}`);
    if (res.ok) {
      setDetail(await res.json());
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  useEffect(() => {
    if (selectedAwb) loadDetail(selectedAwb);
  }, [selectedAwb, loadDetail]);

  // --- Section 3: Interactive Actions (Sync, Chat, Takeover, Reminder) ---
  async function handleSyncNdrs() {
    setLoadingSync(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/ops/sync?limit=25`, { method: "POST" });
      if (!res.ok) throw new Error(await res.text());
      await loadDashboard();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Sync failed");
    } finally {
      setLoadingSync(false);
    }
  }

  async function handleStartChat(awb: string) {
    setSending(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/ops/shipments/${awb}/start-chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ language: languageHint }),
      });
      if (!res.ok) throw new Error(await res.text());
      await Promise.all([loadDetail(awb), loadDashboard()]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start chat");
    } finally {
      setSending(false);
    }
  }

  async function handleSendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!detail?.conversation || !replyText.trim()) return;
    setSending(true);
    setErrorMsg(null);
    const convId = detail.conversation.id;
    const isHumanMode = Boolean(detail.conversation.human_takeover);
    const endpoint = isHumanMode
      ? `${API_BASE}/api/ops/conversations/${convId}/human-message`
      : `${API_BASE}/api/ops/conversations/${convId}/customer-message`;

    try {
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: replyText.trim() }),
      });
      if (!res.ok) throw new Error(await res.text());
      setReplyText("");
      await Promise.all([loadDetail(detail.shipment.awb), loadDashboard()]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Message failed");
    } finally {
      setSending(false);
    }
  }

  async function handleToggleTakeover() {
    if (!detail?.conversation) return;
    const nextState = !detail.conversation.human_takeover;
    await fetch(`${API_BASE}/api/ops/conversations/${detail.conversation.id}/takeover`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: nextState }),
    });
    await Promise.all([loadDetail(detail.shipment.awb), loadDashboard()]);
  }

  async function handleSendReminder() {
    if (!detail?.conversation) return;
    await fetch(`${API_BASE}/api/ops/conversations/${detail.conversation.id}/reminder`, {
      method: "POST",
    });
    await Promise.all([loadDetail(detail.shipment.awb), loadDashboard()]);
  }

  // --- Section 4: Page Layout (KPI Header + 3-Column Ops Console) ---
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Top Bar & KPIs */}
      <header className="bg-white border-b border-slate-200 px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-xl font-bold text-slate-900">
              Dellivery NDR Rescue — Ops Console
            </h1>
            <p className="text-xs text-slate-500">
              Multilingual AI WhatsApp Agent • Idempotent TMS Write-Back • Human Takeover
            </p>
          </div>
          <button
            onClick={handleSyncNdrs}
            disabled={loadingSync}
            className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium disabled:opacity-50 cursor-pointer"
          >
            {loadingSync ? "Syncing TMS..." : "Sync NDRs from TMS"}
          </button>
        </div>

        {errorMsg && (
          <div className="mt-3 p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs">
            {errorMsg}
          </div>
        )}

        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 mt-4">
          <KpiCard label="Total NDRs" value={metrics?.total_shipments ?? 0} />
          <KpiCard label="Contacted" value={metrics?.contacted ?? 0} />
          <KpiCard label="Rescued %" value={`${metrics?.rescued_pct ?? 0}%`} highlight />
          <KpiCard label="RTOs" value={metrics?.rto ?? 0} />
          <KpiCard label="Human Takeovers" value={metrics?.human_takeover ?? 0} />
          <KpiCard
            label="Cost / Rescued"
            value={`₹${(metrics?.cost_per_rescued_inr ?? 0).toFixed(2)}`}
            highlight
          />
        </div>
      </header>

      {/* Main 3-Column Workspace */}
      <main className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 p-4 max-w-[1600px] w-full mx-auto">
        {/* Left Column: Shipment Queue & Filters */}
        <section className="lg:col-span-4 bg-white rounded-xl border border-slate-200 flex flex-col overflow-hidden h-[75vh]">
          <div className="p-3 border-b border-slate-200 flex gap-2 bg-slate-50">
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="flex-1 text-xs border border-slate-300 rounded-lg px-2 py-1.5 bg-white"
            >
              <option value="">All Statuses</option>
              <option value="open">Open</option>
              <option value="rescued">Rescued</option>
              <option value="rto">RTO</option>
              <option value="opted_out">Opted Out</option>
            </select>
            <select
              value={reasonFilter}
              onChange={(e) => setReasonFilter(e.target.value)}
              className="flex-1 text-xs border border-slate-300 rounded-lg px-2 py-1.5 bg-white"
            >
              <option value="">All Reasons</option>
              <option value="CUSTOMER_NOT_REACHABLE">Unreachable</option>
              <option value="ADDRESS_ISSUE">Address Issue</option>
              <option value="COD_NOT_READY">COD Not Ready</option>
              <option value="CUSTOMER_REFUSED">Refused</option>
            </select>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
            {shipments.length === 0 ? (
              <div className="p-6 text-center text-sm text-slate-500">
                No shipments yet. Click <strong>Sync NDRs from TMS</strong> above to load sample NDRs.
              </div>
            ) : (
              shipments.map((s) => (
                <button
                  key={s.awb}
                  onClick={() => setSelectedAwb(s.awb)}
                  className={`w-full text-left p-3 hover:bg-slate-50 transition cursor-pointer ${
                    selectedAwb === s.awb ? "bg-emerald-50/70 border-l-4 border-emerald-600" : ""
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-semibold text-slate-800">{s.awb}</span>
                    <span
                      className={`text-[10px] px-2 py-0.5 rounded-full border font-medium ${
                        STATUS_BADGE[s.status] || "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {s.status.toUpperCase()}
                    </span>
                  </div>
                  <div className="mt-1 text-sm font-medium text-slate-900">
                    {s.customer_name} • <span className="text-slate-500">{s.brand}</span>
                  </div>
                  <div className="mt-0.5 flex items-center justify-between text-xs text-slate-500">
                    <span>{s.reason_code}</span>
                    <span>₹{s.cod_amount} COD</span>
                  </div>
                </button>
              ))
            )}
          </div>
        </section>

        {/* Middle Column: WhatsApp-Style Chat */}
        <section className="lg:col-span-5 bg-white rounded-xl border border-slate-200 flex flex-col overflow-hidden h-[75vh]">
          {!detail ? (
            <div className="flex-1 flex items-center justify-center text-sm text-slate-400 p-6 text-center">
              Select a shipment on the left to view or simulate its WhatsApp conversation.
            </div>
          ) : (
            <>
              {/* Chat Header */}
              <div className="p-3 border-b border-slate-200 bg-emerald-700 text-white flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-semibold">{detail.shipment.customer_name}</div>
                  <div className="text-[11px] text-emerald-100">
                    {detail.shipment.awb} • {detail.shipment.brand}
                  </div>
                </div>
                {detail.conversation ? (
                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleSendReminder}
                      className="text-xs px-2.5 py-1 rounded bg-emerald-800 hover:bg-emerald-900 cursor-pointer"
                    >
                      Send Reminder
                    </button>
                    <button
                      onClick={handleToggleTakeover}
                      className={`text-xs px-2.5 py-1 rounded font-medium cursor-pointer ${
                        detail.conversation.human_takeover
                          ? "bg-amber-400 text-slate-900"
                          : "bg-white text-emerald-800"
                      }`}
                    >
                      {detail.conversation.human_takeover ? "Human Mode ON" : "Take Over"}
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <select
                      value={languageHint}
                      onChange={(e) => setLanguageHint(e.target.value)}
                      className="text-xs text-slate-900 bg-white rounded px-2 py-1"
                    >
                      <option value="en">English</option>
                      <option value="hinglish">Hinglish</option>
                      <option value="hi">Hindi</option>
                      <option value="ta">Tamil</option>
                    </select>
                    <button
                      onClick={() => handleStartChat(detail.shipment.awb)}
                      disabled={sending}
                      className="text-xs px-3 py-1 rounded bg-white text-emerald-800 font-semibold cursor-pointer"
                    >
                      Start AI Chat
                    </button>
                  </div>
                )}
              </div>

              {/* Chat Bubbles */}
              <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-[#efeae2]">
                {detail.messages.map((m) => {
                  const isCustomer = m.sender === "customer";
                  return (
                    <div
                      key={m.id}
                      className={`flex ${isCustomer ? "justify-end" : "justify-start"}`}
                    >
                      <div
                        className={`max-w-[80%] rounded-xl px-3.5 py-2 text-sm shadow-sm ${
                          isCustomer
                            ? "bg-[#d9fdd3] text-slate-900"
                            : m.sender === "human_ops"
                            ? "bg-amber-50 border border-amber-300 text-slate-900"
                            : "bg-white text-slate-900"
                        }`}
                      >
                        <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 mb-0.5">
                          {m.sender === "customer"
                            ? "Customer"
                            : m.sender === "human_ops"
                            ? "Human Ops"
                            : "AI Agent"}
                        </div>
                        <div>{m.text}</div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Message Input */}
              {detail.conversation && (
                <form
                  onSubmit={handleSendMessage}
                  className="p-3 border-t border-slate-200 bg-slate-50 flex gap-2"
                >
                  <input
                    type="text"
                    value={replyText}
                    onChange={(e) => setReplyText(e.target.value)}
                    placeholder={
                      detail.conversation.human_takeover
                        ? "Type a manual Human Ops reply..."
                        : "Simulate Customer reply (e.g. 'Tomorrow morning' or 'STOP')..."
                    }
                    className="flex-1 text-sm border border-slate-300 rounded-lg px-3 py-2 bg-white"
                  />
                  <button
                    type="submit"
                    disabled={sending || !replyText.trim()}
                    className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium disabled:opacity-50 cursor-pointer"
                  >
                    {sending ? "..." : "Send"}
                  </button>
                </form>
              )}
            </>
          )}
        </section>

        {/* Right Column: Shipment Details & Event Timeline */}
        <section className="lg:col-span-3 bg-white rounded-xl border border-slate-200 flex flex-col overflow-hidden h-[75vh]">
          <div className="p-3 border-b border-slate-200 bg-slate-50 font-semibold text-sm">
            Shipment & Timeline
          </div>
          {!detail ? (
            <div className="p-4 text-xs text-slate-400">No shipment selected.</div>
          ) : (
            <div className="flex-1 overflow-y-auto p-4 space-y-4 text-xs">
              <div className="space-y-1 bg-slate-50 p-3 rounded-lg border border-slate-200">
                <div>
                  <span className="text-slate-500">Reason:</span>{" "}
                  <span className="font-medium">{detail.shipment.reason_code}</span>
                </div>
                <div>
                  <span className="text-slate-500">Remark:</span> {detail.shipment.courier_remark}
                </div>
                <div>
                  <span className="text-slate-500">Address:</span>{" "}
                  {detail.shipment.address?.line1}, {detail.shipment.address?.city} -{" "}
                  {detail.shipment.address?.pincode}
                </div>
                {detail.shipment.outcome_action && (
                  <div className="pt-1 text-emerald-700 font-semibold">
                    Outcome: {detail.shipment.outcome_action}
                  </div>
                )}
              </div>

              <div>
                <h3 className="font-semibold text-slate-700 mb-2">Event Timeline</h3>
                <div className="space-y-2 border-l-2 border-emerald-200 pl-3">
                  {detail.timeline.map((ev) => (
                    <div key={ev.id} className="relative">
                      <div className="font-semibold text-slate-800">{ev.event_type}</div>
                      <div className="text-slate-600">{ev.detail}</div>
                      <div className="text-[10px] text-slate-400">
                        {new Date(ev.created_at).toLocaleTimeString()}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}

function KpiCard({
  label,
  value,
  highlight = false,
}: {
  label: string;
  value: string | number;
  highlight?: boolean;
}) {
  return (
    <div className="bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className={`text-lg font-bold ${highlight ? "text-emerald-700" : "text-slate-900"}`}>
        {value}
      </div>
    </div>
  );
}

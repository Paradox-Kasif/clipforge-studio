import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CalendarClock,
  Film,
  Image as ImageIcon,
  LayoutTemplate,
  MoreHorizontal,
  Radar,
  Radio,
  RefreshCw,
  Scissors,
  Settings,
  X,
} from "lucide-react";
import { api, createEventsSocket } from "./api/client";
import { ClipDetailDrawer } from "./components/ClipDetailDrawer";
import { LayoutDesigner } from "./pages/LayoutDesigner";
import { LiveControl } from "./pages/LiveControl";
import { ReviewQueue } from "./pages/ReviewQueue";
import { SchedulerPage } from "./pages/Scheduler";
import { SettingsPage } from "./pages/Settings";
import { ThumbnailStudio } from "./pages/ThumbnailStudio";
import { VodScanner } from "./pages/VodScanner";
import type {
  ChatMessageItem,
  ClipRecord,
  LayoutPreset,
  LiveStatus,
  ScanJobRecord,
  ScheduleResponse,
  SettingsPayload,
} from "./types";

export type TabId =
  | "live"
  | "clips"
  | "scheduler"
  | "layouts"
  | "thumbnails"
  | "scanner"
  | "settings";

export interface ToastItem {
  id: number;
  msg: string;
  tone: "ok" | "err";
  actionLabel?: string;
  onAction?: () => void;
}

const VALID_TABS: TabId[] = [
  "live",
  "clips",
  "scheduler",
  "layouts",
  "thumbnails",
  "scanner",
  "settings",
];

function parseHashState(): { tab: TabId; clipId: number | null } {
  const raw = window.location.hash.replace(/^#/, "");
  const [pathPart, queryPart] = raw.split("?");
  const tab: TabId = VALID_TABS.includes(pathPart as TabId) ? (pathPart as TabId) : "live";
  let clipId: number | null = null;
  if (queryPart) {
    const params = new URLSearchParams(queryPart);
    const parsed = Number(params.get("clip"));
    if (!Number.isNaN(parsed) && parsed > 0) clipId = parsed;
  }
  return { tab, clipId };
}

function writeHashState(tab: TabId, clipId: number | null) {
  const nextHash = clipId ? `#${tab}?clip=${clipId}` : `#${tab}`;
  if (window.location.hash !== nextHash) {
    window.history.replaceState(null, "", nextHash);
  }
}

export default function App() {
  const initial = parseHashState();
  const [tab, setTabState] = useState<TabId>(initial.tab);
  const [selectedClipId, setSelectedClipIdState] = useState<number | null>(initial.clipId);
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false);

  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [clips, setClips] = useState<ClipRecord[]>([]);
  const [presets, setPresets] = useState<LayoutPreset[]>([]);
  const [scanJobs, setScanJobs] = useState<ScanJobRecord[]>([]);
  const [scheduleData, setScheduleData] = useState<ScheduleResponse | null>(null);
  const [settingsPayload, setSettingsPayload] = useState<SettingsPayload | null>(null);
  const [chatFeed, setChatFeed] = useState<ChatMessageItem[]>([]);
  const [velocityHistory, setVelocityHistory] = useState<number[]>(Array(20).fill(0));
  const [wsConnected, setWsConnected] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastItem | null>(null);

  const setTab = useCallback((next: TabId) => {
    setTabState(next);
    setMobileMoreOpen(false);
    writeHashState(next, null);
    setSelectedClipIdState(null);
  }, []);

  const setSelectedClipId = useCallback(
    (nextId: number | null) => {
      setSelectedClipIdState(nextId);
      writeHashState(tab, nextId);
    },
    [tab]
  );

  useEffect(() => {
    const onHash = () => {
      const parsed = parseHashState();
      setTabState(parsed.tab);
      setSelectedClipIdState(parsed.clipId);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const notify = useCallback(
    (
      msg: string,
      tone: "ok" | "err" = "ok",
      action?: { label: string; onClick: () => void }
    ) => {
      const id = Date.now();
      setToast({
        id,
        msg,
        tone,
        actionLabel: action?.label,
        onAction: action?.onClick,
      });
      if (tone === "ok") {
        setTimeout(() => {
          setToast((curr) => (curr?.id === id ? null : curr));
        }, 5000);
      }
    },
    []
  );

  const refreshAll = useCallback(async () => {
    try {
      const [st, cl, pr, sj, sch, cfg] = await Promise.all([
        api.getLiveStatus(),
        api.listClips(),
        api.listLayouts(),
        api.listScanJobs(),
        api.getSchedule(),
        api.getSettings(),
      ]);
      setStatus(st);
      setClips(cl);
      setPresets(pr);
      setScanJobs(sj);
      setScheduleData(sch);
      setSettingsPayload(cfg);
      setLoadError(null);
      const mergedChat = [
        ...(st.chat.recent_messages || []),
        ...(st.kick_chat?.recent_messages || []),
      ];
      if (mergedChat.length) {
        setChatFeed(mergedChat.slice(-50));
      }
    } catch (err: any) {
      setLoadError(
        err?.message || "Could not connect to ClipForge backend on http://127.0.0.1:8000."
      );
    } finally {
      setInitialLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshAll();
    const poll = setInterval(() => {
      api
        .getLiveStatus()
        .then((st) => {
          setStatus(st);
          setLoadError(null);
        })
        .catch(() => {});
      api
        .listClips()
        .then((fresh) => {
          setClips((prev) => {
            const byId = new Map(prev.map((c) => [c.id, c]));
            return fresh.map((f) => {
              const old = byId.get(f.id);
              if (old && old.updated_at > f.updated_at) return old;
              return f;
            });
          });
        })
        .catch(() => {});
    }, 3000);
    return () => clearInterval(poll);
  }, [refreshAll]);

  // Real-time WebSocket event subscription
  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;

    const connect = () => {
      ws = createEventsSocket((msg) => {
        if (msg.type === "clip_created" || msg.type === "clip_updated") {
          const updated: ClipRecord = msg.data;
          setClips((prev) => {
            const exists = prev.some((c) => c.id === updated.id);
            return exists
              ? prev.map((c) => (c.id === updated.id ? updated : c))
              : [updated, ...prev];
          });
        } else if (msg.type === "clip_deleted") {
          setClips((prev) => prev.filter((c) => c.id !== msg.data.id));
        } else if (msg.type === "chat_message") {
          setChatFeed((prev) => [...prev.slice(-49), msg.data]);
        } else if (msg.type === "chat_velocity") {
          const val = Number(msg.data?.messages_per_10s || 0);
          setVelocityHistory((prev) => [...prev.slice(1), val]);
        } else if (msg.type === "scan_updated") {
          const updatedJob: ScanJobRecord = msg.data;
          setScanJobs((prev) => {
            const exists = prev.some((j) => j.id === updatedJob.id);
            return exists
              ? prev.map((j) => (j.id === updatedJob.id ? updatedJob : j))
              : [updatedJob, ...prev];
          });
        } else if (msg.type === "schedule_updated" || msg.type === "schedule_deleted") {
          api
            .getSchedule()
            .then((sch) => setScheduleData(sch))
            .catch(() => {});
        } else if (msg.type === "trigger_error") {
          notify(`Trigger error (${msg.data.trigger_source}): ${msg.data.error}`, "err");
        } else if (msg.type === "worker_status") {
          setStatus((prev) => (prev ? { ...prev, worker: msg.data } : prev));
        } else if (msg.type === "voice_status") {
          setStatus((prev) => (prev ? { ...prev, voice: msg.data } : prev));
        } else if (msg.type === "kick_chat_status") {
          setStatus((prev) => (prev ? { ...prev, kick_chat: msg.data } : prev));
        } else if (msg.type === "raw_replay_saved") {
          setStatus((prev) => (prev ? { ...prev, last_raw_replay: msg.data } : prev));
          notify(
            `Saved Raw OBS Replay (${msg.data.filename}, ${msg.data.size_mb} MB) — skipped auto-clipping.`
          );
        }
      });
      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => {
        setWsConnected(false);
        if (!closed) setTimeout(connect, 2500);
      };
    };

    connect();
    return () => {
      closed = true;
      ws?.close();
    };
  }, [notify]);

  const selectedClipIndex = clips.findIndex((c) => c.id === selectedClipId);
  const selectedClip = selectedClipIndex >= 0 ? clips[selectedClipIndex] : null;
  const readyCount = clips.filter((c) => c.status === "ready").length;
  const scheduledCount = (scheduleData?.posts || []).filter(
    (p) => p.status === "scheduled"
  ).length;

  const navGroups: {
    group: string;
    items: { id: TabId; label: string; icon: React.ComponentType<any>; badge?: number }[];
  }[] = [
    {
      group: "Broadcast",
      items: [{ id: "live", label: "Live Control", icon: Radio }],
    },
    {
      group: "Post-Stream",
      items: [
        { id: "clips", label: "Review Queue", icon: Film, badge: readyCount || undefined },
        {
          id: "scheduler",
          label: "Drip Scheduler",
          icon: CalendarClock,
          badge: scheduledCount || undefined,
        },
        { id: "scanner", label: "VOD Scanner", icon: Radar },
      ],
    },
    {
      group: "Studio",
      items: [
        { id: "layouts", label: "9:16 Layouts", icon: LayoutTemplate },
        { id: "thumbnails", label: "AI Thumbnails", icon: ImageIcon },
        { id: "settings", label: "Settings", icon: Settings },
      ],
    },
  ];

  const secondaryTabs: { id: TabId; label: string; icon: React.ComponentType<any> }[] = [
    { id: "scanner", label: "VOD Scanner", icon: Radar },
    { id: "layouts", label: "9:16 Layouts", icon: LayoutTemplate },
    { id: "thumbnails", label: "AI Thumbnails", icon: ImageIcon },
    { id: "settings", label: "Settings", icon: Settings },
  ];

  const isSecondaryActive = secondaryTabs.some((t) => t.id === tab);

  return (
    <div className="min-h-screen bg-obsidian-900 text-slate-100 flex flex-col md:flex-row">
      {/* Mobile Top Brand & Live Status Strip */}
      <header className="md:hidden sticky top-0 z-30 bg-obsidian-950/95 backdrop-blur border-b border-slate-800/90 px-4 py-3 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-lg bg-crimson-500 border border-crimson-400/50 flex items-center justify-center shrink-0">
            <Scissors className="w-4 h-4 text-white" />
          </div>
          <span className="text-sm font-extrabold tracking-tight text-white truncate">
            CLIPFORGE STUDIO
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0 text-xs font-mono">
          <span
            className={`px-2 py-0.5 rounded-full border ${
              status?.obs.connected
                ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                : "bg-obsidian-800 border-slate-700 text-slate-300"
            }`}
          >
            OBS {status?.obs.connected ? "ON" : "OFF"}
          </span>
          <span
            aria-label={wsConnected ? "Live events connected" : "Live events reconnecting"}
            className={`w-2.5 h-2.5 rounded-full ${
              wsConnected ? "bg-emerald-400" : "bg-amber-400 animate-pulse motion-reduce:animate-none"
            }`}
          />
        </div>
      </header>

      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-64 bg-obsidian-950 border-r border-slate-800/90 flex-col justify-between shrink-0 sticky top-0 h-screen">
        <div className="overflow-y-auto">
          <div className="px-5 py-5 flex items-center gap-3 border-b border-slate-800/90">
            <div className="w-9 h-9 rounded-lg bg-crimson-500 border border-crimson-400/40 flex items-center justify-center shrink-0">
              <Scissors className="w-5 h-5 text-white" />
            </div>
            <div className="min-w-0">
              <h1 className="text-sm font-extrabold tracking-tight text-white whitespace-nowrap">
                CLIPFORGE STUDIO
              </h1>
              <div className="text-xs text-slate-400 whitespace-nowrap">
                9:16 Stream Pipeline
              </div>
            </div>
          </div>

          <nav aria-label="Main navigation" className="p-3 space-y-4">
            {navGroups.map((grp) => (
              <div key={grp.group} className="space-y-1">
                <div className="px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  {grp.group}
                </div>
                {grp.items.map((item) => {
                  const Icon = item.icon;
                  const active = tab === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setTab(item.id)}
                      aria-current={active ? "page" : undefined}
                      className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-lg text-sm font-medium whitespace-nowrap transition ${
                        active
                          ? "bg-crimson-500/20 text-white border border-crimson-400/50"
                          : "text-slate-300 hover:text-white hover:bg-obsidian-800 border border-transparent"
                      }`}
                    >
                      <span className="flex items-center gap-2.5">
                        <Icon className={`w-4 h-4 ${active ? "text-crimson-400" : "text-slate-400"}`} />
                        {item.label}
                      </span>
                      {item.badge !== undefined && (
                        <span className="px-2 py-0.5 rounded-full bg-crimson-500 text-white text-xs font-mono font-bold tabular">
                          {item.badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
        </div>

        {/* Bottom Telemetry */}
        <div className="p-4 border-t border-slate-800/90 space-y-2 text-xs font-mono text-slate-300 tabular">
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-400">EVENTS</span>
            <span className={wsConnected ? "text-emerald-400" : "text-amber-300"}>
              ● {wsConnected ? "ONLINE" : "SYNCING"}
            </span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-400">ENCODER</span>
            <span className="text-cyan-300">
              {status ? status.encoder : initialLoading ? "Checking..." : "Unavailable"}
            </span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-400">OBS</span>
            <span className={status?.obs.connected ? "text-emerald-400" : "text-slate-400"}>
              {status?.obs.connected
                ? status.obs.replay_buffer_active
                  ? "BUFFER ON"
                  : "CONNECTED"
                : "OFFLINE"}
            </span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto px-4 py-5 md:px-8 md:py-7 pb-24 md:pb-8 max-w-[1460px] w-full mx-auto space-y-5">
        {loadError && (
          <div
            role="alert"
            className="p-3.5 rounded-xl bg-red-950/70 border border-red-500/40 flex flex-wrap items-center justify-between gap-3 text-sm text-red-100"
          >
            <div className="flex items-center gap-2.5">
              <AlertCircle className="w-4 h-4 text-red-300 shrink-0" />
              <span>{loadError}</span>
            </div>
            <button
              type="button"
              onClick={refreshAll}
              className="studio-btn-secondary text-xs py-1.5"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Retry Connection
            </button>
          </div>
        )}

        {tab === "live" && (
          <LiveControl
            status={status}
            clips={clips}
            settingsPayload={settingsPayload}
            initialLoading={initialLoading}
            chatFeed={chatFeed}
            velocityHistory={velocityHistory}
            onRefresh={refreshAll}
            onOpenClip={(c) => setSelectedClipId(c.id)}
            onNavigate={setTab}
            notify={notify}
          />
        )}
        {tab === "clips" && (
          <ReviewQueue
            clips={clips}
            initialLoading={initialLoading}
            settingsPayload={settingsPayload}
            onSelectClip={(c) => setSelectedClipId(c.id)}
            onRefresh={refreshAll}
            onNavigate={setTab}
            notify={notify}
          />
        )}
        {tab === "scheduler" && (
          <SchedulerPage
            clips={clips}
            scheduleData={scheduleData}
            settingsPayload={settingsPayload}
            onRefresh={refreshAll}
            onOpenClip={(c) => setSelectedClipId(c.id)}
            onNavigate={setTab}
            notify={notify}
          />
        )}
        {tab === "layouts" && (
          <LayoutDesigner
            presets={presets}
            initialLoading={initialLoading}
            onRefresh={refreshAll}
            notify={notify}
          />
        )}
        {tab === "thumbnails" && (
          <ThumbnailStudio
            clips={clips}
            settingsPayload={settingsPayload}
            onRefresh={refreshAll}
            notify={notify}
          />
        )}
        {tab === "scanner" && (
          <VodScanner
            jobs={scanJobs}
            presets={presets}
            onRefresh={refreshAll}
            onOpenReviewQueue={() => setTab("clips")}
            notify={notify}
          />
        )}
        {tab === "settings" && (
          <SettingsPage notify={notify} onSettingsSaved={refreshAll} />
        )}
      </main>

      {/* Mobile Bottom Thumb-Zone Navigation Bar */}
      <nav
        aria-label="Mobile navigation"
        className="md:hidden fixed bottom-0 inset-x-0 z-40 bg-obsidian-950/95 backdrop-blur border-t border-slate-800 grid grid-cols-4 px-1 py-1.5"
      >
        {(
          [
            { id: "live", label: "Live", icon: Radio },
            { id: "clips", label: "Review", icon: Film, badge: readyCount || undefined },
            {
              id: "scheduler",
              label: "Schedule",
              icon: CalendarClock,
              badge: scheduledCount || undefined,
            },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              aria-current={active ? "page" : undefined}
              className={`relative flex flex-col items-center justify-center gap-0.5 py-1.5 rounded-lg text-xs font-semibold transition ${
                active ? "text-white bg-crimson-500/20" : "text-slate-400"
              }`}
            >
              <Icon className={`w-4 h-4 ${active ? "text-crimson-400" : ""}`} />
              <span>{item.label}</span>
              {"badge" in item && item.badge !== undefined && (
                <span className="absolute top-1 right-3 px-1.5 py-0 rounded-full bg-crimson-500 text-white text-[10px] font-mono font-bold">
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}

        <button
          type="button"
          onClick={() => setMobileMoreOpen((v) => !v)}
          aria-expanded={mobileMoreOpen}
          className={`flex flex-col items-center justify-center gap-0.5 py-1.5 rounded-lg text-xs font-semibold transition ${
            isSecondaryActive || mobileMoreOpen
              ? "text-white bg-crimson-500/20"
              : "text-slate-400"
          }`}
        >
          <MoreHorizontal className="w-4 h-4" />
          <span>More</span>
        </button>
      </nav>

      {/* Mobile "More" Bottom Sheet */}
      {mobileMoreOpen && (
        <div
          className="md:hidden fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-end"
          onClick={() => setMobileMoreOpen(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="More studio tools"
            onClick={(e) => e.stopPropagation()}
            className="w-full bg-obsidian-850 border-t border-slate-700 rounded-t-2xl p-4 pb-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-white">Studio Tools</h2>
              <button
                type="button"
                onClick={() => setMobileMoreOpen(false)}
                aria-label="Close studio tools menu"
                className="p-1.5 rounded-lg text-slate-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              {secondaryTabs.map((item) => {
                const Icon = item.icon;
                const active = tab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setTab(item.id)}
                    className={`flex items-center gap-2.5 px-3.5 py-3 rounded-xl border text-sm font-semibold transition ${
                      active
                        ? "bg-crimson-500/20 border-crimson-400/50 text-white"
                        : "bg-obsidian-900 border-slate-800 text-slate-200"
                    }`}
                  >
                    <Icon className="w-4 h-4 text-crimson-400 shrink-0" />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </div>
            <div className="pt-2 border-t border-slate-800 flex items-center justify-between text-xs font-mono text-slate-300">
              <span>Encoder: {status?.encoder || "Checking..."}</span>
              <span>Events: {wsConnected ? "Online" : "Syncing"}</span>
            </div>
          </div>
        </div>
      )}

      {/* Clip Detail Studio Drawer */}
      {selectedClip && (
        <ClipDetailDrawer
          clip={selectedClip}
          presets={presets}
          settingsPayload={settingsPayload}
          hasPrev={selectedClipIndex > 0}
          hasNext={selectedClipIndex >= 0 && selectedClipIndex < clips.length - 1}
          onPrev={() => {
            if (selectedClipIndex > 0) setSelectedClipId(clips[selectedClipIndex - 1].id);
          }}
          onNext={() => {
            if (selectedClipIndex < clips.length - 1)
              setSelectedClipId(clips[selectedClipIndex + 1].id);
          }}
          onClose={() => setSelectedClipId(null)}
          onUpdated={(u) => setClips((prev) => prev.map((c) => (c.id === u.id ? u : c)))}
          onDeleted={(id) => {
            setClips((prev) => prev.filter((c) => c.id !== id));
            setSelectedClipId(null);
          }}
          notify={notify}
        />
      )}

      {/* Accessible Dismissible Toast */}
      {toast && (
        <div
          role={toast.tone === "err" ? "alert" : "status"}
          aria-live={toast.tone === "err" ? "assertive" : "polite"}
          className={`fixed bottom-20 md:bottom-5 right-4 left-4 md:left-auto z-[80] px-4 py-3 rounded-xl shadow-2xl border text-sm font-medium md:max-w-md flex items-start justify-between gap-3 ${
            toast.tone === "err"
              ? "bg-red-950/95 border-red-500/60 text-red-100"
              : "bg-emerald-950/95 border-emerald-500/60 text-emerald-100"
          }`}
        >
          <div className="space-y-1.5 min-w-0">
            <p className="leading-snug break-words">{toast.msg}</p>
            {toast.actionLabel && toast.onAction && (
              <button
                type="button"
                onClick={() => {
                  toast.onAction?.();
                  setToast(null);
                }}
                className="text-xs font-semibold underline underline-offset-2 text-white hover:text-cyan-200"
              >
                {toast.actionLabel}
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => setToast(null)}
            aria-label="Dismiss notification"
            className="p-1 rounded-md hover:bg-white/10 text-slate-200 shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}
    </div>
  );
}

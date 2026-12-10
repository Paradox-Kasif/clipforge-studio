import React, { useMemo, useRef, useState } from "react";
import {
  CalendarClock,
  CheckSquare,
  Download,
  Film,
  Flame,
  Instagram,
  Square,
  Trash2,
  Upload,
  Youtube,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import type { TabId } from "../App";
import type { ClipRecord, SettingsPayload } from "../types";

interface ReviewQueueProps {
  clips: ClipRecord[];
  initialLoading: boolean;
  settingsPayload: SettingsPayload | null;
  onSelectClip: (clip: ClipRecord) => void;
  onRefresh: () => void;
  onNavigate: (tab: TabId) => void;
  notify: (msg: string, tone?: "ok" | "err") => void;
}

const PROCESSING_STATUSES = new Set([
  "captured",
  "analyzing",
  "queued",
  "rendering",
  "publishing",
]);

function formatTrigger(source: ClipRecord["trigger_source"]): string {
  const map: Record<ClipRecord["trigger_source"], string> = {
    chat_clip: "Chat !clip",
    chat_spike: "Chat Hype",
    hotkey: "Hotkey",
    voice_clip: "Voice Clip",
    manual: "Manual",
    vod_scan: "VOD Scan",
    simulation: "Test Clip",
  };
  return map[source] || source;
}

export const ReviewQueue: React.FC<ReviewQueueProps> = ({
  clips,
  initialLoading,
  settingsPayload,
  onSelectClip,
  onRefresh,
  onNavigate,
  notify,
}) => {
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<"newest" | "hype">("newest");
  const [uploading, setUploading] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [batchAction, setBatchAction] = useState<null | "delete" | "schedule">(null);
  const [batchBusy, setBatchBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const counts = useMemo(() => {
    return {
      all: clips.length,
      ready: clips.filter((c) => c.status === "ready").length,
      processing: clips.filter((c) => PROCESSING_STATUSES.has(c.status)).length,
      published: clips.filter((c) => c.status === "published").length,
      failed: clips.filter((c) => c.status === "failed").length,
    };
  }, [clips]);

  const filtered = useMemo(
    () =>
      clips
        .filter((c) => {
          if (statusFilter === "all") return true;
          if (statusFilter === "processing") return PROCESSING_STATUSES.has(c.status);
          return c.status === statusFilter;
        })
        .sort((a, b) => (sortBy === "hype" ? b.hype_score - a.hype_score : b.id - a.id)),
    [clips, statusFilter, sortBy]
  );

  const toggleSelected = (id: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const clip = await api.uploadClip(file, file.name);
      notify(`Uploaded ${file.name} -> Clip #${clip.id} queued for 9:16 processing.`);
      onRefresh();
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleBatchDeleteConfirmed = async () => {
    setBatchBusy(true);
    try {
      const ids = Array.from(selectedIds);
      for (const id of ids) {
        await api.deleteClip(id);
      }
      setSelectedIds(new Set());
      notify(`Deleted ${ids.length} clip${ids.length === 1 ? "" : "s"}.`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBatchBusy(false);
      setBatchAction(null);
    }
  };

  const handleBatchScheduleConfirmed = async () => {
    setBatchBusy(true);
    try {
      const privacy = (
        settingsPayload?.settings.youtube_default_privacy || "unlisted"
      ) as "public" | "unlisted" | "private";
      const ids = Array.from(selectedIds);
      let queued = 0;
      for (const id of ids) {
        const clip = clips.find((c) => c.id === id);
        if (!clip?.rendered_path) continue;
        await api.scheduleClip({
          clip_id: id,
          platforms: ["youtube", "instagram"],
          privacy_status: privacy,
        });
        queued += 1;
      }
      setSelectedIds(new Set());
      notify(
        queued > 0
          ? `Scheduled ${queued} clip${queued === 1 ? "" : "s"} into upcoming peak slots (${privacy}).`
          : "Selected clips are not rendered yet."
      );
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBatchBusy(false);
      setBatchAction(null);
    }
  };

  const defaultPrivacy = settingsPayload?.settings.youtube_default_privacy || "unlisted";

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">Review Queue</h2>
          <p className="text-sm text-slate-300 mt-0.5">
            Preview rendered 9:16 clips, toggle per-clip effects, and publish or drip-schedule.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <input
            ref={fileRef}
            type="file"
            accept="video/*"
            onChange={handleUpload}
            className="hidden"
          />
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            disabled={uploading}
            className="studio-btn-primary text-xs whitespace-nowrap"
          >
            <Upload className="w-4 h-4" />
            {uploading ? "Uploading..." : "Import Local Clip"}
          </button>

          <label htmlFor="review-sort" className="sr-only">
            Sort clips
          </label>
          <select
            id="review-sort"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as any)}
            className="studio-input w-auto text-xs py-2"
          >
            <option value="newest">Sort: Newest</option>
            <option value="hype">Sort: Highest Hype</option>
          </select>
        </div>
      </div>

      {/* Filter Pills with Counts */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {(
            [
              { id: "all", label: `All (${counts.all})` },
              { id: "ready", label: `Ready (${counts.ready})` },
              { id: "processing", label: `Processing (${counts.processing})` },
              { id: "published", label: `Published (${counts.published})` },
              { id: "failed", label: `Failed (${counts.failed})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setStatusFilter(tab.id)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition tabular ${
                statusFilter === tab.id
                  ? "bg-crimson-500 text-white"
                  : "bg-obsidian-850 border border-slate-800 text-slate-300 hover:text-white"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {selectedIds.size > 0 && (
          <div className="flex flex-wrap items-center gap-2 px-3 py-1.5 rounded-lg bg-obsidian-850 border border-slate-700 text-xs">
            <span className="font-semibold text-white tabular">{selectedIds.size} selected</span>
            <button
              type="button"
              onClick={() => setBatchAction("schedule")}
              className="studio-btn-secondary text-xs py-1 px-2.5 text-cyan-200 border-cyan-500/40"
            >
              <CalendarClock className="w-3.5 h-3.5" /> Schedule Selected
            </button>
            <button
              type="button"
              onClick={() => setBatchAction("delete")}
              className="studio-btn-danger text-xs py-1 px-2.5"
            >
              <Trash2 className="w-3.5 h-3.5" /> Delete Selected
            </button>
            <button
              type="button"
              onClick={() => setSelectedIds(new Set())}
              className="text-slate-400 hover:text-white px-1"
            >
              Clear
            </button>
          </div>
        )}
      </div>

      {/* Clip Grid */}
      {initialLoading ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-5">
          {[1, 2, 3, 4].map((k) => (
            <div
              key={k}
              className="studio-card h-80 animate-pulse motion-reduce:animate-none"
            />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="studio-card p-10 text-center space-y-3">
          <Film className="w-10 h-10 mx-auto text-slate-400" />
          <p className="text-sm font-medium text-slate-200">No clips match this filter yet.</p>
          <p className="text-xs text-slate-400">
            Capture live from OBS, scan a past recording, or import a local gameplay clip.
          </p>
          <div className="flex flex-wrap justify-center gap-2 pt-1">
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="studio-btn-primary text-xs"
            >
              <Upload className="w-3.5 h-3.5" /> Import Local Clip
            </button>
            <button
              type="button"
              onClick={() => onNavigate("scanner")}
              className="studio-btn-secondary text-xs"
            >
              Open VOD Scanner
            </button>
            <button
              type="button"
              onClick={() => onNavigate("live")}
              className="studio-btn-secondary text-xs"
            >
              Go to Live Control
            </button>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-5">
          {filtered.map((clip) => {
            const isSelected = selectedIds.has(clip.id);
            return (
              <article
                key={clip.id}
                className={`studio-card overflow-hidden transition flex flex-col relative ${
                  isSelected
                    ? "border-crimson-400 ring-1 ring-crimson-400/50"
                    : "hover:border-slate-600"
                }`}
              >
                {/* Batch Selection Checkbox */}
                <button
                  type="button"
                  onClick={() => toggleSelected(clip.id)}
                  aria-label={isSelected ? `Deselect Clip #${clip.id}` : `Select Clip #${clip.id}`}
                  aria-pressed={isSelected}
                  className="absolute top-2.5 left-2.5 z-10 p-1.5 rounded-md bg-black/75 text-white hover:bg-black transition"
                >
                  {isSelected ? (
                    <CheckSquare className="w-4 h-4 text-crimson-400" />
                  ) : (
                    <Square className="w-4 h-4 text-slate-300" />
                  )}
                </button>

                {/* Primary Keyboard-Accessible Trigger */}
                <button
                  type="button"
                  onClick={() => onSelectClip(clip)}
                  className="text-left flex flex-col flex-1 group focus-visible:outline-none"
                >
                  {/* True 9:16 Thumbnail */}
                  <div className="relative w-full aspect-[9/16] max-h-[340px] bg-obsidian-950 overflow-hidden">
                    {clip.thumbnail_path ? (
                      <img
                        src={`/api/clips/${clip.id}/thumbnail?t=${encodeURIComponent(clip.updated_at)}`}
                        alt={clip.title || `Clip #${clip.id}`}
                        className="w-full h-full object-contain bg-black group-hover:scale-[1.02] transition duration-200"
                      />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-xs font-mono text-slate-300">
                        {clip.status.toUpperCase()} {clip.progress}%
                      </div>
                    )}

                    {/* Top-right status + hype */}
                    <div className="absolute top-2.5 right-2.5 flex items-center gap-1.5">
                      <span className="px-2 py-0.5 rounded-md bg-black/80 text-amber-200 font-mono text-xs font-bold inline-flex items-center gap-1 tabular">
                        <Flame className="w-3.5 h-3.5 text-crimson-400" />
                        {clip.hype_score}/100
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-md text-xs font-mono font-bold uppercase ${
                          clip.status === "ready"
                            ? "bg-emerald-500 text-slate-950"
                            : clip.status === "published"
                            ? "bg-cyan-400 text-slate-950"
                            : clip.status === "failed"
                            ? "bg-crimson-500 text-white"
                            : "bg-amber-400 text-slate-950"
                        }`}
                      >
                        {clip.status}
                      </span>
                    </div>

                    {/* Bottom tags & duration */}
                    <div className="absolute bottom-0 inset-x-0 bg-gradient-to-t from-black/90 via-black/45 to-transparent p-3 pt-8 flex items-end justify-between gap-2">
                      <div className="flex flex-wrap gap-1">
                        {(clip.valorant_tags || []).slice(0, 2).map((t) => (
                          <span
                            key={t}
                            className="px-1.5 py-0.5 rounded bg-black/75 text-xs font-mono text-slate-100"
                          >
                            {t}
                          </span>
                        ))}
                      </div>
                      <span className="text-xs font-mono text-slate-100 bg-black/75 px-2 py-0.5 rounded tabular">
                        {Math.max(0, clip.end_sec - clip.start_sec).toFixed(1)}s
                      </span>
                    </div>
                  </div>

                  {/* Card Footer */}
                  <div className="p-3.5 space-y-2.5 flex-1 flex flex-col justify-between w-full">
                    <div>
                      <h3 className="text-sm font-semibold text-white line-clamp-2 leading-snug group-hover:text-cyan-200 transition">
                        {clip.title || `Clip #${clip.id}`}
                      </h3>
                      <p className="text-xs font-mono text-slate-400 mt-1">
                        {formatTrigger(clip.trigger_source)} • {clip.triggered_by || "Auto"}
                      </p>
                    </div>

                    <div className="flex items-center justify-between pt-2 border-t border-slate-800/80 gap-2">
                      <div className="flex items-center gap-2 text-xs">
                        <span
                          className={`inline-flex items-center gap-1 ${
                            clip.youtube_status === "published"
                              ? "text-red-300 font-semibold"
                              : "text-slate-400"
                          }`}
                          title={`YouTube: ${clip.youtube_status}`}
                        >
                          <Youtube className="w-3.5 h-3.5" />
                          <span>{clip.youtube_status === "published" ? "YT Live" : "YT"}</span>
                        </span>
                        <span
                          className={`inline-flex items-center gap-1 ${
                            clip.instagram_status === "published"
                              ? "text-pink-300 font-semibold"
                              : "text-slate-400"
                          }`}
                          title={`Instagram: ${clip.instagram_status}`}
                        >
                          <Instagram className="w-3.5 h-3.5" />
                          <span>{clip.instagram_status === "published" ? "IG Live" : "IG"}</span>
                        </span>
                      </div>
                      <span className="text-xs text-crimson-400 font-semibold group-hover:underline">
                        Open Studio
                      </span>
                    </div>
                  </div>
                </button>

                {/* Quick Download Strip (Edited 9:16 & Raw Clip — outside primary button for valid HTML) */}
                <div className="px-3.5 py-2 border-t border-slate-800/80 bg-obsidian-950/50 flex items-center justify-between gap-2 text-xs">
                  {clip.rendered_path ? (
                    <a
                      href={`/api/clips/${clip.id}/download/edited`}
                      download
                      className="text-cyan-300 hover:text-cyan-200 font-semibold inline-flex items-center gap-1"
                    >
                      <Download className="w-3.5 h-3.5" /> Edited 9:16
                    </a>
                  ) : (
                    <span className="text-slate-500">Rendering...</span>
                  )}
                  <a
                    href={`/api/clips/${clip.id}/download/raw`}
                    download
                    className="text-slate-300 hover:text-white font-medium inline-flex items-center gap-1"
                  >
                    <Download className="w-3.5 h-3.5" /> Raw Clip
                  </a>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <ConfirmDialog
        open={batchAction === "delete"}
        title={`Delete ${selectedIds.size} Selected Clip${selectedIds.size === 1 ? "" : "s"}?`}
        description="This permanently removes the selected clips along with their rendered 9:16 videos and covers."
        confirmLabel="Delete Selected"
        tone="danger"
        busy={batchBusy}
        onConfirm={handleBatchDeleteConfirmed}
        onCancel={() => setBatchAction(null)}
      />

      <ConfirmDialog
        open={batchAction === "schedule"}
        title={`Schedule ${selectedIds.size} Selected Clip${selectedIds.size === 1 ? "" : "s"}?`}
        description="Each rendered clip will be spaced across your upcoming peak gaming slots."
        details={[
          { label: "Clips", value: String(selectedIds.size) },
          { label: "Platforms", value: "YouTube Shorts + Instagram Reels" },
          { label: "YouTube Privacy", value: String(defaultPrivacy).toUpperCase() },
        ]}
        confirmLabel="Confirm Schedule"
        busy={batchBusy}
        onConfirm={handleBatchScheduleConfirmed}
        onCancel={() => setBatchAction(null)}
      />
    </div>
  );
};

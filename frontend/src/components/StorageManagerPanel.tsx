import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckSquare,
  Film,
  FolderOpen,
  HardDrive,
  RefreshCw,
  Square,
  Trash2,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog, type ConfirmDetailRow } from "./ConfirmDialog";
import type { StorageClipMediaRow, StorageSummary } from "../types";

interface StorageManagerPanelProps {
  notify: (msg: string, tone?: "ok" | "err") => void;
  onDataChanged: () => void;
}

type ConfirmAction =
  | null
  | { kind: "temp" }
  | { kind: "orphans" }
  | { kind: "raw_keep_edited" }
  | { kind: "published"; mode: "media_only" | "delete_records" }
  | { kind: "replays"; filenames: string[]; mb: number }
  | { kind: "clip"; clip: StorageClipMediaRow; target: "raw" | "edited" | "both" | "record" };

function fmtSize(mb: number): string {
  if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
  return `${mb.toFixed(1)} MB`;
}

export const StorageManagerPanel: React.FC<StorageManagerPanelProps> = ({
  notify,
  onDataChanged,
}) => {
  const [summary, setSummary] = useState<StorageSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [selectedReplays, setSelectedReplays] = useState<Set<string>>(new Set());
  const [clipFilter, setClipFilter] = useState<"all" | "published" | "has_raw">("all");
  const [confirm, setConfirm] = useState<ConfirmAction>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getStorageSummary();
      setSummary(res);
      setSelectedReplays((prev) => {
        const valid = new Set(res.replays.map((r) => r.name));
        return new Set(Array.from(prev).filter((n) => valid.has(n)));
      });
    } catch (e: any) {
      notify(e.message || "Could not inspect local storage.", "err");
    } finally {
      setLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    load();
  }, [load]);

  const selectedReplayStats = useMemo(() => {
    if (!summary) return { count: 0, mb: 0 };
    const picked = summary.replays.filter((r) => selectedReplays.has(r.name));
    return {
      count: picked.length,
      mb: Number(picked.reduce((acc, r) => acc + r.size_mb, 0).toFixed(2)),
    };
  }, [summary, selectedReplays]);

  const filteredClips = useMemo(() => {
    if (!summary) return [];
    return summary.clips_media.filter((c) => {
      if (clipFilter === "published") return c.published;
      if (clipFilter === "has_raw") return c.raw_exists;
      return true;
    });
  }, [summary, clipFilter]);

  const toggleReplay = (name: string) => {
    setSelectedReplays((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const selectUnusedReplays = () => {
    if (!summary) return;
    setSelectedReplays(
      new Set(summary.replays.filter((r) => r.in_use_by_clip_ids.length === 0).map((r) => r.name))
    );
  };

  const selectOldReplays = () => {
    if (!summary) return;
    setSelectedReplays(
      new Set(summary.replays.filter((r) => r.age_hours >= 24).map((r) => r.name))
    );
  };

  const runConfirmed = async () => {
    if (!confirm) return;
    setBusy(true);
    try {
      if (confirm.kind === "temp") {
        const res = await api.cleanupTempCache();
        notify(`Cleared temp cache (${res.deleted_files} files, freed ${fmtSize(res.freed_mb)}).`);
      } else if (confirm.kind === "orphans") {
        const res = await api.cleanupOrphanFiles();
        notify(`Removed ${res.deleted_files} orphan file(s), freed ${fmtSize(res.freed_mb)}.`);
      } else if (confirm.kind === "raw_keep_edited") {
        const res = await api.cleanupRawKeepEdited(null, true);
        notify(
          `Disposed ${res.deleted_files} raw replay(s) while keeping edited 9:16 clips (freed ${fmtSize(res.freed_mb)}).`
        );
      } else if (confirm.kind === "published") {
        const res = await api.cleanupPublishedClips(confirm.mode, true);
        notify(
          confirm.mode === "delete_records"
            ? `Deleted ${res.affected_clips} published clip(s) and freed ${fmtSize(res.freed_mb)}.`
            : `Disposed heavy video files for ${res.affected_clips} published clip(s) (freed ${fmtSize(res.freed_mb)}, kept history & links).`
        );
      } else if (confirm.kind === "replays") {
        const res = await api.deleteReplayFiles(confirm.filenames);
        setSelectedReplays(new Set());
        notify(`Deleted ${res.deleted_files} OBS replay file(s), freed ${fmtSize(res.freed_mb)}.`);
      } else if (confirm.kind === "clip") {
        const res = await api.disposeClipMedia(confirm.clip.id, confirm.target);
        notify(`Clip #${confirm.clip.id}: freed ${fmtSize(res.freed_mb)}.`);
      }
      await load();
      onDataChanged();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  };

  const confirmCopy = useMemo((): {
    title: string;
    description: string;
    confirmLabel: string;
    details: ConfirmDetailRow[];
  } | null => {
    if (!confirm || !summary) return null;
    if (confirm.kind === "temp") {
      return {
        title: "Clear Temp & VOD Cache?",
        description:
          "Removes temporary render proxies, trimmed download slices, and downloaded VOD cache. Your saved clips and settings are untouched.",
        confirmLabel: "Clear Temp Cache",
        details: [
          { label: "Temp Files", value: String(summary.categories.temp_cache.files) },
          { label: "Space to Free", value: fmtSize(summary.categories.temp_cache.size_mb) },
        ],
      };
    }
    if (confirm.kind === "orphans") {
      return {
        title: "Clean Orphan Media Files?",
        description:
          "Deletes unreferenced files inside ClipForge's managed folders that are not linked to any active clip or thumbnail.",
        confirmLabel: "Delete Orphans",
        details: [
          { label: "Orphan Files", value: String(summary.categories.orphans.files) },
          { label: "Space to Free", value: fmtSize(summary.categories.orphans.size_mb) },
        ],
      };
    }
    if (confirm.kind === "raw_keep_edited") {
      return {
        title: "Dispose Raw Replays & Keep Edited 9:16?",
        description:
          "Deletes large original 16:9 raw recordings for clips that already have a finished 9:16 edited MP4. You will keep the edited Shorts/Reels, but you will not be able to re-trim or re-render those clips from raw later.",
        confirmLabel: "Dispose Raw Files",
        details: [
          { label: "Eligible Clips", value: String(summary.reclaimable_raw.count) },
          { label: "Space to Free", value: fmtSize(summary.reclaimable_raw.size_mb) },
        ],
      };
    }
    if (confirm.kind === "published") {
      return {
        title:
          confirm.mode === "delete_records"
            ? "Delete All Published Clips Completely?"
            : "Dispose Video Files for Published Clips?",
        description:
          confirm.mode === "delete_records"
            ? "Permanently deletes published clip entries along with their raw and edited video files from disk."
            : "Deletes raw and edited video files for clips already published to YouTube or Instagram, while keeping their titles and published links in your Review Queue history.",
        confirmLabel:
          confirm.mode === "delete_records" ? "Delete Published Clips" : "Free Published Media",
        details: [
          { label: "Published Clips", value: String(summary.published_clips.count) },
          { label: "Space to Free", value: fmtSize(summary.published_clips.size_mb) },
        ],
      };
    }
    if (confirm.kind === "replays") {
      return {
        title: `Delete ${confirm.filenames.length} OBS Replay Buffer File(s)?`,
        description:
          "Permanently deletes the selected recordings from your OBS Replay Buffer folder to reclaim disk space.",
        confirmLabel: "Delete Selected Replays",
        details: [
          { label: "Folder", value: summary.replay_dir.path },
          { label: "Selected Files", value: String(confirm.filenames.length) },
          { label: "Space to Free", value: fmtSize(confirm.mb) },
        ],
      };
    }
    const labelMap = {
      raw: "Raw Source Only (keep Edited 9:16)",
      edited: "Edited 9:16 Video Only",
      both: "Both Raw & Edited Video Files",
      record: "Delete Entire Clip Record & Files",
    };
    return {
      title: `Dispose Clip #${confirm.clip.id}?`,
      description: `Action: ${labelMap[confirm.target]}. This permanently deletes the selected local file(s) from disk.`,
      confirmLabel: "Confirm Dispose",
      details: [
        { label: "Clip", value: confirm.clip.title },
        { label: "Raw File", value: confirm.clip.raw_exists ? fmtSize(confirm.clip.raw_mb) : "None" },
        {
          label: "Edited 9:16",
          value: confirm.clip.edited_exists ? fmtSize(confirm.clip.edited_mb) : "None",
        },
      ],
    };
  }, [confirm, summary]);

  if (loading && !summary) {
    return (
      <div className="space-y-4">
        <div className="h-6 w-56 rounded bg-obsidian-800 animate-pulse motion-reduce:animate-none" />
        <div className="h-44 rounded-xl bg-obsidian-950 border border-slate-800 animate-pulse motion-reduce:animate-none" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-bold text-white flex items-center gap-2">
            <HardDrive className="w-4 h-4 text-cyan-300" />
            Local Storage &amp; Replay Buffer Cleanup
          </h3>
          <p className="max-w-[68ch] text-xs text-slate-300 mt-0.5 leading-relaxed">
            Reclaim disk space after streaming by clearing temporary caches, disposing heavy raw
            replays once clips are edited or published, and removing old OBS replay buffer files.
          </p>
        </div>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="studio-btn-secondary text-xs py-1.5 px-3 whitespace-nowrap"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Disk Usage
        </button>
      </div>

      {summary && (
        <>
          {/* Flat Storage Tally Strip (no nested cards) */}
          <div className="grid grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 lg:divide-x divide-slate-800/80 py-3 border-y border-slate-800/80 gap-y-3">
            <div className="pr-3">
              <div className="text-xs text-slate-400 uppercase tracking-wider font-semibold">
                ClipForge Media
              </div>
              <div className="text-lg font-bold text-white font-mono tabular mt-0.5">
                {fmtSize(summary.total_managed_mb)}
              </div>
              <div className="text-xs text-slate-400 font-mono tabular">
                {summary.categories.rendered_clips.files} edited •{" "}
                {summary.categories.raw_clips.files} raw
              </div>
            </div>

            <div className="lg:px-4">
              <div className="text-xs text-slate-400 uppercase tracking-wider font-semibold">
                OBS Replay Folder
              </div>
              <div className="text-lg font-bold text-white font-mono tabular mt-0.5">
                {fmtSize(summary.replay_dir.total_mb)}
              </div>
              <div className="text-xs text-slate-400 font-mono tabular">
                {summary.replay_dir.total_files} files ({summary.replay_dir.unused_files} unused)
              </div>
            </div>

            <div className="lg:px-4">
              <div className="text-xs text-slate-400 uppercase tracking-wider font-semibold">
                Reclaimable Raw
              </div>
              <div className="text-lg font-bold text-amber-300 font-mono tabular mt-0.5">
                {fmtSize(summary.reclaimable_raw.size_mb)}
              </div>
              <div className="text-xs text-slate-400 font-mono tabular">
                {summary.reclaimable_raw.count} clip(s) already edited
              </div>
            </div>

            <div className="lg:pl-4">
              <div className="text-xs text-slate-400 uppercase tracking-wider font-semibold">
                Temp &amp; Orphans
              </div>
              <div className="text-lg font-bold text-cyan-300 font-mono tabular mt-0.5">
                {fmtSize(
                  summary.categories.temp_cache.size_mb + summary.categories.orphans.size_mb
                )}
              </div>
              <div className="text-xs text-slate-400 font-mono tabular">
                {summary.categories.temp_cache.files} temp • {summary.categories.orphans.files}{" "}
                orphan
              </div>
            </div>
          </div>

          {/* One-Click Cleanup Actions */}
          <div className="space-y-2.5">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Quick Post-Stream Disposal Actions
            </h4>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy || summary.categories.temp_cache.files === 0}
                onClick={() => setConfirm({ kind: "temp" })}
                className="studio-btn-secondary text-xs py-2 px-3 disabled:opacity-45"
              >
                <Trash2 className="w-3.5 h-3.5 text-cyan-300" />
                Clear Temp Cache ({fmtSize(summary.categories.temp_cache.size_mb)})
              </button>

              <button
                type="button"
                disabled={busy || summary.reclaimable_raw.count === 0}
                onClick={() => setConfirm({ kind: "raw_keep_edited" })}
                className="studio-btn-secondary text-xs py-2 px-3 disabled:opacity-45"
              >
                <Trash2 className="w-3.5 h-3.5 text-amber-300" />
                Dispose Raw Replays, Keep Edited 9:16 ({fmtSize(summary.reclaimable_raw.size_mb)})
              </button>

              <button
                type="button"
                disabled={busy || summary.published_clips.count === 0}
                onClick={() => setConfirm({ kind: "published", mode: "media_only" })}
                className="studio-btn-secondary text-xs py-2 px-3 disabled:opacity-45"
              >
                <Trash2 className="w-3.5 h-3.5 text-emerald-300" />
                Free Published Video Files ({fmtSize(summary.published_clips.size_mb)})
              </button>

              <button
                type="button"
                disabled={busy || summary.published_clips.count === 0}
                onClick={() => setConfirm({ kind: "published", mode: "delete_records" })}
                className="studio-btn-secondary text-xs py-2 px-3 text-red-200 border-red-500/40 disabled:opacity-45"
              >
                <Trash2 className="w-3.5 h-3.5 text-red-400" />
                Purge Published Clips ({summary.published_clips.count})
              </button>

              {summary.categories.orphans.files > 0 && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setConfirm({ kind: "orphans" })}
                  className="studio-btn-secondary text-xs py-2 px-3"
                >
                  <Trash2 className="w-3.5 h-3.5 text-slate-300" />
                  Clean Orphans ({summary.categories.orphans.files} •{" "}
                  {fmtSize(summary.categories.orphans.size_mb)})
                </button>
              )}
            </div>
          </div>

          {/* OBS Replay Buffer Manager */}
          <div className="pt-4 border-t border-slate-800 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-bold text-white flex items-center gap-2">
                  <FolderOpen className="w-4 h-4 text-amber-300" />
                  OBS Replay Buffer Files ({summary.replay_dir.total_files})
                </h4>
                <p className="text-xs font-mono text-slate-400 truncate max-w-xl mt-0.5">
                  {summary.replay_dir.path || "Set OBS Replay Folder in Settings -> OBS Studio"}
                </p>
              </div>
              {summary.replays.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={selectUnusedReplays}
                    className="studio-btn-secondary text-xs py-1 px-2.5"
                  >
                    Select Unused ({summary.replay_dir.unused_files})
                  </button>
                  <button
                    type="button"
                    onClick={selectOldReplays}
                    className="studio-btn-secondary text-xs py-1 px-2.5"
                  >
                    Select &gt;24h Old
                  </button>
                  {selectedReplayStats.count > 0 && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        setConfirm({
                          kind: "replays",
                          filenames: Array.from(selectedReplays),
                          mb: selectedReplayStats.mb,
                        })
                      }
                      className="studio-btn-primary text-xs py-1 px-3"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Delete Selected ({selectedReplayStats.count} •{" "}
                      {fmtSize(selectedReplayStats.mb)})
                    </button>
                  )}
                </div>
              )}
            </div>

            {summary.replays.length === 0 ? (
              <p className="text-xs text-slate-400 py-3">
                No replay video files found in the configured OBS folder.
              </p>
            ) : (
              <div className="max-h-64 overflow-y-auto divide-y divide-slate-800/80 border-y border-slate-800/80">
                {summary.replays.map((r) => {
                  const checked = selectedReplays.has(r.name);
                  const inUse = r.in_use_by_clip_ids.length > 0;
                  return (
                    <div
                      key={r.name}
                      className="py-2 px-1 flex items-center justify-between gap-3 text-xs hover:bg-obsidian-800/40"
                    >
                      <button
                        type="button"
                        onClick={() => toggleReplay(r.name)}
                        className="flex items-center gap-2.5 min-w-0 text-left flex-1"
                      >
                        {checked ? (
                          <CheckSquare className="w-4 h-4 text-crimson-400 shrink-0" />
                        ) : (
                          <Square className="w-4 h-4 text-slate-500 shrink-0" />
                        )}
                        <span className="font-mono text-slate-200 truncate">{r.name}</span>
                      </button>
                      <div className="flex items-center gap-2.5 shrink-0 font-mono tabular">
                        {inUse ? (
                          <span className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-200">
                            Clip #{r.in_use_by_clip_ids.join(", #")}
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded bg-obsidian-800 text-slate-400">
                            Unused
                          </span>
                        )}
                        <span className="text-slate-300 w-20 text-right">{fmtSize(r.size_mb)}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Per-Clip Media Disposal Table */}
          <div className="pt-4 border-t border-slate-800 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-bold text-white flex items-center gap-2">
                <Film className="w-4 h-4 text-crimson-400" />
                Clip Media Files ({filteredClips.length})
              </h4>
              <div className="flex items-center gap-1.5 text-xs">
                {(
                  [
                    { id: "all", label: "All Clips" },
                    { id: "has_raw", label: "Has Raw File" },
                    { id: "published", label: "Published" },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setClipFilter(f.id)}
                    className={`px-2.5 py-1 rounded-md font-medium transition ${
                      clipFilter === f.id
                        ? "bg-obsidian-800 text-white border border-slate-600"
                        : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            {filteredClips.length === 0 ? (
              <p className="text-xs text-slate-400 py-3">No clips match this filter.</p>
            ) : (
              <div className="max-h-72 overflow-y-auto divide-y divide-slate-800/80 border-y border-slate-800/80">
                {filteredClips.map((c) => (
                  <div
                    key={c.id}
                    className="py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-white truncate">
                        #{c.id} {c.title}
                      </div>
                      <div className="text-slate-400 font-mono tabular mt-0.5">
                        Raw: {c.raw_exists ? fmtSize(c.raw_mb) : "disposed"} • Edited 9:16:{" "}
                        {c.edited_exists ? fmtSize(c.edited_mb) : "none"}
                        {c.published ? " • Published" : ""}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                      {c.raw_exists && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => setConfirm({ kind: "clip", clip: c, target: "raw" })}
                          className="px-2 py-1 rounded bg-obsidian-800 hover:bg-obsidian-700 text-amber-200 transition"
                        >
                          Dispose Raw
                        </button>
                      )}
                      {c.edited_exists && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => setConfirm({ kind: "clip", clip: c, target: "edited" })}
                          className="px-2 py-1 rounded bg-obsidian-800 hover:bg-obsidian-700 text-slate-200 transition"
                        >
                          Dispose Edited
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => setConfirm({ kind: "clip", clip: c, target: "record" })}
                        className="px-2 py-1 rounded bg-red-950/60 hover:bg-red-950 text-red-200 border border-red-500/30 transition"
                      >
                        Delete All
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      <ConfirmDialog
        open={confirmCopy !== null}
        title={confirmCopy?.title || ""}
        description={confirmCopy?.description || ""}
        details={confirmCopy?.details}
        confirmLabel={confirmCopy?.confirmLabel || "Confirm"}
        tone="danger"
        busy={busy}
        onConfirm={runConfirmed}
        onCancel={() => setConfirm(null)}
      />
    </div>
  );
};

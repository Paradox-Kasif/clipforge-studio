import React, { useEffect, useState } from "react";
import {
  Flame,
  FolderOpen,
  Link,
  Radar,
  RefreshCw,
  Scissors,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import type { LayoutPreset, LocalRecordingFile, ScanJobRecord } from "../types";

interface VodScannerProps {
  jobs: ScanJobRecord[];
  presets: LayoutPreset[];
  onRefresh: () => void;
  onOpenReviewQueue: () => void;
  notify: (
    msg: string,
    tone?: "ok" | "err",
    action?: { label: string; onClick: () => void }
  ) => void;
}

export const VodScanner: React.FC<VodScannerProps> = ({
  jobs,
  presets,
  onRefresh,
  onOpenReviewQueue,
  notify,
}) => {
  const [sourceType, setSourceType] = useState<"local_file" | "youtube_url" | "kick_url">("local_file");
  const [sourceInput, setSourceInput] = useState("");
  const [recordings, setRecordings] = useState<LocalRecordingFile[]>([]);
  const [maxCandidates, setMaxCandidates] = useState(5);
  const [clipWindowSec, setClipWindowSec] = useState(45);
  const [verifyWithGemini, setVerifyWithGemini] = useState(true);
  const [presetId, setPresetId] = useState<number>(presets[0]?.id || 1);
  const [busy, setBusy] = useState(false);
  const [extractingKey, setExtractingKey] = useState<string | null>(null);
  const [confirmDeleteJob, setConfirmDeleteJob] = useState<ScanJobRecord | null>(null);

  const loadRecordings = () => {
    api
      .listRecentRecordings()
      .then((list) => setRecordings(list))
      .catch(() => {});
  };

  useEffect(() => {
    loadRecordings();
  }, []);

  const handleStartScan = async (overrideType?: "local_file" | "youtube_url" | "kick_url", overrideSrc?: string) => {
    const typeToUse = overrideType ?? sourceType;
    const rawSrc = (overrideSrc ?? sourceInput).trim().replace(/^"|"$/g, "");
    if (!rawSrc) {
      notify(
        typeToUse === "local_file"
          ? "Pick a recent OBS recording or enter a full file path (.mkv / .mp4)."
          : typeToUse === "kick_url"
          ? "Paste a Kick VOD link (e.g. https://kick.com/channel/videos/...) first."
          : "Paste a YouTube Stream VOD link first.",
        "err"
      );
      return;
    }
    setBusy(true);
    try {
      const job = await api.startScan({
        source_type: typeToUse,
        source_path_or_url: rawSrc,
        max_candidates: maxCandidates,
        clip_window_sec: clipWindowSec,
        verify_with_gemini: verifyWithGemini,
        layout_preset_id: presetId,
      });
      notify(`Started VOD Scan #${job.id}.`);
      if (!overrideSrc) setSourceInput("");
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const handleExtract = async (jobId: number, candIndex: number) => {
    const key = `${jobId}-${candIndex}`;
    setExtractingKey(key);
    try {
      const clip = await api.extractCandidate(jobId, candIndex, presetId);
      notify(`Extracted Clip #${clip.id} and queued 9:16 GPU render.`, "ok", {
        label: "Open Review Queue",
        onClick: onOpenReviewQueue,
      });
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setExtractingKey(null);
    }
  };

  const handleDeleteJobConfirmed = async () => {
    if (!confirmDeleteJob) return;
    setBusy(true);
    try {
      await api.deleteScanJob(confirmDeleteJob.id);
      notify(`Removed Scan #${confirmDeleteJob.id}.`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
      setConfirmDeleteJob(null);
    }
  };

  const fmtTime = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-xl font-bold text-white tracking-tight">
          VOD &amp; Recording Hype Scanner
        </h2>
        <p className="text-sm text-slate-300 mt-0.5">
          Scan multi-hour OBS recordings, YouTube VODs, or Kick VODs to locate loudness peaks and
          verify Valorant highlights with Gemini AI.
        </p>
      </div>

      {/* Scanner Launcher */}
      <div className="studio-card p-5 space-y-4">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setSourceType("local_file")}
            className={`px-4 py-2 rounded-lg text-xs font-semibold border inline-flex items-center gap-2 transition ${
              sourceType === "local_file"
                ? "bg-obsidian-800 border-crimson-400 text-white"
                : "bg-obsidian-900 border-slate-800 text-slate-300 hover:text-white"
            }`}
          >
            <FolderOpen className="w-4 h-4" /> Local OBS Recording
          </button>
          <button
            type="button"
            onClick={() => setSourceType("youtube_url")}
            className={`px-4 py-2 rounded-lg text-xs font-semibold border inline-flex items-center gap-2 transition ${
              sourceType === "youtube_url"
                ? "bg-obsidian-800 border-crimson-400 text-white"
                : "bg-obsidian-900 border-slate-800 text-slate-300 hover:text-white"
            }`}
          >
            <Link className="w-4 h-4" /> YouTube VOD Link
          </button>
          <button
            type="button"
            onClick={() => setSourceType("kick_url")}
            className={`px-4 py-2 rounded-lg text-xs font-semibold border inline-flex items-center gap-2 transition ${
              sourceType === "kick_url"
                ? "bg-obsidian-800 border-emerald-400 text-white"
                : "bg-obsidian-900 border-slate-800 text-slate-300 hover:text-white"
            }`}
          >
            <Link className="w-4 h-4 text-emerald-400" /> Kick VOD Link
          </button>
        </div>

        {/* One-Tap Recent OBS Recordings Picker (works cleanly from phone over Wi-Fi) */}
        {sourceType === "local_file" && recordings.length > 0 && (
          <div>
            <div className="flex items-center justify-between mb-1">
              <label htmlFor="vod-recent-rec" className="text-xs text-slate-300">
                Recent OBS Recordings (1-tap select)
              </label>
              <button
                type="button"
                onClick={loadRecordings}
                className="text-xs text-cyan-300 hover:underline inline-flex items-center gap-1"
              >
                <RefreshCw className="w-3 h-3" /> Refresh list
              </button>
            </div>
            <select
              id="vod-recent-rec"
              value={recordings.some((r) => r.path === sourceInput) ? sourceInput : ""}
              onChange={(e) => {
                if (e.target.value) setSourceInput(e.target.value);
              }}
              className="studio-input text-xs font-mono"
            >
              <option value="">Choose a recent local recording...</option>
              {recordings.map((rec) => (
                <option key={rec.path} value={rec.path}>
                  {rec.name} ({rec.size_mb} MB)
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
          <div className="lg:col-span-6">
            <label htmlFor="vod-source-input" className="text-xs text-slate-300 block mb-1">
              {sourceType === "local_file"
                ? "Local Recording Path (.mkv / .mp4)"
                : sourceType === "kick_url"
                ? "Kick Stream VOD URL"
                : "YouTube Stream VOD URL"}
            </label>
            <input
              id="vod-source-input"
              value={sourceInput}
              onChange={(e) => setSourceInput(e.target.value)}
              placeholder={
                sourceType === "local_file"
                  ? "C:\\Users\\<Name>\\Videos\\Valorant_Stream.mkv"
                  : sourceType === "kick_url"
                  ? "https://kick.com/<channel>/videos/..."
                  : "https://www.youtube.com/watch?v=..."
              }
              className="studio-input font-mono text-xs"
            />
          </div>

          <div className="lg:col-span-2">
            <label htmlFor="vod-peaks" className="text-xs text-slate-300 block mb-1">
              Top Peaks
            </label>
            <input
              id="vod-peaks"
              type="number"
              min={1}
              max={15}
              value={maxCandidates}
              onChange={(e) => setMaxCandidates(Number(e.target.value) || 5)}
              className="studio-input font-mono tabular"
            />
          </div>

          <div className="lg:col-span-2">
            <label htmlFor="vod-window" className="text-xs text-slate-300 block mb-1">
              Clip Length (s)
            </label>
            <input
              id="vod-window"
              type="number"
              min={15}
              max={90}
              value={clipWindowSec}
              onChange={(e) => setClipWindowSec(Number(e.target.value) || 45)}
              className="studio-input font-mono tabular"
            />
          </div>

          <div className="lg:col-span-2">
            <label htmlFor="vod-preset" className="text-xs text-slate-300 block mb-1">
              9:16 Layout
            </label>
            <select
              id="vod-preset"
              value={presetId}
              onChange={(e) => setPresetId(Number(e.target.value))}
              className="studio-input text-xs"
            >
              {presets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={verifyWithGemini}
              onChange={(e) => setVerifyWithGemini(e.target.checked)}
              className="w-4 h-4 accent-crimson-500"
            />
            <Sparkles className="w-3.5 h-3.5 text-cyan-300" />
            Verify highlights with Gemini AI (if API key configured)
          </label>

          <button
            type="button"
            onClick={() => handleStartScan()}
            disabled={busy}
            className="studio-btn-primary text-xs"
          >
            <Radar className="w-4 h-4" />
            {busy ? "Starting Scan..." : "Scan for Hype Moments"}
          </button>
        </div>
      </div>

      {/* Scan Jobs List */}
      <div className="space-y-4">
        {jobs.length === 0 ? (
          <div className="studio-card p-10 text-center space-y-2">
            <Radar className="w-8 h-8 mx-auto text-slate-400" />
            <p className="text-sm text-slate-200">No VOD scans run yet.</p>
            <p className="text-xs text-slate-400">
              Pick a recent OBS recording or paste a past YouTube stream link above to extract
              highlights automatically.
            </p>
          </div>
        ) : (
          jobs.map((job) => (
            <div key={job.id} className="studio-card p-5 space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-xs font-bold text-crimson-400">
                      SCAN #{job.id}
                    </span>
                    <span className="text-sm font-semibold text-white break-all">
                      {job.source_path_or_url}
                    </span>
                  </div>
                  <div className="text-xs text-slate-300 font-mono mt-0.5 tabular">
                    Status: {job.status.replace("_", " ")} ({job.progress}%) •{" "}
                    {job.candidates.length} candidates found
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {job.status !== "completed" && job.status !== "failed" && (
                    <div className="w-36 h-2 bg-slate-800 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-crimson-500 transition-all"
                        style={{ width: `${job.progress}%` }}
                      />
                    </div>
                  )}
                  {job.status === "failed" && (
                    <button
                      type="button"
                      onClick={() =>
                        handleStartScan(
                          job.source_type === "youtube_url" ? "youtube_url" : "local_file",
                          job.source_path_or_url
                        )
                      }
                      disabled={busy}
                      className="studio-btn-secondary text-xs py-1.5"
                    >
                      <RefreshCw className="w-3.5 h-3.5" /> Retry
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setConfirmDeleteJob(job)}
                    aria-label={`Remove Scan #${job.id}`}
                    title="Remove scan job"
                    className="p-2 rounded-lg bg-obsidian-900 hover:bg-red-950/70 text-slate-300 hover:text-red-300 border border-slate-800"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>

              {job.error_message && (
                <div className="p-3 rounded-lg bg-red-950/60 border border-red-500/40 text-red-200 text-xs font-mono">
                  {job.error_message}
                </div>
              )}

              {job.candidates.length > 0 && (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 pt-2 border-t border-slate-800">
                  {job.candidates.map((c) => {
                    const exKey = `${job.id}-${c.index}`;
                    return (
                      <div
                        key={c.index}
                        className="p-3.5 rounded-lg bg-obsidian-900 border border-slate-800 flex flex-col justify-between gap-3"
                      >
                        <div>
                          <div className="flex items-center justify-between gap-2 mb-1">
                            <span className="text-xs font-mono text-cyan-300 font-semibold tabular">
                              {fmtTime(c.start_sec)} → {fmtTime(c.end_sec)}
                            </span>
                            <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-200 font-mono text-xs font-bold inline-flex items-center gap-1 tabular">
                              <Flame className="w-3 h-3 text-crimson-400" />
                              {c.hype_score}/100
                            </span>
                          </div>
                          <div className="text-sm font-semibold text-white">{c.title}</div>
                          <div className="text-xs text-slate-300 mt-1">{c.summary}</div>
                        </div>

                        {c.extracted_clip_id ? (
                          <button
                            type="button"
                            onClick={onOpenReviewQueue}
                            className="text-xs font-mono text-emerald-300 hover:underline text-left"
                          >
                            ✓ Extracted to Clip #{c.extracted_clip_id} (Open Review Queue)
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleExtract(job.id, c.index)}
                            disabled={extractingKey === exKey}
                            className="studio-btn-secondary text-xs py-1.5 w-full"
                          >
                            <Scissors className="w-3.5 h-3.5 text-crimson-400" />
                            {extractingKey === exKey ? "Slicing..." : "Extract & Render 9:16"}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      <ConfirmDialog
        open={Boolean(confirmDeleteJob)}
        title={`Remove Scan #${confirmDeleteJob?.id}?`}
        description="This deletes the scan job from history. Any clips you already extracted stay safely in Review Queue."
        confirmLabel="Remove Scan"
        tone="danger"
        busy={busy}
        onConfirm={handleDeleteJobConfirmed}
        onCancel={() => setConfirmDeleteJob(null)}
      />
    </div>
  );
};

import React, { useEffect, useState } from "react";
import {
  CalendarClock,
  CheckCircle2,
  Clock,
  ExternalLink,
  Instagram,
  Play,
  RefreshCw,
  Sparkles,
  Trash2,
  Youtube,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import type { TabId } from "../App";
import type {
  ClipRecord,
  ScheduledPostRecord,
  ScheduleResponse,
  SettingsPayload,
} from "../types";

interface SchedulerProps {
  clips: ClipRecord[];
  scheduleData: ScheduleResponse | null;
  settingsPayload: SettingsPayload | null;
  onRefresh: () => void;
  onOpenClip: (clip: ClipRecord) => void;
  onNavigate: (tab: TabId) => void;
  notify: (msg: string, tone?: "ok" | "err") => void;
}

export const SchedulerPage: React.FC<SchedulerProps> = ({
  clips,
  scheduleData,
  settingsPayload,
  onRefresh,
  onOpenClip,
  onNavigate,
  notify,
}) => {
  const settingsPrivacy = (
    settingsPayload?.settings.youtube_default_privacy || "unlisted"
  ) as "public" | "unlisted" | "private";

  const readyClips = clips.filter(
    (c) => c.rendered_path && (c.status === "ready" || c.status === "published")
  );
  const unscheduledReadyCount = clips.filter(
    (c) => c.rendered_path && c.status === "ready"
  ).length;

  const [selectedClipId, setSelectedClipId] = useState<number | "">(readyClips[0]?.id ?? "");
  const [platYoutube, setPlatYoutube] = useState(true);
  const [platInstagram, setPlatInstagram] = useState(true);
  const [privacy, setPrivacy] = useState<"public" | "unlisted" | "private">(settingsPrivacy);
  const [customTime, setCustomTime] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "scheduled" | "published" | "failed">(
    "all"
  );
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmAuto, setConfirmAuto] = useState(false);
  const [confirmPublishPost, setConfirmPublishPost] = useState<ScheduledPostRecord | null>(null);
  const [confirmDeletePost, setConfirmDeletePost] = useState<ScheduledPostRecord | null>(null);

  useEffect(() => {
    setPrivacy(settingsPrivacy);
  }, [settingsPrivacy]);

  useEffect(() => {
    if (selectedClipId === "" && readyClips.length > 0) {
      setSelectedClipId(readyClips[0].id);
    }
  }, [readyClips.length]);

  const selectedPlatforms = (): ("youtube" | "instagram")[] => {
    const out: ("youtube" | "instagram")[] = [];
    if (platYoutube) out.push("youtube");
    if (platInstagram) out.push("instagram");
    return out;
  };

  const handleAutoScheduleConfirmed = async () => {
    const plats = selectedPlatforms();
    if (!plats.length) {
      notify("Select at least one platform first.", "err");
      setConfirmAuto(false);
      return;
    }
    setBusy("auto");
    try {
      const res = await api.autoScheduleAll({
        platforms: plats,
        privacy_status: privacy,
        max_clips: 10,
      });
      if (res.count === 0) {
        notify("No unscheduled ready clips left to queue.");
      } else {
        notify(`Scheduled ${res.count} posts across your upcoming peak gaming slots (${privacy}).`);
      }
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmAuto(false);
    }
  };

  const handleScheduleSingle = async () => {
    const plats = selectedPlatforms();
    if (!selectedClipId) {
      notify("Pick a rendered clip first.", "err");
      return;
    }
    if (!plats.length) {
      notify("Select at least one platform.", "err");
      return;
    }
    setBusy("single");
    try {
      const res = await api.scheduleClip({
        clip_id: Number(selectedClipId),
        platforms: plats,
        scheduled_for_iso: customTime ? new Date(customTime).toISOString() : null,
        privacy_status: privacy,
      });
      const times = res.scheduled
        .map((p) => `${p.platform.toUpperCase()} @ ${p.scheduled_for_local}`)
        .join(" • ");
      notify(`Added to Drip Queue: ${times}`);
      setCustomTime("");
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handlePublishNowConfirmed = async () => {
    if (!confirmPublishPost) return;
    const post = confirmPublishPost;
    setBusy(`pub-${post.id}`);
    try {
      const updated = await api.publishScheduledNow(post.id);
      if (updated.status === "published") {
        notify(`Published Clip #${post.clip_id} to ${post.platform.toUpperCase()}.`);
      } else {
        notify(updated.error_message || "Publish failed", "err");
      }
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmPublishPost(null);
    }
  };

  const handleDeleteConfirmed = async () => {
    if (!confirmDeletePost) return;
    const post = confirmDeletePost;
    setBusy(`del-${post.id}`);
    try {
      await api.deleteScheduledPost(post.id);
      notify(`Removed scheduled ${post.platform} post #${post.id}.`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmDeletePost(null);
    }
  };

  const posts = (scheduleData?.posts || []).filter((p) =>
    statusFilter === "all" ? true : p.status === statusFilter
  );

  const cfg = scheduleData?.config;
  const nextSlots = scheduleData?.next_slots;

  return (
    <div className="space-y-5">
      {/* Compact Operational Header (no marketing eyebrow) */}
      <div className="studio-card p-5 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <h2 className="text-xl font-bold text-white tracking-tight">
              Peak-Time Drip Scheduler
            </h2>
            <p className="text-sm text-slate-300 mt-0.5">
              Spaces uploads across peak slots (
              <span className="font-mono text-cyan-300">
                {cfg?.peak_slots || "12:30, 18:30, 21:30"}
              </span>{" "}
              {cfg?.timezone || "Asia/Kolkata"}, min {cfg?.min_gap_hours ?? 3}h gap).
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setConfirmAuto(true)}
              disabled={busy !== null || unscheduledReadyCount === 0}
              className="studio-btn-primary text-xs py-2.5 px-4 whitespace-nowrap"
            >
              <Sparkles className="w-4 h-4" />
              Auto-Schedule Ready Clips ({unscheduledReadyCount})
            </button>
            <button
              type="button"
              onClick={onRefresh}
              aria-label="Refresh schedule"
              title="Refresh schedule"
              className="studio-btn-secondary py-2.5 px-3"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Next Open Peak Slots Strip */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-3 border-t border-slate-800/80">
          <div className="flex items-center justify-between gap-3 px-3.5 py-3 rounded-lg bg-obsidian-900 border border-slate-800">
            <div className="flex items-center gap-2.5 min-w-0">
              <Youtube className="w-5 h-5 text-red-400 shrink-0" />
              <div className="min-w-0">
                <div className="text-xs text-slate-400">Next YouTube Shorts Slot</div>
                <div className="text-sm font-mono font-bold text-white whitespace-nowrap tabular">
                  {nextSlots?.youtube.local || "Loading..."}
                </div>
              </div>
            </div>
            <span className="text-xs font-mono px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-200 border border-emerald-500/35 whitespace-nowrap shrink-0">
              {cfg?.use_youtube_native ? "Cloud Scheduled" : "Local Queue"}
            </span>
          </div>

          <div className="flex items-center justify-between gap-3 px-3.5 py-3 rounded-lg bg-obsidian-900 border border-slate-800">
            <div className="flex items-center gap-2.5 min-w-0">
              <Instagram className="w-5 h-5 text-pink-400 shrink-0" />
              <div className="min-w-0">
                <div className="text-xs text-slate-400">Next Instagram Reels Slot</div>
                <div className="text-sm font-mono font-bold text-white whitespace-nowrap tabular">
                  {nextSlots?.instagram.local || "Loading..."}
                </div>
              </div>
            </div>
            <span className="text-xs font-mono px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-200 border border-cyan-500/35 whitespace-nowrap shrink-0">
              Auto Drip Queue
            </span>
          </div>
        </div>
      </div>

      {/* Quick Schedule Single Clip */}
      <div className="studio-card p-5 space-y-4">
        <h3 className="text-sm font-bold text-white flex items-center gap-2">
          <Clock className="w-4 h-4 text-crimson-400" />
          Schedule a Clip
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
          <div className="md:col-span-5">
            <label htmlFor="sched-clip" className="text-xs text-slate-300 block mb-1">
              Rendered Clip
            </label>
            <select
              id="sched-clip"
              value={selectedClipId}
              onChange={(e) => setSelectedClipId(e.target.value ? Number(e.target.value) : "")}
              className="studio-input text-xs"
            >
              {readyClips.length === 0 ? (
                <option value="">No rendered clips available yet</option>
              ) : (
                readyClips.map((c) => (
                  <option key={c.id} value={c.id}>
                    #{c.id} • Hype {c.hype_score} — {c.title || "Untitled Clip"}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="md:col-span-4">
            <label htmlFor="sched-custom-time" className="text-xs text-slate-300 block mb-1">
              Custom Date &amp; Time (blank = auto peak)
            </label>
            <input
              id="sched-custom-time"
              type="datetime-local"
              value={customTime}
              onChange={(e) => setCustomTime(e.target.value)}
              className="studio-input text-xs font-mono"
            />
          </div>

          <div className="md:col-span-3">
            <label htmlFor="sched-privacy" className="text-xs text-slate-300 block mb-1">
              YouTube Privacy
            </label>
            <select
              id="sched-privacy"
              value={privacy}
              onChange={(e) => setPrivacy(e.target.value as any)}
              className="studio-input text-xs"
            >
              <option value="unlisted">Unlisted (Safe default)</option>
              <option value="public">Public</option>
              <option value="private">Private</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex items-center gap-4 text-xs text-slate-200">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={platYoutube}
                onChange={(e) => setPlatYoutube(e.target.checked)}
                className="w-4 h-4 accent-crimson-500"
              />
              YouTube Shorts
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={platInstagram}
                onChange={(e) => setPlatInstagram(e.target.checked)}
                className="w-4 h-4 accent-crimson-500"
              />
              Instagram Reels
            </label>
          </div>
          <button
            type="button"
            onClick={handleScheduleSingle}
            disabled={busy !== null || readyClips.length === 0}
            className="studio-btn-primary text-xs py-2 px-4 whitespace-nowrap"
          >
            {busy === "single" ? "Queuing..." : "Add to Drip Queue"}
          </button>
        </div>
      </div>

      {/* Scheduled Queue Timeline */}
      <div className="studio-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-bold text-white">Upcoming &amp; Recent Schedule</h3>
          <div className="flex gap-1.5">
            {(["all", "scheduled", "published", "failed"] as const).map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={`px-3 py-1 rounded-lg text-xs font-semibold capitalize transition ${
                  statusFilter === st
                    ? "bg-crimson-500 text-white"
                    : "bg-obsidian-900 text-slate-300 hover:text-white border border-slate-800"
                }`}
              >
                {st}
              </button>
            ))}
          </div>
        </div>

        {posts.length === 0 ? (
          <div className="py-10 px-4 text-center border-t border-slate-800/80 space-y-3">
            <CalendarClock className="w-8 h-8 mx-auto text-slate-400" />
            <p className="text-sm text-slate-300">No scheduled posts in this filter.</p>
            <div className="flex flex-wrap justify-center gap-2">
              {unscheduledReadyCount > 0 ? (
                <button
                  type="button"
                  onClick={() => setConfirmAuto(true)}
                  className="studio-btn-primary text-xs"
                >
                  Auto-Schedule Ready Clips ({unscheduledReadyCount})
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => onNavigate("clips")}
                  className="studio-btn-secondary text-xs"
                >
                  Open Review Queue
                </button>
              )}
            </div>
          </div>
        ) : (
          <div className="divide-y divide-slate-800/80 border-t border-slate-800/80">
            {posts.map((post) => {
              const matchedClip = clips.find((c) => c.id === post.clip_id);
              return (
                <div
                  key={post.id}
                  className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div
                      className={`p-2.5 rounded-lg shrink-0 ${
                        post.platform === "youtube"
                          ? "bg-red-950/60 text-red-300 border border-red-500/35"
                          : "bg-pink-950/60 text-pink-300 border border-pink-500/35"
                      }`}
                    >
                      {post.platform === "youtube" ? (
                        <Youtube className="w-4 h-4" />
                      ) : (
                        <Instagram className="w-4 h-4" />
                      )}
                    </div>

                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => matchedClip && onOpenClip(matchedClip)}
                          className="text-sm font-semibold text-white hover:text-cyan-300 truncate text-left"
                        >
                          Clip #{post.clip_id}: {post.clip_title || "Untitled Clip"}
                        </button>
                        <span
                          className={`px-2 py-0.5 rounded text-xs font-mono font-semibold uppercase ${
                            post.status === "published"
                              ? "bg-emerald-500/20 text-emerald-200"
                              : post.status === "failed"
                              ? "bg-red-500/20 text-red-200"
                              : post.status === "publishing"
                              ? "bg-amber-500/20 text-amber-200"
                              : "bg-cyan-500/20 text-cyan-200"
                          }`}
                        >
                          {post.status}
                        </span>
                        {post.youtube_native_scheduled && (
                          <span className="px-2 py-0.5 rounded text-xs font-mono bg-emerald-500/15 text-emerald-200 border border-emerald-500/35">
                            Cloud Scheduled
                          </span>
                        )}
                      </div>
                      <div className="text-xs font-mono text-slate-300 mt-1 flex flex-wrap items-center gap-2 tabular">
                        <span className="text-amber-300">{post.scheduled_for_local}</span>
                        <span className="text-slate-400">({post.timezone_name})</span>
                        <span aria-hidden="true">•</span>
                        <span>
                          {post.platform === "youtube"
                            ? `YouTube (${post.privacy_status})`
                            : "Instagram Reels"}
                        </span>
                      </div>
                      {post.error_message && (
                        <div className="text-xs font-mono text-red-300 mt-1">
                          {post.error_message}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {post.published_url && (
                      <a
                        href={post.published_url}
                        target="_blank"
                        rel="noreferrer"
                        className="studio-btn-secondary text-xs py-1.5 px-3"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                        View
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                    {post.status !== "published" && !post.youtube_native_scheduled && (
                      <button
                        type="button"
                        onClick={() => setConfirmPublishPost(post)}
                        disabled={busy !== null}
                        className="studio-btn-secondary text-xs py-1.5 px-3 text-emerald-200 border-emerald-500/40"
                      >
                        <Play className="w-3.5 h-3.5" />
                        {busy === `pub-${post.id}` ? "Publishing..." : "Publish Now"}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setConfirmDeletePost(post)}
                      disabled={busy !== null}
                      aria-label={`Remove scheduled ${post.platform} post for Clip #${post.clip_id}`}
                      title="Remove from schedule"
                      className="p-2 rounded-lg bg-obsidian-900 hover:bg-red-950/70 text-slate-300 hover:text-red-300 border border-slate-800"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Confirmation Modals */}
      <ConfirmDialog
        open={confirmAuto}
        title="Auto-Schedule All Ready Clips?"
        description="ClipForge will queue your highest-Hype ready clips across upcoming peak gaming slots so they don't compete for reach."
        details={[
          { label: "Ready Clips", value: `${unscheduledReadyCount} clip(s)` },
          {
            label: "Platforms",
            value: [platYoutube ? "YouTube Shorts" : null, platInstagram ? "Instagram Reels" : null]
              .filter(Boolean)
              .join(" + ") || "None selected",
          },
          ...(platYoutube
            ? [
                {
                  label: "YouTube Privacy",
                  value: `${privacy.toUpperCase()} (change in Schedule form if needed)`,
                },
              ]
            : []),
          {
            label: "First Peak Slot",
            value: nextSlots?.youtube.local || "Next open slot",
          },
        ]}
        confirmLabel="Confirm Auto-Schedule"
        busy={busy === "auto"}
        onConfirm={handleAutoScheduleConfirmed}
        onCancel={() => setConfirmAuto(false)}
      />

      <ConfirmDialog
        open={Boolean(confirmPublishPost)}
        title={`Publish Clip #${confirmPublishPost?.clip_id} Immediately?`}
        description="This publishes the scheduled clip right now instead of waiting for its peak slot."
        details={
          confirmPublishPost
            ? [
                { label: "Clip", value: confirmPublishPost.clip_title || `#${confirmPublishPost.clip_id}` },
                { label: "Platform", value: confirmPublishPost.platform.toUpperCase() },
                { label: "Privacy", value: confirmPublishPost.privacy_status.toUpperCase() },
              ]
            : undefined
        }
        confirmLabel="Publish Now"
        busy={busy !== null}
        onConfirm={handlePublishNowConfirmed}
        onCancel={() => setConfirmPublishPost(null)}
      />

      <ConfirmDialog
        open={Boolean(confirmDeletePost)}
        title="Remove Scheduled Post?"
        description={`Remove the scheduled ${confirmDeletePost?.platform.toUpperCase()} post for "${confirmDeletePost?.clip_title || `Clip #${confirmDeletePost?.clip_id}`}"? The clip itself stays in your Review Queue.`}
        confirmLabel="Remove from Queue"
        tone="danger"
        busy={busy !== null}
        onConfirm={handleDeleteConfirmed}
        onCancel={() => setConfirmDeletePost(null)}
      />
    </div>
  );
};

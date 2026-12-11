import type {
  BgmTrackOption,
  ClipRecord,
  GeneratedThumbnailRecord,
  KickChatStatus,
  LayoutPreset,
  LiveStatus,
  LocalRecordingFile,
  MicrophoneDevice,
  OverlayAssetItem,
  ScanJobRecord,
  ScheduledPostRecord,
  ScheduleResponse,
  SettingsPayload,
  StorageSummary,
  ThumbnailStyleOption,
  TransitionOption,
  VideoOverlayItem,
  VoiceStatus,
} from "../types";

function formatApiError(status: number, rawDetail: any): string {
  if (typeof rawDetail === "string" && rawDetail.trim()) {
    return rawDetail.trim();
  }
  if (rawDetail && typeof rawDetail === "object") {
    const entries = Object.entries(rawDetail)
      .map(([k, v]) => `${k.toUpperCase()}: ${String(v)}`)
      .join(" | ");
    if (entries) return entries;
  }
  if (status === 0 || status >= 500) {
    return `ClipForge server error (HTTP ${status}). Verify ClipForge is running and try again.`;
  }
  return `Request failed (HTTP ${status}).`;
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      headers:
        init?.body instanceof FormData
          ? undefined
          : { "Content-Type": "application/json", ...(init?.headers || {}) },
      ...init,
    });
  } catch {
    throw new Error("Could not reach the ClipForge backend. Make sure Start-ClipForge.bat is running.");
  }
  if (!res.ok) {
    let detail: any = null;
    try {
      const data = await res.json();
      detail = data.detail ?? data;
    } catch {
      detail = await res.text();
    }
    throw new Error(formatApiError(res.status, detail));
  }
  return res.json();
}

export const api = {
  // Live Control
  getLiveStatus: () => req<LiveStatus>("/api/live/status"),
  connectObs: (body: { host?: string; port?: number; password?: string } = {}) =>
    req<LiveStatus["obs"]>("/api/live/obs/connect", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  disconnectObs: () => req<LiveStatus["obs"]>("/api/live/obs/disconnect", { method: "POST" }),
  startReplay: () => req<LiveStatus["obs"]>("/api/live/obs/replay/start", { method: "POST" }),
  stopReplay: () => req<LiveStatus["obs"]>("/api/live/obs/replay/stop", { method: "POST" }),
  configureReplayBuffer: (payload: {
    replay_buffer_duration_sec?: number;
    capture_duration_sec?: number;
    apply_to_obs?: boolean;
  }) =>
    req<{
      replay_buffer_duration_sec: number;
      capture_duration_sec: number;
      obs_sync: {
        applied_to_obs: boolean;
        restarted_buffer: boolean;
        duration_sec: number;
        message: string;
      } | null;
      obs: LiveStatus["obs"];
    }>("/api/live/obs/replay/config", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  saveRawReplayNow: () =>
    req<{
      filename: string;
      path: string;
      size_mb: number;
      duration_sec: number;
      triggered_by: string;
      saved_at: string;
    }>("/api/live/raw-replay-now", { method: "POST" }),
  connectChat: (stream_url_or_id: string) =>
    req<LiveStatus["chat"]>("/api/live/chat/connect", {
      method: "POST",
      body: JSON.stringify({ stream_url_or_id }),
    }),
  disconnectChat: () => req<LiveStatus["chat"]>("/api/live/chat/disconnect", { method: "POST" }),
  simulateChat: (author: string, message: string) =>
    req<{ triggered: boolean; event: any; velocity: any }>("/api/live/chat/simulate", {
      method: "POST",
      body: JSON.stringify({ author, message }),
    }),
  connectKickChat: (channel_or_url: string, chatroom_id?: number | null) =>
    req<KickChatStatus>("/api/live/kick/connect", {
      method: "POST",
      body: JSON.stringify({ channel_or_url, chatroom_id: chatroom_id ?? null }),
    }),
  disconnectKickChat: () =>
    req<KickChatStatus>("/api/live/kick/disconnect", { method: "POST" }),
  simulateKickChat: (author: string, message: string) =>
    req<{ triggered: boolean; event: any; velocity: any }>("/api/live/kick/simulate", {
      method: "POST",
      body: JSON.stringify({ author, message }),
    }),
  clipNow: (note: string) =>
    req<ClipRecord>("/api/live/clip-now", {
      method: "POST",
      body: JSON.stringify({ note, triggered_by: "Streamer" }),
    }),
  simulateClip: (note = "Simulated Valorant 4K Clutch") =>
    req<ClipRecord>("/api/live/simulate-clip", {
      method: "POST",
      body: JSON.stringify({ note, triggered_by: "Demo Viewer (!clip)" }),
    }),
  toggleWorkerPause: (paused: boolean) =>
    req<LiveStatus["worker"]>("/api/live/worker/pause", {
      method: "POST",
      body: JSON.stringify({ paused }),
    }),
  listVoiceDevices: () => req<MicrophoneDevice[]>("/api/live/voice/devices"),
  toggleVoiceClipping: (enabled: boolean) =>
    req<VoiceStatus>("/api/live/voice/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  simulateVoicePhrase: (text: string) =>
    req<{
      heard: string;
      matched_phrase: string | null;
      triggered: boolean;
      cooldown_blocked: boolean;
    }>("/api/live/voice/simulate", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),

  // Clips
  listClips: (status = "all", sortBy = "newest") =>
    req<ClipRecord[]>(`/api/clips?status=${encodeURIComponent(status)}&sort_by=${encodeURIComponent(sortBy)}`),
  uploadClip: (file: File, note = "Uploaded gameplay clip") => {
    const fd = new FormData();
    fd.append("file", file);
    return req<ClipRecord>(`/api/clips/upload?note=${encodeURIComponent(note)}`, {
      method: "POST",
      body: fd,
    });
  },
  updateClip: (id: number, patch: Partial<ClipRecord>) =>
    req<ClipRecord>(`/api/clips/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  rerenderClip: (id: number) => req<ClipRecord>(`/api/clips/${id}/rerender`, { method: "POST" }),
  reanalyzeClip: (id: number) => req<ClipRecord>(`/api/clips/${id}/reanalyze`, { method: "POST" }),
  generateClipCaptions: (id: number) =>
    req<ClipRecord>(`/api/clips/${id}/generate-captions`, { method: "POST" }),
  publishClip: (
    id: number,
    platforms: ("youtube" | "instagram")[],
    privacy_status?: "public" | "unlisted" | "private",
    schedule_iso?: string
  ) =>
    req<{ clip: ClipRecord; results: any; errors: any; discord_notified?: boolean }>(
      `/api/clips/${id}/publish`,
      {
        method: "POST",
        body: JSON.stringify({ platforms, privacy_status, schedule_iso }),
      }
    ),
  deleteClip: (id: number) => req<{ deleted: boolean }>(`/api/clips/${id}`, { method: "DELETE" }),
  generateClipCover: (
    id: number,
    payload: {
      hook_text?: string;
      badge_text?: string;
      frame_sec?: number | null;
      style_preset?: ThumbnailStyleOption["id"];
      extra_instructions?: string;
      auto_art_direct?: boolean;
      include_facecam?: boolean;
      use_ai_cutout?: boolean;
      engine_mode?: "auto" | "pro_esports" | "cloudflare_flux" | "gemini_nano_banana";
      use_fallback_local?: boolean;
    }
  ) =>
    req<ClipRecord>(`/api/clips/${id}/generate-cover`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  refineClipCover: (id: number, instruction: string) =>
    req<ClipRecord>(`/api/clips/${id}/refine-cover`, {
      method: "POST",
      body: JSON.stringify({ instruction }),
    }),
  uploadClipCover: (id: number, file: File, fitMode: "cover" | "contain_blur" = "cover") => {
    const fd = new FormData();
    fd.append("file", file);
    return req<ClipRecord>(
      `/api/clips/${id}/upload-cover?fit_mode=${encodeURIComponent(fitMode)}`,
      {
        method: "POST",
        body: fd,
      }
    );
  },
  removeClipCover: (id: number) =>
    req<ClipRecord>(`/api/clips/${id}/cover`, { method: "DELETE" }),

  // Standalone AI Thumbnails Studio
  listThumbnailStyles: () => req<ThumbnailStyleOption[]>("/api/thumbnails/styles"),
  listThumbnails: () => req<GeneratedThumbnailRecord[]>("/api/thumbnails"),
  generateThumbnail: (payload: {
    source_type: "obs" | "clip" | "frame" | "demo";
    clip_id?: number | null;
    frame_filename?: string | null;
    frame_sec?: number | null;
    aspect_ratio: "16:9" | "9:16";
    style_preset: ThumbnailStyleOption["id"];
    hook_text: string;
    badge_text?: string;
    extra_instructions?: string;
    auto_art_direct?: boolean;
    include_facecam?: boolean;
    use_ai_cutout?: boolean;
    engine_mode?: "auto" | "pro_esports" | "cloudflare_flux" | "gemini_nano_banana";
    use_fallback_local?: boolean;
  }) =>
    req<GeneratedThumbnailRecord>("/api/thumbnails/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  refineThumbnail: (id: number, instruction: string) =>
    req<GeneratedThumbnailRecord>(`/api/thumbnails/${id}/refine`, {
      method: "POST",
      body: JSON.stringify({ instruction }),
    }),
  deleteThumbnail: (id: number) =>
    req<{ deleted: boolean }>(`/api/thumbnails/${id}`, { method: "DELETE" }),
  applyThumbnailToClip: (thumbId: number, clipId: number) =>
    req<ClipRecord>(`/api/thumbnails/${thumbId}/apply/${clipId}`, { method: "POST" }),
  uploadStudioCover: (
    file: File,
    opts?: { fitMode?: "cover" | "contain_blur"; clipId?: number | null; hookText?: string }
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    const params = new URLSearchParams();
    params.set("fit_mode", opts?.fitMode || "cover");
    if (opts?.clipId) params.set("clip_id", String(opts.clipId));
    if (opts?.hookText) params.set("hook_text", opts.hookText);
    return req<GeneratedThumbnailRecord>(`/api/thumbnails/upload-cover?${params.toString()}`, {
      method: "POST",
      body: fd,
    });
  },

  // Layout Presets
  listLayouts: () => req<LayoutPreset[]>("/api/layouts"),
  createLayout: (payload: Omit<LayoutPreset, "id" | "created_at" | "updated_at">) =>
    req<LayoutPreset>("/api/layouts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateLayout: (id: number, payload: Partial<LayoutPreset>) =>
    req<LayoutPreset>(`/api/layouts/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteLayout: (id: number) => req<{ deleted: boolean }>(`/api/layouts/${id}`, { method: "DELETE" }),
  captureObsFrame: () => req<{ filename: string; url: string }>("/api/layouts/capture-obs-frame", { method: "POST" }),
  generateDemoFrame: () => req<{ filename: string; url: string }>("/api/layouts/generate-demo-frame", { method: "POST" }),
  uploadFrame: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ filename: string; url: string }>("/api/layouts/upload-frame", {
      method: "POST",
      body: fd,
    });
  },

  // VOD Scanner
  listScanJobs: () => req<ScanJobRecord[]>("/api/scanner/jobs"),
  listRecentRecordings: () => req<LocalRecordingFile[]>("/api/scanner/recordings"),
  deleteScanJob: (jobId: number) =>
    req<{ deleted: boolean; id: number }>(`/api/scanner/jobs/${jobId}`, { method: "DELETE" }),
  startScan: (payload: {
    source_type: "local_file" | "youtube_url" | "kick_url";
    source_path_or_url: string;
    max_candidates: number;
    clip_window_sec: number;
    verify_with_gemini: boolean;
    layout_preset_id?: number | null;
  }) =>
    req<ScanJobRecord>("/api/scanner/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  extractCandidate: (jobId: number, candidateIndex: number, layoutPresetId?: number | null) =>
    req<ClipRecord>(
      `/api/scanner/jobs/${jobId}/extract/${candidateIndex}${
        layoutPresetId ? `?layout_preset_id=${layoutPresetId}` : ""
      }`,
      { method: "POST" }
    ),

  // Settings & Integrations
  getSettings: () => req<SettingsPayload>("/api/settings"),
  patchSettings: (updates: Record<string, any>) =>
    req<{ settings: Record<string, any> }>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ updates }),
    }),
  uploadYoutubeSecrets: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<SettingsPayload["youtube"]>("/api/settings/youtube/upload-secrets", {
      method: "POST",
      body: fd,
    });
  },
  getYoutubeAuthUrl: () =>
    req<{ auth_url: string; state: string; redirect_uri: string }>("/api/settings/youtube/auth-url"),
  disconnectYoutube: () =>
    req<SettingsPayload["youtube"]>("/api/settings/youtube/disconnect", { method: "POST" }),
  testInstagram: () =>
    req<{ configured: boolean; connected: boolean; username: string; error: string | null }>(
      "/api/settings/instagram/test"
    ),

  // Auto-Ducked BGM, Intro/Outro Audio & Transitions
  listTransitions: () =>
    req<{
      intro: TransitionOption[];
      outro: TransitionOption[];
      active_intro: string;
      active_outro: string;
    }>("/api/settings/transitions"),
  listIntroAudio: () =>
    req<{ tracks: BgmTrackOption[]; active_track: string }>("/api/settings/audio/intro"),
  uploadIntroAudio: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ track_id: string; tracks: BgmTrackOption[] }>(
      "/api/settings/audio/intro/upload",
      {
        method: "POST",
        body: fd,
      }
    );
  },
  deleteIntroAudio: (filename: string) =>
    req<{ deleted: boolean; filename: string; tracks: BgmTrackOption[] }>(
      `/api/settings/audio/intro/${encodeURIComponent(filename)}`,
      { method: "DELETE" }
    ),
  listOutroAudio: () =>
    req<{ tracks: BgmTrackOption[]; active_track: string }>("/api/settings/audio/outro"),
  uploadOutroAudio: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ track_id: string; tracks: BgmTrackOption[] }>(
      "/api/settings/audio/outro/upload",
      {
        method: "POST",
        body: fd,
      }
    );
  },
  deleteOutroAudio: (filename: string) =>
    req<{ deleted: boolean; filename: string; tracks: BgmTrackOption[] }>(
      `/api/settings/audio/outro/${encodeURIComponent(filename)}`,
      { method: "DELETE" }
    ),
  listBgmTracks: () =>
    req<{ tracks: BgmTrackOption[]; active_track: string }>("/api/settings/bgm"),
  uploadBgmTrack: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ track_id: string; tracks: BgmTrackOption[] }>("/api/settings/bgm/upload", {
      method: "POST",
      body: fd,
    });
  },

  // Custom Brand Logos & Video Overlays
  getOverlays: () =>
    req<{ assets: OverlayAssetItem[]; default_overlays: VideoOverlayItem[] }>(
      "/api/settings/overlays"
    ),
  uploadOverlayAsset: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ asset: OverlayAssetItem; assets: OverlayAssetItem[] }>(
      "/api/settings/overlays/upload",
      {
        method: "POST",
        body: fd,
      }
    );
  },
  deleteOverlayAsset: (filename: string) =>
    req<{ deleted: boolean; filename: string; assets: OverlayAssetItem[] }>(
      `/api/settings/overlays/file/${encodeURIComponent(filename)}`,
      { method: "DELETE" }
    ),
  saveDefaultOverlays: (overlays: VideoOverlayItem[]) =>
    req<{ default_overlays: VideoOverlayItem[]; count: number }>(
      "/api/settings/overlays/defaults",
      {
        method: "PUT",
        body: JSON.stringify({ overlays }),
      }
    ),

  // Discord Webhook
  testDiscordWebhook: (webhook_url?: string) =>
    req<{ ok: boolean; status_code: number }>("/api/settings/discord/test", {
      method: "POST",
      body: JSON.stringify({ webhook_url }),
    }),
  sendDiscordGoingLive: (payload: {
    stream_url: string;
    stream_title?: string;
    custom_message?: string;
    attach_obs_frame?: boolean;
  }) =>
    req<{ ok: boolean; status_code: number; attached_obs_frame?: boolean }>(
      "/api/settings/discord/going-live",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // Peak-Time Drip Scheduler
  getSchedule: (status = "all") =>
    req<ScheduleResponse>(`/api/scheduler?status=${encodeURIComponent(status)}`),
  scheduleClip: (payload: {
    clip_id: number;
    platforms: ("youtube" | "instagram")[];
    scheduled_for_iso?: string | null;
    privacy_status?: "public" | "unlisted" | "private";
    use_youtube_native?: boolean | null;
  }) =>
    req<{ scheduled: ScheduledPostRecord[]; count: number }>("/api/scheduler/schedule", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  autoScheduleAll: (payload: {
    platforms: ("youtube" | "instagram")[];
    privacy_status?: "public" | "unlisted" | "private";
    max_clips?: number;
  }) =>
    req<{ scheduled: ScheduledPostRecord[]; count: number }>("/api/scheduler/auto-schedule-all", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  publishScheduledNow: (postId: number) =>
    req<ScheduledPostRecord>(`/api/scheduler/${postId}/publish-now`, { method: "POST" }),
  deleteScheduledPost: (postId: number) =>
    req<{ deleted: boolean; id: number }>(`/api/scheduler/${postId}`, { method: "DELETE" }),

  // Local Storage & Replay Buffer Cleanup
  getStorageSummary: () => req<StorageSummary>("/api/storage/summary"),
  cleanupTempCache: () =>
    req<{ deleted_files: number; freed_mb: number }>("/api/storage/cleanup/temp", {
      method: "POST",
    }),
  cleanupOrphanFiles: () =>
    req<{ deleted_files: number; freed_mb: number }>("/api/storage/cleanup/orphans", {
      method: "POST",
    }),
  cleanupPublishedClips: (mode: "media_only" | "delete_records", include_external_raw = true) =>
    req<{ affected_clips: number; deleted_files: number; freed_mb: number; mode: string }>(
      "/api/storage/cleanup/published",
      {
        method: "POST",
        body: JSON.stringify({ mode, include_external_raw }),
      }
    ),
  cleanupRawKeepEdited: (clip_ids?: number[] | null, include_external_raw = true) =>
    req<{ deleted_files: number; freed_mb: number }>("/api/storage/cleanup/raw-keep-edited", {
      method: "POST",
      body: JSON.stringify({ clip_ids: clip_ids ?? null, include_external_raw }),
    }),
  deleteReplayFiles: (filenames: string[]) =>
    req<{ deleted_files: number; freed_mb: number; skipped: string[] }>(
      "/api/storage/replays/delete",
      {
        method: "POST",
        body: JSON.stringify({ filenames }),
      }
    ),
  disposeClipMedia: (clipId: number, target: "raw" | "edited" | "both" | "record") =>
    req<{ clip_id: number; target: string; deleted_files: number; freed_mb: number }>(
      `/api/storage/clips/${clipId}/dispose`,
      {
        method: "POST",
        body: JSON.stringify({ target }),
      }
    ),
};

export function createEventsSocket(onEvent: (msg: any) => void): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/ws/events`);
  ws.onmessage = (ev) => {
    try {
      onEvent(JSON.parse(ev.data));
    } catch {
      // ignore malformed frames
    }
  };
  return ws;
}

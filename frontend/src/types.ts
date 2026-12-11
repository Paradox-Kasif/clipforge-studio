export interface NormalizedRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface CaptionStyle {
  font_name: string;
  font_size: number;
  primary_color: string;
  highlight_color: string;
  outline_color: string;
  outline_width: number;
  margin_bottom: number;
  uppercase: boolean;
  words_per_line: number;
}

export interface LayoutPreset {
  id: number;
  name: string;
  template_type: "split_stacked" | "fullscreen_pip" | "blurred_backdrop";
  facecam_rect: NormalizedRect;
  gameplay_rect: NormalizedRect;
  killfeed_enabled: boolean;
  killfeed_rect: NormalizedRect | null;
  facecam_ratio: number;
  pip_position: "top_center" | "top_left" | "top_right";
  pip_scale: number;
  caption_style: CaptionStyle;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface CaptionWord {
  word: string;
  start: number;
  end: number;
}

export interface CaptionSegment {
  start: number;
  end: number;
  text: string;
  words?: CaptionWord[];
}

export interface VideoOverlayItem {
  id: string;
  kind: "image" | "text";
  label: string;
  asset_filename?: string | null;
  text: string;
  x: number;
  y: number;
  scale: number;
  opacity: number;
  start_sec?: number | null;
  end_sec?: number | null;
  color: string;
  enabled: boolean;
}

export interface OverlayAssetItem {
  filename: string;
  label: string;
  width: number;
  height: number;
  size_kb: number;
  url: string;
}

export interface ClipRecord {
  id: number;
  trigger_source: "chat_clip" | "chat_spike" | "hotkey" | "voice_clip" | "manual" | "vod_scan" | "simulation";
  triggered_by: string;
  note: string;
  raw_path: string;
  rendered_path: string | null;
  thumbnail_path: string | null;
  status: "captured" | "analyzing" | "queued" | "rendering" | "ready" | "publishing" | "published" | "failed";
  progress: number;
  error_message: string | null;
  duration_sec: number;
  start_sec: number;
  end_sec: number;
  peak_moment_sec: number | null;
  hype_score: number;
  event_type: string;
  valorant_tags: string[];
  title: string;
  caption_hook: string;
  thumbnail_hook: string;
  description: string;
  hashtags: string[];
  captions_enabled: boolean;
  intro_effect_enabled: boolean;
  intro_effect_style?: string | null;
  outro_effect_style?: string | null;
  intro_sfx_enabled: boolean;
  intro_sfx_track?: string | null;
  outro_audio_enabled?: boolean;
  outro_audio_track?: string | null;
  hook_banner_enabled: boolean;
  reaction_zoom_enabled: boolean;
  meme_stickers_enabled?: boolean;
  overlays?: VideoOverlayItem[];
  bgm_enabled: boolean;
  bgm_track: string | null;
  transcript: CaptionSegment[];
  layout_preset_id: number | null;
  ai_cover_path: string | null;
  cover_interaction_id: string | null;
  use_ai_cover: boolean;
  youtube_video_id: string | null;
  youtube_status: string;
  youtube_url: string | null;
  instagram_media_id: string | null;
  instagram_status: string;
  instagram_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface ThumbnailStyleOption {
  id: "esports_crimson" | "shock_reaction" | "tactical_clean" | "neon_hype";
  label: string;
  description: string;
}

export interface GeneratedThumbnailRecord {
  id: number;
  clip_id: number | null;
  aspect_ratio: "16:9" | "9:16";
  style_preset: string;
  hook_text: string;
  prompt_used: string;
  source_frame_path: string;
  output_path: string;
  interaction_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ChatMessageItem {
  platform?: "youtube" | "kick";
  author: string;
  message: string;
  is_command?: boolean;
  is_spike?: boolean;
  timestamp: string;
}

export interface KickChatStatus {
  connected: boolean;
  platform: "kick";
  channel_slug: string;
  chatroom_id: number | null;
  is_live: boolean;
  stream_title: string;
  total_messages: number;
  last_error: string | null;
  velocity: {
    messages_per_10s: number;
    hype_messages_per_10s: number;
    baseline_per_10s: number;
  };
  recent_messages: ChatMessageItem[];
}

export interface MicrophoneDevice {
  index: number;
  name: string;
  hostapi: string;
  default_samplerate: number;
  is_default: boolean;
}

export interface VoiceStatus {
  enabled: boolean;
  listening: boolean;
  model_ready: boolean;
  model_loading: boolean;
  device_name: string;
  phrases: string[];
  sensitivity: number;
  cooldown_sec: number;
  last_heard: string;
  last_heard_at: string;
  last_triggered_phrase: string;
  last_triggered_at: string;
  trigger_count: number;
  last_error: string | null;
}

export interface LiveStatus {
  obs: {
    connected: boolean;
    host: string;
    port: number;
    replay_buffer_active: boolean;
    replay_buffer_duration_sec?: number | null;
    output_mode?: string;
    streaming: boolean;
    recording: boolean;
    current_scene: string;
    record_directory: string;
    obs_version: string;
    last_error: string | null;
  };
  chat: {
    connected: boolean;
    video_id: string;
    total_messages: number;
    last_error: string | null;
    velocity: {
      messages_per_10s: number;
      hype_messages_per_10s: number;
      baseline_per_10s: number;
    };
    recent_messages: ChatMessageItem[];
  };
  kick_chat?: KickChatStatus;
  hotkey: {
    enabled: boolean;
    combo: string;
    last_error: string | null;
    raw_replay_enabled?: boolean;
    raw_replay_combo?: string;
    raw_replay_last_error?: string | null;
  };
  last_raw_replay?: {
    filename: string;
    path: string;
    size_mb: number;
    duration_sec: number;
    triggered_by: string;
    saved_at: string;
  } | null;
  replay_config?: {
    replay_buffer_duration_sec: number;
    capture_duration_sec: number;
  };
  voice?: VoiceStatus;
  worker: {
    paused: boolean;
    active_clip_id: number | null;
    queued_count: number;
  };
  encoder: string;
  quota: {
    date_utc: string;
    youtube_units: number;
    youtube_daily_limit: number;
    youtube_uploads: number;
    instagram_uploads: number;
  };
}

export interface ScanCandidate {
  index: number;
  peak_sec: number;
  start_sec: number;
  end_sec: number;
  audio_score: number;
  hype_score: number;
  event_type: string;
  title: string;
  summary: string;
  extracted_clip_id: number | null;
}

export interface LocalRecordingFile {
  name: string;
  path: string;
  size_mb: number;
  modified_at: string;
}

export interface ScanJobRecord {
  id: number;
  source_type: string;
  source_path_or_url: string;
  status: "pending" | "downloading" | "scanning_audio" | "analyzing_ai" | "completed" | "failed";
  progress: number;
  error_message: string | null;
  candidates: ScanCandidate[];
  created_at: string;
  updated_at: string;
}

export interface SettingsPayload {
  settings: Record<string, any>;
  quota: LiveStatus["quota"];
  youtube: {
    client_secrets_configured: boolean;
    client_secrets_path: string;
    authenticated: boolean;
    channel_title: string;
    error: string | null;
  };
  instagram: {
    configured: boolean;
    cloudflared_available: boolean;
  };
  gemini: {
    configured: boolean;
    model: string;
  };
  discord?: {
    configured: boolean;
    auto_drop: boolean;
    auto_live_alert: boolean;
  };
}

export interface ScheduledPostRecord {
  id: number;
  clip_id: number;
  clip_title: string;
  platform: "youtube" | "instagram";
  scheduled_for_utc: string;
  scheduled_for_local: string;
  timezone_name: string;
  privacy_status: "public" | "unlisted" | "private";
  status: "scheduled" | "publishing" | "published" | "failed" | "cancelled";
  youtube_native_scheduled: boolean;
  published_url: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleResponse {
  posts: ScheduledPostRecord[];
  next_slots: {
    youtube: { utc: string; local: string };
    instagram: { utc: string; local: string };
  };
  config: {
    timezone: string;
    peak_slots: string;
    min_gap_hours: number;
    use_youtube_native: boolean;
  };
}

export interface BgmTrackOption {
  id: string;
  filename?: string;
  label: string;
  description: string;
  source: "builtin" | "custom";
}

export interface TransitionOption {
  id: string;
  label: string;
  description: string;
}

export interface StorageReplayFile {
  name: string;
  size_mb: number;
  modified_at: string;
  age_hours: number;
  in_use_by_clip_ids: number[];
}

export interface StorageClipMediaRow {
  id: number;
  title: string;
  status: string;
  published: boolean;
  raw_exists: boolean;
  raw_mb: number;
  raw_name: string;
  raw_managed: boolean;
  edited_exists: boolean;
  edited_mb: number;
  created_at: string;
}

export interface StorageSummary {
  total_managed_mb: number;
  categories: {
    raw_clips: { files: number; size_mb: number };
    rendered_clips: { files: number; size_mb: number };
    temp_cache: { files: number; size_mb: number };
    thumbs_and_meta: { files: number; size_mb: number };
    orphans: { files: number; size_mb: number };
  };
  published_clips: { count: number; size_mb: number };
  reclaimable_raw: { count: number; size_mb: number };
  replay_dir: {
    path: string;
    exists: boolean;
    total_files: number;
    total_mb: number;
    unused_files: number;
    unused_mb: number;
  };
  replays: StorageReplayFile[];
  clips_media: StorageClipMediaRow[];
}

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  Image as ImageIcon,
  Instagram,
  Layers,
  Move,
  RefreshCw,
  Save,
  Send,
  Sparkles,
  Square,
  Trash2,
  Type,
  Upload,
  Volume2,
  Wand2,
  X,
  Youtube,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog, type ConfirmDetailRow } from "./ConfirmDialog";
import type {
  BgmTrackOption,
  CaptionSegment,
  ClipRecord,
  LayoutPreset,
  OverlayAssetItem,
  SettingsPayload,
  ThumbnailStyleOption,
  TransitionOption,
  VideoOverlayItem,
} from "../types";

interface SwitchTileProps {
  label: string;
  sublabel: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}

const SwitchTile: React.FC<SwitchTileProps> = ({ label, sublabel, checked, onChange }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    onClick={() => onChange(!checked)}
    className={`flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg border text-left transition ${
      checked
        ? "bg-crimson-500/15 border-crimson-400/55 text-white"
        : "bg-obsidian-900 border-slate-800 text-slate-300 hover:border-slate-700"
    }`}
  >
    <div className="min-w-0">
      <div className="text-xs font-semibold leading-tight text-slate-100">{label}</div>
      <div className="text-xs text-slate-300 leading-tight mt-0.5 truncate">{sublabel}</div>
    </div>
    <span
      className={`w-9 h-5 rounded-full p-0.5 transition-colors shrink-0 flex items-center ${
        checked ? "bg-crimson-500" : "bg-slate-700"
      }`}
    >
      <span
        className={`w-4 h-4 rounded-full bg-white shadow transition-transform ${
          checked ? "translate-x-4" : "translate-x-0"
        }`}
      />
    </span>
  </button>
);

interface ClipDetailDrawerProps {
  clip: ClipRecord;
  presets: LayoutPreset[];
  settingsPayload: SettingsPayload | null;
  hasPrev: boolean;
  hasNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
  onUpdated: (clip: ClipRecord) => void;
  onDeleted: (id: number) => void;
  notify: (msg: string, tone?: "ok" | "err") => void;
}

type DrawerTab = "edit" | "cover" | "publish";

function formatErrorsReadable(errors: Record<string, string>): string {
  return Object.entries(errors)
    .map(([plat, msg]) => `${plat.toUpperCase()}: ${msg}`)
    .join(" | ");
}

export const ClipDetailDrawer: React.FC<ClipDetailDrawerProps> = ({
  clip,
  presets,
  settingsPayload,
  hasPrev,
  hasNext,
  onPrev,
  onNext,
  onClose,
  onUpdated,
  onDeleted,
  notify,
}) => {
  const defaultPrivacy = (
    settingsPayload?.settings.youtube_default_privacy || "unlisted"
  ) as "public" | "unlisted" | "private";

  const [drawerTab, setDrawerTab] = useState<DrawerTab>("edit");
  const [title, setTitle] = useState(clip.title);
  const [captionHook, setCaptionHook] = useState(clip.caption_hook || "");
  const [thumbnailHook, setThumbnailHook] = useState(
    clip.thumbnail_hook || clip.caption_hook || "BHAI 1v4?!"
  );
  const [description, setDescription] = useState(clip.description);
  const [hashtagsText, setHashtagsText] = useState(clip.hashtags.join(", "));
  const [startSec, setStartSec] = useState(clip.start_sec);
  const [endSec, setEndSec] = useState(clip.end_sec || clip.duration_sec);
  const [presetId, setPresetId] = useState<number>(
    clip.layout_preset_id || presets[0]?.id || 1
  );
  const resolveInitialIntroStyle = (c: ClipRecord): string => {
    if (c.intro_effect_style) return c.intro_effect_style;
    if (c.intro_effect_enabled === false) return "none";
    return "";
  };
  const resolveInitialIntroTrack = (c: ClipRecord): string => {
    if (c.intro_sfx_track) return c.intro_sfx_track;
    if (c.intro_sfx_enabled === false) return "none";
    return "";
  };

  const [captionsEnabled, setCaptionsEnabled] = useState(clip.captions_enabled);
  const [introEffectStyle, setIntroEffectStyle] = useState<string>(resolveInitialIntroStyle(clip));
  const [outroEffectStyle, setOutroEffectStyle] = useState<string>(clip.outro_effect_style || "");
  const [introSfxTrack, setIntroSfxTrack] = useState<string>(resolveInitialIntroTrack(clip));
  const [outroAudioTrack, setOutroAudioTrack] = useState<string>(clip.outro_audio_track || "");
  const [hookBannerEnabled, setHookBannerEnabled] = useState(clip.hook_banner_enabled ?? true);
  const [reactionZoomEnabled, setReactionZoomEnabled] = useState(
    clip.reaction_zoom_enabled ?? true
  );
  const [bgmEnabled, setBgmEnabled] = useState(clip.bgm_enabled ?? true);
  const [memeStickersEnabled, setMemeStickersEnabled] = useState(
    clip.meme_stickers_enabled ?? true
  );
  const [overlays, setOverlays] = useState<VideoOverlayItem[]>(clip.overlays || []);
  const [overlayAssets, setOverlayAssets] = useState<OverlayAssetItem[]>([]);
  const [selectedOverlayId, setSelectedOverlayId] = useState<string | null>(
    (clip.overlays && clip.overlays[0]?.id) || null
  );
  const [showOverlayPreview, setShowOverlayPreview] = useState(true);
  const [bgmTrack, setBgmTrack] = useState<string>(clip.bgm_track || "");
  const [bgmTracks, setBgmTracks] = useState<BgmTrackOption[]>([]);
  const [introTracks, setIntroTracks] = useState<BgmTrackOption[]>([]);
  const [outroTracks, setOutroTracks] = useState<BgmTrackOption[]>([]);
  const [introTransitions, setIntroTransitions] = useState<TransitionOption[]>([]);
  const [outroTransitions, setOutroTransitions] = useState<TransitionOption[]>([]);
  const [defaultBgmTrack, setDefaultBgmTrack] = useState<string>("phonk_pulse");
  const [defaultIntroTrack, setDefaultIntroTrack] = useState<string>("esports_whoosh_pop");
  const [defaultOutroTrack, setDefaultOutroTrack] = useState<string>("none");
  const [playingAudioKey, setPlayingAudioKey] = useState<string | null>(null);
  const [coverFitMode, setCoverFitMode] = useState<"cover" | "contain_blur">("cover");

  const [useAiCover, setUseAiCover] = useState(clip.use_ai_cover ?? true);
  const [coverStyle, setCoverStyle] = useState<ThumbnailStyleOption["id"]>("esports_crimson");
  const [coverFrameSec, setCoverFrameSec] = useState<string>(
    clip.peak_moment_sec != null ? String(clip.peak_moment_sec) : ""
  );
  const [coverRefine, setCoverRefine] = useState("");
  const [showGridGuide, setShowGridGuide] = useState(true);
  const [transcript, setTranscript] = useState<CaptionSegment[]>(clip.transcript || []);

  const [privacy, setPrivacy] = useState<"public" | "unlisted" | "private">(defaultPrivacy);
  const [pubYoutube, setPubYoutube] = useState(true);
  const [pubInstagram, setPubInstagram] = useState(true);

  const [busy, setBusy] = useState<string | null>(null);
  const [videoVersion, setVideoVersion] = useState(Date.now());
  const [coverVersion, setCoverVersion] = useState(Date.now());
  const [confirmKind, setConfirmKind] = useState<
    null | "publish" | "schedule" | "delete" | "discard_close"
  >(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const previewStageRef = useRef<HTMLDivElement | null>(null);
  const overlayUploadRef = useRef<HTMLInputElement | null>(null);
  const introAudioUploadRef = useRef<HTMLInputElement | null>(null);
  const outroAudioUploadRef = useRef<HTMLInputElement | null>(null);
  const customCoverUploadRef = useRef<HTMLInputElement | null>(null);
  const dragStateRef = useRef<{
    id: string;
    startClientX: number;
    startClientY: number;
    origX: number;
    origY: number;
  } | null>(null);
  const bgmAudioRef = useRef<HTMLAudioElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const prevStatusRef = useRef<ClipRecord["status"]>(clip.status);
  const loadedClipIdRef = useRef<number>(clip.id);

  const stopBgmPreview = () => {
    if (bgmAudioRef.current) {
      bgmAudioRef.current.pause();
      bgmAudioRef.current.currentTime = 0;
      bgmAudioRef.current = null;
    }
    setPlayingAudioKey(null);
  };

  // Sync full draft ONLY when switching to a different clip ID (prevents 3s poll from wiping edits)
  useEffect(() => {
    if (loadedClipIdRef.current !== clip.id) {
      loadedClipIdRef.current = clip.id;
      setTitle(clip.title);
      setCaptionHook(clip.caption_hook || "");
      setThumbnailHook(clip.thumbnail_hook || clip.caption_hook || "BHAI 1v4?!");
      setDescription(clip.description);
      setHashtagsText(clip.hashtags.join(", "));
      setStartSec(clip.start_sec);
      setEndSec(clip.end_sec || clip.duration_sec);
      setPresetId(clip.layout_preset_id || presets[0]?.id || 1);
      setCaptionsEnabled(clip.captions_enabled);
      setIntroEffectStyle(resolveInitialIntroStyle(clip));
      setOutroEffectStyle(clip.outro_effect_style || "");
      setIntroSfxTrack(resolveInitialIntroTrack(clip));
      setOutroAudioTrack(clip.outro_audio_track || "");
      setHookBannerEnabled(clip.hook_banner_enabled ?? true);
      setReactionZoomEnabled(clip.reaction_zoom_enabled ?? true);
      setBgmEnabled(clip.bgm_enabled ?? true);
      setMemeStickersEnabled(clip.meme_stickers_enabled ?? true);
      setOverlays(clip.overlays || []);
      setSelectedOverlayId((clip.overlays && clip.overlays[0]?.id) || null);
      setBgmTrack(clip.bgm_track || "");
      setUseAiCover(clip.use_ai_cover ?? true);
      setCoverFrameSec(clip.peak_moment_sec != null ? String(clip.peak_moment_sec) : "");
      setTranscript(clip.transcript || []);
      setPrivacy(defaultPrivacy);
      setVideoVersion(Date.now());
      setCoverVersion(Date.now());
      stopBgmPreview();
    }
  }, [clip.id, defaultPrivacy, presets]);

  // Reload video ONLY when a background render actually finishes (rendering/queued -> ready)
  useEffect(() => {
    const prev = prevStatusRef.current;
    prevStatusRef.current = clip.status;
    if (
      ["captured", "analyzing", "queued", "rendering"].includes(prev) &&
      clip.status === "ready"
    ) {
      setVideoVersion(Date.now());
      setStartSec(clip.start_sec);
      setEndSec(clip.end_sec || clip.duration_sec);
      if (clip.transcript.length > 0 && transcript.length === 0) {
        setTranscript(clip.transcript);
      }
    }
  }, [clip.status, clip.start_sec, clip.end_sec]);

  useEffect(() => {
    api
      .listBgmTracks()
      .then((res) => {
        setBgmTracks((res.tracks || []).filter((t) => t.id !== "none"));
        if (res.active_track) setDefaultBgmTrack(res.active_track);
      })
      .catch(() => {});
    api
      .listIntroAudio()
      .then((res) => {
        setIntroTracks(res.tracks || []);
        if (res.active_track) setDefaultIntroTrack(res.active_track);
      })
      .catch(() => {});
    api
      .listOutroAudio()
      .then((res) => {
        setOutroTracks(res.tracks || []);
        if (res.active_track) setDefaultOutroTrack(res.active_track);
      })
      .catch(() => {});
    api
      .listTransitions()
      .then((res) => {
        setIntroTransitions(res.intro || []);
        setOutroTransitions(res.outro || []);
      })
      .catch(() => {});
    api
      .getOverlays()
      .then((res) => {
        setOverlayAssets(res.assets || []);
      })
      .catch(() => {});
    closeBtnRef.current?.focus();
    return () => stopBgmPreview();
  }, []);

  const renderDirty = useMemo(() => {
    const serverEnd = clip.end_sec || clip.duration_sec;
    const serverPreset = clip.layout_preset_id || presets[0]?.id || 1;
    const serverIntroStyle = resolveInitialIntroStyle(clip);
    const serverOutroStyle = clip.outro_effect_style || "";
    const serverIntroTrack = resolveInitialIntroTrack(clip);
    const serverOutroTrack = clip.outro_audio_track || "";
    const transcriptChanged =
      JSON.stringify(transcript.map((t) => t.text)) !==
      JSON.stringify((clip.transcript || []).map((t) => t.text));
    const overlaysChanged =
      JSON.stringify(overlays) !== JSON.stringify(clip.overlays || []);
    return (
      Math.abs(Number(startSec) - clip.start_sec) > 0.05 ||
      Math.abs(Number(endSec) - serverEnd) > 0.05 ||
      presetId !== serverPreset ||
      captionHook.trim() !== (clip.caption_hook || "").trim() ||
      captionsEnabled !== clip.captions_enabled ||
      introEffectStyle !== serverIntroStyle ||
      outroEffectStyle !== serverOutroStyle ||
      introSfxTrack !== serverIntroTrack ||
      outroAudioTrack !== serverOutroTrack ||
      hookBannerEnabled !== (clip.hook_banner_enabled ?? true) ||
      reactionZoomEnabled !== (clip.reaction_zoom_enabled ?? true) ||
      bgmEnabled !== (clip.bgm_enabled ?? true) ||
      memeStickersEnabled !== (clip.meme_stickers_enabled ?? true) ||
      (bgmTrack.trim() || null) !== (clip.bgm_track || null) ||
      transcriptChanged ||
      overlaysChanged
    );
  }, [
    clip,
    presets,
    startSec,
    endSec,
    presetId,
    captionHook,
    captionsEnabled,
    introEffectStyle,
    outroEffectStyle,
    introSfxTrack,
    outroAudioTrack,
    hookBannerEnabled,
    reactionZoomEnabled,
    bgmEnabled,
    memeStickersEnabled,
    bgmTrack,
    transcript,
    overlays,
  ]);

  const metadataDirty = useMemo(() => {
    return (
      title !== clip.title ||
      description !== clip.description ||
      hashtagsText !== clip.hashtags.join(", ") ||
      thumbnailHook !== (clip.thumbnail_hook || clip.caption_hook || "BHAI 1v4?!") ||
      useAiCover !== (clip.use_ai_cover ?? true)
    );
  }, [clip, title, description, hashtagsText, thumbnailHook, useAiCover]);

  const anyDirty = renderDirty || metadataDirty;

  const requestClose = () => {
    if (anyDirty && !busy) {
      setConfirmKind("discard_close");
      return;
    }
    stopBgmPreview();
    onClose();
  };

  // Esc key closes drawer (unless ConfirmDialog is currently open)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && confirmKind === null) {
        e.preventDefault();
        requestClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [anyDirty, busy, confirmKind]);

  const toggleAudioPreview = (key: string, url: string) => {
    if (playingAudioKey === key) {
      stopBgmPreview();
      return;
    }
    stopBgmPreview();
    const audio = new Audio(url);
    audio.volume = 0.85;
    audio.onended = () => setPlayingAudioKey((curr) => (curr === key ? null : curr));
    audio.onerror = () => {
      setPlayingAudioKey((curr) => (curr === key ? null : curr));
      notify("Could not play audio preview.", "err");
    };
    bgmAudioRef.current = audio;
    setPlayingAudioKey(key);
    audio.play().catch((err) => {
      setPlayingAudioKey(null);
      notify(`Audio playback blocked: ${err.message}`, "err");
    });
  };

  const toggleBgmPreview = () => {
    const targetTrack =
      bgmTrack.trim() ||
      (defaultBgmTrack && defaultBgmTrack !== "none" ? defaultBgmTrack : "phonk_pulse");
    toggleAudioPreview(
      `bgm:${targetTrack}`,
      `/api/settings/bgm/preview?track_id=${encodeURIComponent(targetTrack)}`
    );
  };

  const handleUploadClipIntroAudio = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy("upload_intro");
    try {
      const res = await api.uploadIntroAudio(f);
      setIntroTracks(res.tracks || []);
      setIntroSfxTrack(res.track_id);
      notify(`Uploaded custom intro audio "${f.name}" and selected for this clip.`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      if (introAudioUploadRef.current) introAudioUploadRef.current.value = "";
    }
  };

  const handleUploadClipOutroAudio = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy("upload_outro");
    try {
      const res = await api.uploadOutroAudio(f);
      setOutroTracks(res.tracks || []);
      setOutroAudioTrack(res.track_id);
      notify(`Uploaded custom outro music "${f.name}" and selected for this clip.`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      if (outroAudioUploadRef.current) outroAudioUploadRef.current.value = "";
    }
  };

  const handleUploadCustomCover = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy("cover_upload");
    try {
      const updated = await api.uploadClipCover(clip.id, f, coverFitMode);
      onUpdated(updated);
      setUseAiCover(true);
      setCoverVersion(Date.now());
      notify(`Uploaded custom 9:16 cover "${f.name}" (normalized to 1080×1920).`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      if (customCoverUploadRef.current) customCoverUploadRef.current.value = "";
    }
  };

  const handleRemoveCover = async () => {
    setBusy("cover_remove");
    try {
      const updated = await api.removeClipCover(clip.id);
      onUpdated(updated);
      setUseAiCover(false);
      setCoverVersion(Date.now());
      notify("Removed 9:16 cover from clip.");
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const buildPatch = (): Partial<ClipRecord> => ({
    title,
    caption_hook: captionHook,
    thumbnail_hook: thumbnailHook,
    description,
    hashtags: hashtagsText
      .split(/[\s,]+/)
      .map((s) => s.replace(/^#/, "").trim())
      .filter(Boolean),
    start_sec: Number(startSec),
    end_sec: Number(endSec),
    layout_preset_id: presetId,
    captions_enabled: captionsEnabled,
    intro_effect_enabled: introEffectStyle !== "none",
    intro_effect_style: introEffectStyle.trim() || null,
    outro_effect_style: outroEffectStyle.trim() || null,
    intro_sfx_enabled: introSfxTrack !== "none",
    intro_sfx_track: introSfxTrack.trim() || null,
    outro_audio_enabled:
      outroAudioTrack === "none"
        ? false
        : outroAudioTrack.trim() !== ""
        ? true
        : clip.outro_audio_enabled ?? false,
    outro_audio_track: outroAudioTrack.trim() || null,
    hook_banner_enabled: hookBannerEnabled,
    reaction_zoom_enabled: reactionZoomEnabled,
    bgm_enabled: bgmEnabled,
    meme_stickers_enabled: memeStickersEnabled,
    overlays,
    bgm_track: bgmTrack.trim() || null,
    use_ai_cover: useAiCover,
    transcript,
  });

  const selectedOverlay = useMemo(
    () => overlays.find((o) => o.id === selectedOverlayId) || null,
    [overlays, selectedOverlayId]
  );

  const updateOverlay = (id: string, patch: Partial<VideoOverlayItem>) => {
    setOverlays((prev) => prev.map((o) => (o.id === id ? { ...o, ...patch } : o)));
  };

  const removeOverlay = (id: string) => {
    setOverlays((prev) => {
      const next = prev.filter((o) => o.id !== id);
      if (selectedOverlayId === id) {
        setSelectedOverlayId(next[0]?.id || null);
      }
      return next;
    });
  };

  const addImageOverlay = (asset: OverlayAssetItem) => {
    const id = `ov_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
    const item: VideoOverlayItem = {
      id,
      kind: "image",
      label: asset.label || asset.filename,
      asset_filename: asset.filename,
      text: "",
      x: 0.72,
      y: 0.04,
      scale: 0.22,
      opacity: 0.9,
      start_sec: null,
      end_sec: null,
      color: "#FFFFFF",
      enabled: true,
    };
    setOverlays((prev) => [...prev, item]);
    setSelectedOverlayId(id);
    setShowOverlayPreview(true);
  };

  const addTextWatermark = () => {
    const id = `ov_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
    const item: VideoOverlayItem = {
      id,
      kind: "text",
      label: "Copyright Watermark",
      asset_filename: null,
      text: "© @paradox.kasif",
      x: 0.04,
      y: 0.04,
      scale: 0.16,
      opacity: 0.85,
      start_sec: null,
      end_sec: null,
      color: "#FFFFFF",
      enabled: true,
    };
    setOverlays((prev) => [...prev, item]);
    setSelectedOverlayId(id);
    setShowOverlayPreview(true);
  };

  const handleUploadOverlayImage = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy("upload_overlay");
    try {
      const res = await api.uploadOverlayAsset(f);
      setOverlayAssets(res.assets || []);
      addImageOverlay(res.asset);
      notify(`Uploaded "${res.asset.label}" and placed on clip preview.`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      if (overlayUploadRef.current) overlayUploadRef.current.value = "";
    }
  };

  const handleSaveAsDefaultOverlays = async () => {
    setBusy("default_overlays");
    try {
      const res = await api.saveDefaultOverlays(overlays);
      notify(
        res.count > 0
          ? `Saved ${res.count} default brand overlay(s) — future clips will include them automatically.`
          : "Cleared default brand overlays for future clips."
      );
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleOverlayPointerDown = (
    e: React.PointerEvent<HTMLDivElement>,
    ov: VideoOverlayItem
  ) => {
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    setSelectedOverlayId(ov.id);
    dragStateRef.current = {
      id: ov.id,
      startClientX: e.clientX,
      startClientY: e.clientY,
      origX: ov.x,
      origY: ov.y,
    };
  };

  const handleOverlayPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const st = dragStateRef.current;
    const stage = previewStageRef.current;
    if (!st || !stage) return;
    const rect = stage.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const dx = (e.clientX - st.startClientX) / rect.width;
    const dy = (e.clientY - st.startClientY) / rect.height;
    const nextX = Math.max(0, Math.min(0.92, Number((st.origX + dx).toFixed(3))));
    const nextY = Math.max(0, Math.min(0.92, Number((st.origY + dy).toFixed(3))));
    updateOverlay(st.id, { x: nextX, y: nextY });
  };

  const handleOverlayPointerUp = () => {
    dragStateRef.current = null;
  };

  const getPlayheadSourceSec = (): number | null => {
    const vid = videoRef.current;
    if (!vid) return null;
    const rawSec = Number((clip.start_sec + vid.currentTime).toFixed(1));
    return Math.min(clip.duration_sec, Math.max(0, rawSec));
  };

  const handleSetFromPlayhead = (target: "start" | "end" | "cover") => {
    const sec = getPlayheadSourceSec();
    if (sec === null) {
      notify("Play or scrub the 9:16 preview video first.", "err");
      return;
    }
    if (target === "start") {
      if (sec >= endSec - 0.5) {
        notify("Start time must stay before End time.", "err");
        return;
      }
      setStartSec(sec);
    } else if (target === "end") {
      if (sec <= startSec + 0.5) {
        notify("End time must stay after Start time.", "err");
        return;
      }
      setEndSec(sec);
    } else {
      setCoverFrameSec(String(sec));
    }
  };

  const handleGenerateCaptions = async () => {
    setBusy("captions");
    try {
      const updated = await api.generateClipCaptions(clip.id);
      onUpdated(updated);
      setTranscript(updated.transcript || []);
      setCaptionsEnabled(true);
      notify(
        updated.transcript.length > 0
          ? `Generated ${updated.transcript.length} caption lines. Click "Save & Re-Render 9:16" to burn them in.`
          : "No spoken dialogue detected in this clip window."
      );
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleGenerateCover = async () => {
    setBusy("cover_ai");
    try {
      const parsedFrameSec =
        coverFrameSec.trim() !== "" && !Number.isNaN(Number(coverFrameSec))
          ? Number(coverFrameSec)
          : null;
      const updated = await api.generateClipCover(clip.id, {
        hook_text: thumbnailHook,
        frame_sec: parsedFrameSec,
        style_preset: coverStyle,
        include_facecam: false,
      });
      onUpdated(updated);
      setCoverVersion(Date.now());
      notify("Generated 9:16 Gameplay Cover (no facecam, subtle blur + top hook).");
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleRefineCover = async () => {
    if (!coverRefine.trim()) return;
    setBusy("cover_refine");
    try {
      const updated = await api.refineClipCover(clip.id, coverRefine.trim());
      onUpdated(updated);
      setCoverRefine("");
      setCoverVersion(Date.now());
      notify("Refined 9:16 cover.");
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSave = async () => {
    setBusy("save");
    try {
      const updated = await api.updateClip(clip.id, buildPatch());
      onUpdated(updated);
      notify(
        renderDirty
          ? "Saved metadata & switches. Click 'Save & Re-Render 9:16' to update the video file."
          : "Clip metadata saved."
      );
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleRerender = async () => {
    setBusy("rerender");
    try {
      await api.updateClip(clip.id, buildPatch());
      const updated = await api.rerenderClip(clip.id);
      onUpdated(updated);
      notify("Queued 9:16 GPU re-render with your updated switches & trims.");
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleReanalyze = async () => {
    setBusy("ai");
    try {
      const updated = await api.reanalyzeClip(clip.id);
      onUpdated(updated);
      notify("Queued full Gemini AI analysis & render.");
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const selectedPlatforms = (): ("youtube" | "instagram")[] => {
    const list: ("youtube" | "instagram")[] = [];
    if (pubYoutube) list.push("youtube");
    if (pubInstagram) list.push("instagram");
    return list;
  };

  const handlePublishConfirmed = async () => {
    const platforms = selectedPlatforms();
    if (!platforms.length) return;
    setBusy("publish");
    try {
      await api.updateClip(clip.id, buildPatch());
      const res = await api.publishClip(clip.id, platforms, privacy);
      onUpdated(res.clip);
      const okNames = Object.keys(res.results || {}).map((k) => k.toUpperCase());
      const errObj = res.errors || {};
      const errKeys = Object.keys(errObj);
      const discordSuffix = res.discord_notified ? " + Auto-Dropped to Discord." : ".";
      if (okNames.length > 0 && errKeys.length === 0) {
        notify(`Published to ${okNames.join(" & ")}${discordSuffix}`);
      } else if (okNames.length > 0) {
        notify(
          `Published to ${okNames.join(" & ")}, but failed: ${formatErrorsReadable(errObj)}`,
          "err"
        );
      } else if (errKeys.length > 0) {
        notify(`Publish failed — ${formatErrorsReadable(errObj)}`, "err");
      } else {
        notify("Publish returned no result. Check platform connections in Settings.", "err");
      }
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmKind(null);
    }
  };

  const handleScheduleConfirmed = async () => {
    const platforms = selectedPlatforms();
    if (!platforms.length) return;
    setBusy("schedule");
    try {
      await api.updateClip(clip.id, buildPatch());
      const res = await api.scheduleClip({
        clip_id: clip.id,
        platforms,
        privacy_status: privacy,
      });
      const summary = res.scheduled
        .map((p) => `${p.platform.toUpperCase()} @ ${p.scheduled_for_local}`)
        .join(" • ");
      notify(`Scheduled for Peak Gaming Slots: ${summary}`);
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmKind(null);
    }
  };

  const handleDeleteConfirmed = async () => {
    setBusy("delete");
    try {
      await api.deleteClip(clip.id);
      onDeleted(clip.id);
      stopBgmPreview();
      onClose();
      notify(`Deleted Clip #${clip.id}.`);
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmKind(null);
    }
  };

  const isProcessing = ["captured", "analyzing", "queued", "rendering", "publishing"].includes(
    clip.status
  );

  const ytChannel = settingsPayload?.youtube.channel_title || "Connected YouTube";
  const discordAutoDrop =
    Boolean(settingsPayload?.discord?.configured) &&
    Boolean(settingsPayload?.discord?.auto_drop);

  const publishDetails: ConfirmDetailRow[] = [
    { label: "Clip", value: `#${clip.id} — ${title || "Untitled Clip"}` },
    {
      label: "Platforms",
      value: [
        pubYoutube ? `YouTube Shorts (${ytChannel})` : null,
        pubInstagram ? "Instagram Reels" : null,
      ]
        .filter(Boolean)
        .join(" + "),
    },
    ...(pubYoutube ? [{ label: "YouTube Privacy", value: privacy.toUpperCase() }] : []),
    {
      label: "9:16 Cover",
      value: useAiCover && clip.ai_cover_path ? "Custom 9:16 cover attached" : "Default frame",
    },
    {
      label: "Discord Auto-Drop",
      value: discordAutoDrop ? "Will post to Discord after publish" : "Off",
    },
    ...(renderDirty
      ? [
          {
            label: "Warning",
            value: "Unsaved render switches/trims are NOT in the current video yet!",
          },
        ]
      : []),
  ];

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/75 backdrop-blur-sm"
      onClick={requestClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="clip-drawer-title"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-5xl bg-obsidian-900 border-l border-slate-800 h-full overflow-y-auto flex flex-col"
      >
        {/* Sticky Header */}
        <div className="sticky top-0 z-20 flex items-center justify-between gap-3 px-4 md:px-6 py-3.5 bg-obsidian-950/95 border-b border-slate-800 backdrop-blur">
          <div className="flex items-center gap-2 flex-wrap min-w-0">
            <h2
              id="clip-drawer-title"
              className="px-2.5 py-1 rounded-md bg-crimson-500/20 border border-crimson-400/50 text-crimson-400 font-mono text-xs font-bold whitespace-nowrap"
            >
              CLIP #{clip.id}
            </h2>
            <span className="px-2.5 py-1 rounded-md bg-amber-500/15 text-amber-200 font-mono text-xs font-bold whitespace-nowrap tabular">
              Hype {clip.hype_score}/100
            </span>
            <span className="text-xs text-slate-300 font-mono whitespace-nowrap">
              {clip.event_type.replace("_", " ")} • {Math.max(0, endSec - startSec).toFixed(1)}s
            </span>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={onPrev}
              disabled={!hasPrev || busy !== null}
              aria-label="Previous clip"
              title="Previous clip"
              className="p-2 rounded-lg bg-obsidian-800 hover:bg-obsidian-700 text-slate-200 disabled:opacity-35 transition"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={onNext}
              disabled={!hasNext || busy !== null}
              aria-label="Next clip"
              title="Next clip"
              className="p-2 rounded-lg bg-obsidian-800 hover:bg-obsidian-700 text-slate-200 disabled:opacity-35 transition"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
            <button
              ref={closeBtnRef}
              type="button"
              onClick={requestClose}
              aria-label="Close Clip Studio"
              className="p-2 rounded-lg hover:bg-obsidian-800 text-slate-300 hover:text-white ml-1"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Render-Dirty Banner */}
        {renderDirty && (
          <div className="px-4 md:px-6 py-2.5 bg-amber-950/60 border-b border-amber-500/40 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-100">
            <span className="flex items-center gap-2 font-medium">
              <AlertTriangle className="w-4 h-4 text-amber-300 shrink-0" />
              Video preview is out of date — re-render 9:16 to apply your updated switches, trims, or captions.
            </span>
            <button
              type="button"
              onClick={handleRerender}
              disabled={busy !== null}
              className="studio-btn-primary text-xs py-1 px-3 whitespace-nowrap"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy === "rerender" ? "animate-spin" : ""}`} />
              Save &amp; Re-Render 9:16
            </button>
          </div>
        )}

        {/* Body */}
        <div className="p-4 md:p-6 grid grid-cols-1 lg:grid-cols-12 gap-6 flex-1">
          {/* Left: Sticky 9:16 Video Preview */}
          <div className="lg:col-span-5 flex flex-col items-center gap-4 lg:sticky lg:top-20 lg:self-start">
            <div
              ref={previewStageRef}
              className="w-full max-w-[300px] aspect-[9/16] bg-black rounded-2xl overflow-hidden border border-slate-700 shadow-xl relative flex items-center justify-center"
            >
              {clip.rendered_path ? (
                <video
                  ref={videoRef}
                  key={`${clip.id}-${videoVersion}`}
                  src={`/api/clips/${clip.id}/video?v=${videoVersion}`}
                  controls
                  playsInline
                  className="w-full h-full object-contain"
                />
              ) : (
                <div className="text-center p-6 text-slate-300 text-sm">
                  {isProcessing
                    ? `Processing (${clip.status} ${clip.progress}%)...`
                    : "No rendered 9:16 video yet"}
                </div>
              )}

              {/* Live Draggable Brand Logo / Copyright Preview Stage */}
              {showOverlayPreview && overlays.some((o) => o.enabled) && (
                <div className="absolute inset-0 pointer-events-none select-none overflow-hidden">
                  {overlays
                    .filter((o) => o.enabled)
                    .map((ov) => {
                      const isSel = ov.id === selectedOverlayId;
                      return (
                        <div
                          key={ov.id}
                          role="button"
                          tabIndex={0}
                          aria-label={`Drag overlay ${ov.label || ov.text || "asset"}`}
                          onPointerDown={(e) => handleOverlayPointerDown(e, ov)}
                          onPointerMove={handleOverlayPointerMove}
                          onPointerUp={handleOverlayPointerUp}
                          onPointerCancel={handleOverlayPointerUp}
                          style={{
                            left: `${ov.x * 100}%`,
                            top: `${ov.y * 100}%`,
                            width: ov.kind === "image" ? `${ov.scale * 100}%` : "auto",
                            opacity: ov.opacity,
                            touchAction: "none",
                          }}
                          className={`absolute pointer-events-auto cursor-grab active:cursor-grabbing rounded transition-shadow ${
                            isSel
                              ? "ring-2 ring-cyan-400 shadow-lg"
                              : "hover:ring-1 hover:ring-white/60"
                          }`}
                        >
                          {ov.kind === "image" && ov.asset_filename ? (
                            <img
                              src={`/api/settings/overlays/file/${encodeURIComponent(ov.asset_filename)}`}
                              alt={ov.label || "Overlay"}
                              draggable={false}
                              className="w-full h-auto block pointer-events-none"
                            />
                          ) : (
                            <span
                              style={{
                                color: ov.color || "#FFFFFF",
                                fontSize: `${Math.max(10, Math.round(7 + ov.scale * 34))}px`,
                                textShadow: "0 1px 3px rgba(0,0,0,0.92)",
                              }}
                              className="font-bold whitespace-nowrap px-1 leading-tight block"
                            >
                              {ov.text || "© Watermark"}
                            </span>
                          )}
                        </div>
                      );
                    })}
                </div>
              )}
            </div>

            {overlays.length > 0 && (
              <div className="w-full max-w-[300px] flex items-center justify-between text-xs text-slate-300">
                <span className="inline-flex items-center gap-1">
                  <Move className="w-3.5 h-3.5 text-cyan-300" />
                  Drag overlays directly on preview
                </span>
                <button
                  type="button"
                  onClick={() => setShowOverlayPreview((v) => !v)}
                  className="text-cyan-300 hover:underline font-medium"
                >
                  {showOverlayPreview ? "Hide guides" : "Show guides"}
                </button>
              </div>
            )}

            {/* Download Options: Edited 9:16 + Raw (Full & Trimmed) */}
            <div className="w-full max-w-[300px] space-y-2">
              {clip.rendered_path && (
                <a
                  href={`/api/clips/${clip.id}/download/edited`}
                  download
                  className="studio-btn-primary w-full text-xs py-2"
                >
                  <Download className="w-4 h-4" />
                  Download Edited 9:16 MP4
                </a>
              )}
              <div className="grid grid-cols-2 gap-2">
                <a
                  href={`/api/clips/${clip.id}/download/raw`}
                  download
                  className="studio-btn-secondary text-xs py-1.5 px-2.5 text-center"
                >
                  <Download className="w-3.5 h-3.5" />
                  Raw Full
                </a>
                <a
                  href={`/api/clips/${clip.id}/download/raw?trimmed=true`}
                  download
                  className="studio-btn-secondary text-xs py-1.5 px-2.5 text-center"
                >
                  <Download className="w-3.5 h-3.5" />
                  Raw Trimmed
                </a>
              </div>
            </div>

            {/* Published Links */}
            <div className="w-full max-w-[300px] space-y-2 text-xs">
              {clip.youtube_url && (
                <a
                  href={clip.youtube_url}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-between px-3 py-2 rounded-lg bg-red-950/50 border border-red-500/40 text-red-200 hover:bg-red-950/80"
                >
                  <span className="flex items-center gap-2 font-medium">
                    <Youtube className="w-4 h-4" /> Open YouTube Short
                  </span>
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
              {clip.instagram_url && (
                <a
                  href={clip.instagram_url}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-between px-3 py-2 rounded-lg bg-pink-950/50 border border-pink-500/40 text-pink-200 hover:bg-pink-950/80"
                >
                  <span className="flex items-center gap-2 font-medium">
                    <Instagram className="w-4 h-4" /> Open Instagram Reel
                  </span>
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
            </div>
          </div>

          {/* Right: 3 Focused Stage Tabs */}
          <div className="lg:col-span-7 space-y-4">
            {clip.error_message && (
              <div
                role="alert"
                className="p-3 rounded-lg bg-red-950/60 border border-red-500/40 text-red-200 text-xs font-mono"
              >
                Error: {clip.error_message}
              </div>
            )}

            {/* Stage Tab Switcher */}
            <div
              role="tablist"
              aria-label="Clip editing stages"
              className="grid grid-cols-3 gap-1.5 p-1 rounded-xl bg-obsidian-950 border border-slate-800"
            >
              {(
                [
                  { id: "edit", label: "1. Edit & Effects" },
                  { id: "cover", label: "2. 9:16 Cover" },
                  { id: "publish", label: "3. Publish" },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === t.id}
                  onClick={() => {
                    if (t.id !== "edit") stopBgmPreview();
                    setDrawerTab(t.id);
                  }}
                  className={`py-2 px-2 rounded-lg text-xs font-semibold transition whitespace-nowrap ${
                    drawerTab === t.id
                      ? "bg-crimson-500 text-white"
                      : "text-slate-300 hover:text-white hover:bg-obsidian-800"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {/* TAB 1: EDIT & EFFECTS */}
            {drawerTab === "edit" && (
              <div className="space-y-4">
                <div className="studio-card p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-white">Title, Hook &amp; Caption Copy</h3>
                    <button
                      type="button"
                      onClick={handleReanalyze}
                      disabled={busy !== null}
                      className="text-xs text-cyan-300 hover:text-cyan-200 inline-flex items-center gap-1 font-semibold"
                    >
                      <Sparkles className="w-3.5 h-3.5" /> Re-run Gemini AI
                    </button>
                  </div>

                  <div>
                    <label htmlFor="clip-title" className="text-xs text-slate-300 block mb-1">
                      Shorts / Reels Title
                    </label>
                    <input
                      id="clip-title"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      className="studio-input"
                      placeholder="Insane 1v4 Valorant Clutch!"
                    />
                  </div>

                  <div>
                    <label htmlFor="clip-hook-banner" className="text-xs text-slate-300 block mb-1">
                      Viral Hook Banner (0–2.5s Pop-In Overlay)
                    </label>
                    <input
                      id="clip-hook-banner"
                      value={captionHook}
                      onChange={(e) => setCaptionHook(e.target.value)}
                      className="studio-input font-semibold text-amber-200"
                      placeholder="WAIT FOR THE 1v4 CLUTCH..."
                    />
                  </div>

                  <div>
                    <label htmlFor="clip-desc" className="text-xs text-slate-300 block mb-1">
                      Description / Reel Caption
                    </label>
                    <textarea
                      id="clip-desc"
                      rows={2}
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      className="studio-input"
                    />
                  </div>

                  <div>
                    <label htmlFor="clip-tags" className="text-xs text-slate-300 block mb-1">
                      Hashtags (comma separated)
                    </label>
                    <input
                      id="clip-tags"
                      value={hashtagsText}
                      onChange={(e) => setHashtagsText(e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="valorant, valorantclips, clutch, shorts, reels"
                    />
                  </div>
                </div>

                {/* Trim, Layout & Post-Render Switches */}
                <div className="studio-card p-4 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-white">
                      Trim, Layout &amp; Re-Render Switches
                    </h3>
                    <button
                      type="button"
                      onClick={handleGenerateCaptions}
                      disabled={busy !== null}
                      className="text-xs px-2.5 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/40 text-cyan-200 hover:bg-cyan-500/25 font-semibold disabled:opacity-50"
                    >
                      {busy === "captions" ? "Transcribing..." : "Generate Subtitles"}
                    </button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <label htmlFor="clip-start" className="text-xs text-slate-300">
                          Start (source sec)
                        </label>
                        <button
                          type="button"
                          onClick={() => handleSetFromPlayhead("start")}
                          className="text-xs text-cyan-300 hover:underline inline-flex items-center gap-1"
                        >
                          <Clock className="w-3 h-3" /> Set from video
                        </button>
                      </div>
                      <input
                        id="clip-start"
                        type="number"
                        step="0.5"
                        min={0}
                        max={clip.duration_sec}
                        value={startSec}
                        onChange={(e) => setStartSec(parseFloat(e.target.value) || 0)}
                        className="studio-input font-mono tabular"
                      />
                    </div>
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <label htmlFor="clip-end" className="text-xs text-slate-300">
                          End (max {clip.duration_sec.toFixed(1)}s)
                        </label>
                        <button
                          type="button"
                          onClick={() => handleSetFromPlayhead("end")}
                          className="text-xs text-cyan-300 hover:underline inline-flex items-center gap-1"
                        >
                          <Clock className="w-3 h-3" /> Set from video
                        </button>
                      </div>
                      <input
                        id="clip-end"
                        type="number"
                        step="0.5"
                        min={0.5}
                        max={clip.duration_sec}
                        value={endSec}
                        onChange={(e) =>
                          setEndSec(parseFloat(e.target.value) || clip.duration_sec)
                        }
                        className="studio-input font-mono tabular"
                      />
                    </div>
                  </div>

                  <div>
                    <label htmlFor="clip-preset" className="text-xs text-slate-300 block mb-1">
                      9:16 Layout Preset
                    </label>
                    <select
                      id="clip-preset"
                      value={presetId}
                      onChange={(e) => setPresetId(Number(e.target.value))}
                      className="studio-input"
                    >
                      {presets.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.template_type.replace("_", " ")})
                        </option>
                      ))}
                    </select>
                  </div>

                  {/* Per-Clip Post-Render Effect Switches */}
                  <div className="space-y-2">
                    <div className="text-xs font-semibold text-slate-300">
                      Per-Clip Effects (applied when you click Save &amp; Re-Render)
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <SwitchTile
                        label="Facecam Reaction Zoom"
                        sublabel="Zoom facecam on loudest audio peak"
                        checked={reactionZoomEnabled}
                        onChange={setReactionZoomEnabled}
                      />
                      <SwitchTile
                        label="Cat Meme Stickers"
                        sublabel="Emotion-matched cat beside captions"
                        checked={memeStickersEnabled}
                        onChange={setMemeStickersEnabled}
                      />
                      <SwitchTile
                        label="0–2.5s Viral Hook Banner"
                        sublabel="Burn pop-in hook banner at top"
                        checked={hookBannerEnabled}
                        onChange={setHookBannerEnabled}
                      />
                      <SwitchTile
                        label="Auto-Ducked BGM"
                        sublabel="Background beat under voice comms"
                        checked={bgmEnabled}
                        onChange={setBgmEnabled}
                      />
                      <SwitchTile
                        label="Animated Subtitles"
                        sublabel="Word-level highlighted captions"
                        checked={captionsEnabled}
                        onChange={setCaptionsEnabled}
                      />
                    </div>

                    {/* Transitions & Intro/Outro Audio Dropdowns */}
                    <div className="pt-2 space-y-3 border-t border-slate-800/80">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                          <label
                            htmlFor="clip-intro-trans"
                            className="text-xs text-slate-300 block mb-1"
                          >
                            Intro Transition
                          </label>
                          <select
                            id="clip-intro-trans"
                            value={introEffectStyle}
                            onChange={(e) => setIntroEffectStyle(e.target.value)}
                            className="studio-input text-xs py-1.5"
                          >
                            <option value="">Use Default from Settings</option>
                            {(introTransitions.length > 0
                              ? introTransitions
                              : [
                                  { id: "none", label: "None (Direct Cut)", description: "" },
                                  { id: "zoom_flash", label: "Punch Zoom + Impact Flash (0.45s)", description: "" },
                                  { id: "zoom_punch", label: "Smooth Punch Zoom In (0.45s)", description: "" },
                                  { id: "flash_pop", label: "Impact Flash Pop (0.28s)", description: "" },
                                  { id: "zoom_out_drop", label: "Zoom-Out Slam (0.42s)", description: "" },
                                  { id: "fade_black", label: "Cinematic Fade from Black (0.55s)", description: "" },
                                  { id: "fade_white", label: "Flashbang Fade from White (0.45s)", description: "" },
                                  { id: "blur_snap", label: "Focus Blur Snap-In (0.45s)", description: "" },
                                  { id: "glitch_rgb", label: "RGB Glitch Split (0.38s)", description: "" },
                                  { id: "slide_up", label: "Slide Up Reveal (0.40s)", description: "" },
                                  { id: "whip_pan_left", label: "Whip Pan Horizontal (0.35s)", description: "" },
                                  { id: "cinema_bars", label: "Cinema Letterbox Open (0.55s)", description: "" },
                                ]
                            ).map((tr) => (
                              <option key={tr.id} value={tr.id}>
                                {tr.label}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div>
                          <label
                            htmlFor="clip-outro-trans"
                            className="text-xs text-slate-300 block mb-1"
                          >
                            Outro Transition
                          </label>
                          <select
                            id="clip-outro-trans"
                            value={outroEffectStyle}
                            onChange={(e) => setOutroEffectStyle(e.target.value)}
                            className="studio-input text-xs py-1.5"
                          >
                            <option value="">Use Default from Settings</option>
                            {(outroTransitions.length > 0
                              ? outroTransitions
                              : [
                                  { id: "none", label: "None (Direct Cut)", description: "" },
                                  { id: "fade_black", label: "Cinematic Fade to Black (0.65s)", description: "" },
                                  { id: "fade_white", label: "Flash Out to White (0.45s)", description: "" },
                                  { id: "zoom_fade_black", label: "Zoom-In + Fade to Black (0.70s)", description: "" },
                                  { id: "blur_fade", label: "Cinematic Blur & Fade Out (0.75s)", description: "" },
                                  { id: "glitch_out", label: "RGB Glitch Cut-Out (0.45s)", description: "" },
                                  { id: "cinema_bars_close", label: "Cinema Letterbox Close (0.60s)", description: "" },
                                ]
                            ).map((tr) => (
                              <option key={tr.id} value={tr.id}>
                                {tr.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      {/* Intro Music / SFX Selector + Upload */}
                      <div>
                        <label
                          htmlFor="clip-intro-audio"
                          className="text-xs text-slate-300 block mb-1"
                        >
                          Intro Music / Sound Effect
                        </label>
                        <input
                          ref={introAudioUploadRef}
                          type="file"
                          accept=".mp3,.wav,.m4a,.ogg"
                          onChange={handleUploadClipIntroAudio}
                          className="hidden"
                        />
                        <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                          <select
                            id="clip-intro-audio"
                            value={introSfxTrack}
                            onChange={(e) => {
                              stopBgmPreview();
                              setIntroSfxTrack(e.target.value);
                            }}
                            className="studio-input text-xs py-1.5 w-full sm:flex-1 min-w-0"
                          >
                            <option value="">Use Default Intro from Settings</option>
                            {introTracks.map((tr) => (
                              <option key={tr.id} value={tr.id}>
                                {tr.label}
                              </option>
                            ))}
                          </select>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <button
                              type="button"
                              disabled={(introSfxTrack || defaultIntroTrack) === "none"}
                              onClick={() => {
                                const target = introSfxTrack || defaultIntroTrack;
                                if (target && target !== "none") {
                                  toggleAudioPreview(
                                    `intro:${target}`,
                                    `/api/settings/audio/intro/preview?track_id=${encodeURIComponent(target)}`
                                  );
                                }
                              }}
                              className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 whitespace-nowrap transition disabled:opacity-40 ${
                                playingAudioKey?.startsWith("intro:")
                                  ? "bg-crimson-500 text-white"
                                  : "studio-btn-secondary"
                              }`}
                            >
                              {playingAudioKey?.startsWith("intro:") ? (
                                <>
                                  <Square className="w-3.5 h-3.5 fill-current" /> Stop
                                </>
                              ) : (
                                <>
                                  <Volume2 className="w-3.5 h-3.5" /> Listen
                                </>
                              )}
                            </button>
                            <button
                              type="button"
                              disabled={busy === "upload_intro"}
                              onClick={() => introAudioUploadRef.current?.click()}
                              className="studio-btn-secondary text-xs py-1.5 px-2.5 whitespace-nowrap"
                            >
                              <Upload className="w-3.5 h-3.5" /> Upload
                            </button>
                          </div>
                        </div>
                      </div>

                      {/* Outro Music Selector + Upload */}
                      <div>
                        <label
                          htmlFor="clip-outro-audio"
                          className="text-xs text-slate-300 block mb-1"
                        >
                          Outro Music / Closing Sting
                        </label>
                        <input
                          ref={outroAudioUploadRef}
                          type="file"
                          accept=".mp3,.wav,.m4a,.ogg"
                          onChange={handleUploadClipOutroAudio}
                          className="hidden"
                        />
                        <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                          <select
                            id="clip-outro-audio"
                            value={outroAudioTrack}
                            onChange={(e) => {
                              stopBgmPreview();
                              setOutroAudioTrack(e.target.value);
                            }}
                            className="studio-input text-xs py-1.5 w-full sm:flex-1 min-w-0"
                          >
                            <option value="">Use Default Outro from Settings</option>
                            {outroTracks.map((tr) => (
                              <option key={tr.id} value={tr.id}>
                                {tr.label}
                              </option>
                            ))}
                          </select>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <button
                              type="button"
                              disabled={(outroAudioTrack || defaultOutroTrack) === "none"}
                              onClick={() => {
                                const target = outroAudioTrack || defaultOutroTrack;
                                if (target && target !== "none") {
                                  toggleAudioPreview(
                                    `outro:${target}`,
                                    `/api/settings/audio/outro/preview?track_id=${encodeURIComponent(target)}`
                                  );
                                }
                              }}
                              className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 whitespace-nowrap transition disabled:opacity-40 ${
                                playingAudioKey?.startsWith("outro:")
                                  ? "bg-crimson-500 text-white"
                                  : "studio-btn-secondary"
                              }`}
                            >
                              {playingAudioKey?.startsWith("outro:") ? (
                                <>
                                  <Square className="w-3.5 h-3.5 fill-current" /> Stop
                                </>
                              ) : (
                                <>
                                  <Volume2 className="w-3.5 h-3.5" /> Listen
                                </>
                              )}
                            </button>
                            <button
                              type="button"
                              disabled={busy === "upload_outro"}
                              onClick={() => outroAudioUploadRef.current?.click()}
                              className="studio-btn-secondary text-xs py-1.5 px-2.5 whitespace-nowrap"
                            >
                              <Upload className="w-3.5 h-3.5" /> Upload
                            </button>
                          </div>
                        </div>
                      </div>
                    </div>

                    {bgmEnabled && bgmTracks.length > 0 && (
                      <div className="pt-1">
                        <label
                          htmlFor="clip-bgm-override"
                          className="text-xs text-slate-300 block mb-1"
                        >
                          Clip Music Track Override (optional)
                        </label>
                        <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                          <select
                            id="clip-bgm-override"
                            value={bgmTrack}
                            onChange={(e) => {
                              stopBgmPreview();
                              setBgmTrack(e.target.value);
                            }}
                            className="studio-input text-xs py-1.5 w-full sm:flex-1 min-w-0"
                          >
                            <option value="">Use Default Track from Settings</option>
                            {bgmTracks.map((tr) => (
                              <option key={tr.id} value={tr.id}>
                                {tr.label}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            onClick={toggleBgmPreview}
                            className={`px-3 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 whitespace-nowrap shrink-0 transition ${
                              playingAudioKey?.startsWith("bgm:")
                                ? "bg-crimson-500 text-white"
                                : "studio-btn-secondary"
                            }`}
                          >
                            {playingAudioKey?.startsWith("bgm:") ? (
                              <>
                                <Square className="w-3.5 h-3.5 fill-current" /> Stop
                              </>
                            ) : (
                              <>
                                <Volume2 className="w-3.5 h-3.5" /> Listen
                              </>
                            )}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Manual Brand Logos, Custom Images & Copyright Overlays */}
                  <div className="pt-4 border-t border-slate-800 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-200 flex items-center gap-1.5">
                          <Layers className="w-3.5 h-3.5 text-cyan-300" />
                          Manual Assets, Brand Logo &amp; Copyright ({overlays.length})
                        </h4>
                        <p className="text-xs text-slate-400 mt-0.5">
                          Drop your logo, custom image, or copyright text onto the video, drag it
                          on the preview, then click Save &amp; Re-Render.
                        </p>
                      </div>
                      <input
                        ref={overlayUploadRef}
                        type="file"
                        accept=".png,.webp,.jpg,.jpeg"
                        onChange={handleUploadOverlayImage}
                        className="hidden"
                      />
                    </div>

                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => overlayUploadRef.current?.click()}
                        disabled={busy === "upload_overlay"}
                        className="studio-btn-secondary text-xs py-1.5 px-3"
                      >
                        <Upload className="w-3.5 h-3.5 text-cyan-300" />
                        {busy === "upload_overlay" ? "Uploading..." : "Upload Logo / Image"}
                      </button>
                      <button
                        type="button"
                        onClick={addTextWatermark}
                        className="studio-btn-secondary text-xs py-1.5 px-3"
                      >
                        <Type className="w-3.5 h-3.5 text-amber-300" />
                        Add Copyright / Text
                      </button>
                      <button
                        type="button"
                        onClick={handleSaveAsDefaultOverlays}
                        disabled={busy === "default_overlays"}
                        className="studio-btn-secondary text-xs py-1.5 px-3"
                      >
                        <Save className="w-3.5 h-3.5 text-emerald-400" />
                        {busy === "default_overlays" ? "Saving..." : "Set as Default for New Clips"}
                      </button>
                    </div>

                    {/* Saved Reusable Brand Assets Library */}
                    {overlayAssets.length > 0 && (
                      <div className="space-y-1.5">
                        <div className="text-xs text-slate-400">
                          Saved Brand Assets (click to add to this clip):
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {overlayAssets.map((asset) => (
                            <button
                              key={asset.filename}
                              type="button"
                              onClick={() => addImageOverlay(asset)}
                              className="px-2 py-1.5 rounded-lg bg-obsidian-950 border border-slate-800 hover:border-cyan-400/70 transition inline-flex items-center gap-2 text-xs text-slate-200"
                            >
                              <img
                                src={asset.url}
                                alt={asset.label}
                                className="w-6 h-6 object-contain rounded bg-obsidian-800"
                              />
                              <span className="max-w-[110px] truncate">{asset.label}</span>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Active Overlays on This Clip */}
                    {overlays.length > 0 && (
                      <div className="space-y-2.5">
                        <div className="flex flex-wrap gap-1.5">
                          {overlays.map((ov) => {
                            const active = ov.id === selectedOverlayId;
                            return (
                              <div
                                key={ov.id}
                                className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs ${
                                  active
                                    ? "bg-obsidian-800 border-cyan-400 text-white"
                                    : "bg-obsidian-950 border-slate-800 text-slate-300"
                                }`}
                              >
                                <button
                                  type="button"
                                  onClick={() => setSelectedOverlayId(ov.id)}
                                  className="inline-flex items-center gap-1.5 font-medium max-w-[140px] truncate"
                                >
                                  {ov.kind === "image" ? (
                                    <ImageIcon className="w-3.5 h-3.5 text-cyan-300 shrink-0" />
                                  ) : (
                                    <Type className="w-3.5 h-3.5 text-amber-300 shrink-0" />
                                  )}
                                  <span className="truncate">
                                    {ov.kind === "text" ? ov.text || "Text" : ov.label || "Image"}
                                  </span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => updateOverlay(ov.id, { enabled: !ov.enabled })}
                                  aria-label={ov.enabled ? "Hide overlay" : "Show overlay"}
                                  className="p-0.5 text-slate-400 hover:text-white"
                                >
                                  {ov.enabled ? (
                                    <Eye className="w-3.5 h-3.5" />
                                  ) : (
                                    <EyeOff className="w-3.5 h-3.5" />
                                  )}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => removeOverlay(ov.id)}
                                  aria-label="Remove overlay"
                                  className="p-0.5 text-slate-400 hover:text-red-300"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            );
                          })}
                        </div>

                        {selectedOverlay && (
                          <div className="p-3 rounded-xl bg-obsidian-950/90 border border-slate-800 space-y-3">
                            {selectedOverlay.kind === "text" && (
                              <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 items-end">
                                <div className="sm:col-span-3">
                                  <label
                                    htmlFor="ov-text-input"
                                    className="text-xs text-slate-300 block mb-1"
                                  >
                                    Copyright / Watermark Text
                                  </label>
                                  <input
                                    id="ov-text-input"
                                    value={selectedOverlay.text}
                                    onChange={(e) =>
                                      updateOverlay(selectedOverlay.id, {
                                        text: e.target.value,
                                        label: e.target.value.slice(0, 28) || "Text",
                                      })
                                    }
                                    placeholder="© @paradox.kasif"
                                    className="studio-input text-xs py-1.5"
                                  />
                                </div>
                                <div>
                                  <label
                                    htmlFor="ov-color-input"
                                    className="text-xs text-slate-300 block mb-1"
                                  >
                                    Color
                                  </label>
                                  <input
                                    id="ov-color-input"
                                    type="color"
                                    value={selectedOverlay.color || "#FFFFFF"}
                                    onChange={(e) =>
                                      updateOverlay(selectedOverlay.id, { color: e.target.value })
                                    }
                                    className="w-full h-8 rounded bg-obsidian-900 border border-slate-700 cursor-pointer"
                                  />
                                </div>
                              </div>
                            )}

                            {/* Quick Position Snap Presets */}
                            <div className="flex flex-wrap items-center gap-1.5 text-xs">
                              <span className="text-slate-400 mr-1">Snap:</span>
                              {[
                                { label: "Top-Left", x: 0.04, y: 0.03 },
                                {
                                  label: "Top-Right",
                                  x: Math.max(0.05, Number((0.96 - selectedOverlay.scale).toFixed(2))),
                                  y: 0.03,
                                },
                                { label: "Center", x: 0.36, y: 0.44 },
                                { label: "Bottom-Left", x: 0.04, y: 0.86 },
                                {
                                  label: "Bottom-Right",
                                  x: Math.max(0.05, Number((0.96 - selectedOverlay.scale).toFixed(2))),
                                  y: 0.86,
                                },
                              ].map((pos) => (
                                <button
                                  key={pos.label}
                                  type="button"
                                  onClick={() =>
                                    updateOverlay(selectedOverlay.id, { x: pos.x, y: pos.y })
                                  }
                                  className="px-2 py-1 rounded bg-obsidian-800 hover:bg-obsidian-700 text-slate-200 transition"
                                >
                                  {pos.label}
                                </button>
                              ))}
                            </div>

                            {/* Size & Opacity */}
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                              <div>
                                <label
                                  htmlFor="ov-scale-range"
                                  className="text-xs text-slate-300 block mb-1 tabular"
                                >
                                  Size: {Math.round(selectedOverlay.scale * 100)}%
                                </label>
                                <input
                                  id="ov-scale-range"
                                  type="range"
                                  min={0.06}
                                  max={0.65}
                                  step={0.01}
                                  value={selectedOverlay.scale}
                                  onChange={(e) =>
                                    updateOverlay(selectedOverlay.id, {
                                      scale: Number(e.target.value),
                                    })
                                  }
                                  className="w-full accent-cyan-400"
                                />
                              </div>
                              <div>
                                <label
                                  htmlFor="ov-opacity-range"
                                  className="text-xs text-slate-300 block mb-1 tabular"
                                >
                                  Opacity: {Math.round(selectedOverlay.opacity * 100)}%
                                </label>
                                <input
                                  id="ov-opacity-range"
                                  type="range"
                                  min={0.15}
                                  max={1.0}
                                  step={0.05}
                                  value={selectedOverlay.opacity}
                                  onChange={(e) =>
                                    updateOverlay(selectedOverlay.id, {
                                      opacity: Number(e.target.value),
                                    })
                                  }
                                  className="w-full accent-cyan-400"
                                />
                              </div>
                            </div>

                            {/* Timing Controls (Full Clip or Custom Start/End Window) */}
                            <div className="flex flex-wrap items-center gap-3 text-xs pt-1 border-t border-slate-800/80">
                              <label className="inline-flex items-center gap-1.5 text-slate-200 cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={
                                    selectedOverlay.start_sec == null &&
                                    selectedOverlay.end_sec == null
                                  }
                                  onChange={(e) => {
                                    if (e.target.checked) {
                                      updateOverlay(selectedOverlay.id, {
                                        start_sec: null,
                                        end_sec: null,
                                      });
                                    } else {
                                      const clipLen = Math.max(2, Number(endSec) - Number(startSec));
                                      updateOverlay(selectedOverlay.id, {
                                        start_sec: 0,
                                        end_sec: Number(Math.min(clipLen, 4).toFixed(1)),
                                      });
                                    }
                                  }}
                                  className="w-3.5 h-3.5 accent-crimson-500"
                                />
                                Show for entire clip
                              </label>
                              {(selectedOverlay.start_sec != null ||
                                selectedOverlay.end_sec != null) && (
                                <div className="flex items-center gap-2">
                                  <label htmlFor="ov-start-sec" className="text-slate-400">
                                    From (s)
                                  </label>
                                  <input
                                    id="ov-start-sec"
                                    type="number"
                                    min={0}
                                    step={0.5}
                                    value={selectedOverlay.start_sec ?? 0}
                                    onChange={(e) =>
                                      updateOverlay(selectedOverlay.id, {
                                        start_sec: Math.max(0, Number(e.target.value) || 0),
                                      })
                                    }
                                    className="studio-input font-mono text-xs py-1 w-20 tabular"
                                  />
                                  <label htmlFor="ov-end-sec" className="text-slate-400">
                                    To (s)
                                  </label>
                                  <input
                                    id="ov-end-sec"
                                    type="number"
                                    min={0.5}
                                    step={0.5}
                                    value={
                                      selectedOverlay.end_sec ??
                                      Math.max(1, Number((endSec - startSec).toFixed(1)))
                                    }
                                    onChange={(e) =>
                                      updateOverlay(selectedOverlay.id, {
                                        end_sec: Math.max(0.5, Number(e.target.value) || 1),
                                      })
                                    }
                                    className="studio-input font-mono text-xs py-1 w-20 tabular"
                                  />
                                </div>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Clip-Relative Caption Lines */}
                  {captionsEnabled && transcript.length > 0 && (
                    <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1 pt-2 border-t border-slate-800">
                      <div className="text-xs text-slate-300 font-medium">
                        Editable Subtitle Lines (clip time)
                      </div>
                      {transcript.map((seg, idx) => {
                        const relStart = Math.max(0, seg.start - startSec);
                        const relEnd = Math.max(relStart, seg.end - startSec);
                        return (
                          <div key={idx} className="flex items-center gap-2">
                            <span className="text-xs font-mono text-slate-400 w-24 shrink-0 tabular">
                              {relStart.toFixed(1)}s–{relEnd.toFixed(1)}s
                            </span>
                            <input
                              aria-label={`Subtitle line ${idx + 1}`}
                              value={seg.text}
                              onChange={(e) => {
                                const next = [...transcript];
                                next[idx] = { ...seg, text: e.target.value, words: [] };
                                setTranscript(next);
                              }}
                              className="studio-input py-1 text-xs"
                            />
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Save / Re-Render Footer */}
                  <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-slate-800">
                    <button
                      type="button"
                      onClick={handleSave}
                      disabled={busy !== null}
                      className="studio-btn-secondary text-xs"
                    >
                      <Save className="w-4 h-4" /> Save Metadata
                    </button>
                    <button
                      type="button"
                      onClick={handleRerender}
                      disabled={busy !== null}
                      className="studio-btn-primary text-xs"
                    >
                      <RefreshCw
                        className={`w-4 h-4 ${busy === "rerender" ? "animate-spin" : ""}`}
                      />
                      Save &amp; Re-Render 9:16
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* TAB 2: 9:16 COVER */}
            {drawerTab === "cover" && (
              <div className="studio-card p-4 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-white flex items-center gap-1.5">
                    <Wand2 className="w-4 h-4 text-amber-300" />
                    9:16 Reels &amp; Shorts Cover
                  </h3>
                  {clip.ai_cover_path && (
                    <button
                      type="button"
                      onClick={() => setShowGridGuide(!showGridGuide)}
                      className={`text-xs px-2.5 py-1 rounded-md inline-flex items-center gap-1 ${
                        showGridGuide
                          ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                          : "bg-obsidian-800 text-slate-300"
                      }`}
                    >
                      <Eye className="w-3.5 h-3.5" /> 1:1 Grid Guide
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-12 gap-4 items-start">
                  <div className="sm:col-span-4 flex flex-col items-center gap-2">
                    <div className="relative w-36 aspect-[9/16] rounded-lg overflow-hidden bg-obsidian-950 border border-slate-700 flex items-center justify-center">
                      {clip.ai_cover_path ? (
                        <>
                          <img
                            key={`cover-${coverVersion}`}
                            src={`/api/clips/${clip.id}/ai-cover?v=${coverVersion}`}
                            alt="9:16 Gameplay Cover"
                            className="w-full h-full object-cover"
                          />
                          {showGridGuide && (
                            <div className="absolute inset-x-0 top-1/2 -translate-y-1/2 aspect-square border-2 border-dashed border-amber-400/90 pointer-events-none" />
                          )}
                        </>
                      ) : (
                        <span className="text-xs text-slate-400 text-center px-2 font-mono">
                          No Cover Yet
                        </span>
                      )}
                    </div>
                    {clip.ai_cover_path && (
                      <div className="flex items-center gap-3">
                        <a
                          href={`/api/clips/${clip.id}/ai-cover`}
                          download={`clipforge_${clip.id}_cover.jpg`}
                          className="text-xs text-cyan-300 hover:underline inline-flex items-center gap-1"
                        >
                          <Download className="w-3.5 h-3.5" /> Download
                        </a>
                        <button
                          type="button"
                          onClick={handleRemoveCover}
                          disabled={busy !== null}
                          className="text-xs text-red-300 hover:underline inline-flex items-center gap-1"
                        >
                          <Trash2 className="w-3.5 h-3.5" /> Remove
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="sm:col-span-8 space-y-3">
                    {/* Upload Custom 9:16 Cover */}
                    <div className="p-3 rounded-xl bg-obsidian-950/90 border border-slate-800 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="text-xs font-semibold text-white">
                            Upload Your Own 9:16 Cover
                          </div>
                          <div className="text-xs text-slate-400">
                            PNG, JPG, or WebP — auto-formatted to 1080×1920 for Reels &amp; Shorts.
                          </div>
                        </div>
                        <input
                          ref={customCoverUploadRef}
                          type="file"
                          accept=".png,.jpg,.jpeg,.webp"
                          onChange={handleUploadCustomCover}
                          className="hidden"
                        />
                      </div>
                      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                        <select
                          aria-label="Custom cover framing mode"
                          value={coverFitMode}
                          onChange={(e) => setCoverFitMode(e.target.value as "cover" | "contain_blur")}
                          className="studio-input text-xs py-1.5 sm:flex-1"
                        >
                          <option value="cover">Fill 9:16 (Center-Crop Edge-to-Edge)</option>
                          <option value="contain_blur">Fit Full Image + Blurred Backdrop</option>
                        </select>
                        <button
                          type="button"
                          onClick={() => customCoverUploadRef.current?.click()}
                          disabled={busy !== null}
                          className="studio-btn-secondary text-xs py-1.5 px-3 border-cyan-500/40 text-cyan-200 hover:bg-cyan-950/40 whitespace-nowrap"
                        >
                          <Upload className="w-3.5 h-3.5" />
                          {busy === "cover_upload" ? "Uploading..." : "Upload 9:16 Cover"}
                        </button>
                      </div>
                    </div>

                    <p className="text-xs text-slate-300 pt-1">
                      Or auto-generate a clean 9:16 gameplay cover (no facecam, subtle blur on your
                      kill/whiff + bold headline on top).
                    </p>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                      <div className="sm:col-span-2">
                        <label htmlFor="cover-hook" className="text-xs text-slate-300 block mb-1">
                          Top Headline (2–4 Words)
                        </label>
                        <input
                          id="cover-hook"
                          value={thumbnailHook}
                          onChange={(e) => setThumbnailHook(e.target.value)}
                          className="studio-input text-xs font-bold"
                          placeholder="BHAI 1v4?!"
                        />
                      </div>
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label htmlFor="cover-sec" className="text-xs text-slate-300">
                            Moment Sec
                          </label>
                          <button
                            type="button"
                            onClick={() => handleSetFromPlayhead("cover")}
                            className="text-xs text-cyan-300 hover:underline"
                          >
                            Use video
                          </button>
                        </div>
                        <input
                          id="cover-sec"
                          type="number"
                          step="0.5"
                          value={coverFrameSec}
                          onChange={(e) => setCoverFrameSec(e.target.value)}
                          className="studio-input text-xs font-mono tabular"
                          placeholder="Auto"
                        />
                      </div>
                    </div>

                    <div>
                      <label htmlFor="cover-style" className="text-xs text-slate-300 block mb-1">
                        Visual Style
                      </label>
                      <select
                        id="cover-style"
                        value={coverStyle}
                        onChange={(e) => setCoverStyle(e.target.value as any)}
                        className="studio-input text-xs"
                      >
                        <option value="esports_crimson">Esports Neon Crimson</option>
                        <option value="shock_reaction">Shock Reaction</option>
                        <option value="tactical_clean">Radiant Tactical Clean</option>
                        <option value="neon_hype">Indian Esports Neon Hype</option>
                      </select>
                    </div>

                    <button
                      type="button"
                      onClick={handleGenerateCover}
                      disabled={busy !== null}
                      className="studio-btn-primary text-xs"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      {busy === "cover_ai" ? "Generating Cover..." : "Generate 9:16 Cover"}
                    </button>

                    {clip.cover_interaction_id && (
                      <div className="flex gap-2 pt-1">
                        <label htmlFor="cover-refine-input" className="sr-only">
                          Cover refinement instruction
                        </label>
                        <input
                          id="cover-refine-input"
                          value={coverRefine}
                          onChange={(e) => setCoverRefine(e.target.value)}
                          onKeyDown={(e) => e.key === "Enter" && handleRefineCover()}
                          placeholder="Refine cover (e.g. brighter yellow text)"
                          className="studio-input text-xs py-1.5 flex-1"
                        />
                        <button
                          type="button"
                          onClick={handleRefineCover}
                          disabled={busy !== null || !coverRefine.trim()}
                          aria-label="Send cover refinement"
                          className="studio-btn-secondary text-xs py-1.5"
                        >
                          <Send className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    )}

                    <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer pt-1">
                      <input
                        type="checkbox"
                        checked={useAiCover}
                        onChange={(e) => setUseAiCover(e.target.checked)}
                        className="w-4 h-4 accent-crimson-500"
                      />
                      Auto-attach this 9:16 cover when publishing
                    </label>
                  </div>
                </div>
              </div>
            )}

            {/* TAB 3: PUBLISH & SCHEDULE */}
            {drawerTab === "publish" && (
              <div className="studio-card p-5 space-y-4">
                <h3 className="text-sm font-bold text-white">Publish or Schedule Peak Slot</h3>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label className="flex items-center justify-between gap-3 p-3 rounded-lg bg-obsidian-900 border border-slate-800 cursor-pointer">
                    <span className="flex items-center gap-2 text-sm text-white font-medium">
                      <Youtube className="w-4 h-4 text-red-400" />
                      YouTube Shorts
                    </span>
                    <input
                      type="checkbox"
                      checked={pubYoutube}
                      onChange={(e) => setPubYoutube(e.target.checked)}
                      className="w-4 h-4 accent-crimson-500"
                    />
                  </label>

                  <label className="flex items-center justify-between gap-3 p-3 rounded-lg bg-obsidian-900 border border-slate-800 cursor-pointer">
                    <span className="flex items-center gap-2 text-sm text-white font-medium">
                      <Instagram className="w-4 h-4 text-pink-400" />
                      Instagram Reels
                    </span>
                    <input
                      type="checkbox"
                      checked={pubInstagram}
                      onChange={(e) => setPubInstagram(e.target.checked)}
                      className="w-4 h-4 accent-crimson-500"
                    />
                  </label>
                </div>

                {pubYoutube && (
                  <div>
                    <label htmlFor="clip-privacy" className="text-xs text-slate-300 block mb-1">
                      YouTube Privacy (default from Settings)
                    </label>
                    <select
                      id="clip-privacy"
                      value={privacy}
                      onChange={(e) => setPrivacy(e.target.value as any)}
                      className="studio-input text-sm"
                    >
                      <option value="unlisted">Unlisted (Recommended for review)</option>
                      <option value="public">Public (Visible immediately)</option>
                      <option value="private">Private</option>
                    </select>
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                  <button
                    type="button"
                    onClick={() => setConfirmKind("schedule")}
                    disabled={
                      busy !== null || !clip.rendered_path || selectedPlatforms().length === 0
                    }
                    className="studio-btn-secondary py-2.5 text-xs border-cyan-500/40 text-cyan-200 hover:bg-cyan-950/40"
                  >
                    <CalendarClock className="w-4 h-4" />
                    Schedule Next Peak Slot
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmKind("publish")}
                    disabled={
                      busy !== null || !clip.rendered_path || selectedPlatforms().length === 0
                    }
                    className="studio-btn-primary py-2.5 text-xs"
                  >
                    Publish Now
                  </button>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-800 text-xs text-slate-400">
                  <span>Triggered by: {clip.triggered_by || "Auto"}</span>
                  <button
                    type="button"
                    onClick={() => setConfirmKind("delete")}
                    disabled={busy !== null}
                    className="text-red-300 hover:text-red-200 inline-flex items-center gap-1.5 font-semibold"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> Delete Clip
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Confirmation Dialogs */}
      <ConfirmDialog
        open={confirmKind === "publish"}
        title="Publish Clip Now?"
        description="Review the target platforms and privacy level before uploading."
        details={publishDetails}
        confirmLabel="Confirm & Publish"
        busy={busy === "publish"}
        onConfirm={handlePublishConfirmed}
        onCancel={() => setConfirmKind(null)}
      />

      <ConfirmDialog
        open={confirmKind === "schedule"}
        title="Schedule for Next Peak Gaming Slot?"
        description="ClipForge will queue this clip into your next open peak slot (YouTube uploads with cloud scheduling when enabled)."
        details={publishDetails}
        confirmLabel="Confirm Schedule"
        busy={busy === "schedule"}
        onConfirm={handleScheduleConfirmed}
        onCancel={() => setConfirmKind(null)}
      />

      <ConfirmDialog
        open={confirmKind === "delete"}
        title={`Delete Clip #${clip.id}?`}
        description={`This permanently removes "${title || `Clip #${clip.id}`}" along with its rendered 9:16 video and cover art.`}
        confirmLabel="Delete Clip"
        tone="danger"
        busy={busy === "delete"}
        onConfirm={handleDeleteConfirmed}
        onCancel={() => setConfirmKind(null)}
      />

      <ConfirmDialog
        open={confirmKind === "discard_close"}
        title="Discard unsaved clip changes?"
        description="You have unsaved edits in Clip Studio. Close without saving?"
        confirmLabel="Discard & Close"
        cancelLabel="Keep Editing"
        tone="danger"
        onConfirm={() => {
          setConfirmKind(null);
          stopBgmPreview();
          onClose();
        }}
        onCancel={() => setConfirmKind(null)}
      />
    </div>
  );
};

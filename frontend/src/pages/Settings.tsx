import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  BellRing,
  CalendarClock,
  CheckCircle2,
  HardDrive,
  Image as ImageIcon,
  KeyRound,
  Mic,
  Music,
  RotateCcw,
  Save,
  Sliders,
  Sparkles,
  Square,
  Trash2,
  Tv,
  Upload,
  Volume2,
  Youtube,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { HotkeyRecorder } from "../components/HotkeyRecorder";
import { StorageManagerPanel } from "../components/StorageManagerPanel";
import type {
  BgmTrackOption,
  MicrophoneDevice,
  OverlayAssetItem,
  SettingsPayload,
  TransitionOption,
  VideoOverlayItem,
} from "../types";

interface SettingsPageProps {
  notify: (msg: string, tone?: "ok" | "err") => void;
  onSettingsSaved: () => void;
}

type SettingsTab = "obs" | "triggers" | "audio" | "ai" | "scheduler" | "platforms" | "storage";

export const SettingsPage: React.FC<SettingsPageProps> = ({ notify, onSettingsSaved }) => {
  const [data, setData] = useState<SettingsPayload | null>(null);
  const [form, setForm] = useState<Record<string, any>>({});
  const [bgmTracks, setBgmTracks] = useState<BgmTrackOption[]>([]);
  const [introTracks, setIntroTracks] = useState<BgmTrackOption[]>([]);
  const [outroTracks, setOutroTracks] = useState<BgmTrackOption[]>([]);
  const [introTransitions, setIntroTransitions] = useState<TransitionOption[]>([]);
  const [outroTransitions, setOutroTransitions] = useState<TransitionOption[]>([]);
  const [mics, setMics] = useState<MicrophoneDevice[]>([]);
  const [overlayAssets, setOverlayAssets] = useState<OverlayAssetItem[]>([]);
  const [defaultOverlays, setDefaultOverlays] = useState<VideoOverlayItem[]>([]);
  const [tab, setTab] = useState<SettingsTab>("obs");
  const [saving, setSaving] = useState(false);
  const [syncingObsReplay, setSyncingObsReplay] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [igTestResult, setIgTestResult] = useState<string | null>(null);
  const [discordTestResult, setDiscordTestResult] = useState<string | null>(null);
  const [playingPreview, setPlayingPreview] = useState<string | null>(null);
  const [confirmDisconnectYt, setConfirmDisconnectYt] = useState(false);
  const secretsRef = useRef<HTMLInputElement>(null);
  const bgmUploadRef = useRef<HTMLInputElement>(null);
  const introUploadRef = useRef<HTMLInputElement>(null);
  const outroUploadRef = useRef<HTMLInputElement>(null);
  const overlayAssetUploadRef = useRef<HTMLInputElement>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const stopPreview = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      audioRef.current = null;
    }
    setPlayingPreview(null);
  };

  const toggleAudioPreview = (key: string, url: string) => {
    if (playingPreview === key) {
      stopPreview();
      return;
    }
    stopPreview();
    const audio = new Audio(url);
    audio.volume = 0.85;
    audio.onended = () => setPlayingPreview((curr) => (curr === key ? null : curr));
    audio.onerror = () => {
      setPlayingPreview((curr) => (curr === key ? null : curr));
      notify("Could not play audio preview.", "err");
    };
    audioRef.current = audio;
    setPlayingPreview(key);
    audio.play().catch((err) => {
      setPlayingPreview(null);
      notify(`Audio playback blocked: ${err.message}`, "err");
    });
  };

  const load = async () => {
    try {
      const [res, bgm, introRes, outroRes, transRes, micList, ovData] = await Promise.all([
        api.getSettings(),
        api.listBgmTracks(),
        api.listIntroAudio().catch(() => ({ tracks: [], active_track: "esports_whoosh_pop" })),
        api.listOutroAudio().catch(() => ({ tracks: [], active_track: "none" })),
        api.listTransitions().catch(() => ({ intro: [], outro: [], active_intro: "zoom_flash", active_outro: "none" })),
        api.listVoiceDevices().catch(() => []),
        api.getOverlays().catch(() => ({ assets: [], default_overlays: [] })),
      ]);
      setData(res);
      setForm(res.settings);
      setBgmTracks((bgm.tracks || []).filter((t) => t.id !== "none"));
      setIntroTracks(introRes.tracks || []);
      setOutroTracks(outroRes.tracks || []);
      setIntroTransitions(transRes.intro || []);
      setOutroTransitions(transRes.outro || []);
      setMics(micList || []);
      setOverlayAssets(ovData.assets || []);
      setDefaultOverlays(ovData.default_overlays || []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(e.message || "Could not load settings.");
      notify(e.message, "err");
    }
  };

  useEffect(() => {
    load();
    const onMsg = (ev: MessageEvent) => {
      if (ev.data?.type === "youtube_oauth_done") {
        notify("YouTube channel connected.");
        load();
      }
    };
    window.addEventListener("message", onMsg);
    return () => {
      window.removeEventListener("message", onMsg);
      stopPreview();
    };
  }, []);

  const isDirty = useMemo(() => {
    if (!data) return false;
    return JSON.stringify(form) !== JSON.stringify(data.settings);
  }, [data, form]);

  const setField = (k: string, v: any) => setForm((prev) => ({ ...prev, [k]: v }));

  const switchTab = (next: SettingsTab) => {
    stopPreview();
    setTab(next);
  };

  const handleUploadOverlayAsset = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const res = await api.uploadOverlayAsset(f);
      setOverlayAssets(res.assets || []);
      notify(`Uploaded brand asset "${res.asset.label}".`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      if (overlayAssetUploadRef.current) overlayAssetUploadRef.current.value = "";
    }
  };

  const handleDeleteOverlayAsset = async (filename: string) => {
    try {
      const res = await api.deleteOverlayAsset(filename);
      setOverlayAssets(res.assets || []);
      notify("Removed brand asset.");
    } catch (err: any) {
      notify(err.message, "err");
    }
  };

  const handleClearDefaultOverlays = async () => {
    try {
      await api.saveDefaultOverlays([]);
      setDefaultOverlays([]);
      notify("Cleared default brand overlays for new clips.");
    } catch (err: any) {
      notify(err.message, "err");
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.patchSettings(form);
      notify("Settings saved and applied live.");
      await load();
      onSettingsSaved();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setSaving(false);
    }
  };

  const handleDiscard = () => {
    if (data) setForm(data.settings);
  };

  const handleUploadSecrets = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      await api.uploadYoutubeSecrets(f);
      notify("Uploaded Google OAuth client_secrets.json.");
      await load();
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      if (secretsRef.current) secretsRef.current.value = "";
    }
  };

  const handleConnectYoutube = async () => {
    try {
      const { auth_url } = await api.getYoutubeAuthUrl();
      window.open(auth_url, "clipforge_yt_oauth", "width=540,height=680");
    } catch (e: any) {
      notify(e.message, "err");
    }
  };

  const handleDisconnectYoutubeConfirmed = async () => {
    try {
      await api.disconnectYoutube();
      notify("Disconnected YouTube account.");
      await load();
      onSettingsSaved();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setConfirmDisconnectYt(false);
    }
  };

  const handleTestInstagram = async () => {
    setIgTestResult(null);
    try {
      await api.patchSettings(form);
      const res = await api.testInstagram();
      if (res.connected) {
        setIgTestResult(`Connected as @${res.username}`);
        notify(`Instagram connected as @${res.username}.`);
      } else {
        setIgTestResult(`Failed: ${res.error}`);
        notify(res.error || "Instagram test failed", "err");
      }
      await load();
    } catch (e: any) {
      notify(e.message, "err");
    }
  };

  const handleUploadBgm = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const res = await api.uploadBgmTrack(f);
      setBgmTracks((res.tracks || []).filter((t) => t.id !== "none"));
      setField("bgm_track", res.track_id);
      setField("bgm_enabled", true);
      notify(`Uploaded custom music track: ${f.name}`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      if (bgmUploadRef.current) bgmUploadRef.current.value = "";
    }
  };

  const handleUploadIntroAudio = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const res = await api.uploadIntroAudio(f);
      setIntroTracks(res.tracks || []);
      setField("intro_sfx_preset", res.track_id);
      setField("intro_sfx_enabled", true);
      notify(`Uploaded custom intro audio: ${f.name}`);
      onSettingsSaved();
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      if (introUploadRef.current) introUploadRef.current.value = "";
    }
  };

  const handleDeleteIntroAudio = async (trackId: string) => {
    if (!trackId.startsWith("custom:")) return;
    const fname = trackId.slice("custom:".length);
    try {
      stopPreview();
      const res = await api.deleteIntroAudio(fname);
      setIntroTracks(res.tracks || []);
      if (form.intro_sfx_preset === trackId) {
        setField("intro_sfx_preset", "esports_whoosh_pop");
      }
      notify("Deleted custom intro audio.");
    } catch (err: any) {
      notify(err.message, "err");
    }
  };

  const handleUploadOutroAudio = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const res = await api.uploadOutroAudio(f);
      setOutroTracks(res.tracks || []);
      setField("outro_audio_track", res.track_id);
      setField("outro_audio_enabled", true);
      notify(`Uploaded custom outro music: ${f.name}`);
      onSettingsSaved();
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      if (outroUploadRef.current) outroUploadRef.current.value = "";
    }
  };

  const handleDeleteOutroAudio = async (trackId: string) => {
    if (!trackId.startsWith("custom:")) return;
    const fname = trackId.slice("custom:".length);
    try {
      stopPreview();
      const res = await api.deleteOutroAudio(fname);
      setOutroTracks(res.tracks || []);
      if (form.outro_audio_track === trackId) {
        setField("outro_audio_track", "none");
        setField("outro_audio_enabled", false);
      }
      notify("Deleted custom outro music.");
    } catch (err: any) {
      notify(err.message, "err");
    }
  };

  const handleApplyReplayToObs = async () => {
    setSyncingObsReplay(true);
    try {
      const res = await api.configureReplayBuffer({
        replay_buffer_duration_sec: Number(form.obs_replay_buffer_duration_sec ?? 120),
        capture_duration_sec: Number(form.default_clip_duration_sec ?? 45),
        apply_to_obs: true,
      });
      notify(res.obs_sync?.message || "Saved replay buffer & capture durations.");
      await load();
      onSettingsSaved();
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setSyncingObsReplay(false);
    }
  };

  const handleTestDiscord = async () => {
    setDiscordTestResult(null);
    try {
      await api.patchSettings(form);
      await api.testDiscordWebhook(form.discord_webhook_url);
      setDiscordTestResult("Test alert delivered!");
      notify("Discord Webhook connected — check your channel.");
      await load();
      onSettingsSaved();
    } catch (e: any) {
      setDiscordTestResult(`Failed: ${e.message}`);
      notify(e.message, "err");
    }
  };

  if (loadError && !data) {
    return (
      <div className="studio-card p-8 text-center space-y-3">
        <p className="text-sm text-red-200">{loadError}</p>
        <button type="button" onClick={load} className="studio-btn-secondary text-xs">
          Retry Loading Settings
        </button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="space-y-4">
        <div className="h-8 w-56 rounded-lg bg-obsidian-850 animate-pulse motion-reduce:animate-none" />
        <div className="studio-card h-96 animate-pulse motion-reduce:animate-none" />
      </div>
    );
  }

  const tabs: { id: SettingsTab; label: string; icon: React.ComponentType<any> }[] = [
    { id: "obs", label: "OBS Studio", icon: Tv },
    { id: "triggers", label: "Triggers & Hotkey", icon: Sliders },
    { id: "audio", label: "Render, SFX & Music", icon: Music },
    { id: "ai", label: "AI & Subtitles", icon: Sparkles },
    { id: "scheduler", label: "Drip Scheduler", icon: CalendarClock },
    { id: "platforms", label: "Publishing & Discord", icon: BellRing },
    { id: "storage", label: "Storage & Cleanup", icon: HardDrive },
  ];

  const activeIntroAudio = form.intro_sfx_enabled
    ? form.intro_sfx_preset || "esports_whoosh_pop"
    : "none";
  const activeOutroAudio = form.outro_audio_enabled
    ? form.outro_audio_track || "none"
    : "none";
  const activeIntroTransition = form.intro_effect_enabled
    ? form.intro_effect_style || "zoom_flash"
    : "none";
  const activeOutroTransition = form.outro_effect_enabled
    ? form.outro_effect_style || "none"
    : "none";
  const activeBgm =
    form.bgm_track && form.bgm_track !== "none" ? form.bgm_track : "phonk_pulse";
  const hotkeyConflict =
    Boolean(form.hotkey_enabled) &&
    Boolean(form.raw_replay_hotkey_enabled) &&
    String(form.hotkey_combo || "").trim().toLowerCase() !== "" &&
    String(form.hotkey_combo || "").trim().toLowerCase() ===
      String(form.raw_replay_hotkey_combo || "").trim().toLowerCase();

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">Studio Settings</h2>
          <p className="text-sm text-slate-300 mt-0.5">
            Saved locally on your PC and applied immediately without restarting.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {playingPreview && (
            <button
              type="button"
              onClick={stopPreview}
              className="studio-btn-secondary text-xs border-crimson-400/50 text-crimson-400"
            >
              <Square className="w-3.5 h-3.5 fill-current" /> Stop Audio Preview
            </button>
          )}
          <button
            type="button"
            onClick={handleSave}
            disabled={saving || !isDirty}
            className="studio-btn-primary whitespace-nowrap text-xs"
          >
            <Save className="w-4 h-4" />
            {saving ? "Saving..." : isDirty ? "Save Changes" : "Saved"}
          </button>
        </div>
      </div>

      {/* Mobile Section Selector */}
      <div className="md:hidden">
        <label htmlFor="settings-section-select" className="text-xs text-slate-300 block mb-1">
          Settings Section
        </label>
        <select
          id="settings-section-select"
          value={tab}
          onChange={(e) => switchTab(e.target.value as SettingsTab)}
          className="studio-input text-sm font-semibold"
        >
          {tabs.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label}
            </option>
          ))}
        </select>
      </div>

      {/* Desktop Vertical Sub-Nav + Content */}
      <div className="flex flex-col md:flex-row gap-5 items-start">
        <nav
          aria-label="Settings sections"
          className="hidden md:flex flex-col gap-1 w-56 shrink-0 studio-card p-2"
        >
          {tabs.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => switchTab(t.id)}
                aria-current={active ? "page" : undefined}
                className={`w-full px-3 py-2.5 rounded-lg text-sm font-medium inline-flex items-center gap-2.5 text-left transition ${
                  active
                    ? "bg-crimson-500 text-white font-semibold"
                    : "text-slate-300 hover:text-white hover:bg-obsidian-800"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{t.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex-1 w-full studio-card p-5 md:p-6 space-y-5">
          {/* TAB 1: OBS STUDIO */}
          {tab === "obs" && (
            <>
              <h3 className="text-base font-bold text-white">
                OBS Studio Connection &amp; Replay Buffer
              </h3>
              <div className="pb-4 border-b border-slate-800/80">
                <p className="max-w-[68ch] text-xs text-cyan-100 leading-relaxed">
                  <strong>Quick OBS Setup:</strong> Open OBS Studio →{" "}
                  <code>Tools → WebSocket Server Settings</code> → enable port <code>4455</code> and
                  paste the password below. Then open <code>Settings → Output → Replay Buffer</code>{" "}
                  and set Maximum Replay Time to <code>60–120s</code>.
                </p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label htmlFor="set-obs-host" className="text-xs text-slate-300 block mb-1">
                    OBS Host
                  </label>
                  <input
                    id="set-obs-host"
                    value={form.obs_host || ""}
                    onChange={(e) => setField("obs_host", e.target.value)}
                    className="studio-input font-mono"
                  />
                </div>
                <div>
                  <label htmlFor="set-obs-port" className="text-xs text-slate-300 block mb-1">
                    WebSocket Port
                  </label>
                  <input
                    id="set-obs-port"
                    type="number"
                    value={form.obs_port || 4455}
                    onChange={(e) => setField("obs_port", Number(e.target.value))}
                    className="studio-input font-mono tabular"
                  />
                </div>
                <div>
                  <label htmlFor="set-obs-pass" className="text-xs text-slate-300 block mb-1">
                    WebSocket Password
                  </label>
                  <input
                    id="set-obs-pass"
                    type="password"
                    value={form.obs_password || ""}
                    onChange={(e) => setField("obs_password", e.target.value)}
                    className="studio-input font-mono"
                    placeholder="Leave blank if auth disabled"
                  />
                </div>
              </div>
              <div>
                <label htmlFor="set-obs-dir" className="text-xs text-slate-300 block mb-1">
                  Fallback Replay Folder (optional — OBS reports the exact file automatically)
                </label>
                <input
                  id="set-obs-dir"
                  value={form.obs_replay_dir || ""}
                  onChange={(e) => setField("obs_replay_dir", e.target.value)}
                  className="studio-input font-mono"
                  placeholder="C:\Users\<YourName>\Videos"
                />
              </div>

              {/* Replay Buffer Duration & Clip Capture Seconds */}
              <div className="pt-5 border-t border-slate-800 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-sm font-bold text-white">
                      Replay Buffer Duration &amp; Clip Capture Window
                    </h4>
                    <p className="text-xs text-slate-400 mt-0.5 max-w-[68ch]">
                      Choose how many seconds OBS keeps in RAM (full Raw Replay length) and how many
                      trailing seconds ClipForge captures when an Auto-Clip trigger fires.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleApplyReplayToObs}
                    disabled={syncingObsReplay}
                    className="studio-btn-secondary text-xs px-3 py-2 border-cyan-500/40 text-cyan-200 hover:bg-cyan-950/40 whitespace-nowrap"
                  >
                    {syncingObsReplay ? "Syncing to OBS..." : "Apply Duration to OBS Now"}
                  </button>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="rounded-xl border border-slate-800 bg-obsidian-950/70 p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <label htmlFor="set-rb-dur" className="text-xs font-semibold text-white">
                        OBS Replay Buffer Duration (seconds)
                      </label>
                      <span className="text-xs font-mono text-cyan-300 tabular">
                        {Number(form.obs_replay_buffer_duration_sec ?? 120)}s
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {[30, 60, 90, 120, 180, 300].map((sec) => {
                        const active = Number(form.obs_replay_buffer_duration_sec ?? 120) === sec;
                        return (
                          <button
                            key={sec}
                            type="button"
                            onClick={() => setField("obs_replay_buffer_duration_sec", sec)}
                            className={`px-2.5 py-1 rounded-md text-xs font-mono font-semibold transition tabular ${
                              active
                                ? "bg-crimson-500 text-white"
                                : "bg-obsidian-800 text-slate-300 hover:text-white hover:bg-obsidian-700"
                            }`}
                          >
                            {sec >= 60 ? `${sec / 60}m (${sec}s)` : `${sec}s`}
                          </button>
                        );
                      })}
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        id="set-rb-dur"
                        type="number"
                        min={10}
                        max={600}
                        step={5}
                        value={form.obs_replay_buffer_duration_sec ?? 120}
                        onChange={(e) =>
                          setField(
                            "obs_replay_buffer_duration_sec",
                            Math.max(10, Math.min(600, Number(e.target.value) || 60))
                          )
                        }
                        className="studio-input font-mono text-xs w-28 tabular"
                      />
                      <span className="text-xs text-slate-400">
                        Custom length (10–600s). Saved in full by the Raw Replay hotkey.
                      </span>
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-800 bg-obsidian-950/70 p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <label htmlFor="set-capture-dur" className="text-xs font-semibold text-white">
                        Auto-Clip Capture Length (seconds)
                      </label>
                      <span className="text-xs font-mono text-amber-300 tabular">
                        Last {Number(form.default_clip_duration_sec ?? 45)}s
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {[15, 20, 30, 45, 60, 90].map((sec) => {
                        const active = Number(form.default_clip_duration_sec ?? 45) === sec;
                        return (
                          <button
                            key={sec}
                            type="button"
                            onClick={() => setField("default_clip_duration_sec", sec)}
                            className={`px-2.5 py-1 rounded-md text-xs font-mono font-semibold transition tabular ${
                              active
                                ? "bg-crimson-500 text-white"
                                : "bg-obsidian-800 text-slate-300 hover:text-white hover:bg-obsidian-700"
                            }`}
                          >
                            {sec}s
                          </button>
                        );
                      })}
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        id="set-capture-dur"
                        type="number"
                        min={5}
                        max={300}
                        step={5}
                        value={form.default_clip_duration_sec ?? 45}
                        onChange={(e) =>
                          setField(
                            "default_clip_duration_sec",
                            Math.max(5, Math.min(300, Number(e.target.value) || 30))
                          )
                        }
                        className="studio-input font-mono text-xs w-28 tabular"
                      />
                      <span className="text-xs text-slate-400">
                        Trailing seconds extracted for Shorts/Reels (full replay stays trimmable).
                      </span>
                    </div>
                    {Number(form.default_clip_duration_sec ?? 45) >
                      Number(form.obs_replay_buffer_duration_sec ?? 120) && (
                      <p className="text-xs text-amber-300">
                        Capture length is longer than your OBS Replay Buffer duration — OBS can only
                        capture up to {Number(form.obs_replay_buffer_duration_sec ?? 120)}s.
                      </p>
                    )}
                  </div>
                </div>
              </div>
            </>
          )}

          {/* TAB 2: TRIGGERS & HOTKEY */}
          {tab === "triggers" && (
            <>
              <h3 className="text-base font-bold text-white">
                In-Game Hotkeys, Chat Commands &amp; Hype Spikes
              </h3>

              {/* Dual Manual Hotkey Assignment */}
              <div className="space-y-3">
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <HotkeyRecorder
                    id="set-hotkey"
                    label="Auto-Clip Pipeline Hotkey"
                    description="Saves OBS Replay Buffer and automatically runs ClipForge AI, captions, and 9:16 vertical rendering."
                    value={form.hotkey_combo || "<ctrl>+<alt>+<f9>"}
                    defaultValue="<ctrl>+<alt>+<f9>"
                    enabled={Boolean(form.hotkey_enabled)}
                    onChangeValue={(v) => setField("hotkey_combo", v)}
                    onToggleEnabled={(v) => setField("hotkey_enabled", v)}
                    accent="crimson"
                  />
                  <HotkeyRecorder
                    id="set-raw-hotkey"
                    label="Raw Replay Record Hotkey (Separated)"
                    description="Saves the full raw OBS Replay Buffer directly to disk without triggering auto-clipping, AI, or rendering."
                    value={form.raw_replay_hotkey_combo || "<ctrl>+<alt>+<f10>"}
                    defaultValue="<ctrl>+<alt>+<f10>"
                    enabled={Boolean(form.raw_replay_hotkey_enabled ?? true)}
                    onChangeValue={(v) => setField("raw_replay_hotkey_combo", v)}
                    onToggleEnabled={(v) => setField("raw_replay_hotkey_enabled", v)}
                    error={
                      hotkeyConflict
                        ? "Conflicts with Auto-Clip Hotkey. Assign a different key combination."
                        : null
                    }
                    accent="cyan"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2 border-t border-slate-800">
                <div>
                  <label htmlFor="set-commands" className="text-xs text-slate-300 block mb-1">
                    Chat Trigger Commands (comma separated)
                  </label>
                  <input
                    id="set-commands"
                    value={form.clip_commands || ""}
                    onChange={(e) => setField("clip_commands", e.target.value)}
                    className="studio-input font-mono"
                  />
                </div>
                <div>
                  <label htmlFor="set-global-cd" className="text-xs text-slate-300 block mb-1">
                    Global Cooldown (seconds)
                  </label>
                  <input
                    id="set-global-cd"
                    type="number"
                    value={form.clip_global_cooldown_sec || 30}
                    onChange={(e) => setField("clip_global_cooldown_sec", Number(e.target.value))}
                    className="studio-input font-mono tabular"
                  />
                </div>
                <div>
                  <label htmlFor="set-user-cd" className="text-xs text-slate-300 block mb-1">
                    Per-Viewer Cooldown (seconds)
                  </label>
                  <input
                    id="set-user-cd"
                    type="number"
                    value={form.clip_user_cooldown_sec || 60}
                    onChange={(e) => setField("clip_user_cooldown_sec", Number(e.target.value))}
                    className="studio-input font-mono tabular"
                  />
                </div>
                <div>
                  <label htmlFor="set-spike-min" className="text-xs text-slate-300 block mb-1">
                    Hype Spike Min Messages / 10s
                  </label>
                  <input
                    id="set-spike-min"
                    type="number"
                    value={form.chat_spike_min_messages || 8}
                    onChange={(e) => setField("chat_spike_min_messages", Number(e.target.value))}
                    className="studio-input font-mono tabular"
                  />
                </div>
                <div>
                  <label htmlFor="set-spike-mult" className="text-xs text-slate-300 block mb-1">
                    Hype Spike Multiplier (vs normal chat)
                  </label>
                  <input
                    id="set-spike-mult"
                    type="number"
                    step="0.5"
                    value={form.chat_spike_multiplier || 3.0}
                    onChange={(e) => setField("chat_spike_multiplier", Number(e.target.value))}
                    className="studio-input font-mono tabular"
                  />
                </div>
                <div>
                  <label htmlFor="set-kick-slug" className="text-xs text-slate-300 block mb-1">
                    Default Kick Channel (optional)
                  </label>
                  <input
                    id="set-kick-slug"
                    value={form.kick_channel_slug || ""}
                    onChange={(e) => setField("kick_channel_slug", e.target.value)}
                    className="studio-input font-mono"
                    placeholder="e.g. paradoxkasif"
                  />
                </div>
                <div>
                  <label htmlFor="set-kick-chatroom" className="text-xs text-slate-300 block mb-1">
                    Kick Chatroom ID Override (optional — auto-detected)
                  </label>
                  <input
                    id="set-kick-chatroom"
                    value={form.kick_chatroom_id || ""}
                    onChange={(e) => setField("kick_chatroom_id", e.target.value)}
                    className="studio-input font-mono tabular"
                    placeholder="Leave blank to auto-detect"
                  />
                </div>
              </div>

              <div className="flex flex-wrap gap-6 pt-2 border-t border-slate-800">
                <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.chat_spike_enabled)}
                    onChange={(e) => setField("chat_spike_enabled", e.target.checked)}
                    className="w-4 h-4 accent-crimson-500"
                  />
                  Auto-clip on chat hype spikes
                </label>
              </div>

              {/* Voice Clipping ("Clip That") Settings */}
              <div className="pt-5 border-t border-slate-800 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-sm font-bold text-white flex items-center gap-2">
                    <Mic className="w-4 h-4 text-emerald-400" />
                    Voice Clipping (&quot;Clip That&quot;)
                  </h4>
                  <label className="flex items-center gap-2 text-sm font-semibold text-white cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(form.voice_clip_enabled)}
                      onChange={(e) => setField("voice_clip_enabled", e.target.checked)}
                      className="w-4 h-4 accent-crimson-500"
                    />
                    Enable Voice Clipping
                  </label>
                </div>

                <p className="max-w-[68ch] text-xs text-slate-300 leading-relaxed">
                  Listens locally on your Windows microphone (works even while Valorant is fullscreen
                  and the browser is closed). Only transcribes short spoken bursts so idle CPU stays
                  under 1%.
                </p>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label htmlFor="set-voice-mic" className="text-xs text-slate-300 block mb-1">
                      Microphone Device
                    </label>
                    <select
                      id="set-voice-mic"
                      value={form.voice_clip_device || ""}
                      onChange={(e) => setField("voice_clip_device", e.target.value)}
                      className="studio-input text-xs"
                    >
                      <option value="">Default System Microphone</option>
                      {mics.map((m) => (
                        <option key={`${m.index}-${m.name}`} value={m.name}>
                          {m.name}
                          {m.is_default ? " (Default)" : ""}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label htmlFor="set-voice-cd" className="text-xs text-slate-300 block mb-1">
                      Voice Cooldown (seconds)
                    </label>
                    <input
                      id="set-voice-cd"
                      type="number"
                      min={5}
                      max={120}
                      value={form.voice_clip_cooldown_sec ?? 20}
                      onChange={(e) =>
                        setField("voice_clip_cooldown_sec", Number(e.target.value) || 20)
                      }
                      className="studio-input font-mono text-xs tabular"
                    />
                  </div>

                  <div className="md:col-span-2">
                    <label htmlFor="set-voice-phrases" className="text-xs text-slate-300 block mb-1">
                      Wake Phrases (comma separated)
                    </label>
                    <input
                      id="set-voice-phrases"
                      value={form.voice_clip_phrases || ""}
                      onChange={(e) => setField("voice_clip_phrases", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="clip that, clip it, clip this, save that clip, clipforge"
                    />
                  </div>

                  <div className="md:col-span-2 max-w-md">
                    <label htmlFor="set-voice-sens" className="text-xs text-slate-300 block mb-1 tabular">
                      Voice Gate Threshold: {(Number(form.voice_clip_sensitivity ?? 0.018) * 100).toFixed(1)}%{" "}
                      ({Number(form.voice_clip_sensitivity ?? 0.018) <= 0.012
                        ? "High sensitivity"
                        : Number(form.voice_clip_sensitivity ?? 0.018) >= 0.032
                        ? "Loud callouts only"
                        : "Balanced"})
                    </label>
                    <input
                      id="set-voice-sens"
                      type="range"
                      min={0.006}
                      max={0.055}
                      step={0.002}
                      value={Number(form.voice_clip_sensitivity ?? 0.018)}
                      onChange={(e) => setField("voice_clip_sensitivity", Number(e.target.value))}
                      className="w-full accent-crimson-500"
                    />
                  </div>
                </div>
              </div>
            </>
          )}

          {/* TAB 3: RENDER, SFX & MUSIC */}
          {tab === "audio" && (
            <>
              <h3 className="text-base font-bold text-white">
                GPU Encoder, Retention Effects &amp; Auto-Ducked Music
              </h3>

              {/* GPU Encoder */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="set-encoder" className="text-xs text-slate-300 block mb-1">
                    Video Encoder
                  </label>
                  <select
                    id="set-encoder"
                    value={form.preferred_encoder || "h264_nvenc"}
                    onChange={(e) => setField("preferred_encoder", e.target.value)}
                    className="studio-input"
                  >
                    <option value="h264_nvenc">NVIDIA RTX NVENC (Fastest)</option>
                    <option value="libx264">CPU Software (libx264)</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="set-fps" className="text-xs text-slate-300 block mb-1">
                    Output Frame Rate
                  </label>
                  <select
                    id="set-fps"
                    value={form.output_fps || 60}
                    onChange={(e) => setField("output_fps", Number(e.target.value))}
                    className="studio-input"
                  >
                    <option value={60}>60 fps (Recommended)</option>
                    <option value={30}>30 fps (Smaller files)</option>
                  </select>
                </div>
              </div>

              <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(form.game_safe_priority)}
                  onChange={(e) => setField("game_safe_priority", e.target.checked)}
                  className="w-4 h-4 accent-crimson-500"
                />
                Game-Safe Low Process Priority (protects Valorant FPS during renders)
              </label>

              {/* Intro & Hook Controls (single toggle paired directly with its selector) */}
              <div className="pt-4 border-t border-slate-800 space-y-4">
                <h4 className="text-sm font-bold text-white">Default Clip Effects (Auto Pipeline)</h4>
                <p className="text-xs text-slate-300">
                  These apply automatically to every new clip. You can still toggle any effect off
                  per clip after rendering inside Review Queue.
                </p>

                {/* Intro & Outro Video Transitions (Dropdown Selectors) */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <label htmlFor="set-intro-trans" className="text-sm font-medium text-white block">
                      Intro Video Transition
                    </label>
                    <select
                      id="set-intro-trans"
                      value={activeIntroTransition}
                      onChange={(e) => {
                        const val = e.target.value;
                        setField("intro_effect_style", val);
                        setField("intro_effect_enabled", val !== "none");
                      }}
                      className="studio-input text-xs"
                    >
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
                    <p className="text-xs text-slate-400">
                      {introTransitions.find((t) => t.id === activeIntroTransition)?.description ||
                        "Opening visual transition applied to the start of every clip."}
                    </p>
                  </div>

                  <div className="space-y-1.5">
                    <label htmlFor="set-outro-trans" className="text-sm font-medium text-white block">
                      Outro Video Transition
                    </label>
                    <select
                      id="set-outro-trans"
                      value={activeOutroTransition}
                      onChange={(e) => {
                        const val = e.target.value;
                        setField("outro_effect_style", val);
                        setField("outro_effect_enabled", val !== "none");
                      }}
                      className="studio-input text-xs"
                    >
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
                    <p className="text-xs text-slate-400">
                      {outroTransitions.find((t) => t.id === activeOutroTransition)?.description ||
                        "Closing visual transition applied at the end of every clip."}
                    </p>
                  </div>
                </div>

                {/* Intro & Outro Music / Audio Selectors + Custom Uploads */}
                <div className="grid grid-cols-1 gap-4 pt-3 border-t border-slate-800/80">
                  {/* Intro Music / SFX */}
                  <div className="rounded-xl border border-slate-800 bg-obsidian-950/70 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <label htmlFor="set-intro-audio" className="text-sm font-semibold text-white block">
                          Intro Music / Sound Effect
                        </label>
                        <p className="text-xs text-slate-400">
                          Plays right at the opening hook. Pick a built-in sting/music track or upload your own MP3/WAV.
                        </p>
                      </div>
                      <input
                        ref={introUploadRef}
                        type="file"
                        accept=".mp3,.wav,.m4a,.ogg"
                        onChange={handleUploadIntroAudio}
                        className="hidden"
                      />
                    </div>

                    <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                      <select
                        id="set-intro-audio"
                        value={activeIntroAudio}
                        onChange={(e) => {
                          stopPreview();
                          const val = e.target.value;
                          setField("intro_sfx_preset", val);
                          setField("intro_sfx_enabled", val !== "none");
                        }}
                        className="studio-input text-xs w-full sm:flex-1 min-w-0"
                      >
                        {(introTracks.length > 0
                          ? introTracks
                          : [
                              { id: "none", label: "None (No Intro Audio)", description: "", source: "builtin" },
                              { id: "esports_whoosh_pop", label: "Whoosh + Sub-Bass Pop + Sparkle (0.42s)", description: "", source: "builtin" },
                              { id: "sub_impact", label: "Heavy Esports Bass Drop + Crisp Air Snap (0.40s)", description: "", source: "builtin" },
                              { id: "arcade_spark", label: "Snappy Rising Synth Spark + Click (0.30s)", description: "", source: "builtin" },
                              { id: "hype_riser", label: "Hype Trap Intro Beat Drop (2.4s Music Sting)", description: "", source: "builtin" },
                              { id: "cyber_fanfare", label: "Esports Synth Intro Theme (2.8s Music Opening)", description: "", source: "builtin" },
                            ]
                        ).map((tr) => (
                          <option key={tr.id} value={tr.id}>
                            {tr.label}
                          </option>
                        ))}
                      </select>

                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          disabled={activeIntroAudio === "none"}
                          onClick={() =>
                            toggleAudioPreview(
                              `intro:${activeIntroAudio}`,
                              `/api/settings/audio/intro/preview?track_id=${encodeURIComponent(activeIntroAudio)}`
                            )
                          }
                          className={`px-3 py-2 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 whitespace-nowrap transition disabled:opacity-40 ${
                            playingPreview?.startsWith("intro:")
                              ? "bg-crimson-500 text-white"
                              : "studio-btn-secondary"
                          }`}
                        >
                          {playingPreview?.startsWith("intro:") ? (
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
                          onClick={() => introUploadRef.current?.click()}
                          className="studio-btn-secondary text-xs px-3 py-2 whitespace-nowrap"
                        >
                          <Upload className="w-3.5 h-3.5" /> Upload Intro
                        </button>
                        {activeIntroAudio.startsWith("custom:") && (
                          <button
                            type="button"
                            onClick={() => handleDeleteIntroAudio(activeIntroAudio)}
                            title="Delete selected custom intro audio"
                            aria-label="Delete selected custom intro audio"
                            className="p-2 rounded-lg text-slate-400 hover:text-red-300 hover:bg-red-950/50 transition"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    {activeIntroAudio !== "none" && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
                        <div>
                          <label htmlFor="set-intro-vol" className="text-xs text-slate-300 block mb-1 tabular">
                            Intro Volume: {Math.round(Number(form.intro_audio_volume ?? 0.82) * 100)}%
                          </label>
                          <input
                            id="set-intro-vol"
                            type="range"
                            min={0.15}
                            max={1.1}
                            step={0.05}
                            value={Number(form.intro_audio_volume ?? 0.82)}
                            onChange={(e) => setField("intro_audio_volume", Number(e.target.value))}
                            className="w-full accent-crimson-500"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <label htmlFor="set-intro-dur" className="text-xs text-slate-300 shrink-0">
                            Max Intro Length (sec):
                          </label>
                          <input
                            id="set-intro-dur"
                            type="number"
                            min={0.5}
                            max={12}
                            step={0.5}
                            value={form.intro_audio_duration_sec ?? 3.5}
                            onChange={(e) =>
                              setField(
                                "intro_audio_duration_sec",
                                Math.max(0.5, Math.min(12, Number(e.target.value) || 3.5))
                              )
                            }
                            className="studio-input font-mono text-xs w-24 tabular"
                          />
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Outro Music / Audio */}
                  <div className="rounded-xl border border-slate-800 bg-obsidian-950/70 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <label htmlFor="set-outro-audio" className="text-sm font-semibold text-white block">
                          Outro Music / Closing Sting
                        </label>
                        <p className="text-xs text-slate-400">
                          Fades in cleanly over the final seconds of your clip. Pick a built-in outro or upload your own MP3/WAV.
                        </p>
                      </div>
                      <input
                        ref={outroUploadRef}
                        type="file"
                        accept=".mp3,.wav,.m4a,.ogg"
                        onChange={handleUploadOutroAudio}
                        className="hidden"
                      />
                    </div>

                    <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                      <select
                        id="set-outro-audio"
                        value={activeOutroAudio}
                        onChange={(e) => {
                          stopPreview();
                          const val = e.target.value;
                          setField("outro_audio_track", val);
                          setField("outro_audio_enabled", val !== "none");
                        }}
                        className="studio-input text-xs w-full sm:flex-1 min-w-0"
                      >
                        {(outroTracks.length > 0
                          ? outroTracks
                          : [
                              { id: "none", label: "None (No Outro Music)", description: "", source: "builtin" },
                              { id: "valorant_outro_drop", label: "Esports Bass Outro + Clean Fade (3.0s)", description: "", source: "builtin" },
                              { id: "chill_fade_out", label: "Lo-Fi Warm Chord Outro (3.5s)", description: "", source: "builtin" },
                              { id: "hype_sting_out", label: "Snappy Victory Synth Sting (2.2s)", description: "", source: "builtin" },
                              { id: "cinematic_boom", label: "Deep Sub-Boom Tail Fade (2.6s)", description: "", source: "builtin" },
                            ]
                        ).map((tr) => (
                          <option key={tr.id} value={tr.id}>
                            {tr.label}
                          </option>
                        ))}
                      </select>

                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          disabled={activeOutroAudio === "none"}
                          onClick={() =>
                            toggleAudioPreview(
                              `outro:${activeOutroAudio}`,
                              `/api/settings/audio/outro/preview?track_id=${encodeURIComponent(activeOutroAudio)}`
                            )
                          }
                          className={`px-3 py-2 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 whitespace-nowrap transition disabled:opacity-40 ${
                            playingPreview?.startsWith("outro:")
                              ? "bg-crimson-500 text-white"
                              : "studio-btn-secondary"
                          }`}
                        >
                          {playingPreview?.startsWith("outro:") ? (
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
                          onClick={() => outroUploadRef.current?.click()}
                          className="studio-btn-secondary text-xs px-3 py-2 whitespace-nowrap"
                        >
                          <Upload className="w-3.5 h-3.5" /> Upload Outro
                        </button>
                        {activeOutroAudio.startsWith("custom:") && (
                          <button
                            type="button"
                            onClick={() => handleDeleteOutroAudio(activeOutroAudio)}
                            title="Delete selected custom outro music"
                            aria-label="Delete selected custom outro music"
                            className="p-2 rounded-lg text-slate-400 hover:text-red-300 hover:bg-red-950/50 transition"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    {activeOutroAudio !== "none" && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
                        <div>
                          <label htmlFor="set-outro-vol" className="text-xs text-slate-300 block mb-1 tabular">
                            Outro Volume: {Math.round(Number(form.outro_audio_volume ?? 0.68) * 100)}%
                          </label>
                          <input
                            id="set-outro-vol"
                            type="range"
                            min={0.15}
                            max={1.1}
                            step={0.05}
                            value={Number(form.outro_audio_volume ?? 0.68)}
                            onChange={(e) => setField("outro_audio_volume", Number(e.target.value))}
                            className="w-full accent-crimson-500"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <label htmlFor="set-outro-dur" className="text-xs text-slate-300 shrink-0">
                            Outro Tail Length (sec):
                          </label>
                          <input
                            id="set-outro-dur"
                            type="number"
                            min={1.0}
                            max={12}
                            step={0.5}
                            value={form.outro_audio_duration_sec ?? 3.0}
                            onChange={(e) =>
                              setField(
                                "outro_audio_duration_sec",
                                Math.max(1.0, Math.min(12, Number(e.target.value) || 3.0))
                              )
                            }
                            className="studio-input font-mono text-xs w-24 tabular"
                          />
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">

                  {/* Hook Banner + Duration */}
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 text-sm font-medium text-white cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(form.hook_banner_enabled)}
                        onChange={(e) => setField("hook_banner_enabled", e.target.checked)}
                        className="w-4 h-4 accent-crimson-500"
                      />
                      Viral Hook Banner (Pop-In Top Overlay)
                    </label>
                    <div className="flex items-center gap-2">
                      <label htmlFor="set-hook-dur" className="text-xs text-slate-300 shrink-0">
                        Duration (sec):
                      </label>
                      <input
                        id="set-hook-dur"
                        type="number"
                        step="0.25"
                        min={1.0}
                        max={5.0}
                        disabled={!form.hook_banner_enabled}
                        value={form.hook_banner_duration_sec ?? 2.5}
                        onChange={(e) =>
                          setField("hook_banner_duration_sec", Number(e.target.value))
                        }
                        className="studio-input font-mono text-xs w-28 tabular disabled:opacity-45"
                      />
                    </div>
                  </div>

                  {/* Facecam Reaction Zoom */}
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 text-sm font-medium text-white cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(form.reaction_zoom_enabled)}
                        onChange={(e) => setField("reaction_zoom_enabled", e.target.checked)}
                        className="w-4 h-4 accent-crimson-500"
                      />
                      Facecam Reaction Zoom-Punch
                    </label>
                    <p className="text-xs text-slate-400">
                      Smoothly punches in your facecam on the loudest audio reaction peak.
                    </p>
                  </div>

                  {/* Cat Meme Stickers */}
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 text-sm font-medium text-white cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(form.meme_stickers_enabled ?? true)}
                        onChange={(e) => setField("meme_stickers_enabled", e.target.checked)}
                        className="w-4 h-4 accent-crimson-500"
                      />
                      Cat Meme Stickers
                    </label>
                    <p className="text-xs text-slate-400">
                      Pops a compact emotion-matched cat cutout right above the invoking caption word.
                    </p>
                    <div className="flex items-center gap-3">
                      <label className="text-xs text-slate-400" htmlFor="meme-sticker-size">
                        Sticker max size (px)
                      </label>
                      <input
                        id="meme-sticker-size"
                        type="number"
                        min={70}
                        max={260}
                        step={10}
                        disabled={!(form.meme_stickers_enabled ?? true)}
                        value={form.meme_sticker_size ?? 132}
                        onChange={(e) => setField("meme_sticker_size", Number(e.target.value))}
                        className="studio-input font-mono text-xs w-28 tabular disabled:opacity-45"
                      />
                    </div>
                  </div>
                </div>

                {/* Background Music (Mobile-safe flex-col sm:flex-row) */}
                <div className="pt-4 border-t border-slate-800 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-white cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(form.bgm_enabled)}
                      onChange={(e) => setField("bgm_enabled", e.target.checked)}
                      className="w-4 h-4 accent-crimson-500"
                    />
                    Auto-Ducked Background Music (lowers automatically when you talk)
                  </label>

                  <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                    <label htmlFor="set-bgm-track" className="sr-only">
                      Background music track
                    </label>
                    <select
                      id="set-bgm-track"
                      disabled={!form.bgm_enabled}
                      value={activeBgm}
                      onChange={(e) => {
                        stopPreview();
                        setField("bgm_track", e.target.value);
                      }}
                      className="studio-input w-full sm:flex-1 min-w-0 text-xs disabled:opacity-45"
                    >
                      {bgmTracks.map((tr) => (
                        <option key={tr.id} value={tr.id}>
                          {tr.label}
                        </option>
                      ))}
                    </select>

                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={!form.bgm_enabled}
                        onClick={() =>
                          toggleAudioPreview(
                            `bgm:${activeBgm}`,
                            `/api/settings/bgm/preview?track_id=${encodeURIComponent(activeBgm)}`
                          )
                        }
                        className={`flex-1 sm:flex-none px-3 py-2 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 whitespace-nowrap transition disabled:opacity-40 ${
                          playingPreview?.startsWith("bgm:")
                            ? "bg-crimson-500 text-white"
                            : "studio-btn-secondary"
                        }`}
                      >
                        {playingPreview?.startsWith("bgm:") ? (
                          <>
                            <Square className="w-3.5 h-3.5 fill-current" /> Stop
                          </>
                        ) : (
                          <>
                            <Volume2 className="w-3.5 h-3.5" /> Listen
                          </>
                        )}
                      </button>

                      <input
                        ref={bgmUploadRef}
                        type="file"
                        accept=".mp3,.wav,.m4a,.ogg"
                        onChange={handleUploadBgm}
                        className="hidden"
                      />
                      <button
                        type="button"
                        onClick={() => bgmUploadRef.current?.click()}
                        className="flex-1 sm:flex-none studio-btn-secondary text-xs px-3 py-2 whitespace-nowrap"
                      >
                        <Upload className="w-3.5 h-3.5" /> Upload MP3/WAV
                      </button>
                    </div>
                  </div>

                  <div className="max-w-sm">
                    <label htmlFor="set-bgm-vol" className="text-xs text-slate-300 block mb-1 tabular">
                      Music Mix Level: {Math.round(Number(form.bgm_volume ?? 0.18) * 100)}%
                    </label>
                    <input
                      id="set-bgm-vol"
                      type="range"
                      min={0.05}
                      max={0.45}
                      step={0.01}
                      disabled={!form.bgm_enabled}
                      value={Number(form.bgm_volume ?? 0.18)}
                      onChange={(e) => setField("bgm_volume", Number(e.target.value))}
                      className="w-full accent-crimson-500 disabled:opacity-45"
                    />
                  </div>
                </div>

                {/* Brand Assets & Default Video Overlays Library */}
                <div className="pt-4 border-t border-slate-800 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h4 className="text-sm font-semibold text-white flex items-center gap-2">
                        <ImageIcon className="w-4 h-4 text-cyan-300" />
                        Brand Logos &amp; Custom Overlay Assets
                      </h4>
                      <p className="max-w-[68ch] text-xs text-slate-400 mt-0.5">
                        Upload transparent PNG/WebP logos, sponsor badges, or custom images to drag
                        onto any clip in Review Queue, or set global copyright watermarks for new clips.
                      </p>
                    </div>
                    <input
                      ref={overlayAssetUploadRef}
                      type="file"
                      accept=".png,.webp,.jpg,.jpeg"
                      onChange={handleUploadOverlayAsset}
                      className="hidden"
                    />
                    <button
                      type="button"
                      onClick={() => overlayAssetUploadRef.current?.click()}
                      className="studio-btn-secondary text-xs px-3 py-2 whitespace-nowrap"
                    >
                      <Upload className="w-3.5 h-3.5" /> Upload Logo / Image
                    </button>
                  </div>

                  {overlayAssets.length > 0 ? (
                    <div className="flex flex-wrap gap-2">
                      {overlayAssets.map((a) => (
                        <div
                          key={a.filename}
                          className="inline-flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-obsidian-950 border border-slate-800 text-xs text-slate-200"
                        >
                          <img
                            src={a.url}
                            alt={a.label}
                            className="w-7 h-7 object-contain rounded bg-obsidian-800"
                          />
                          <div className="min-w-0">
                            <div className="font-medium truncate max-w-[130px]">{a.label}</div>
                            <div className="text-slate-400 font-mono tabular">
                              {a.width}×{a.height}
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleDeleteOverlayAsset(a.filename)}
                            aria-label={`Delete ${a.label}`}
                            className="p-1 text-slate-400 hover:text-red-300"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-400">
                      No brand logos or custom images uploaded yet.
                    </p>
                  )}

                  {defaultOverlays.length > 0 && (
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800/70 text-xs">
                      <span className="text-emerald-300">
                        {defaultOverlays.length} default brand overlay(s) active for newly captured clips.
                      </span>
                      <button
                        type="button"
                        onClick={handleClearDefaultOverlays}
                        className="text-slate-300 hover:text-white underline"
                      >
                        Clear Defaults
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}

          {/* TAB 4: AI & SUBTITLES */}
          {tab === "ai" && (
            <>
              <h3 className="text-base font-bold text-white">
                Gemini AI Analysis, Subtitles &amp; Thumbnail Engine
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="set-gemini-key" className="text-xs text-slate-300 block mb-1">
                    Gemini API Key (from aistudio.google.com)
                  </label>
                  <input
                    id="set-gemini-key"
                    type="password"
                    value={form.gemini_api_key || ""}
                    onChange={(e) => setField("gemini_api_key", e.target.value)}
                    className="studio-input font-mono"
                    placeholder="AIza..."
                  />
                </div>
                <div>
                  <label htmlFor="set-gemini-model" className="text-xs text-slate-300 block mb-1">
                    Gemini Video Model
                  </label>
                  <select
                    id="set-gemini-model"
                    value={form.gemini_model || "gemini-4-hydrogen"}
                    onChange={(e) => setField("gemini_model", e.target.value)}
                    className="studio-input font-mono text-xs"
                  >
                    <option value="gemini-4-hydrogen">gemini-4-hydrogen (Balanced)</option>
                    <option value="gemini-4-neon">gemini-4-neon (Highest accuracy)</option>
                    <option value="gemini-3.5-flash-lite">gemini-3.5-flash-lite (Fastest)</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="set-cap-engine" className="text-xs text-slate-300 block mb-1">
                    Subtitle Transcription Engine
                  </label>
                  <select
                    id="set-cap-engine"
                    value={form.default_caption_engine || "auto"}
                    onChange={(e) => setField("default_caption_engine", e.target.value)}
                    className="studio-input text-xs"
                  >
                    <option value="auto">Auto (Local Whisper → Gemini fallback)</option>
                    <option value="whisper">Local Whisper only (Free)</option>
                    <option value="gemini">Gemini Audio only</option>
                    <option value="off">Off</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="set-lang-style" className="text-xs text-slate-300 block mb-1">
                    Clip Titles, Hooks &amp; Captions Language Style
                  </label>
                  <select
                    id="set-lang-style"
                    value={form.content_language_style || "hinglish_gaming"}
                    onChange={(e) => setField("content_language_style", e.target.value)}
                    className="studio-input text-xs"
                  >
                    <option value="hinglish_gaming">Hinglish / Indian Valorant Gaming</option>
                    <option value="global_english">Global Gaming English</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="set-thumb-eng" className="text-xs text-slate-300 block mb-1">
                    Thumbnail &amp; Cover Engine
                  </label>
                  <select
                    id="set-thumb-eng"
                    value={form.thumbnail_engine || "pro_esports"}
                    onChange={(e) => setField("thumbnail_engine", e.target.value)}
                    className="studio-input text-xs"
                  >
                    <option value="pro_esports">Pro Esports Compositor (Free Local)</option>
                    <option value="cloudflare_flux">Cloudflare FLUX Backdrop (Free 10K/day)</option>
                    <option value="gemini_nano_banana">Gemini Nano Banana 2K (Paid Tier)</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="set-img-model" className="text-xs text-slate-300 block mb-1">
                    Gemini Image Model (Paid Tier)
                  </label>
                  <select
                    id="set-img-model"
                    value={form.gemini_image_model || "gemini-nano-banana-2.1"}
                    onChange={(e) => setField("gemini_image_model", e.target.value)}
                    className="studio-input font-mono text-xs"
                  >
                    <option value="gemini-nano-banana-2.1">gemini-nano-banana-2.1 (2K)</option>
                    <option value="gemini-nano-banana-3">gemini-nano-banana-3 (Max)</option>
                    <option value="gemini-3.1-flash-lite-image">gemini-3.1-flash-lite-image</option>
                  </select>
                </div>
              </div>

              {/* Optional Cloudflare Workers AI */}
              <div className="pt-4 border-t border-slate-800 space-y-3">
                <h4 className="text-xs font-bold uppercase tracking-wider text-cyan-300">
                  Optional: Free Cloudflare Workers AI Backdrops (FLUX.1-schnell)
                </h4>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="set-cf-acct" className="text-xs text-slate-300 block mb-1">
                      Cloudflare Account ID
                    </label>
                    <input
                      id="set-cf-acct"
                      value={form.cloudflare_account_id || ""}
                      onChange={(e) => setField("cloudflare_account_id", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="32-char Account ID"
                    />
                  </div>
                  <div>
                    <label htmlFor="set-cf-tok" className="text-xs text-slate-300 block mb-1">
                      Cloudflare Workers AI Token
                    </label>
                    <input
                      id="set-cf-tok"
                      type="password"
                      value={form.cloudflare_api_token || ""}
                      onChange={(e) => setField("cloudflare_api_token", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="Workers AI Read/Edit token"
                    />
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap gap-6 pt-3 border-t border-slate-800">
                <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.gemini_enabled)}
                    onChange={(e) => setField("gemini_enabled", e.target.checked)}
                    className="w-4 h-4 accent-crimson-500"
                  />
                  Enable Gemini hype &amp; trim analysis
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.captions_enabled_by_default)}
                    onChange={(e) => setField("captions_enabled_by_default", e.target.checked)}
                    className="w-4 h-4 accent-crimson-500"
                  />
                  Burn animated subtitles by default
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.auto_generate_ai_cover)}
                    onChange={(e) => setField("auto_generate_ai_cover", e.target.checked)}
                    className="w-4 h-4 accent-crimson-500"
                  />
                  Auto-generate 9:16 cover for live clips
                </label>
              </div>
            </>
          )}

          {/* TAB 5: DRIP SCHEDULER */}
          {tab === "scheduler" && (
            <>
              <h3 className="text-base font-bold text-white">Peak-Time Drip Scheduler</h3>
              <p className="text-xs text-slate-300 leading-relaxed">
                Spaces approved clips across your peak gaming hours instead of posting everything at
                once after stream.
              </p>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label htmlFor="set-tz" className="text-xs text-slate-300 block mb-1">
                    Audience Timezone
                  </label>
                  <select
                    id="set-tz"
                    value={form.scheduler_timezone || "Asia/Kolkata"}
                    onChange={(e) => setField("scheduler_timezone", e.target.value)}
                    className="studio-input text-xs"
                  >
                    <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
                    <option value="Asia/Singapore">Asia/Singapore (SGT)</option>
                    <option value="UTC">UTC</option>
                    <option value="Europe/London">Europe/London</option>
                    <option value="America/New_York">America/New_York (EST)</option>
                    <option value="America/Los_Angeles">America/Los_Angeles (PST)</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="set-slots" className="text-xs text-slate-300 block mb-1">
                    Peak Slots (24h, comma separated)
                  </label>
                  <input
                    id="set-slots"
                    value={form.scheduler_peak_slots || "12:30,18:30,21:30"}
                    onChange={(e) => setField("scheduler_peak_slots", e.target.value)}
                    className="studio-input font-mono text-xs"
                    placeholder="12:30,18:30,21:30"
                  />
                </div>
                <div>
                  <label htmlFor="set-gap" className="text-xs text-slate-300 block mb-1">
                    Minimum Gap Between Posts (hours)
                  </label>
                  <input
                    id="set-gap"
                    type="number"
                    min={1}
                    max={24}
                    value={form.scheduler_min_gap_hours ?? 3}
                    onChange={(e) => setField("scheduler_min_gap_hours", Number(e.target.value))}
                    className="studio-input font-mono text-xs tabular"
                  />
                </div>
              </div>

              <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer pt-2">
                <input
                  type="checkbox"
                  checked={Boolean(form.scheduler_use_youtube_native_publish_at)}
                  onChange={(e) =>
                    setField("scheduler_use_youtube_native_publish_at", e.target.checked)
                  }
                  className="w-4 h-4 accent-crimson-500 shrink-0"
                />
                <span>
                  Use YouTube Cloud Scheduling (uploads immediately as private so YouTube publishes
                  even when your PC is off)
                </span>
              </label>
            </>
          )}

          {/* TAB 6: PUBLISHING & DISCORD */}
          {tab === "platforms" && (
            <div className="space-y-6">
              {/* YouTube Section */}
              <section className="space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h3 className="text-base font-bold text-white flex items-center gap-2">
                      <Youtube className="w-4 h-4 text-red-400" /> YouTube Shorts
                    </h3>
                    <div className="text-xs text-slate-300 mt-1 flex items-center gap-1.5">
                      {data.youtube.authenticated ? (
                        <>
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                          Connected: <strong>{data.youtube.channel_title || "YouTube Channel"}</strong>
                        </>
                      ) : (
                        <>
                          <KeyRound className="w-3.5 h-3.5 text-amber-300" />
                          Not connected yet
                        </>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <input
                      ref={secretsRef}
                      type="file"
                      accept=".json"
                      onChange={handleUploadSecrets}
                      className="hidden"
                    />
                    <button
                      type="button"
                      onClick={() => secretsRef.current?.click()}
                      className="studio-btn-secondary text-xs"
                    >
                      <Upload className="w-3.5 h-3.5" />
                      {data.youtube.client_secrets_configured
                        ? "Replace client_secrets.json"
                        : "Upload client_secrets.json"}
                    </button>
                    {data.youtube.authenticated ? (
                      <button
                        type="button"
                        onClick={() => setConfirmDisconnectYt(true)}
                        className="studio-btn-danger text-xs"
                      >
                        Disconnect
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={handleConnectYoutube}
                        disabled={!data.youtube.client_secrets_configured}
                        className="studio-btn-primary text-xs"
                      >
                        Connect YouTube
                      </button>
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
                  <div>
                    <label htmlFor="set-yt-priv" className="text-xs text-slate-300 block mb-1">
                      Default Upload Privacy
                    </label>
                    <select
                      id="set-yt-priv"
                      value={form.youtube_default_privacy || "unlisted"}
                      onChange={(e) => setField("youtube_default_privacy", e.target.value)}
                      className="studio-input text-xs"
                    >
                      <option value="unlisted">Unlisted (Recommended)</option>
                      <option value="public">Public (Immediate)</option>
                      <option value="private">Private</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="set-yt-hype" className="text-xs text-slate-300 block mb-1">
                      Auto-Publish Min Hype (0–100)
                    </label>
                    <input
                      id="set-yt-hype"
                      type="number"
                      min={50}
                      max={100}
                      value={form.youtube_auto_publish_min_hype || 85}
                      onChange={(e) =>
                        setField("youtube_auto_publish_min_hype", Number(e.target.value))
                      }
                      className="studio-input font-mono text-xs tabular"
                    />
                  </div>
                  <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer pb-2">
                    <input
                      type="checkbox"
                      checked={Boolean(form.youtube_auto_publish)}
                      onChange={(e) => setField("youtube_auto_publish", e.target.checked)}
                      className="w-4 h-4 accent-crimson-500"
                    />
                    Auto-publish high-hype Shorts
                  </label>
                </div>
              </section>

              {/* Instagram Reels Section */}
              <section className="pt-5 border-t border-slate-800 space-y-4">
                <h3 className="text-base font-bold text-white">Instagram Reels</h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label htmlFor="set-ig-id" className="text-xs text-slate-300 block mb-1">
                      Instagram Account ID
                    </label>
                    <input
                      id="set-ig-id"
                      value={form.instagram_user_id || ""}
                      onChange={(e) => setField("instagram_user_id", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="1784140..."
                    />
                  </div>
                  <div>
                    <label htmlFor="set-ig-tok" className="text-xs text-slate-300 block mb-1">
                      Access Token
                    </label>
                    <input
                      id="set-ig-tok"
                      type="password"
                      value={form.instagram_access_token || ""}
                      onChange={(e) => setField("instagram_access_token", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="EAA..."
                    />
                  </div>
                  <div>
                    <label htmlFor="set-ig-stage" className="text-xs text-slate-300 block mb-1">
                      Temporary Video Staging
                    </label>
                    <select
                      id="set-ig-stage"
                      value={form.instagram_staging_provider || "cloudflare_tunnel"}
                      onChange={(e) => setField("instagram_staging_provider", e.target.value)}
                      className="studio-input text-xs"
                    >
                      <option value="cloudflare_tunnel">
                        Cloudflare Quick Tunnel ({data.instagram.cloudflared_available ? "Ready" : "Install needed"})
                      </option>
                      <option value="s3">Cloudflare R2 / AWS S3</option>
                      <option value="custom_url">Custom Public HTTPS URL</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="set-ig-hype" className="text-xs text-slate-300 block mb-1">
                      Auto-Publish Min Hype (0–100)
                    </label>
                    <input
                      id="set-ig-hype"
                      type="number"
                      min={50}
                      max={100}
                      value={form.instagram_auto_publish_min_hype || 85}
                      onChange={(e) =>
                        setField("instagram_auto_publish_min_hype", Number(e.target.value))
                      }
                      className="studio-input font-mono text-xs tabular"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(form.instagram_auto_publish)}
                      onChange={(e) => setField("instagram_auto_publish", e.target.checked)}
                      className="w-4 h-4 accent-crimson-500"
                    />
                    Auto-publish high-hype Reels
                  </label>

                  <div className="flex items-center gap-3">
                    {igTestResult && (
                      <span className="text-xs font-mono text-slate-200">{igTestResult}</span>
                    )}
                    <button
                      type="button"
                      onClick={handleTestInstagram}
                      className="studio-btn-secondary text-xs"
                    >
                      Test Instagram Connection
                    </button>
                  </div>
                </div>
              </section>

              {/* Discord Section */}
              <section className="pt-5 border-t border-slate-800 space-y-4">
                <h3 className="text-base font-bold text-white flex items-center gap-2">
                  <BellRing className="w-4 h-4 text-indigo-300" />
                  Discord Auto-Drop &amp; Going Live Alerts
                </h3>
                <p className="text-xs text-slate-300">
                  In Discord: open your channel → <code>Edit Channel → Integrations → Webhooks → Copy Webhook URL</code>.
                </p>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="md:col-span-2">
                    <label htmlFor="set-disc-url" className="text-xs text-slate-300 block mb-1">
                      Discord Channel Webhook URL
                    </label>
                    <input
                      id="set-disc-url"
                      type="password"
                      value={form.discord_webhook_url || ""}
                      onChange={(e) => setField("discord_webhook_url", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="https://discord.com/api/webhooks/..."
                    />
                  </div>
                  <div>
                    <label htmlFor="set-disc-ping" className="text-xs text-slate-300 block mb-1">
                      Role / Everyone Ping (Optional)
                    </label>
                    <input
                      id="set-disc-ping"
                      value={form.discord_role_ping || ""}
                      onChange={(e) => setField("discord_role_ping", e.target.value)}
                      className="studio-input font-mono text-xs"
                      placeholder="@everyone or <@&ROLE_ID>"
                    />
                  </div>
                  <div>
                    <label htmlFor="set-disc-msg" className="text-xs text-slate-300 block mb-1">
                      Default Going Live Message
                    </label>
                    <input
                      id="set-disc-msg"
                      value={form.discord_live_message || ""}
                      onChange={(e) => setField("discord_live_message", e.target.value)}
                      className="studio-input text-xs"
                      placeholder="Valorant Ranked Grind is LIVE! Type !clip on crazy plays!"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex flex-wrap gap-6">
                    <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(form.discord_auto_drop_enabled)}
                        onChange={(e) => setField("discord_auto_drop_enabled", e.target.checked)}
                        className="w-4 h-4 accent-[#5865F2]"
                      />
                      Auto-drop published Shorts &amp; Reels to Discord
                    </label>
                    <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(form.discord_auto_live_alert)}
                        onChange={(e) => setField("discord_auto_live_alert", e.target.checked)}
                        className="w-4 h-4 accent-[#5865F2]"
                      />
                      Auto-send Going Live alert when attaching Live Chat
                    </label>
                  </div>

                  <div className="flex items-center gap-3">
                    {discordTestResult && (
                      <span className="text-xs font-mono text-slate-200">{discordTestResult}</span>
                    )}
                    <button
                      type="button"
                      onClick={handleTestDiscord}
                      className="px-3.5 py-2 rounded-lg bg-[#4752C4] hover:bg-[#3c45a5] text-white text-xs font-semibold transition whitespace-nowrap"
                    >
                      Test Discord Webhook
                    </button>
                  </div>
                </div>
              </section>
            </div>
          )}

          {/* TAB 7: STORAGE & CLEANUP */}
          {tab === "storage" && (
            <StorageManagerPanel notify={notify} onDataChanged={onSettingsSaved} />
          )}
        </div>
      </div>

      {/* Sticky Bottom Unsaved Changes Bar (never lost on mobile scroll) */}
      {isDirty && (
        <div className="sticky bottom-16 md:bottom-4 z-30 studio-card px-4 py-3 border-amber-500/50 bg-obsidian-950/95 backdrop-blur flex flex-wrap items-center justify-between gap-3 shadow-xl">
          <span className="text-xs font-semibold text-amber-200">
            You have unsaved settings changes.
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleDiscard}
              disabled={saving}
              className="studio-btn-secondary text-xs py-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" /> Discard
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="studio-btn-primary text-xs py-1.5"
            >
              <Save className="w-3.5 h-3.5" /> {saving ? "Saving..." : "Save Settings"}
            </button>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmDisconnectYt}
        title="Disconnect YouTube Account?"
        description="ClipForge will remove your saved YouTube OAuth token. You will need to sign in again before publishing or scheduling YouTube Shorts."
        confirmLabel="Disconnect YouTube"
        tone="danger"
        onConfirm={handleDisconnectYoutubeConfirmed}
        onCancel={() => setConfirmDisconnectYt(false)}
      />
    </div>
  );
};

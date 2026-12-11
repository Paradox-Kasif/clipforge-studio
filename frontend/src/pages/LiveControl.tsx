import React, { useState } from "react";
import {
  Activity,
  AlertTriangle,
  BellRing,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  FlaskConical,
  HardDrive,
  Keyboard,
  MessageSquare,
  Mic,
  MicOff,
  Pause,
  Play,
  PowerOff,
  Scissors,
  Settings as SettingsIcon,
  Sparkles,
  Tv,
  Zap,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import type { TabId } from "../App";
import type {
  ChatMessageItem,
  ClipRecord,
  LiveStatus,
  SettingsPayload,
} from "../types";

interface LiveControlProps {
  status: LiveStatus | null;
  clips: ClipRecord[];
  settingsPayload: SettingsPayload | null;
  initialLoading: boolean;
  chatFeed: ChatMessageItem[];
  velocityHistory: number[];
  onRefresh: () => void;
  onOpenClip: (clip: ClipRecord) => void;
  onNavigate: (tab: TabId) => void;
  notify: (
    msg: string,
    tone?: "ok" | "err",
    action?: { label: string; onClick: () => void }
  ) => void;
}

function formatHotkeyLabel(combo: string): string {
  return combo
    .replace(/</g, "")
    .replace(/>/g, "")
    .split("+")
    .map((part) => part.trim().toUpperCase())
    .join(" + ");
}

function formatTriggerLabel(source: ClipRecord["trigger_source"]): string {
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

export const LiveControl: React.FC<LiveControlProps> = ({
  status,
  clips,
  settingsPayload,
  initialLoading,
  chatFeed,
  velocityHistory,
  onRefresh,
  onOpenClip,
  onNavigate,
  notify,
}) => {
  const [chatPlatform, setChatPlatform] = useState<"youtube" | "kick">("youtube");
  const [streamUrl, setStreamUrl] = useState("");
  const [kickChannel, setKickChannel] = useState("");
  const [liveTitle, setLiveTitle] = useState("LIVE Valorant Ranked Grind!");
  const [attachObsFrame, setAttachObsFrame] = useState(true);
  const [clipNote, setClipNote] = useState("");
  const [simChatText, setSimChatText] = useState("!clip insane 4k clutch");
  const [simVoiceText, setSimVoiceText] = useState("Bro insane clutch, clip that!");
  const [showTestDrawer, setShowTestDrawer] = useState(false);
  const [readinessDismissed, setReadinessDismissed] = useState(false);
  const [confirmAction, setConfirmAction] = useState<
    null | "disconnect_obs" | "discord_live"
  >(null);
  const [busy, setBusy] = useState<string | null>(null);

  const obsConnected = Boolean(status?.obs.connected);
  const replayActive = Boolean(status?.obs.replay_buffer_active);
  const canClipNow = obsConnected && replayActive;

  const handleObsConnect = async () => {
    setBusy("obs");
    try {
      const res = await api.connectObs();
      if (res.connected) {
        notify(`Connected to OBS Studio (${res.obs_version || "WebSocket v5"}).`);
      } else {
        notify(
          res.last_error ||
            "Could not connect to OBS. Check OBS Tools -> WebSocket Server Settings.",
          "err"
        );
      }
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleObsDisconnectConfirmed = async () => {
    setBusy("obs");
    try {
      await api.disconnectObs();
      notify("Disconnected from OBS Studio.");
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmAction(null);
    }
  };

  const handleReplayToggle = async () => {
    setBusy("replay");
    try {
      if (replayActive) {
        await api.stopReplay();
        notify("OBS Replay Buffer stopped.");
      } else {
        await api.startReplay();
        notify("OBS Replay Buffer armed — ready for instant clipping.");
      }
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleChatConnect = async () => {
    if (!streamUrl.trim()) {
      notify("Paste your YouTube Live Stream URL or 11-character Video ID first.", "err");
      return;
    }
    setBusy("chat");
    try {
      await api.connectChat(streamUrl.trim());
      notify("Listening to YouTube Live Chat (!clip + Hype Spike detector active).");
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleChatDisconnect = async () => {
    setBusy("chat");
    try {
      await api.disconnectChat();
      notify("YouTube Live Chat listener stopped.");
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const savedKickSlug = String(settingsPayload?.settings?.kick_channel_slug || "").trim();
  const effectiveKickInput = kickChannel.trim() || savedKickSlug;

  const handleKickConnect = async () => {
    if (!effectiveKickInput) {
      notify("Enter your Kick channel URL or username (e.g. kick.com/yourname).", "err");
      return;
    }
    setBusy("kick");
    try {
      const res = await api.connectKickChat(effectiveKickInput);
      notify(`Listening to Kick Live Chat (${res.channel_slug}) — !clip & Hype Spike active.`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleKickDisconnect = async () => {
    setBusy("kick");
    try {
      await api.disconnectKickChat();
      notify("Kick Live Chat listener stopped.");
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSimKickChat = async () => {
    try {
      const res = await api.simulateKickChat("ClutchViewerKick", simChatText);
      if (res.triggered) {
        notify(`Kick chat trigger fired (${res.event?.trigger_source}).`);
      } else {
        notify("Test Kick chat message sent (normal chat or cooldown active).");
      }
    } catch (e: any) {
      notify(e.message, "err");
    }
  };

  const handleClipNow = async () => {
    setBusy("clip");
    try {
      const clip = await api.clipNow(clipNote);
      setClipNote("");
      notify(`Saved OBS Replay -> Clip #${clip.id} queued for 9:16 render.`, "ok", {
        label: "Open in Review Queue",
        onClick: () => onOpenClip(clip),
      });
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSaveRawReplay = async () => {
    setBusy("raw_replay");
    try {
      const res = await api.saveRawReplayNow();
      notify(
        `Saved Raw OBS Replay (${res.filename}, ${res.size_mb} MB) — skipped auto-clipping.`
      );
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleQuickReplayConfig = async (patch: {
    replay_buffer_duration_sec?: number;
    capture_duration_sec?: number;
  }) => {
    setBusy("replay_cfg");
    try {
      const res = await api.configureReplayBuffer({
        ...patch,
        apply_to_obs: patch.replay_buffer_duration_sec !== undefined,
      });
      notify(
        res.obs_sync?.message ||
          `Updated Auto-Clip capture window to ${res.capture_duration_sec}s.`
      );
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSimulateClip = async () => {
    setBusy("sim");
    try {
      const clip = await api.simulateClip(clipNote || "Simulated Valorant 4K Clutch");
      setClipNote("");
      notify(`Test clip #${clip.id} queued for 9:16 render.`, "ok", {
        label: "Open Clip",
        onClick: () => onOpenClip(clip),
      });
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSimChat = async () => {
    try {
      const res = await api.simulateChat("AceViewerYT", simChatText);
      if (res.triggered) {
        notify(`Chat trigger fired (${res.event?.trigger_source}).`);
      } else {
        notify("Test chat message sent (normal chat or cooldown active).");
      }
    } catch (e: any) {
      notify(e.message, "err");
    }
  };

  const handleVoiceToggle = async () => {
    const nextEnabled = !status?.voice?.enabled;
    setBusy("voice");
    try {
      const res = await api.toggleVoiceClipping(nextEnabled);
      if (res.last_error) {
        notify(res.last_error, "err");
      } else if (nextEnabled) {
        notify(`Voice clipping ON — say "${res.phrases[0] || "clip that"}" anytime.`);
      } else {
        notify("Voice clipping turned OFF (microphone closed).");
      }
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSimVoice = async () => {
    try {
      const res = await api.simulateVoicePhrase(simVoiceText);
      if (res.triggered) {
        notify(`Voice command matched "${res.matched_phrase}" — live capture triggered!`);
      } else if (res.cooldown_blocked) {
        notify(`Matched "${res.matched_phrase}" (blocked by active cooldown).`);
      } else {
        notify(`No wake phrase matched in "${res.heard}".`);
      }
    } catch (e: any) {
      notify(e.message, "err");
    }
  };

  const handlePauseToggle = async () => {
    const nextPaused = !status?.worker.paused;
    try {
      await api.toggleWorkerPause(nextPaused);
      notify(
        nextPaused
          ? "Game-Safe Mode ON: background renders paused to protect Valorant FPS."
          : "Background rendering resumed."
      );
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    }
  };

  const kickConnected = Boolean(status?.kick_chat?.connected);
  const effectiveLiveUrl =
    chatPlatform === "kick"
      ? status?.kick_chat?.channel_slug
        ? `https://kick.com/${status.kick_chat.channel_slug}`
        : effectiveKickInput
        ? effectiveKickInput.startsWith("http")
          ? effectiveKickInput
          : `https://kick.com/${effectiveKickInput.replace(/^@/, "")}`
        : ""
      : streamUrl.trim() ||
        (status?.chat.video_id ? `https://www.youtube.com/watch?v=${status.chat.video_id}` : "") ||
        (status?.kick_chat?.channel_slug ? `https://kick.com/${status.kick_chat.channel_slug}` : "");

  const handleRequestDiscordLive = () => {
    if (!settingsPayload?.discord?.configured) {
      notify("Add your Discord Webhook URL in Settings first.", "err", {
        label: "Open Settings",
        onClick: () => onNavigate("settings"),
      });
      return;
    }
    if (!effectiveLiveUrl) {
      notify("Paste your YouTube or Kick stream URL above before sending a Discord alert.", "err");
      return;
    }
    setConfirmAction("discord_live");
  };

  const handleDiscordGoingLiveConfirmed = async () => {
    setBusy("discord_live");
    try {
      const res = await api.sendDiscordGoingLive({
        stream_url: effectiveLiveUrl,
        stream_title: liveTitle.trim() || "LIVE Valorant Ranked Grind!",
        attach_obs_frame: attachObsFrame,
      });
      notify(
        res.attached_obs_frame
          ? "Sent Going Live alert to Discord with live OBS screenshot."
          : "Sent Going Live alert to Discord."
      );
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(null);
      setConfirmAction(null);
    }
  };

  const recentJobs = clips.slice(0, 6);
  const maxVel = Math.max(10, ...velocityHistory);
  const ytConfigured = Boolean(settingsPayload?.youtube.authenticated);
  const igConfigured = Boolean(settingsPayload?.instagram.configured);
  const discordConfigured = Boolean(settingsPayload?.discord?.configured);
  const needsReadiness = !obsConnected || !ytConfigured || !igConfigured || !discordConfigured;

  return (
    <div className="space-y-5">
      {/* Compact Broadcast Control Header */}
      <div className="studio-card p-4 md:p-5">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-xl font-bold text-white tracking-tight">Live Broadcast Desk</h2>
            <p className="text-sm text-slate-300 mt-0.5">
              Trigger clips from chat <code className="text-cyan-300 font-mono">!clip</code>, voice{" "}
              <span className="text-amber-200 font-semibold">&quot;Clip that&quot;</span>, hotkey{" "}
              <kbd className="px-1.5 py-0.5 rounded bg-obsidian-900 border border-slate-700 font-mono text-xs text-amber-300">
                {formatHotkeyLabel(status?.hotkey.combo || "<ctrl>+<alt>+<f9>")}
              </kbd>
              , or Clip Now.
            </p>
          </div>

          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5 shrink-0">
            <label htmlFor="live-clip-note" className="sr-only">
              Optional clip note
            </label>
            <input
              id="live-clip-note"
              value={clipNote}
              onChange={(e) => setClipNote(e.target.value)}
              placeholder="Clip note (optional)"
              className="studio-input sm:w-52"
            />
            <button
              type="button"
              onClick={handleSaveRawReplay}
              disabled={busy !== null || !canClipNow}
              title={
                canClipNow
                  ? "Save full raw OBS Replay Buffer directly to disk (bypasses auto-clipping)"
                  : "Connect OBS Studio and start Replay Buffer first"
              }
              className="studio-btn-secondary py-2.5 px-3.5 text-xs border-cyan-500/40 text-cyan-200 hover:bg-cyan-950/40 whitespace-nowrap"
            >
              <HardDrive className="w-4 h-4" />
              {busy === "raw_replay" ? "Saving Raw..." : "Save Raw Replay"}
            </button>
            <button
              type="button"
              onClick={handleClipNow}
              disabled={busy !== null || !canClipNow}
              title={
                canClipNow
                  ? "Save current OBS Replay Buffer as a 9:16 clip"
                  : "Connect OBS Studio and start the Replay Buffer to clip live"
              }
              className="studio-btn-primary py-2.5 px-5 whitespace-nowrap"
            >
              <Scissors className="w-4 h-4" />
              {busy === "clip"
                ? "Saving Replay..."
                : canClipNow
                ? "Clip Now (OBS)"
                : obsConnected
                ? "Start Buffer to Clip"
                : "OBS Offline"}
            </button>
          </div>
        </div>

        {/* High-Contrast Broadcast Tally Strip (flat divided console — zero nested cards) */}
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 divide-y sm:divide-y-0 xl:divide-x divide-slate-800/90 gap-y-4 sm:gap-x-5 xl:gap-x-0 mt-4 pt-4 border-t border-slate-800/90">
          {/* OBS + Replay Tally */}
          <div className="pb-3 sm:pb-0 xl:pr-4 flex flex-col justify-between gap-3">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5 min-w-0">
                <Tv
                  className={`w-5 h-5 shrink-0 ${
                    canClipNow
                      ? "text-emerald-400"
                      : obsConnected
                      ? "text-amber-300"
                      : "text-slate-400"
                  }`}
                />
                <div className="min-w-0">
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    OBS Studio
                  </div>
                  <div
                    className={`text-base font-bold leading-tight mt-0.5 ${
                      canClipNow
                        ? "text-emerald-300"
                        : obsConnected
                        ? "text-amber-300"
                        : "text-white"
                    }`}
                  >
                    {canClipNow
                      ? "ARMED • BUFFER ON"
                      : obsConnected
                      ? "CONNECTED • BUFFER OFF"
                      : initialLoading
                      ? "Checking..."
                      : "OFFLINE"}
                  </div>
                </div>
              </div>
              {obsConnected && (
                <button
                  type="button"
                  onClick={() => setConfirmAction("disconnect_obs")}
                  disabled={busy === "obs"}
                  aria-label="Disconnect OBS Studio"
                  title="Disconnect OBS Studio"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-red-300 hover:bg-red-950/60 transition shrink-0"
                >
                  <PowerOff className="w-4 h-4" />
                </button>
              )}
            </div>

            {status?.obs.last_error && !obsConnected && (
              <p className="text-xs text-amber-300 leading-snug">{status.obs.last_error}</p>
            )}

            {/* Quick Replay Buffer & Capture Seconds Controls */}
            <div className="grid grid-cols-2 gap-1.5 text-xs">
              <div>
                <label htmlFor="live-rb-dur" className="text-[11px] text-slate-400 block mb-0.5">
                  Buffer Length
                </label>
                <select
                  id="live-rb-dur"
                  disabled={busy === "replay_cfg"}
                  value={
                    status?.obs.replay_buffer_duration_sec ||
                    status?.replay_config?.replay_buffer_duration_sec ||
                    Number(settingsPayload?.settings?.obs_replay_buffer_duration_sec ?? 120)
                  }
                  onChange={(e) =>
                    handleQuickReplayConfig({
                      replay_buffer_duration_sec: Number(e.target.value),
                    })
                  }
                  className="studio-input py-1 px-2 text-xs font-mono tabular"
                >
                  {[30, 60, 90, 120, 180, 300].map((s) => (
                    <option key={s} value={s}>
                      {s}s
                    </option>
                  ))}
                  {![30, 60, 90, 120, 180, 300].includes(
                    status?.obs.replay_buffer_duration_sec ||
                      status?.replay_config?.replay_buffer_duration_sec ||
                      120
                  ) && (
                    <option
                      value={
                        status?.obs.replay_buffer_duration_sec ||
                        status?.replay_config?.replay_buffer_duration_sec ||
                        120
                      }
                    >
                      {status?.obs.replay_buffer_duration_sec ||
                        status?.replay_config?.replay_buffer_duration_sec}
                      s
                    </option>
                  )}
                </select>
              </div>
              <div>
                <label htmlFor="live-cap-dur" className="text-[11px] text-slate-400 block mb-0.5">
                  Clip Capture
                </label>
                <select
                  id="live-cap-dur"
                  disabled={busy === "replay_cfg"}
                  value={
                    status?.replay_config?.capture_duration_sec ||
                    Number(settingsPayload?.settings?.default_clip_duration_sec ?? 45)
                  }
                  onChange={(e) =>
                    handleQuickReplayConfig({
                      capture_duration_sec: Number(e.target.value),
                    })
                  }
                  className="studio-input py-1 px-2 text-xs font-mono tabular"
                >
                  {[15, 20, 30, 45, 60, 90].map((s) => (
                    <option key={s} value={s}>
                      Last {s}s
                    </option>
                  ))}
                  {![15, 20, 30, 45, 60, 90].includes(
                    status?.replay_config?.capture_duration_sec || 45
                  ) && (
                    <option value={status?.replay_config?.capture_duration_sec || 45}>
                      Last {status?.replay_config?.capture_duration_sec}s
                    </option>
                  )}
                </select>
              </div>
            </div>

            <div className="flex items-center gap-2">
              {!obsConnected ? (
                <button
                  type="button"
                  onClick={handleObsConnect}
                  disabled={busy === "obs"}
                  className="studio-btn-secondary flex-1 text-xs py-1.5"
                >
                  {busy === "obs" ? "Connecting..." : "Connect OBS"}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleReplayToggle}
                  disabled={busy === "replay"}
                  className={`flex-1 text-xs py-1.5 px-3 rounded-lg font-semibold transition ${
                    replayActive
                      ? "bg-emerald-500/20 text-emerald-200 border border-emerald-500/50 hover:bg-emerald-500/30"
                      : "studio-btn-primary"
                  }`}
                >
                  {replayActive ? "Stop Replay Buffer" : "Start Replay Buffer"}
                </button>
              )}
            </div>
          </div>

          {/* GPU Pipeline / Game-Safe Pause Tally */}
          <div className="py-3 sm:py-0 xl:px-4 flex flex-col justify-between gap-3">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5 min-w-0">
                <Cpu
                  className={`w-5 h-5 shrink-0 ${
                    status?.worker.paused ? "text-amber-300" : "text-emerald-400"
                  }`}
                />
                <div className="min-w-0">
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    GPU Pipeline
                  </div>
                  <div
                    className={`text-base font-bold leading-tight mt-0.5 ${
                      status?.worker.paused ? "text-amber-300" : "text-white"
                    }`}
                  >
                    {!status
                      ? "Checking..."
                      : status.worker.paused
                      ? "PAUSED (GAME-SAFE)"
                      : "ACTIVE"}
                  </div>
                  <div className="text-xs font-mono text-slate-300 mt-0.5 tabular">
                    {status ? `${status.encoder} • Low priority` : "Detecting encoder..."}
                  </div>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={handlePauseToggle}
              disabled={!status}
              className="studio-btn-secondary text-xs py-1.5 w-full whitespace-nowrap"
            >
              {status?.worker.paused ? (
                <>
                  <Play className="w-3.5 h-3.5 text-emerald-400" /> Resume Renders
                </>
              ) : (
                <>
                  <Pause className="w-3.5 h-3.5 text-amber-300" /> Pause Renders (In-Game)
                </>
              )}
            </button>
          </div>

          {/* In-Game Hotkeys Tally (Auto-Clip + Separated Raw Replay) */}
          <div className="py-3 sm:py-0 xl:px-4 flex flex-col justify-between gap-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5 min-w-0">
                <Keyboard
                  className={`w-5 h-5 shrink-0 ${
                    status?.hotkey.enabled || status?.hotkey.raw_replay_enabled
                      ? "text-emerald-400"
                      : "text-slate-400"
                  }`}
                />
                <div className="min-w-0">
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    In-Game Hotkeys
                  </div>
                  <div className="text-xs font-mono mt-1 space-y-1">
                    <div className="flex items-center gap-1.5">
                      <span className="text-slate-400">Auto-Clip:</span>
                      <span className={status?.hotkey.enabled ? "text-amber-300 font-semibold" : "text-slate-500"}>
                        {status?.hotkey.enabled
                          ? formatHotkeyLabel(status.hotkey.combo || "<ctrl>+<alt>+<f9>")
                          : "OFF"}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="text-slate-400">Raw Replay:</span>
                      <span
                        className={
                          status?.hotkey.raw_replay_enabled
                            ? "text-cyan-300 font-semibold"
                            : "text-slate-500"
                        }
                      >
                        {status?.hotkey.raw_replay_enabled
                          ? formatHotkeyLabel(
                              status.hotkey.raw_replay_combo || "<ctrl>+<alt>+<f10>"
                            )
                          : "OFF"}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {status?.hotkey.last_error || status?.hotkey.raw_replay_last_error ? (
              <p className="text-xs text-amber-300 leading-snug">
                {status.hotkey.last_error || status.hotkey.raw_replay_last_error}
              </p>
            ) : status?.last_raw_replay ? (
              <p className="text-xs text-cyan-200 leading-snug truncate" title={status.last_raw_replay.path}>
                Last raw: {status.last_raw_replay.filename} ({status.last_raw_replay.size_mb} MB)
              </p>
            ) : (
              <button
                type="button"
                onClick={() => onNavigate("settings")}
                className="text-xs text-cyan-300 hover:underline text-left font-medium"
              >
                Reassign hotkeys in Settings →
              </button>
            )}
          </div>

          {/* Voice Clip ("Clip That") Tally */}
          <div className="pt-3 sm:pt-0 xl:pl-4 flex flex-col justify-between gap-3">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5 min-w-0">
                {status?.voice?.listening ? (
                  <Mic className="w-5 h-5 shrink-0 text-emerald-400" />
                ) : (
                  <MicOff className="w-5 h-5 shrink-0 text-slate-400" />
                )}
                <div className="min-w-0">
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Voice Clip
                  </div>
                  <div
                    className={`text-base font-bold leading-tight mt-0.5 ${
                      status?.voice?.listening
                        ? status.voice.model_loading
                          ? "text-amber-300"
                          : "text-emerald-300"
                        : "text-white"
                    }`}
                  >
                    {!status
                      ? "Checking..."
                      : status.voice?.listening
                      ? status.voice.model_loading
                        ? "LOADING VOICE..."
                        : "LISTENING"
                      : "OFF"}
                  </div>
                  <div className="text-xs font-mono text-slate-300 mt-0.5 truncate">
                    {status?.voice?.last_error
                      ? status.voice.last_error
                      : status?.voice?.last_heard
                      ? `Heard: "${status.voice.last_heard}"`
                      : `Say "${status?.voice?.phrases?.[0] || "clip that"}"`}
                  </div>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={handleVoiceToggle}
              disabled={!status || busy === "voice"}
              className={`text-xs py-1.5 px-3 rounded-lg font-semibold w-full inline-flex items-center justify-center gap-1.5 transition ${
                status?.voice?.enabled
                  ? "bg-emerald-500/20 text-emerald-200 border border-emerald-500/50 hover:bg-emerald-500/30"
                  : "studio-btn-secondary"
              }`}
            >
              {status?.voice?.enabled ? (
                <>
                  <MicOff className="w-3.5 h-3.5" /> Turn Off Voice Clip
                </>
              ) : (
                <>
                  <Mic className="w-3.5 h-3.5 text-emerald-400" /> Enable &quot;Clip That&quot;
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Dismissible Pre-Stream Studio Readiness Bar */}
      {!initialLoading && needsReadiness && !readinessDismissed && (
        <div className="studio-card px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-semibold text-white">Pre-Stream Readiness:</span>
            {[
              { label: "OBS", ok: obsConnected },
              { label: "YouTube", ok: ytConfigured },
              { label: "Instagram", ok: igConfigured },
              { label: "Discord", ok: discordConfigured },
            ].map((item) => (
              <span
                key={item.label}
                className={`inline-flex items-center gap-1 font-mono ${
                  item.ok ? "text-emerald-300" : "text-amber-300"
                }`}
              >
                {item.ok ? (
                  <CheckCircle2 className="w-3.5 h-3.5" />
                ) : (
                  <AlertTriangle className="w-3.5 h-3.5" />
                )}
                {item.label}
              </span>
            ))}
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="text-cyan-300 hover:text-cyan-200 font-semibold inline-flex items-center gap-1"
            >
              <SettingsIcon className="w-3.5 h-3.5" /> Finish Setup
            </button>
            <button
              type="button"
              onClick={() => setReadinessDismissed(true)}
              className="text-slate-400 hover:text-white"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Main Split Deck */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left Column: YouTube Live Chat + Top-Level Discord Going Live Card */}
        <div className="lg:col-span-6 space-y-5">
          {/* Live Stream Chat (YouTube + Kick — supports multistreaming both at once) */}
          <section className="studio-card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <MessageSquare
                  className={`w-5 h-5 shrink-0 ${
                    chatPlatform === "kick" ? "text-emerald-400" : "text-crimson-400"
                  }`}
                />
                <h3 className="text-base font-bold text-white truncate">Live Stream Chat</h3>
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                <div
                  role="tablist"
                  aria-label="Streaming platform"
                  className="inline-flex p-0.5 rounded-lg bg-obsidian-950 border border-slate-800"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={chatPlatform === "youtube"}
                    onClick={() => setChatPlatform("youtube")}
                    className={`px-2.5 py-1 rounded-md text-xs font-semibold inline-flex items-center gap-1.5 transition ${
                      chatPlatform === "youtube"
                        ? "bg-crimson-500 text-white"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    YouTube
                    {status?.chat.connected && (
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-300" aria-label="Connected" />
                    )}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={chatPlatform === "kick"}
                    onClick={() => setChatPlatform("kick")}
                    className={`px-2.5 py-1 rounded-md text-xs font-semibold inline-flex items-center gap-1.5 transition ${
                      chatPlatform === "kick"
                        ? "bg-emerald-500 text-slate-950"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    Kick
                    {kickConnected && (
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          chatPlatform === "kick" ? "bg-slate-950" : "bg-emerald-400"
                        }`}
                        aria-label="Connected"
                      />
                    )}
                  </button>
                </div>
              </div>
            </div>

            {/* Active Connection Pills (shows both when multistreaming!) */}
            {(status?.chat.connected || kickConnected) && (
              <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
                {status?.chat.connected && (
                  <span className="px-2.5 py-0.5 rounded-full bg-crimson-500/20 text-crimson-200 border border-crimson-500/40">
                    YT Live • {status.chat.video_id}
                  </span>
                )}
                {kickConnected && (
                  <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-200 border border-emerald-500/40">
                    Kick Live • {status?.kick_chat?.channel_slug}
                  </span>
                )}
              </div>
            )}

            {chatPlatform === "youtube" ? (
              <>
                <div className="flex gap-2">
                  <label htmlFor="yt-stream-url" className="sr-only">
                    YouTube Live Stream URL or Video ID
                  </label>
                  <input
                    id="yt-stream-url"
                    value={streamUrl}
                    onChange={(e) => setStreamUrl(e.target.value)}
                    placeholder="Paste YouTube Live URL or 11-char Video ID"
                    className="studio-input flex-1"
                  />
                  {status?.chat.connected ? (
                    <button
                      type="button"
                      onClick={handleChatDisconnect}
                      disabled={busy === "chat"}
                      className="studio-btn-secondary whitespace-nowrap"
                    >
                      Stop YT
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={handleChatConnect}
                      disabled={busy === "chat"}
                      className="studio-btn-primary whitespace-nowrap"
                    >
                      Attach YT
                    </button>
                  )}
                </div>
                {status?.chat.last_error && (
                  <p className="text-xs text-amber-300">{status.chat.last_error}</p>
                )}
              </>
            ) : (
              <>
                <div className="flex gap-2">
                  <label htmlFor="kick-channel-input" className="sr-only">
                    Kick channel URL or username
                  </label>
                  <input
                    id="kick-channel-input"
                    value={kickChannel}
                    onChange={(e) => setKickChannel(e.target.value)}
                    placeholder={
                      savedKickSlug
                        ? `Saved: kick.com/${savedKickSlug} (or enter another)`
                        : "Paste Kick URL or username (e.g. kick.com/yourname)"
                    }
                    className="studio-input flex-1"
                  />
                  {kickConnected ? (
                    <button
                      type="button"
                      onClick={handleKickDisconnect}
                      disabled={busy === "kick"}
                      className="studio-btn-secondary whitespace-nowrap"
                    >
                      Stop Kick
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={handleKickConnect}
                      disabled={busy === "kick"}
                      className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-sm font-semibold whitespace-nowrap disabled:opacity-50 transition"
                    >
                      {busy === "kick" ? "Connecting..." : "Attach Kick"}
                    </button>
                  )}
                </div>
                {status?.kick_chat?.last_error && (
                  <p className="text-xs text-amber-300">{status.kick_chat.last_error}</p>
                )}
              </>
            )}

            {/* Flat Divider Velocity Bar (no nested card) */}
            <div className="pt-3 border-t border-slate-800/80 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="text-slate-300 flex items-center gap-1.5 font-medium">
                  <Activity className="w-3.5 h-3.5 text-cyan-300" />
                  Chat Hype Velocity
                </span>
                <span className="font-mono text-cyan-300 font-semibold tabular">
                  {(status?.chat.velocity.messages_per_10s || 0) +
                    (status?.kick_chat?.velocity.messages_per_10s || 0)}{" "}
                  msgs / 10s •{" "}
                  {(status?.chat.velocity.hype_messages_per_10s || 0) +
                    (status?.kick_chat?.velocity.hype_messages_per_10s || 0)}{" "}
                  hype
                </span>
              </div>
              <div className="h-10 flex items-end gap-1">
                {velocityHistory.map((v, i) => (
                  <div
                    key={i}
                    className={`flex-1 rounded-t transition-all ${
                      chatPlatform === "kick" && kickConnected
                        ? "bg-emerald-500/75"
                        : "bg-crimson-500/75"
                    }`}
                    style={{ height: `${Math.max(10, (v / maxVel) * 100)}%` }}
                  />
                ))}
              </div>
            </div>

            {/* Unified Live Chat Stream (YouTube + Kick) */}
            <div className="min-h-[170px] max-h-[240px] overflow-y-auto pt-3 border-t border-slate-800/80 space-y-1.5 font-mono text-xs">
              {chatFeed.length === 0 ? (
                <div className="h-[150px] flex flex-col items-center justify-center text-center text-slate-400 gap-2 px-3">
                  <p>
                    Attach a live YouTube or Kick stream (or both!) to capture !clip commands and
                    chat spikes.
                  </p>
                  <button
                    type="button"
                    onClick={() => setShowTestDrawer(true)}
                    className="text-xs font-sans font-semibold text-cyan-300 hover:underline"
                  >
                    Open Test Mode to simulate chat commands
                  </button>
                </div>
              ) : (
                chatFeed.map((m, idx) => (
                  <div
                    key={idx}
                    className={`px-2.5 py-1.5 rounded ${
                      m.is_command
                        ? "bg-crimson-500/20 text-white"
                        : m.is_spike
                        ? "bg-amber-500/15 text-amber-200"
                        : "text-slate-200"
                    }`}
                  >
                    <span className="text-slate-400 mr-2 tabular">{m.timestamp}</span>
                    {m.platform === "kick" ? (
                      <span className="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold mr-1.5">
                        KICK
                      </span>
                    ) : (
                      <span className="px-1.5 py-0.5 rounded bg-crimson-500/20 text-crimson-300 font-semibold mr-1.5">
                        YT
                      </span>
                    )}
                    <span className="text-cyan-300 font-semibold mr-1.5">{m.author}:</span>
                    <span>{m.message}</span>
                  </div>
                ))
              )}
            </div>
          </section>

          {/* Standalone Discord Going Live Card (above the fold, not nested!) */}
          <section className="studio-card p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <BellRing className="w-5 h-5 text-indigo-300" />
                <h3 className="text-base font-bold text-white">Discord Going Live Alert</h3>
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={attachObsFrame}
                  onChange={(e) => setAttachObsFrame(e.target.checked)}
                  className="w-4 h-4 accent-[#5865F2]"
                />
                Attach OBS frame
              </label>
            </div>

            <div className="flex flex-col sm:flex-row gap-2">
              <label htmlFor="discord-live-title" className="sr-only">
                Discord Going Live stream title
              </label>
              <input
                id="discord-live-title"
                value={liveTitle}
                onChange={(e) => setLiveTitle(e.target.value)}
                className="studio-input flex-1"
                placeholder="Stream title (e.g. Road to Immortal — Live!)"
              />
              <button
                type="button"
                onClick={handleRequestDiscordLive}
                disabled={busy !== null}
                className="px-4 py-2 rounded-lg bg-[#4752C4] hover:bg-[#3c45a5] text-white text-sm font-semibold whitespace-nowrap disabled:opacity-50 transition"
              >
                {busy === "discord_live" ? "Sending..." : "Notify Discord"}
              </button>
            </div>

            {!discordConfigured && (
              <p className="text-xs text-slate-400">
                No webhook saved yet.{" "}
                <button
                  type="button"
                  onClick={() => onNavigate("settings")}
                  className="text-cyan-300 hover:underline font-medium"
                >
                  Configure Discord Webhook in Settings
                </button>
              </p>
            )}
          </section>
        </div>

        {/* Right Column: Recent Pipeline Jobs + Collapsible Test Mode */}
        <div className="lg:col-span-6 space-y-5">
          <section className="studio-card p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Zap className="w-5 h-5 text-amber-300" />
                <h3 className="text-base font-bold text-white">Recent Pipeline Jobs</h3>
              </div>
              <span className="text-xs font-mono text-slate-300 tabular">
                Queued: {status?.worker.queued_count ?? 0}
              </span>
            </div>

            {initialLoading ? (
              <div className="space-y-3" aria-label="Loading clips">
                {[1, 2, 3].map((k) => (
                  <div
                    key={k}
                    className="h-16 rounded-lg bg-obsidian-900 border border-slate-800 animate-pulse motion-reduce:animate-none"
                  />
                ))}
              </div>
            ) : recentJobs.length === 0 ? (
              <div className="py-10 px-4 text-center space-y-3 border-y border-slate-800/80">
                <p className="text-sm text-slate-300">No clips captured yet.</p>
                <div className="flex flex-wrap justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => onNavigate("clips")}
                    className="studio-btn-secondary text-xs"
                  >
                    Import Local Clip
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowTestDrawer(true)}
                    className="studio-btn-secondary text-xs"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-cyan-300" /> Run Offline Test Clip
                  </button>
                </div>
              </div>
            ) : (
              <div className="divide-y divide-slate-800/80 border-t border-slate-800/80">
                {recentJobs.map((clip) => (
                  <button
                    key={clip.id}
                    type="button"
                    onClick={() => onOpenClip(clip)}
                    className="w-full py-3 px-2 -mx-2 rounded-lg hover:bg-obsidian-800/70 transition flex items-center gap-3 text-left"
                  >
                    <div className="w-10 h-16 rounded bg-obsidian-950 overflow-hidden shrink-0 border border-slate-800 flex items-center justify-center text-xs text-slate-400 font-mono">
                      {clip.thumbnail_path ? (
                        <img
                          src={`/api/clips/${clip.id}/thumbnail?t=${encodeURIComponent(clip.updated_at)}`}
                          alt={clip.title || `Clip #${clip.id}`}
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        "9:16"
                      )}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-semibold text-white truncate">
                          {clip.title || `Clip #${clip.id}`}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded text-xs font-mono font-semibold uppercase shrink-0 tabular ${
                            clip.status === "ready"
                              ? "bg-emerald-500/20 text-emerald-200"
                              : clip.status === "published"
                              ? "bg-cyan-500/20 text-cyan-200"
                              : clip.status === "failed"
                              ? "bg-red-500/20 text-red-200"
                              : "bg-amber-500/20 text-amber-200"
                          }`}
                        >
                          {clip.status}
                          {clip.progress < 100 && clip.status !== "failed"
                            ? ` ${clip.progress}%`
                            : ""}
                        </span>
                      </div>
                      <div className="text-xs text-slate-300 mt-1 flex flex-wrap items-center gap-2 font-mono tabular">
                        <span>{formatTriggerLabel(clip.trigger_source)}</span>
                        <span aria-hidden="true">•</span>
                        <span className="text-amber-300">Hype {clip.hype_score}/100</span>
                        <span aria-hidden="true">•</span>
                        <span>{Math.max(0, clip.end_sec - clip.start_sec).toFixed(1)}s</span>
                      </div>
                      {["captured", "analyzing", "queued", "rendering"].includes(clip.status) && (
                        <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden mt-2">
                          <div
                            className="h-full bg-crimson-500 transition-all duration-300"
                            style={{ width: `${clip.progress}%` }}
                          />
                        </div>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            )}

            {/* Subtle Daily Upload Summary Footer (replaces 0/10000 u raw API card) */}
            <div className="pt-3 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300 font-mono tabular">
              <span>
                Today&apos;s uploads: {status?.quota.youtube_uploads ?? 0} YouTube Shorts •{" "}
                {status?.quota.instagram_uploads ?? 0} Instagram Reels
              </span>
              <button
                type="button"
                onClick={() => onNavigate("clips")}
                className="font-sans text-cyan-300 hover:underline font-semibold"
              >
                Open Review Queue
              </button>
            </div>
          </section>

          {/* Collapsible Offline Simulator / Test Tools Drawer */}
          <div className="studio-card overflow-hidden">
            <button
              type="button"
              onClick={() => setShowTestDrawer((v) => !v)}
              aria-expanded={showTestDrawer}
              className="w-full px-5 py-3.5 flex items-center justify-between gap-2 text-left hover:bg-obsidian-800/60 transition"
            >
              <span className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                <FlaskConical className="w-4 h-4 text-cyan-300" />
                Offline Test &amp; Simulator Tools
              </span>
              {showTestDrawer ? (
                <ChevronUp className="w-4 h-4 text-slate-400" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-400" />
              )}
            </button>

            {showTestDrawer && (
              <div className="px-5 pb-5 pt-2 border-t border-slate-800/80 space-y-3">
                <p className="text-xs text-slate-300">
                  Test your 9:16 GPU render pipeline and chat command triggers without going live.
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={handleSimulateClip}
                    disabled={busy !== null}
                    className="studio-btn-secondary text-xs"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-cyan-300" />
                    {busy === "sim" ? "Generating..." : "Simulate Test Clip"}
                  </button>
                </div>
                <div className="flex gap-2">
                  <label htmlFor="sim-chat-input" className="sr-only">
                    Simulated chat message
                  </label>
                  <input
                    id="sim-chat-input"
                    value={simChatText}
                    onChange={(e) => setSimChatText(e.target.value)}
                    className="studio-input text-xs py-1.5 flex-1 font-mono"
                    placeholder="!clip insane clutch"
                  />
                  <button
                    type="button"
                    onClick={handleSimChat}
                    className="studio-btn-secondary text-xs py-1.5 whitespace-nowrap"
                  >
                    Test YT Chat
                  </button>
                  <button
                    type="button"
                    onClick={handleSimKickChat}
                    className="studio-btn-secondary text-xs py-1.5 whitespace-nowrap text-emerald-300 border-emerald-500/40"
                  >
                    Test Kick Chat
                  </button>
                </div>
                <div className="flex gap-2">
                  <label htmlFor="sim-voice-input" className="sr-only">
                    Simulated voice command phrase
                  </label>
                  <input
                    id="sim-voice-input"
                    value={simVoiceText}
                    onChange={(e) => setSimVoiceText(e.target.value)}
                    className="studio-input text-xs py-1.5 flex-1 font-mono"
                    placeholder="Bro insane clutch, clip that!"
                  />
                  <button
                    type="button"
                    onClick={handleSimVoice}
                    className="studio-btn-secondary text-xs py-1.5 whitespace-nowrap"
                  >
                    Test Voice Phrase
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Confirmation Modals */}
      <ConfirmDialog
        open={confirmAction === "disconnect_obs"}
        title="Disconnect OBS Studio?"
        description="Live !clip commands, chat hype spikes, and your in-game hotkey will not capture replays until you reconnect OBS."
        confirmLabel="Disconnect OBS"
        tone="danger"
        busy={busy === "obs"}
        onConfirm={handleObsDisconnectConfirmed}
        onCancel={() => setConfirmAction(null)}
      />

      <ConfirmDialog
        open={confirmAction === "discord_live"}
        title="Send Going Live Alert to Discord?"
        description="This immediately posts a live announcement to your configured Discord channel."
        details={[
          { label: "Stream Title", value: liveTitle.trim() || "LIVE Valorant Ranked Grind!" },
          { label: "Stream URL", value: effectiveLiveUrl },
          {
            label: "OBS Screenshot",
            value: attachObsFrame ? (obsConnected ? "Attached" : "Skipped (OBS offline)") : "None",
          },
          {
            label: "Role Ping",
            value: settingsPayload?.settings.discord_role_ping || "No ping",
          },
        ]}
        confirmLabel="Send Discord Alert"
        busy={busy === "discord_live"}
        onConfirm={handleDiscordGoingLiveConfirmed}
        onCancel={() => setConfirmAction(null)}
      />
    </div>
  );
};

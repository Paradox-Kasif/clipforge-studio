import React, { useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  Download,
  Eye,
  Film,
  Image as ImageIcon,
  Send,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import type {
  ClipRecord,
  GeneratedThumbnailRecord,
  SettingsPayload,
  ThumbnailStyleOption,
} from "../types";

interface ThumbnailStudioProps {
  clips: ClipRecord[];
  settingsPayload: SettingsPayload | null;
  onRefresh: () => void;
  notify: (msg: string, tone?: "ok" | "err") => void;
}

const HINGLISH_QUICK_HOOKS = ["BHAI 1v4?!", "KYA FLICK THA!", "ACE LIVE!", "NO WAY BRO!"];

function engineLabel(id?: string): string {
  if (id === "cloudflare_flux") return "Cloudflare FLUX + Local Cutout";
  if (id === "gemini_nano_banana") return "Gemini Nano Banana 2K";
  return "Pro Esports Compositor (Local)";
}

export const ThumbnailStudio: React.FC<ThumbnailStudioProps> = ({
  clips,
  settingsPayload,
  onRefresh,
  notify,
}) => {
  const [styles, setStyles] = useState<ThumbnailStyleOption[]>([
    {
      id: "esports_crimson",
      label: "Esports Neon Crimson",
      description: "Neon crimson & cyan rim glow with bold 3D typography.",
    },
    {
      id: "shock_reaction",
      label: "Shock Reaction Cutout",
      description: "Large facecam cutout with white outline & red spotlight.",
    },
    {
      id: "tactical_clean",
      label: "Radiant Tactical Clean",
      description: "Deep obsidian vignette, teal/gold accents, clean focus.",
    },
    {
      id: "neon_hype",
      label: "Indian Esports Neon Hype",
      description: "High-energy yellow/magenta streaks and boosted highlights.",
    },
  ]);
  const [history, setHistory] = useState<GeneratedThumbnailRecord[]>([]);
  const [selected, setSelected] = useState<GeneratedThumbnailRecord | null>(null);

  const [sourceType, setSourceType] = useState<"obs" | "clip" | "frame" | "demo">(
    clips.length > 0 ? "clip" : "obs"
  );
  const [selectedClipId, setSelectedClipId] = useState<number | null>(clips[0]?.id || null);
  const [uploadedFrameName, setUploadedFrameName] = useState<string | null>(null);
  const [aspectRatio, setAspectRatio] = useState<"16:9" | "9:16">("16:9");
  const [stylePreset, setStylePreset] = useState<ThumbnailStyleOption["id"]>("esports_crimson");
  const [hookText, setHookText] = useState("BHAI 1v4?!");
  const [badgeText, setBadgeText] = useState("4K CLUTCH");
  const [extraInstructions, setExtraInstructions] = useState("");
  const [includeFacecam, setIncludeFacecam] = useState(true);
  const [useAiCutout, setUseAiCutout] = useState(true);
  const [autoArtDirect, setAutoArtDirect] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [refineText, setRefineText] = useState("");
  const [showGridGuide, setShowGridGuide] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDeleteItem, setConfirmDeleteItem] = useState<GeneratedThumbnailRecord | null>(null);
  const [imgVersion, setImgVersion] = useState(Date.now());
  const [customCoverFitMode, setCustomCoverFitMode] = useState<"cover" | "contain_blur">("cover");
  const fileRef = useRef<HTMLInputElement>(null);
  const customCoverRef = useRef<HTMLInputElement>(null);

  const loadHistory = async () => {
    try {
      const [st, hist] = await Promise.all([
        api.listThumbnailStyles(),
        api.listThumbnails(),
      ]);
      if (st.length) setStyles(st);
      setHistory(hist);
      setSelected((curr) =>
        curr ? hist.find((h) => h.id === curr.id) || hist[0] || null : hist[0] || null
      );
    } catch {
      // ignore initial load error
    }
  };

  useEffect(() => {
    loadHistory();
  }, []);

  useEffect(() => {
    if (!selectedClipId && clips.length > 0) {
      setSelectedClipId(clips[0].id);
    }
  }, [clips, selectedClipId]);

  const handleUploadFrame = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy("upload");
    try {
      const res = await api.uploadFrame(file);
      setUploadedFrameName(res.filename);
      setSourceType("frame");
      notify(`Loaded frame "${res.filename}" as thumbnail source.`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleUploadDirect9x16Cover = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy("upload_cover");
    try {
      const created = await api.uploadStudioCover(file, {
        fitMode: customCoverFitMode,
        clipId: null,
        hookText: file.name.replace(/\.[^.]+$/, "").slice(0, 48) || "Custom 9:16 Cover",
      });
      setHistory((prev) => [created, ...prev]);
      setSelected(created);
      setAspectRatio("9:16");
      setImgVersion(Date.now());
      notify(
        `Uploaded custom 9:16 cover "${file.name}" (1080×1920). Apply it to any clip from the right panel.`
      );
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      if (customCoverRef.current) customCoverRef.current.value = "";
    }
  };

  const handleGenerate = async () => {
    if (!hookText.trim()) {
      notify("Enter a short 2–4 word headline first.", "err");
      return;
    }
    setBusy("ai");
    try {
      const created = await api.generateThumbnail({
        source_type: sourceType,
        clip_id: sourceType === "clip" ? selectedClipId : null,
        frame_filename: sourceType === "frame" ? uploadedFrameName : null,
        aspect_ratio: aspectRatio,
        style_preset: stylePreset,
        hook_text: hookText.trim(),
        badge_text: badgeText.trim(),
        extra_instructions: extraInstructions.trim(),
        auto_art_direct: autoArtDirect,
        include_facecam: includeFacecam,
        use_ai_cutout: useAiCutout,
        engine_mode: "auto",
      });
      setHistory((prev) => [created, ...prev]);
      setSelected(created);
      setHookText(created.hook_text);
      setImgVersion(Date.now());
      notify(`Generated ${aspectRatio} thumbnail.`);
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleRefine = async () => {
    if (!selected || !refineText.trim()) return;
    setBusy("refine");
    try {
      const updated = await api.refineThumbnail(selected.id, refineText.trim());
      setHistory((prev) => prev.map((h) => (h.id === updated.id ? updated : h)));
      setSelected(updated);
      setRefineText("");
      setImgVersion(Date.now());
      notify("Refined thumbnail.");
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleApplyToClip = async () => {
    if (!selected || !selectedClipId) return;
    setBusy("apply");
    try {
      await api.applyThumbnailToClip(selected.id, selectedClipId);
      notify(`Applied thumbnail #${selected.id} as Clip #${selectedClipId}'s cover.`);
      onRefresh();
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleDeleteConfirmed = async () => {
    if (!confirmDeleteItem) return;
    const id = confirmDeleteItem.id;
    setBusy("delete");
    try {
      await api.deleteThumbnail(id);
      setHistory((prev) => {
        const next = prev.filter((h) => h.id !== id);
        if (selected?.id === id) setSelected(next[0] || null);
        return next;
      });
      notify("Thumbnail deleted.");
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(null);
      setConfirmDeleteItem(null);
    }
  };

  const activeEngine = engineLabel(settingsPayload?.settings.thumbnail_engine);

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">
            Thumbnail &amp; 9:16 Cover Studio
          </h2>
          <p className="text-sm text-slate-300 mt-0.5">
            Build 16:9 YouTube stream thumbnails (with facecam cutout) or clean 9:16 gameplay covers.
          </p>
        </div>
        <span className="px-3 py-1 rounded-lg bg-obsidian-850 border border-slate-700 text-xs font-mono text-cyan-300 self-start sm:self-auto whitespace-nowrap">
          Engine: {activeEngine}
        </span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left Controls */}
        <div className="lg:col-span-5 studio-card p-5 space-y-5">
          {/* Upload Ready-Made Custom 9:16 Cover */}
          <div className="p-3.5 rounded-xl bg-obsidian-950/90 border border-slate-800 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-cyan-300">
                  Upload Ready-Made 9:16 Cover
                </div>
                <p className="text-xs text-slate-400 mt-0.5">
                  Import your own PNG/JPG/WebP cover directly into the library (1080×1920).
                </p>
              </div>
              <input
                ref={customCoverRef}
                type="file"
                accept=".png,.jpg,.jpeg,.webp"
                onChange={handleUploadDirect9x16Cover}
                className="hidden"
              />
            </div>
            <div className="flex flex-col sm:flex-row sm:items-center gap-2">
              <select
                aria-label="Custom 9:16 cover fit mode"
                value={customCoverFitMode}
                onChange={(e) => setCustomCoverFitMode(e.target.value as "cover" | "contain_blur")}
                className="studio-input text-xs py-1.5 sm:flex-1"
              >
                <option value="cover">Fill 9:16 (Center-Crop)</option>
                <option value="contain_blur">Fit Entire Image + Blur BG</option>
              </select>
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => customCoverRef.current?.click()}
                className="studio-btn-secondary text-xs py-1.5 px-3 border-cyan-500/40 text-cyan-200 hover:bg-cyan-950/40 whitespace-nowrap"
              >
                <Upload className="w-3.5 h-3.5" />
                {busy === "upload_cover" ? "Uploading..." : "Upload 9:16 Cover"}
              </button>
            </div>
          </div>

          {/* Source Frame Picker (muted active state so Generate stays sole primary CTA) */}
          <div className="space-y-2.5">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Source Frame
            </div>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setSourceType("clip")}
                disabled={clips.length === 0}
                className={`px-3 py-2 rounded-lg text-xs font-semibold border inline-flex items-center justify-center gap-1.5 transition disabled:opacity-40 ${
                  sourceType === "clip"
                    ? "bg-obsidian-800 border-crimson-400 text-white"
                    : "bg-obsidian-900 border-slate-800 text-slate-300 hover:border-slate-600"
                }`}
              >
                <Film className="w-3.5 h-3.5" /> From Clip Peak
              </button>
              <button
                type="button"
                onClick={() => setSourceType("obs")}
                className={`px-3 py-2 rounded-lg text-xs font-semibold border inline-flex items-center justify-center gap-1.5 transition ${
                  sourceType === "obs"
                    ? "bg-obsidian-800 border-crimson-400 text-white"
                    : "bg-obsidian-900 border-slate-800 text-slate-300 hover:border-slate-600"
                }`}
              >
                <Camera className="w-3.5 h-3.5" /> Live OBS Frame
              </button>
              <input
                ref={fileRef}
                type="file"
                accept="image/*,video/*"
                onChange={handleUploadFrame}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className={`px-3 py-2 rounded-lg text-xs font-semibold border inline-flex items-center justify-center gap-1.5 transition ${
                  sourceType === "frame"
                    ? "bg-obsidian-800 border-crimson-400 text-white"
                    : "bg-obsidian-900 border-slate-800 text-slate-300 hover:border-slate-600"
                }`}
              >
                <Upload className="w-3.5 h-3.5" />
                {uploadedFrameName ? "Frame Loaded" : "Upload Frame"}
              </button>
              <button
                type="button"
                onClick={() => setSourceType("demo")}
                className={`px-3 py-2 rounded-lg text-xs font-semibold border inline-flex items-center justify-center gap-1.5 transition ${
                  sourceType === "demo"
                    ? "bg-obsidian-800 border-crimson-400 text-white"
                    : "bg-obsidian-900 border-slate-800 text-slate-300 hover:border-slate-600"
                }`}
              >
                <Sparkles className="w-3.5 h-3.5" /> Demo Frame
              </button>
            </div>

            {sourceType === "clip" && clips.length > 0 && (
              <div>
                <label htmlFor="thumb-clip-select" className="sr-only">
                  Select clip
                </label>
                <select
                  id="thumb-clip-select"
                  value={selectedClipId || clips[0].id}
                  onChange={(e) => setSelectedClipId(Number(e.target.value))}
                  className="studio-input text-xs"
                >
                  {clips.map((c) => (
                    <option key={c.id} value={c.id}>
                      Clip #{c.id}: {c.title || c.note} (Hype {c.hype_score})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {/* Aspect Ratio */}
          <div className="space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Format
            </div>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => {
                  setAspectRatio("16:9");
                  setIncludeFacecam(true);
                }}
                className={`px-3 py-2.5 rounded-lg text-xs font-semibold border transition ${
                  aspectRatio === "16:9"
                    ? "bg-obsidian-800 border-crimson-400 text-white"
                    : "bg-obsidian-900 border-slate-800 text-slate-300 hover:text-white"
                }`}
              >
                16:9 YouTube Stream
              </button>
              <button
                type="button"
                onClick={() => {
                  setAspectRatio("9:16");
                  setIncludeFacecam(false);
                }}
                className={`px-3 py-2.5 rounded-lg text-xs font-semibold border transition ${
                  aspectRatio === "9:16"
                    ? "bg-obsidian-800 border-crimson-400 text-white"
                    : "bg-obsidian-900 border-slate-800 text-slate-300 hover:text-white"
                }`}
              >
                9:16 Reels / Shorts Cover
              </button>
            </div>
          </div>

          {/* Hook Text + Badge */}
          <div className="space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Headline &amp; Badge
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <div className="sm:col-span-2">
                <label htmlFor="thumb-hook" className="sr-only">
                  Headline text
                </label>
                <input
                  id="thumb-hook"
                  value={hookText}
                  onChange={(e) => setHookText(e.target.value)}
                  className="studio-input font-bold tracking-wide"
                  placeholder="BHAI 1v4?!"
                />
              </div>
              <div>
                <label htmlFor="thumb-badge" className="sr-only">
                  Badge text
                </label>
                <input
                  id="thumb-badge"
                  value={badgeText}
                  onChange={(e) => setBadgeText(e.target.value)}
                  className="studio-input font-mono text-xs"
                  placeholder="4K CLUTCH"
                />
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {HINGLISH_QUICK_HOOKS.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  onClick={() => setHookText(chip)}
                  className="px-2.5 py-1 rounded bg-obsidian-800 hover:bg-obsidian-700 text-xs font-mono text-amber-200"
                >
                  {chip}
                </button>
              ))}
            </div>
          </div>

          {/* Style Presets */}
          <div className="space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Visual Style
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {styles.map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => setStylePreset(st.id)}
                  className={`p-3 rounded-lg border text-left transition ${
                    stylePreset === st.id
                      ? "bg-obsidian-800 border-crimson-400 text-white"
                      : "bg-obsidian-900 border-slate-800 text-slate-300 hover:border-slate-600"
                  }`}
                >
                  <div className="text-xs font-bold text-white">{st.label}</div>
                  <div className="text-xs text-slate-300 mt-0.5 leading-snug">
                    {st.description}
                  </div>
                </button>
              ))}
            </div>
          </div>

          {/* Collapsible Advanced Options */}
          <div className="border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              aria-expanded={showAdvanced}
              className="w-full flex items-center justify-between text-xs font-semibold text-slate-300 hover:text-white"
            >
              <span>Advanced Facecam &amp; AI Backdrop Options</span>
              {showAdvanced ? (
                <ChevronUp className="w-4 h-4" />
              ) : (
                <ChevronDown className="w-4 h-4" />
              )}
            </button>

            {showAdvanced && (
              <div className="space-y-2.5 mt-3">
                <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={includeFacecam}
                    onChange={(e) => setIncludeFacecam(e.target.checked)}
                    className="w-4 h-4 accent-crimson-500"
                  />
                  Include facecam (off by default on 9:16 covers)
                </label>
                {includeFacecam && (
                  <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer pl-5">
                    <input
                      type="checkbox"
                      checked={useAiCutout}
                      onChange={(e) => setUseAiCutout(e.target.checked)}
                      className="w-4 h-4 accent-cyan-400"
                    />
                    Remove facecam background with AI cutout + rim light
                  </label>
                )}
                <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={autoArtDirect}
                    onChange={(e) => setAutoArtDirect(e.target.checked)}
                    className="w-4 h-4 accent-amber-400"
                  />
                  Auto-Art Direct headline &amp; colors with Gemini
                </label>
                <div>
                  <label htmlFor="thumb-extra" className="text-xs text-slate-300 block mb-1">
                    Optional Custom AI Backdrop Prompt
                  </label>
                  <input
                    id="thumb-extra"
                    value={extraInstructions}
                    onChange={(e) => setExtraInstructions(e.target.value)}
                    className="studio-input text-xs"
                    placeholder="e.g. Blazing Valorant Ascent night sky with red sparks"
                  />
                </div>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={handleGenerate}
            disabled={busy !== null}
            className="studio-btn-primary w-full py-2.5"
          >
            <Wand2 className="w-4 h-4" />
            {busy === "ai" ? "Generating Thumbnail..." : "Generate Thumbnail"}
          </button>
        </div>

        {/* Right Sticky Preview Stage & History */}
        <div className="lg:col-span-7 studio-card p-5 space-y-4 lg:sticky lg:top-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <ImageIcon className="w-4 h-4 text-cyan-300 shrink-0" />
              <span className="text-sm font-bold text-white truncate">
                {selected
                  ? `Preview #${selected.id} (${selected.aspect_ratio} • ${selected.hook_text})`
                  : "Preview Stage"}
              </span>
            </div>

            {selected && (
              <div className="flex flex-wrap items-center gap-2">
                {selected.aspect_ratio === "9:16" && (
                  <button
                    type="button"
                    onClick={() => setShowGridGuide(!showGridGuide)}
                    className={`text-xs px-2.5 py-1.5 rounded-md inline-flex items-center gap-1 ${
                      showGridGuide
                        ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                        : "bg-obsidian-800 text-slate-300"
                    }`}
                  >
                    <Eye className="w-3.5 h-3.5" /> 1:1 Grid Guide
                  </button>
                )}
                {selectedClipId && (
                  <button
                    type="button"
                    onClick={handleApplyToClip}
                    disabled={busy !== null}
                    className="studio-btn-secondary text-xs py-1.5 text-emerald-200 border-emerald-500/40"
                  >
                    <Check className="w-3.5 h-3.5" />
                    {busy === "apply" ? "Applying..." : `Apply to Clip #${selectedClipId}`}
                  </button>
                )}
                <a
                  href={`/api/thumbnails/${selected.id}/image`}
                  download={`clipforge_thumb_${selected.id}.jpg`}
                  className="studio-btn-secondary text-xs py-1.5"
                >
                  <Download className="w-3.5 h-3.5" /> Download JPG
                </a>
              </div>
            )}
          </div>

          <div className="min-h-[300px] border-t border-slate-800 pt-4 flex items-center justify-center overflow-hidden">
            {selected ? (
              <div
                className={`relative overflow-hidden rounded-lg shadow-xl border border-slate-700 ${
                  selected.aspect_ratio === "9:16"
                    ? "w-[250px] aspect-[9/16]"
                    : "w-full aspect-video"
                }`}
              >
                <img
                  key={`${selected.id}-${imgVersion}`}
                  src={`/api/thumbnails/${selected.id}/image?v=${imgVersion}`}
                  alt={selected.hook_text}
                  className="w-full h-full object-cover"
                />
                {selected.aspect_ratio === "9:16" && showGridGuide && (
                  <div className="absolute inset-x-0 top-1/2 -translate-y-1/2 aspect-square border-2 border-dashed border-amber-400/90 pointer-events-none flex items-end justify-center pb-1">
                    <span className="px-2 py-0.5 rounded bg-black/80 text-xs font-mono text-amber-200">
                      1:1 Profile Grid Safe Zone
                    </span>
                  </div>
                )}
              </div>
            ) : (
              <div className="text-center text-slate-300 text-sm space-y-2 max-w-sm">
                <Sparkles className="w-8 h-8 mx-auto text-slate-400" />
                <p>Pick a source frame and headline on the left, then click Generate Thumbnail.</p>
                <p className="text-xs text-slate-400">
                  Tip: Use Live OBS Frame right before going live to build a stream thumbnail in
                  seconds.
                </p>
              </div>
            )}
          </div>

          {/* Conversational Refinement */}
          {selected && selected.interaction_id && (
            <div className="pt-3 border-t border-slate-800 space-y-2">
              <label htmlFor="thumb-refine" className="text-xs font-semibold text-cyan-300 block">
                Refine Thumbnail with AI
              </label>
              <div className="flex gap-2">
                <input
                  id="thumb-refine"
                  value={refineText}
                  onChange={(e) => setRefineText(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleRefine()}
                  placeholder="e.g. Brighter yellow headline, zoom facecam 20% closer..."
                  className="studio-input text-xs flex-1"
                />
                <button
                  type="button"
                  onClick={handleRefine}
                  disabled={busy !== null || !refineText.trim()}
                  className="studio-btn-primary text-xs whitespace-nowrap"
                >
                  <Send className="w-3.5 h-3.5" />
                  {busy === "refine" ? "Refining..." : "Refine"}
                </button>
              </div>
            </div>
          )}

          {/* History Strip (semantic buttons + touch-accessible delete) */}
          {history.length > 0 && (
            <div className="space-y-2.5 pt-3 border-t border-slate-800">
              <div className="text-xs font-semibold text-slate-300 tabular">
                Recent Thumbnails ({history.length})
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {history.map((item) => (
                  <div
                    key={item.id}
                    className={`group relative rounded-lg overflow-hidden border bg-obsidian-950 ${
                      selected?.id === item.id
                        ? "border-crimson-400 ring-1 ring-crimson-400/50"
                        : "border-slate-800 hover:border-slate-600"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setSelected(item);
                        setImgVersion(Date.now());
                      }}
                      className="w-full text-left block focus-visible:outline-none"
                    >
                      <div className="aspect-video w-full overflow-hidden">
                        <img
                          src={`/api/thumbnails/${item.id}/image?t=${encodeURIComponent(item.updated_at)}`}
                          alt={item.hook_text}
                          className="w-full h-full object-cover"
                        />
                      </div>
                      <div className="p-2 flex items-center justify-between gap-1 text-xs font-mono">
                        <span className="truncate text-slate-100">{item.hook_text}</span>
                        <span className="text-slate-400 shrink-0">{item.aspect_ratio}</span>
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteItem(item)}
                      aria-label={`Delete thumbnail ${item.hook_text}`}
                      title="Delete thumbnail"
                      className="absolute top-1.5 right-1.5 p-1.5 rounded bg-black/80 text-red-300 hover:text-red-200 opacity-90 sm:opacity-0 sm:group-hover:opacity-100 focus-visible:opacity-100 transition"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={Boolean(confirmDeleteItem)}
        title="Delete Generated Thumbnail?"
        description={`Remove "${confirmDeleteItem?.hook_text}" from thumbnail history?`}
        confirmLabel="Delete Thumbnail"
        tone="danger"
        busy={busy === "delete"}
        onConfirm={handleDeleteConfirmed}
        onCancel={() => setConfirmDeleteItem(null)}
      />
    </div>
  );
};

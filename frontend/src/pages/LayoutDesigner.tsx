import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Camera,
  Eye,
  Plus,
  RotateCcw,
  Save,
  Sparkles,
  Star,
  Trash2,
  Upload,
} from "lucide-react";
import { api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { CropCanvas, type CropLayerKey } from "../components/CropCanvas";
import { VerticalPreview } from "../components/VerticalPreview";
import type { LayoutPreset, NormalizedRect } from "../types";

interface LayoutDesignerProps {
  presets: LayoutPreset[];
  initialLoading: boolean;
  onRefresh: () => void;
  notify: (msg: string, tone?: "ok" | "err") => void;
}

export const LayoutDesigner: React.FC<LayoutDesignerProps> = ({
  presets,
  initialLoading,
  onRefresh,
  notify,
}) => {
  const [selectedId, setSelectedId] = useState<number>(presets[0]?.id || 1);
  const [draft, setDraft] = useState<LayoutPreset | null>(presets[0] || null);
  const [activeLayer, setActiveLayer] = useState<CropLayerKey>("facecam");
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [showSafeZones, setShowSafeZones] = useState(true);
  const [showCoords, setShowCoords] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [pendingPresetSwitch, setPendingPresetSwitch] = useState<number | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const serverPreset = useMemo(
    () => presets.find((p) => p.id === selectedId) || presets[0] || null,
    [presets, selectedId]
  );

  useEffect(() => {
    if (serverPreset) {
      setSelectedId(serverPreset.id);
      setDraft(JSON.parse(JSON.stringify(serverPreset)));
    }
  }, [serverPreset?.id, serverPreset?.updated_at]);

  useEffect(() => {
    if (!frameUrl) {
      api
        .generateDemoFrame()
        .then((res) => setFrameUrl(res.url))
        .catch(() => {});
    }
  }, []);

  const isDirty = useMemo(() => {
    if (!draft || !serverPreset) return false;
    return JSON.stringify(draft) !== JSON.stringify(serverPreset);
  }, [draft, serverPreset]);

  if (initialLoading && !draft) {
    return (
      <div className="space-y-4">
        <div className="h-8 w-64 rounded-lg bg-obsidian-850 animate-pulse motion-reduce:animate-none" />
        <div className="studio-card h-96 animate-pulse motion-reduce:animate-none" />
      </div>
    );
  }

  if (!draft) {
    return (
      <div className="studio-card p-8 text-center text-sm text-slate-300">
        No layout presets found. Refresh to load defaults.
      </div>
    );
  }

  const updateRect = (key: CropLayerKey, rect: NormalizedRect) => {
    setDraft((prev) => {
      if (!prev) return prev;
      if (key === "facecam") return { ...prev, facecam_rect: rect };
      if (key === "gameplay") return { ...prev, gameplay_rect: rect };
      return { ...prev, killfeed_rect: rect };
    });
  };

  const applyQuickCamCorner = (corner: "bl" | "br" | "tl" | "tr") => {
    const map: Record<string, NormalizedRect> = {
      bl: { x: 0.015, y: 0.68, w: 0.24, h: 0.28 },
      br: { x: 0.745, y: 0.68, w: 0.24, h: 0.28 },
      tl: { x: 0.015, y: 0.04, w: 0.24, h: 0.28 },
      tr: { x: 0.745, y: 0.04, w: 0.24, h: 0.28 },
    };
    setActiveLayer("facecam");
    updateRect("facecam", map[corner]);
  };

  const handleSelectPreset = (id: number) => {
    if (id === draft.id) return;
    if (isDirty) {
      setPendingPresetSwitch(id);
      return;
    }
    setSelectedId(id);
  };

  const handleCaptureObs = async () => {
    setBusy(true);
    try {
      const res = await api.captureObsFrame();
      setFrameUrl(res.url);
      notify("Captured live 16:9 frame from OBS Studio.");
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const handleDemoFrame = async () => {
    setBusy(true);
    try {
      const res = await api.generateDemoFrame();
      setFrameUrl(res.url);
      notify("Loaded Demo Valorant 16:9 Frame.");
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const handleUploadFrame = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy(true);
    try {
      const res = await api.uploadFrame(f);
      setFrameUrl(res.url);
      notify("Reference frame loaded into Crop Designer.");
    } catch (err: any) {
      notify(err.message, "err");
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleSave = async () => {
    setBusy(true);
    try {
      await api.updateLayout(draft.id, {
        name: draft.name,
        template_type: draft.template_type,
        facecam_rect: draft.facecam_rect,
        gameplay_rect: draft.gameplay_rect,
        killfeed_enabled: draft.killfeed_enabled,
        killfeed_rect: draft.killfeed_rect,
        facecam_ratio: draft.facecam_ratio,
        pip_position: draft.pip_position,
        pip_scale: draft.pip_scale,
        caption_style: draft.caption_style,
        is_default: draft.is_default,
      });
      notify(`Saved layout preset "${draft.name}".`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateNew = async () => {
    setBusy(true);
    try {
      const created = await api.createLayout({
        name: `${draft.name} Copy`,
        template_type: draft.template_type,
        facecam_rect: draft.facecam_rect,
        gameplay_rect: draft.gameplay_rect,
        killfeed_enabled: draft.killfeed_enabled,
        killfeed_rect: draft.killfeed_rect,
        facecam_ratio: draft.facecam_ratio,
        pip_position: draft.pip_position,
        pip_scale: draft.pip_scale,
        caption_style: draft.caption_style,
        is_default: false,
      });
      setSelectedId(created.id);
      notify(`Created preset "${created.name}".`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteConfirmed = async () => {
    if (presets.length <= 1) return;
    setBusy(true);
    try {
      await api.deleteLayout(draft.id);
      notify(`Deleted preset "${draft.name}".`);
      onRefresh();
    } catch (e: any) {
      notify(e.message, "err");
    } finally {
      setBusy(false);
      setConfirmDelete(false);
    }
  };

  const activeRect: NormalizedRect =
    activeLayer === "facecam"
      ? draft.facecam_rect
      : activeLayer === "gameplay"
      ? draft.gameplay_rect
      : draft.killfeed_rect || { x: 0.74, y: 0.04, w: 0.25, h: 0.22 };

  return (
    <div className="space-y-5">
      {/* Header Bar */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">9:16 Layout Designer</h2>
          <p className="text-sm text-slate-300 mt-0.5">
            Drag, resize, or arrow-nudge your Facecam, Gameplay, and Valorant Killfeed zones once.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={handleCaptureObs}
            disabled={busy}
            className="studio-btn-secondary text-xs"
          >
            <Camera className="w-4 h-4 text-cyan-300" /> Capture OBS Frame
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
            disabled={busy}
            className="studio-btn-secondary text-xs"
          >
            <Upload className="w-4 h-4" /> Upload Frame
          </button>
          <button
            type="button"
            onClick={handleDemoFrame}
            disabled={busy}
            className="studio-btn-secondary text-xs"
          >
            <Sparkles className="w-4 h-4 text-amber-300" /> Demo Frame
          </button>
        </div>
      </div>

      {/* Preset Selector Strip */}
      <div className="flex flex-wrap items-center gap-2">
        {presets.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => handleSelectPreset(p.id)}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition ${
              draft.id === p.id
                ? "bg-crimson-500 text-white"
                : "bg-obsidian-850 border border-slate-800 text-slate-200 hover:border-slate-600"
            }`}
          >
            {p.is_default && <Star className="w-3.5 h-3.5 fill-current" />}
            {p.name}
          </button>
        ))}
        <button
          type="button"
          onClick={handleCreateNew}
          disabled={busy}
          className="studio-btn-secondary text-xs py-2"
        >
          <Plus className="w-3.5 h-3.5" /> Duplicate
        </button>
      </div>

      {/* Editor Workspace (lg: sticky preview keeps 9:16 visible on 1024px+ monitors) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <div className="lg:col-span-8 space-y-5">
          <div className="studio-card p-4 space-y-3">
            {/* Active Layer Switcher + Quick Cam Corners */}
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-1.5">
                <span className="text-slate-400 font-medium">Edit Layer:</span>
                {(
                  [
                    { key: "facecam", label: "Facecam", dot: "bg-cyan-400" },
                    { key: "gameplay", label: "Gameplay", dot: "bg-crimson-400" },
                    ...(draft.killfeed_enabled
                      ? [{ key: "killfeed" as const, label: "Killfeed", dot: "bg-amber-400" }]
                      : []),
                  ] as const
                ).map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setActiveLayer(item.key)}
                    className={`px-2.5 py-1 rounded-md font-semibold inline-flex items-center gap-1.5 transition ${
                      activeLayer === item.key
                        ? "bg-obsidian-800 text-white border border-slate-500"
                        : "bg-obsidian-900 text-slate-300 border border-slate-800 hover:text-white"
                    }`}
                  >
                    <span className={`w-2 h-2 rounded-full ${item.dot}`} />
                    {item.label}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-slate-400">Cam Corner:</span>
                {(
                  [
                    ["bl", "BL"],
                    ["br", "BR"],
                    ["tl", "TL"],
                    ["tr", "TR"],
                  ] as const
                ).map(([k, lbl]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => applyQuickCamCorner(k)}
                    className="px-2 py-1 rounded bg-obsidian-800 hover:bg-obsidian-700 text-slate-200 font-mono text-xs"
                  >
                    {lbl}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => setShowCoords((v) => !v)}
                  className="px-2 py-1 rounded bg-obsidian-900 border border-slate-700 text-cyan-300 text-xs font-medium"
                >
                  {showCoords ? "Hide % Coords" : "Numeric %"}
                </button>
              </div>
            </div>

            <CropCanvas
              imageUrl={frameUrl}
              facecam={draft.facecam_rect}
              gameplay={draft.gameplay_rect}
              killfeed={draft.killfeed_rect}
              killfeedEnabled={draft.killfeed_enabled}
              activeKey={activeLayer}
              onActiveKeyChange={setActiveLayer}
              onChange={updateRect}
            />

            {showCoords && (
              <div className="grid grid-cols-4 gap-2 pt-2 border-t border-slate-800">
                {(["x", "y", "w", "h"] as const).map((field) => (
                  <div key={field}>
                    <label
                      htmlFor={`coord-${field}`}
                      className="text-xs font-mono text-slate-400 uppercase block mb-1"
                    >
                      {activeLayer} {field} (%)
                    </label>
                    <input
                      id={`coord-${field}`}
                      type="number"
                      min={0}
                      max={100}
                      value={Math.round(activeRect[field] * 100)}
                      onChange={(e) => {
                        const pct = Math.max(0, Math.min(100, Number(e.target.value) || 0)) / 100;
                        const next = { ...activeRect, [field]: Number(pct.toFixed(4)) };
                        next.w = Math.max(0.08, Math.min(1 - next.x, next.w));
                        next.h = Math.max(0.08, Math.min(1 - next.y, next.h));
                        updateRect(activeLayer, next);
                      }}
                      className="studio-input py-1 font-mono text-xs tabular"
                    />
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Preset Settings */}
          <div className="studio-card p-5 grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label htmlFor="layout-name" className="text-xs text-slate-300 block mb-1">
                Preset Name
              </label>
              <input
                id="layout-name"
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                className="studio-input"
              />
            </div>

            <div>
              <label htmlFor="layout-style" className="text-xs text-slate-300 block mb-1">
                9:16 Template Style
              </label>
              <select
                id="layout-style"
                value={draft.template_type}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    template_type: e.target.value as LayoutPreset["template_type"],
                  })
                }
                className="studio-input text-xs"
              >
                <option value="split_stacked">Split Stacked (Top Cam + Gameplay)</option>
                <option value="fullscreen_pip">Fullscreen Gameplay + PiP Cam</option>
                <option value="blurred_backdrop">Blurred Backdrop + Wide Gameplay</option>
              </select>
            </div>

            {draft.template_type === "split_stacked" && (
              <div>
                <label htmlFor="layout-cam-ratio" className="text-xs text-slate-300 block mb-1 tabular">
                  Top Facecam Height: {Math.round(draft.facecam_ratio * 100)}%
                </label>
                <input
                  id="layout-cam-ratio"
                  type="range"
                  min={0.2}
                  max={0.48}
                  step={0.01}
                  value={draft.facecam_ratio}
                  onChange={(e) =>
                    setDraft({ ...draft, facecam_ratio: parseFloat(e.target.value) })
                  }
                  className="w-full accent-crimson-500"
                />
              </div>
            )}

            {draft.template_type === "fullscreen_pip" && (
              <>
                <div>
                  <label htmlFor="layout-pip-pos" className="text-xs text-slate-300 block mb-1">
                    PiP Position
                  </label>
                  <select
                    id="layout-pip-pos"
                    value={draft.pip_position}
                    onChange={(e) => setDraft({ ...draft, pip_position: e.target.value as any })}
                    className="studio-input text-xs"
                  >
                    <option value="top_center">Top Center</option>
                    <option value="top_left">Top Left</option>
                    <option value="top_right">Top Right</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="layout-pip-scale" className="text-xs text-slate-300 block mb-1 tabular">
                    PiP Facecam Width: {Math.round(draft.pip_scale * 100)}%
                  </label>
                  <input
                    id="layout-pip-scale"
                    type="range"
                    min={0.2}
                    max={0.5}
                    step={0.02}
                    value={draft.pip_scale}
                    onChange={(e) => setDraft({ ...draft, pip_scale: parseFloat(e.target.value) })}
                    className="w-full accent-crimson-500"
                  />
                </div>
              </>
            )}

            <div className="flex flex-col gap-2.5 justify-center">
              <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={draft.killfeed_enabled}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      killfeed_enabled: e.target.checked,
                      killfeed_rect:
                        draft.killfeed_rect || { x: 0.74, y: 0.04, w: 0.25, h: 0.22 },
                    })
                  }
                  className="w-4 h-4 accent-amber-400"
                />
                Pin Valorant Killfeed Overlay
              </label>

              <label className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={draft.is_default}
                  onChange={(e) => setDraft({ ...draft, is_default: e.target.checked })}
                  className="w-4 h-4 accent-crimson-500"
                />
                Use as Default Preset for Live Clips
              </label>
            </div>

            {/* Subtitle Style */}
            <div className="md:col-span-2 pt-3 border-t border-slate-800 grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div>
                <label htmlFor="cap-size" className="text-xs text-slate-300 block mb-1">
                  Subtitle Size
                </label>
                <input
                  id="cap-size"
                  type="number"
                  min={28}
                  max={100}
                  value={draft.caption_style.font_size}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      caption_style: {
                        ...draft.caption_style,
                        font_size: Number(e.target.value) || 64,
                      },
                    })
                  }
                  className="studio-input font-mono text-xs tabular"
                />
              </div>
              <div>
                <label htmlFor="cap-color" className="text-xs text-slate-300 block mb-1">
                  Highlight Color
                </label>
                <input
                  id="cap-color"
                  type="color"
                  value={draft.caption_style.highlight_color}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      caption_style: { ...draft.caption_style, highlight_color: e.target.value },
                    })
                  }
                  className="w-full h-9 rounded bg-obsidian-900 border border-slate-700 cursor-pointer"
                />
              </div>
              <div>
                <label htmlFor="cap-margin" className="text-xs text-slate-300 block mb-1">
                  Bottom Margin (px)
                </label>
                <input
                  id="cap-margin"
                  type="number"
                  min={120}
                  max={850}
                  value={draft.caption_style.margin_bottom}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      caption_style: {
                        ...draft.caption_style,
                        margin_bottom: Number(e.target.value) || 340,
                      },
                    })
                  }
                  className="studio-input font-mono text-xs tabular"
                />
              </div>
              <div>
                <label htmlFor="cap-words" className="text-xs text-slate-300 block mb-1">
                  Words / Burst
                </label>
                <input
                  id="cap-words"
                  type="number"
                  min={1}
                  max={6}
                  value={draft.caption_style.words_per_line}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      caption_style: {
                        ...draft.caption_style,
                        words_per_line: Number(e.target.value) || 3,
                      },
                    })
                  }
                  className="studio-input font-mono text-xs tabular"
                />
              </div>
            </div>

            <div className="md:col-span-2 flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                disabled={busy || presets.length <= 1}
                className="text-xs text-red-300 hover:text-red-200 inline-flex items-center gap-1.5 font-semibold disabled:opacity-40"
              >
                <Trash2 className="w-3.5 h-3.5" /> Delete Preset
              </button>
              <div className="flex items-center gap-2">
                {isDirty && serverPreset && (
                  <button
                    type="button"
                    onClick={() => setDraft(JSON.parse(JSON.stringify(serverPreset)))}
                    disabled={busy}
                    className="studio-btn-secondary text-xs"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> Reset
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleSave}
                  disabled={busy || !isDirty}
                  className="studio-btn-primary text-xs"
                >
                  <Save className="w-4 h-4" /> Save Layout Preset
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Sticky Live 9:16 Output Preview */}
        <div className="lg:col-span-4 studio-card p-5 flex flex-col items-center gap-4 lg:sticky lg:top-6">
          <div className="w-full flex items-center justify-between gap-2">
            <span className="text-sm font-bold text-white">Live 9:16 Preview</span>
            <button
              type="button"
              onClick={() => setShowSafeZones(!showSafeZones)}
              className={`text-xs px-2.5 py-1 rounded-md inline-flex items-center gap-1 font-medium ${
                showSafeZones
                  ? "bg-crimson-500/20 text-crimson-400 border border-crimson-400/45"
                  : "bg-obsidian-800 text-slate-300"
              }`}
            >
              <Eye className="w-3.5 h-3.5" /> Safe Zones
            </button>
          </div>

          <VerticalPreview
            imageUrl={frameUrl}
            preset={draft}
            showSafeZones={showSafeZones}
          />

          <p className="text-xs text-slate-300 text-center leading-relaxed">
            Dashed guides show YouTube Shorts &amp; Instagram Reels UI overlays so your facecam,
            killfeed, and subtitles stay unobstructed.
          </p>
        </div>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete Layout Preset "${draft.name}"?`}
        description="This permanently removes this layout preset. Clips already rendered are unaffected."
        confirmLabel="Delete Preset"
        tone="danger"
        busy={busy}
        onConfirm={handleDeleteConfirmed}
        onCancel={() => setConfirmDelete(false)}
      />

      <ConfirmDialog
        open={pendingPresetSwitch !== null}
        title="Discard unsaved layout edits?"
        description={`You have unsaved changes on "${draft.name}". Switch presets without saving?`}
        confirmLabel="Discard & Switch"
        cancelLabel="Stay Here"
        tone="danger"
        onConfirm={() => {
          if (pendingPresetSwitch !== null) setSelectedId(pendingPresetSwitch);
          setPendingPresetSwitch(null);
        }}
        onCancel={() => setPendingPresetSwitch(null)}
      />
    </div>
  );
};

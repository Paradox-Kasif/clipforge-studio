import React, { useRef, useState } from "react";
import type { NormalizedRect } from "../types";

export type CropLayerKey = "facecam" | "gameplay" | "killfeed";

interface CropBoxConfig {
  key: CropLayerKey;
  label: string;
  shortTag: string;
  color: string;
  rect: NormalizedRect;
}

interface CropCanvasProps {
  imageUrl: string | null;
  facecam: NormalizedRect;
  gameplay: NormalizedRect;
  killfeed: NormalizedRect | null;
  killfeedEnabled: boolean;
  activeKey?: CropLayerKey;
  onActiveKeyChange?: (key: CropLayerKey) => void;
  onChange: (key: CropLayerKey, rect: NormalizedRect) => void;
}

type DragMode =
  | { type: "move"; key: CropLayerKey; startX: number; startY: number; orig: NormalizedRect }
  | { type: "resize"; key: CropLayerKey; startX: number; startY: number; orig: NormalizedRect };

export const CropCanvas: React.FC<CropCanvasProps> = ({
  imageUrl,
  facecam,
  gameplay,
  killfeed,
  killfeedEnabled,
  activeKey: controlledKey,
  onActiveKeyChange,
  onChange,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<DragMode | null>(null);
  const [internalKey, setInternalKey] = useState<CropLayerKey>("facecam");

  const activeKey = controlledKey ?? internalKey;
  const setActiveKey = (k: CropLayerKey) => {
    setInternalKey(k);
    onActiveKeyChange?.(k);
  };

  const boxes: CropBoxConfig[] = [
    { key: "gameplay", label: "GAMEPLAY", shortTag: "GAME", color: "#ff5c6a", rect: gameplay },
    { key: "facecam", label: "FACECAM", shortTag: "CAM", color: "#22d3ee", rect: facecam },
    ...(killfeedEnabled && killfeed
      ? [{ key: "killfeed" as const, label: "KILLFEED", shortTag: "KF", color: "#fbbf24", rect: killfeed }]
      : []),
  ];

  const handlePointerMove = (e: React.PointerEvent) => {
    if (!drag || !containerRef.current) return;
    const bounds = containerRef.current.getBoundingClientRect();
    const dx = (e.clientX - drag.startX) / bounds.width;
    const dy = (e.clientY - drag.startY) / bounds.height;

    const orig = drag.orig;
    if (drag.type === "move") {
      const nx = Math.max(0, Math.min(1 - orig.w, orig.x + dx));
      const ny = Math.max(0, Math.min(1 - orig.h, orig.y + dy));
      onChange(drag.key, {
        x: Number(nx.toFixed(4)),
        y: Number(ny.toFixed(4)),
        w: orig.w,
        h: orig.h,
      });
    } else {
      const nw = Math.max(0.08, Math.min(1 - orig.x, orig.w + dx));
      const nh = Math.max(0.08, Math.min(1 - orig.y, orig.h + dy));
      onChange(drag.key, {
        x: orig.x,
        y: orig.y,
        w: Number(nw.toFixed(4)),
        h: Number(nh.toFixed(4)),
      });
    }
  };

  const handlePointerUp = () => setDrag(null);

  const handleKeyNudge = (b: CropBoxConfig, e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 0.05 : 0.01;
    let { x, y, w, h } = b.rect;
    if (e.key === "ArrowLeft") x = Math.max(0, x - step);
    else if (e.key === "ArrowRight") x = Math.min(1 - w, x + step);
    else if (e.key === "ArrowUp") y = Math.max(0, y - step);
    else if (e.key === "ArrowDown") y = Math.min(1 - h, y + step);
    else return;
    e.preventDefault();
    onChange(b.key, {
      x: Number(x.toFixed(4)),
      y: Number(y.toFixed(4)),
      w,
      h,
    });
  };

  return (
    <div
      ref={containerRef}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerLeave={handlePointerUp}
      className="relative w-full aspect-video bg-obsidian-950 rounded-xl overflow-hidden border border-slate-700/90 select-none touch-none"
    >
      {imageUrl ? (
        <img
          src={imageUrl}
          alt="16:9 Stream Canvas"
          draggable={false}
          className="w-full h-full object-cover pointer-events-none"
        />
      ) : (
        <div className="w-full h-full flex flex-col items-center justify-center text-slate-300 text-sm gap-1.5 px-4 text-center">
          <span>No 16:9 reference frame loaded yet</span>
          <span className="text-xs text-slate-400">
            Capture live OBS frame, upload a screenshot, or load Demo Valorant Frame
          </span>
        </div>
      )}

      <div className="absolute inset-0 bg-black/25 pointer-events-none" />

      {boxes.map((b) => {
        const isSelected = activeKey === b.key;
        return (
          <div
            key={b.key}
            tabIndex={0}
            role="region"
            aria-label={`${b.label} crop box (use arrow keys to nudge)`}
            onFocus={() => setActiveKey(b.key)}
            onKeyDown={(e) => handleKeyNudge(b, e)}
            onPointerDown={(e) => {
              e.stopPropagation();
              setActiveKey(b.key);
              (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
              setDrag({
                type: "move",
                key: b.key,
                startX: e.clientX,
                startY: e.clientY,
                orig: b.rect,
              });
            }}
            style={{
              left: `${b.rect.x * 100}%`,
              top: `${b.rect.y * 100}%`,
              width: `${b.rect.w * 100}%`,
              height: `${b.rect.h * 100}%`,
              borderColor: b.color,
              boxShadow: isSelected ? `inset 0 0 0 1px ${b.color}` : undefined,
              zIndex: isSelected ? 30 : b.key === "gameplay" ? 10 : 20,
              opacity: isSelected ? 1 : 0.78,
            }}
            className="absolute border-2 cursor-move transition-opacity"
          >
            {/* Active layer shows full dimensions; inactive layers show compact tag to prevent overlap */}
            <span
              style={{ backgroundColor: b.color }}
              className={`absolute ${
                b.rect.y < 0.09 ? "top-0 rounded-b" : "-top-6 rounded-t"
              } ${
                b.rect.x + b.rect.w > 0.74 ? "right-0" : "left-0"
              } px-2 py-0.5 text-xs font-bold tracking-wide text-slate-950 whitespace-nowrap shadow`}
            >
              {isSelected
                ? `${b.label} ${Math.round(b.rect.w * 100)}×${Math.round(b.rect.h * 100)}%`
                : b.shortTag}
            </span>

            {/* 44x44px touch-friendly hit area wrapping visible corner handle */}
            <div
              onPointerDown={(e) => {
                e.stopPropagation();
                setActiveKey(b.key);
                (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
                setDrag({
                  type: "resize",
                  key: b.key,
                  startX: e.clientX,
                  startY: e.clientY,
                  orig: b.rect,
                });
              }}
              title="Drag corner to resize"
              className="absolute -right-5 -bottom-5 w-11 h-11 flex items-center justify-center cursor-nwse-resize"
            >
              <span
                style={{ backgroundColor: b.color }}
                className="w-4 h-4 rounded-sm border-2 border-slate-950 shadow"
              />
            </div>
          </div>
        );
      })}
    </div>
  );
};

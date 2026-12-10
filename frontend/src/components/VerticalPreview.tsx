import React, { useEffect, useRef } from "react";
import type { LayoutPreset } from "../types";

interface VerticalPreviewProps {
  imageUrl: string | null;
  preset: Pick<
    LayoutPreset,
    | "template_type"
    | "facecam_rect"
    | "gameplay_rect"
    | "killfeed_enabled"
    | "killfeed_rect"
    | "facecam_ratio"
    | "pip_position"
    | "pip_scale"
    | "caption_style"
  >;
  showSafeZones: boolean;
}

/**
 * Real-time HTML5 Canvas preview mirroring FFmpeg's 1080x1920 vertical composition math.
 */
export const VerticalPreview: React.FC<VerticalPreviewProps> = ({
  imageUrl,
  preset,
  showSafeZones,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const W = 270; // 1080 / 4
    const H = 480; // 1920 / 4

    const drawCover = (
      img: HTMLImageElement,
      sx: number,
      sy: number,
      sw: number,
      sh: number,
      dx: number,
      dy: number,
      dw: number,
      dh: number
    ) => {
      const srcAspect = sw / Math.max(sh, 1);
      const dstAspect = dw / Math.max(dh, 1);
      let cx = sx;
      let cy = sy;
      let cw = sw;
      let ch = sh;
      if (srcAspect > dstAspect) {
        cw = sh * dstAspect;
        cx = sx + (sw - cw) / 2;
      } else {
        ch = sw / dstAspect;
        cy = sy + (sh - ch) / 2;
      }
      ctx.drawImage(img, cx, cy, cw, ch, dx, dy, dw, dh);
    };

    const renderFrame = (img: HTMLImageElement | null) => {
      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = "#07090e";
      ctx.fillRect(0, 0, W, H);

      let kfY = 160;

      if (img) {
        const iw = img.naturalWidth;
        const ih = img.naturalHeight;
        const fc = preset.facecam_rect;
        const gp = preset.gameplay_rect;

        if (preset.template_type === "split_stacked") {
          const camH = Math.round(H * preset.facecam_ratio);
          const gameH = H - camH;
          kfY = camH + 6;
          drawCover(img, fc.x * iw, fc.y * ih, fc.w * iw, fc.h * ih, 0, 0, W, camH);
          drawCover(img, gp.x * iw, gp.y * ih, gp.w * iw, gp.h * ih, 0, camH, W, gameH);
          ctx.fillStyle = "#ff4655";
          ctx.fillRect(0, camH - 1, W, 2);
        } else if (preset.template_type === "fullscreen_pip") {
          drawCover(img, gp.x * iw, gp.y * ih, gp.w * iw, gp.h * ih, 0, 0, W, H);
          const pipW = Math.round(W * preset.pip_scale);
          const aspect = (fc.h * ih) / Math.max(fc.w * iw, 1);
          const pipH = Math.min(135, Math.max(42, Math.round(pipW * aspect)));
          const pipX =
            preset.pip_position === "top_left"
              ? 10
              : preset.pip_position === "top_right"
              ? W - pipW - 10
              : (W - pipW) / 2;
          const pipY = 20;
          kfY = pipY + pipH + 12;
          ctx.fillStyle = "#ff4655";
          ctx.fillRect(pipX - 2, pipY - 2, pipW + 4, pipH + 4);
          drawCover(img, fc.x * iw, fc.y * ih, fc.w * iw, fc.h * ih, pipX, pipY, pipW, pipH);
        } else {
          // blurred_backdrop
          ctx.save();
          ctx.filter = "blur(8px) brightness(0.75)";
          drawCover(img, 0, 0, iw, ih, 0, 0, W, H);
          ctx.restore();

          const gameAspect = (gp.h * ih) / Math.max(gp.w * iw, 1);
          const gameH = Math.round(W * gameAspect);
          const gameY = Math.round((H - gameH) / 2 + 20);
          ctx.drawImage(img, gp.x * iw, gp.y * ih, gp.w * iw, gp.h * ih, 0, gameY, W, gameH);

          const camW = 165;
          const camH = Math.min(115, Math.max(60, Math.round(camW * ((fc.h * ih) / Math.max(fc.w * iw, 1)))));
          const camX = (W - camW) / 2;
          const camY = 32;
          ctx.fillStyle = "#ff4655";
          ctx.fillRect(camX - 2, camY - 2, camW + 4, camH + 4);
          drawCover(img, fc.x * iw, fc.y * ih, fc.w * iw, fc.h * ih, camX, camY, camW, camH);
          kfY = gameY + gameH + 8;
        }

        if (preset.killfeed_enabled && preset.killfeed_rect) {
          const kf = preset.killfeed_rect;
          const kfW = 105;
          const kfH = Math.round(kfW * ((kf.h * ih) / Math.max(kf.w * iw, 1)));
          const kfX = W - kfW - 6;
          ctx.fillStyle = "rgba(11,14,20,0.8)";
          ctx.fillRect(kfX - 2, kfY - 2, kfW + 4, kfH + 4);
          ctx.drawImage(img, kf.x * iw, kf.y * ih, kf.w * iw, kf.h * ih, kfX, kfY, kfW, kfH);
        }
      }

      // Sample caption preview
      const capY = H - Math.round((preset.caption_style.margin_bottom || 340) / 4);
      ctx.font = `900 ${Math.max(12, Math.round((preset.caption_style.font_size || 64) / 4))}px Inter, sans-serif`;
      ctx.textAlign = "center";
      ctx.lineWidth = 4;
      ctx.strokeStyle = preset.caption_style.outline_color || "#0a0a0f";
      const sample = preset.caption_style.uppercase ? "INSANE 4K CLUTCH!" : "Insane 4K Clutch!";
      ctx.strokeText(sample, W / 2, capY);
      ctx.fillStyle = preset.caption_style.highlight_color || "#ffe600";
      ctx.fillText(sample, W / 2, capY);

      // YouTube Shorts / Instagram Reels UI Safe-Zone Guides
      if (showSafeZones) {
        ctx.fillStyle = "rgba(255, 70, 85, 0.16)";
        // Right engagement rail (Like/Comment/Share buttons)
        ctx.fillRect(W - 44, H - 210, 44, 145);
        // Bottom description/title bar
        ctx.fillRect(0, H - 72, W, 72);
        ctx.strokeStyle = "rgba(255, 70, 85, 0.7)";
        ctx.setLineDash([4, 3]);
        ctx.strokeRect(W - 44, H - 210, 44, 145);
        ctx.strokeRect(0, H - 72, W, 72);
        ctx.setLineDash([]);
        ctx.fillStyle = "rgba(255,255,255,0.75)";
        ctx.font = "600 9px JetBrains Mono, monospace";
        ctx.fillText("SHORTS / REELS UI ZONE", W / 2, H - 14);
      }
    };

    if (!imageUrl) {
      renderFrame(null);
      return;
    }
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => renderFrame(img);
    img.onerror = () => renderFrame(null);
    img.src = imageUrl;
  }, [imageUrl, preset, showSafeZones]);

  return (
    <div className="flex flex-col items-center">
      <div className="relative rounded-[26px] p-2 bg-slate-900 border-2 border-slate-700 shadow-2xl">
        <canvas
          ref={canvasRef}
          width={270}
          height={480}
          className="rounded-[18px] block bg-[#07090e]"
        />
      </div>
      <span className="text-xs text-slate-300 font-mono mt-2 tabular">
        9:16 Preview • 1080 × 1920 @ 60fps
      </span>
    </div>
  );
};

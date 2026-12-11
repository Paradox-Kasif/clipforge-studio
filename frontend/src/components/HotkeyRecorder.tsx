import React, { useEffect, useState } from "react";
import { Keyboard, RotateCcw } from "lucide-react";

interface HotkeyRecorderProps {
  id: string;
  label: string;
  description: string;
  value: string;
  defaultValue: string;
  enabled: boolean;
  onChangeValue: (nextCombo: string) => void;
  onToggleEnabled: (nextEnabled: boolean) => void;
  error?: string | null;
  accent?: "crimson" | "cyan";
}

const MODIFIER_KEYS = new Set(["Control", "Alt", "Shift", "Meta"]);

function keyEventToPynputCombo(e: KeyboardEvent): string | null {
  if (MODIFIER_KEYS.has(e.key)) {
    return null;
  }
  const parts: string[] = [];
  if (e.ctrlKey) parts.push("<ctrl>");
  if (e.altKey) parts.push("<alt>");
  if (e.shiftKey) parts.push("<shift>");
  if (e.metaKey) parts.push("<cmd>");

  let mainKey = "";
  const code = e.code || "";
  const key = e.key || "";

  if (/^F([1-9]|1[0-9]|2[0-4])$/i.test(key)) {
    mainKey = `<${key.toLowerCase()}>`;
  } else if (/^Key[A-Z]$/.test(code)) {
    mainKey = code.slice(3).toLowerCase();
  } else if (/^Digit[0-9]$/.test(code)) {
    mainKey = code.slice(5);
  } else {
    const specialMap: Record<string, string> = {
      Enter: "<enter>",
      " ": "<space>",
      Space: "<space>",
      Tab: "<tab>",
      Backspace: "<backspace>",
      Delete: "<delete>",
      Insert: "<insert>",
      Home: "<home>",
      End: "<end>",
      PageUp: "<page_up>",
      PageDown: "<page_down>",
      Pause: "<pause>",
      PrintScreen: "<print_screen>",
      ArrowUp: "<up>",
      ArrowDown: "<down>",
      ArrowLeft: "<left>",
      ArrowRight: "<right>",
    };
    if (specialMap[key]) {
      mainKey = specialMap[key];
    } else if (key.length === 1 && /^[\x21-\x7e]$/.test(key)) {
      mainKey = key.toLowerCase();
    } else {
      return null;
    }
  }

  parts.push(mainKey);
  return parts.join("+");
}

export function formatHotkeyTokens(combo: string): string[] {
  return (combo || "")
    .split("+")
    .map((p) => p.replace(/[<>]/g, "").trim().replace(/_/g, " ").toUpperCase())
    .filter(Boolean);
}

export const HotkeyRecorder: React.FC<HotkeyRecorderProps> = ({
  id,
  label,
  description,
  value,
  defaultValue,
  enabled,
  onChangeValue,
  onToggleEnabled,
  error,
  accent = "crimson",
}) => {
  const [recording, setRecording] = useState(false);
  const [manualMode, setManualMode] = useState(false);

  useEffect(() => {
    if (!recording) return;
    const onKeyDown = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.shiftKey) {
        setRecording(false);
        return;
      }
      const parsed = keyEventToPynputCombo(e);
      if (parsed) {
        onChangeValue(parsed);
        setRecording(false);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [recording, onChangeValue]);

  const tokens = formatHotkeyTokens(value || defaultValue);
  const borderClass = recording
    ? accent === "cyan"
      ? "border-cyan-400 bg-cyan-950/30"
      : "border-crimson-400 bg-crimson-500/10"
    : "border-slate-800 bg-obsidian-950/80";

  return (
    <div className={`rounded-xl border p-4 space-y-3 transition ${borderClass}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-white flex items-center gap-2">
            <Keyboard
              className={`w-4 h-4 shrink-0 ${
                accent === "cyan" ? "text-cyan-300" : "text-crimson-400"
              }`}
            />
            <span>{label}</span>
          </div>
          <p className="text-xs text-slate-400 mt-0.5 leading-snug">{description}</p>
        </div>
        <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-200 cursor-pointer shrink-0">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => onToggleEnabled(e.target.checked)}
            className="w-4 h-4 accent-crimson-500"
          />
          {enabled ? "Active" : "Off"}
        </label>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          className={`flex flex-wrap items-center gap-1.5 min-h-[34px] ${
            !enabled ? "opacity-45" : ""
          }`}
        >
          {recording ? (
            <span className="text-xs font-semibold text-amber-200 animate-pulse motion-reduce:animate-none">
              Press any key combo now... (Esc to cancel)
            </span>
          ) : tokens.length > 0 ? (
            tokens.map((tok, idx) => (
              <React.Fragment key={`${tok}-${idx}`}>
                {idx > 0 && <span className="text-xs text-slate-500 font-mono">+</span>}
                <kbd className="px-2 py-1 rounded-md bg-obsidian-800 border border-slate-700 font-mono text-xs font-bold text-amber-200">
                  {tok}
                </kbd>
              </React.Fragment>
            ))
          ) : (
            <span className="text-xs text-slate-400 font-mono">Unassigned</span>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={() => {
              setManualMode(false);
              setRecording((r) => !r);
            }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition whitespace-nowrap ${
              recording
                ? "bg-amber-500 text-slate-950"
                : accent === "cyan"
                ? "bg-cyan-500/20 border border-cyan-400/50 text-cyan-200 hover:bg-cyan-500/30"
                : "studio-btn-secondary"
            }`}
          >
            {recording ? "Cancel" : "Record Key"}
          </button>
          <button
            type="button"
            onClick={() => {
              setRecording(false);
              setManualMode((m) => !m);
            }}
            className="px-2.5 py-1.5 rounded-lg text-xs text-slate-300 hover:text-white bg-obsidian-800 hover:bg-obsidian-700 transition whitespace-nowrap"
          >
            {manualMode ? "Done" : "Type"}
          </button>
          <button
            type="button"
            onClick={() => {
              setRecording(false);
              onChangeValue(defaultValue);
            }}
            title={`Reset to ${formatHotkeyTokens(defaultValue).join(" + ")}`}
            aria-label={`Reset ${label} to default`}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-obsidian-800 transition"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {manualMode && (
        <div>
          <label htmlFor={id} className="text-xs text-slate-400 block mb-1">
            Manual shortcut syntax (e.g. Ctrl+Shift+F8, Alt+F10, or &lt;ctrl&gt;+&lt;alt&gt;+&lt;f9&gt;)
          </label>
          <input
            id={id}
            value={value}
            onChange={(e) => onChangeValue(e.target.value)}
            placeholder={defaultValue}
            className="studio-input font-mono text-xs py-1.5"
          />
        </div>
      )}

      {error && (
        <p role="alert" className="text-xs text-amber-300 font-medium">
          {error}
        </p>
      )}
    </div>
  );
};

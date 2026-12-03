import { RotateCcw, Scissors } from "lucide-react";
import { formatDuration, parseTimestampInput } from "../lib/formatters";

interface TrimControlsProps {
  enabled: boolean;
  onToggle: (enabled: boolean) => void;
  startInput: string;
  endInput: string;
  onStartChange: (val: string) => void;
  onEndChange: (val: string) => void;
  maxDuration?: number | null;
}

export function TrimControls({
  enabled,
  onToggle,
  startInput,
  endInput,
  onStartChange,
  onEndChange,
  maxDuration,
}: TrimControlsProps) {
  const startSec = parseTimestampInput(startInput);
  const endSec = parseTimestampInput(endInput);

  let error: string | null = null;
  if (enabled) {
    if (startInput.trim() && startSec === null) {
      error = "Invalid start time. Use MM:SS, HH:MM:SS, or seconds.";
    } else if (endInput.trim() && endSec === null) {
      error = "Invalid end time. Use MM:SS, HH:MM:SS, or seconds.";
    } else if (startSec !== null && endSec !== null && endSec <= startSec) {
      error = "End timestamp must be after start timestamp.";
    } else if (
      maxDuration != null &&
      ((startSec !== null && startSec >= maxDuration) ||
        (endSec !== null && endSec > maxDuration))
    ) {
      error = `Timestamps must be within media duration (${formatDuration(maxDuration)}).`;
    }
  }

  return (
    <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Scissors className="h-4 w-4 text-neutral-400" />
          <span className="text-xs font-medium uppercase tracking-wider text-neutral-400">
            Audio Trimming
          </span>
          {maxDuration != null && (
            <span className="font-mono text-[11px] text-neutral-500">
              (Total: {formatDuration(maxDuration)})
            </span>
          )}
        </div>

        <button
          type="button"
          role="switch"
          aria-checked={enabled}
          onClick={() => onToggle(!enabled)}
          className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border transition-colors ${
            enabled
              ? "border-white bg-white"
              : "border-[#2a2a2a] bg-[#141414]"
          }`}
        >
          <span
            className={`pointer-events-none inline-block h-3.5 w-3.5 translate-y-[2px] rounded-full transition-transform ${
              enabled ? "translate-x-4 bg-black" : "translate-x-[3px] bg-neutral-400"
            }`}
          />
        </button>
      </div>

      {enabled && (
        <div className="mt-4 animate-fade-slide-up">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block font-mono text-[11px] text-neutral-400">
                Start Timestamp (e.g. 00:15)
              </label>
              <input
                type="text"
                value={startInput}
                onChange={(e) => onStartChange(e.target.value)}
                placeholder="00:00"
                className="h-10 w-full rounded-lg border border-[#262626] bg-[#050505] px-3 font-mono text-sm text-white placeholder-neutral-600 outline-none focus:border-neutral-400"
              />
            </div>

            <div>
              <label className="mb-1.5 block font-mono text-[11px] text-neutral-400">
                End Timestamp (optional)
              </label>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={endInput}
                  onChange={(e) => onEndChange(e.target.value)}
                  placeholder={maxDuration ? formatDuration(maxDuration) : "01:30"}
                  className="h-10 w-full rounded-lg border border-[#262626] bg-[#050505] px-3 font-mono text-sm text-white placeholder-neutral-600 outline-none focus:border-neutral-400"
                />
                {(startInput || endInput) && (
                  <button
                    type="button"
                    onClick={() => {
                      onStartChange("");
                      onEndChange("");
                    }}
                    title="Reset timestamps"
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-[#262626] bg-[#121212] text-neutral-400 hover:text-white"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          </div>

          {error && <p className="mt-2 text-xs text-red-400">{error}</p>}
        </div>
      )}
    </div>
  );
}

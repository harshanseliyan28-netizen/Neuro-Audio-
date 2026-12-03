import { ArrowRight, Clipboard, Globe, Loader2, Search, X } from "lucide-react";
import { detectPlatformClient } from "../lib/platform";

interface UrlInputPanelProps {
  url: string;
  onUrlChange: (value: string) => void;
  onAnalyze: () => void;
  onExtract: () => void;
  isAnalyzing: boolean;
  isExtracting: boolean;
  clipboardError: string | null;
  onPasteClick: () => void;
}

export function UrlInputPanel({
  url,
  onUrlChange,
  onAnalyze,
  onExtract,
  isAnalyzing,
  isExtracting,
  clipboardError,
  onPasteClick,
}: UrlInputPanelProps) {
  const detected = detectPlatformClient(url);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && detected.isValidUrl && !isAnalyzing) {
      e.preventDefault();
      onAnalyze();
    }
  };

  return (
    <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Globe className="h-3.5 w-3.5 text-neutral-500" />
          <span className="text-xs font-medium text-neutral-400">
            Video or Direct Media URL
          </span>
        </div>

        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 font-mono text-[11px] ${
              detected.isValidUrl
                ? "border-[#2e2e2e] bg-[#141414] text-neutral-200"
                : "border-[#1f1f1f] bg-[#080808] text-neutral-500"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                detected.isValidUrl ? "bg-emerald-400" : "bg-neutral-600"
              }`}
            />
            {detected.label}
          </span>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row">
        <div className="relative flex-1">
          <input
            type="url"
            value={url}
            onChange={(e) => onUrlChange(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="https://www.youtube.com/watch?v=... or direct .mp4 / .webm URL"
            aria-label="Video URL"
            className="h-12 w-full rounded-lg border border-[#262626] bg-[#050505] pl-4 pr-24 text-sm text-white placeholder-neutral-600 outline-none transition-colors focus:border-neutral-400"
          />
          <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center gap-1">
            {url && (
              <button
                type="button"
                onClick={() => onUrlChange("")}
                title="Clear URL"
                className="rounded p-1.5 text-neutral-500 transition-colors hover:bg-[#1a1a1a] hover:text-neutral-200"
              >
                <X className="h-4 w-4" />
              </button>
            )}
            <button
              type="button"
              onClick={onPasteClick}
              className="flex items-center gap-1 rounded-md border border-[#262626] bg-[#121212] px-2.5 py-1.5 text-xs font-medium text-neutral-300 transition-colors hover:border-[#3a3a3a] hover:text-white"
            >
              <Clipboard className="h-3.5 w-3.5" />
              <span>Paste</span>
            </button>
          </div>
        </div>

        <div className="flex gap-2">
          <button
            type="button"
            onClick={onAnalyze}
            disabled={!detected.isValidUrl || isAnalyzing}
            className="flex h-12 items-center justify-center gap-2 rounded-lg border border-[#262626] bg-[#121212] px-4 text-sm font-medium text-neutral-200 transition-colors hover:border-[#3a3a3a] hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            {isAnalyzing ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Search className="h-4 w-4" />
            )}
            <span>{isAnalyzing ? "Analyzing" : "Inspect"}</span>
          </button>

          <button
            type="button"
            onClick={onExtract}
            disabled={!detected.isValidUrl || isExtracting}
            className="flex h-12 flex-1 items-center justify-center gap-2 rounded-lg bg-white px-5 text-sm font-semibold text-black transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40 sm:flex-initial"
          >
            {isExtracting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ArrowRight className="h-4 w-4" />
            )}
            <span>Extract Audio</span>
          </button>
        </div>
      </div>

      {clipboardError && (
        <p className="mt-2 text-xs text-amber-400">{clipboardError}</p>
      )}
    </div>
  );
}

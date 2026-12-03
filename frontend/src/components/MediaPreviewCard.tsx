import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, Clock, Disc3, Film, Radio } from "lucide-react";
import { formatBytes, formatDuration } from "../lib/formatters";
import type { AnalyzeResponse } from "../types";

interface MediaPreviewCardProps {
  analysis: AnalyzeResponse;
}

export function MediaPreviewCard({ analysis }: MediaPreviewCardProps) {
  const [showFormats, setShowFormats] = useState(false);

  return (
    <div className="animate-fade-slide-up rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
      <div className="flex flex-col gap-4 sm:flex-row">
        <div className="relative h-28 w-full shrink-0 overflow-hidden rounded-lg border border-[#262626] bg-[#050505] sm:w-48">
          {analysis.thumbnail ? (
            <img
              src={analysis.thumbnail}
              alt={analysis.title}
              className="h-full w-full object-cover"
              loading="lazy"
            />
          ) : (
            <div className="flex h-full w-full items-center justify-center text-neutral-600">
              <Film className="h-7 w-7" />
            </div>
          )}
          <span className="absolute bottom-1.5 right-1.5 rounded bg-black/85 px-1.5 py-0.5 font-mono text-[11px] text-white">
            {analysis.is_live ? "LIVE" : formatDuration(analysis.duration)}
          </span>
        </div>

        <div className="flex min-w-0 flex-1 flex-col justify-between">
          <div>
            <div className="mb-1.5 flex flex-wrap items-center gap-2">
              <span className="rounded border border-[#262626] bg-[#141414] px-2 py-0.5 font-mono text-[11px] text-neutral-300">
                {analysis.platform}
              </span>
              {analysis.uploader && (
                <span className="truncate text-xs text-neutral-500">
                  {analysis.uploader}
                </span>
              )}
            </div>

            <h2 className="line-clamp-2 text-base font-semibold text-white">
              {analysis.title}
            </h2>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 font-mono text-xs text-neutral-400">
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5 text-neutral-500" />
              {formatDuration(analysis.duration)}
            </span>
            {analysis.source_audio_codec && (
              <span className="inline-flex items-center gap-1 uppercase">
                <Disc3 className="h-3.5 w-3.5 text-neutral-500" />
                {analysis.source_audio_codec}
              </span>
            )}
            {analysis.source_audio_bitrate_kbps && (
              <span className="inline-flex items-center gap-1">
                <Radio className="h-3.5 w-3.5 text-neutral-500" />
                {analysis.source_audio_bitrate_kbps} kbps source
              </span>
            )}
            {analysis.estimated_size_bytes && (
              <span>Est. {formatBytes(analysis.estimated_size_bytes)}</span>
            )}
          </div>
        </div>
      </div>

      {analysis.warnings.length > 0 && (
        <div className="mt-3 space-y-1.5 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
          {analysis.warnings.map((w, idx) => (
            <div key={idx} className="flex items-start gap-2 text-xs text-amber-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {analysis.available_formats.length > 0 && (
        <div className="mt-3 border-t border-[#1a1a1a] pt-3">
          <button
            type="button"
            onClick={() => setShowFormats((v) => !v)}
            className="flex items-center gap-1.5 text-xs font-medium text-neutral-400 transition-colors hover:text-white"
          >
            {showFormats ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
            <span>
              Detected source audio streams ({analysis.available_formats.length})
            </span>
          </button>

          {showFormats && (
            <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {analysis.available_formats.map((fmt) => (
                <div
                  key={`${fmt.format_id}-${fmt.ext}-${fmt.abr_kbps}`}
                  className="flex items-center justify-between rounded-md border border-[#1f1f1f] bg-[#080808] px-2.5 py-1.5 font-mono text-[11px]"
                >
                  <span className="text-neutral-200">
                    {fmt.ext.toUpperCase()} · {fmt.acodec || "audio"}
                  </span>
                  <span className="text-neutral-400">
                    {fmt.abr_kbps ? `${fmt.abr_kbps}k` : "—"}
                    {fmt.filesize_bytes ? ` · ${formatBytes(fmt.filesize_bytes)}` : ""}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

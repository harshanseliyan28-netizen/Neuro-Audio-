import { Info } from "lucide-react";
import type { AudioFormat } from "../types";

interface FormatOption {
  id: AudioFormat;
  label: string;
  desc: string;
  qualities: Array<{ value: string; label: string }>;
  defaultQuality: string;
}

export const FORMAT_OPTIONS: FormatOption[] = [
  {
    id: "mp3",
    label: "MP3",
    desc: "Universal compatibility",
    defaultQuality: "320",
    qualities: [
      { value: "320", label: "320 kbps (High)" },
      { value: "256", label: "256 kbps" },
      { value: "192", label: "192 kbps" },
      { value: "128", label: "128 kbps" },
      { value: "96", label: "96 kbps" },
    ],
  },
  {
    id: "m4a",
    label: "M4A (AAC)",
    desc: "Efficient Apple / web audio",
    defaultQuality: "256",
    qualities: [
      { value: "320", label: "320 kbps (High)" },
      { value: "256", label: "256 kbps" },
      { value: "192", label: "192 kbps" },
      { value: "128", label: "128 kbps" },
      { value: "96", label: "96 kbps" },
    ],
  },
  {
    id: "opus",
    label: "OPUS",
    desc: "High efficiency at low bitrates",
    defaultQuality: "192",
    qualities: [
      { value: "320", label: "320 kbps (Max)" },
      { value: "256", label: "256 kbps (High)" },
      { value: "192", label: "192 kbps" },
      { value: "128", label: "128 kbps" },
      { value: "96", label: "96 kbps" },
      { value: "64", label: "64 kbps" },
    ],
  },
  {
    id: "wav",
    label: "WAV",
    desc: "Uncompressed PCM",
    defaultQuality: "24bit",
    qualities: [
      { value: "24bit_96k", label: "24-bit / 96 kHz (Hi-Res)" },
      { value: "24bit", label: "24-bit PCM" },
      { value: "16bit", label: "16-bit PCM" },
    ],
  },
  {
    id: "flac",
    label: "FLAC",
    desc: "Lossless compression",
    defaultQuality: "24bit",
    qualities: [
      { value: "24bit_96k", label: "24-bit / 96 kHz (Hi-Res)" },
      { value: "24bit", label: "24-bit Lossless" },
      { value: "5", label: "16-bit Balanced (Lvl 5)" },
      { value: "8", label: "16-bit Smallest (Lvl 8)" },
      { value: "0", label: "16-bit Fastest (Lvl 0)" },
    ],
  },
];

interface FormatSelectorProps {
  format: AudioFormat;
  quality: string;
  sourceBitrateKbps?: number | null;
  sourceCodec?: string | null;
  onFormatChange: (fmt: AudioFormat, defaultQuality: string) => void;
  onQualityChange: (quality: string) => void;
}

export function FormatSelector({
  format,
  quality,
  sourceBitrateKbps,
  sourceCodec,
  onFormatChange,
  onQualityChange,
}: FormatSelectorProps) {
  const activeFmt = FORMAT_OPTIONS.find((f) => f.id === format) || FORMAT_OPTIONS[0];

  const numericTarget = Number(quality);
  const isHigherBitrateThanSource =
    Number.isFinite(numericTarget) &&
    numericTarget >= 64 &&
    sourceBitrateKbps != null &&
    numericTarget > sourceBitrateKbps + 8;

  const isLossyToLossless =
    (format === "wav" || format === "flac") &&
    sourceCodec != null &&
    !["flac", "pcm_s16le", "pcm_s24le", "alac"].includes(sourceCodec.toLowerCase());

  return (
    <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wider text-neutral-400">
          Output Format & Quality
        </span>
        {sourceBitrateKbps && (
          <span className="font-mono text-[11px] text-neutral-500">
            Source: ~{sourceBitrateKbps} kbps{sourceCodec ? ` (${sourceCodec})` : ""}
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {FORMAT_OPTIONS.map((opt) => {
          const selected = opt.id === format;
          return (
            <button
              key={opt.id}
              type="button"
              onClick={() => onFormatChange(opt.id, opt.defaultQuality)}
              className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
                selected
                  ? "border-white bg-[#161616] text-white"
                  : "border-[#1f1f1f] bg-[#080808] text-neutral-400 hover:border-[#333333] hover:text-neutral-200"
              }`}
            >
              <div className="font-mono text-xs font-semibold">{opt.label}</div>
              <div className="mt-0.5 truncate text-[11px] text-neutral-500">
                {opt.desc}
              </div>
            </button>
          );
        })}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <span className="mr-1 text-xs text-neutral-500">Quality:</span>
        {activeFmt.qualities.map((q) => {
          const selected = q.value === quality;
          return (
            <button
              key={q.value}
              type="button"
              onClick={() => onQualityChange(q.value)}
              className={`rounded-md border px-2.5 py-1 font-mono text-xs transition-colors ${
                selected
                  ? "border-white bg-white text-black font-medium"
                  : "border-[#262626] bg-[#080808] text-neutral-300 hover:border-[#3a3a3a]"
              }`}
            >
              {q.label}
            </button>
          );
        })}
      </div>

      {(isHigherBitrateThanSource || isLossyToLossless) && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-[#262626] bg-[#080808] px-3 py-2 text-xs text-neutral-400">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-neutral-500" />
          <span>
            {isLossyToLossless
              ? "The source stream uses lossy compression. Exporting to WAV or FLAC preserves it without further loss, but does not restore original studio fidelity."
              : `Selected bitrate (${quality} kbps) is higher than the detected source (~${sourceBitrateKbps} kbps). Transcoding to a higher bitrate increases file size without improving original audio quality.`}
          </span>
        </div>
      )}
    </div>
  );
}

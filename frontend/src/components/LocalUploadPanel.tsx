import { useRef, useState } from "react";
import { FileAudio, Loader2, Trash2, UploadCloud } from "lucide-react";
import { formatBytes, formatDuration } from "../lib/formatters";
import type { UploadResponse } from "../types";

interface LocalUploadPanelProps {
  uploaded: UploadResponse | null;
  isUploading: boolean;
  uploadProgress: number;
  uploadError: string | null;
  onFileSelected: (file: File) => void;
  onClearUpload: () => void;
}

export function LocalUploadPanel({
  uploaded,
  isUploading,
  uploadProgress,
  uploadError,
  onFileSelected,
  onClearUpload,
}: LocalUploadPanelProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragActive, setDragActive] = useState(false);

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      onFileSelected(file);
    }
  };

  return (
    <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
      <input
        ref={inputRef}
        type="file"
        accept="video/*,audio/*,.mkv,.flv,.ts,.m4v,.opus"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onFileSelected(file);
          e.target.value = "";
        }}
      />

      {!uploaded ? (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={handleDrop}
          onClick={() => !isUploading && inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if ((e.key === "Enter" || e.key === " ") && !isUploading) {
              inputRef.current?.click();
            }
          }}
          className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed px-6 py-10 text-center transition-colors ${
            dragActive
              ? "border-white bg-[#141414]"
              : "border-[#2a2a2a] bg-[#080808] hover:border-[#404040]"
          }`}
        >
          {isUploading ? (
            <>
              <Loader2 className="mb-3 h-7 w-7 animate-spin text-white" />
              <p className="text-sm font-medium text-white">
                Uploading & probing media streams... {uploadProgress}%
              </p>
              <div className="mt-3 h-1.5 w-64 max-w-full overflow-hidden rounded-full bg-[#1f1f1f]">
                <div
                  className="h-full bg-white transition-all duration-150"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </>
          ) : (
            <>
              <UploadCloud className="mb-3 h-7 w-7 text-neutral-400" />
              <p className="text-sm font-medium text-white">
                Drag and drop a local video or audio file
              </p>
              <p className="mt-1 text-xs text-neutral-500">
                Supports MP4, MKV, MOV, WebM, AVI, M4A, MP3, WAV, FLAC, OPUS
              </p>
            </>
          )}
        </div>
      ) : (
        <div className="flex flex-col justify-between gap-4 rounded-lg border border-[#262626] bg-[#080808] p-4 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-[#262626] bg-[#121212]">
              <FileAudio className="h-5 w-5 text-white" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-white">
                {uploaded.filename}
              </p>
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs text-neutral-400">
                <span>{formatBytes(uploaded.file_size_bytes)}</span>
                <span>{formatDuration(uploaded.duration)}</span>
                {uploaded.audio_codec && (
                  <span className="uppercase">{uploaded.audio_codec}</span>
                )}
                {uploaded.audio_bitrate_kbps && (
                  <span>{uploaded.audio_bitrate_kbps} kbps</span>
                )}
                {uploaded.sample_rate_hz && (
                  <span>{(uploaded.sample_rate_hz / 1000).toFixed(1)} kHz</span>
                )}
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={onClearUpload}
            className="flex items-center gap-1.5 self-start rounded-lg border border-[#262626] bg-[#121212] px-3 py-1.5 text-xs font-medium text-neutral-300 transition-colors hover:border-red-500/40 hover:text-red-400 sm:self-center"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Remove</span>
          </button>
        </div>
      )}

      {uploadError && (
        <p className="mt-3 text-xs text-red-400">{uploadError}</p>
      )}
    </div>
  );
}

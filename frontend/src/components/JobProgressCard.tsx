import {
  AlertCircle,
  CheckCircle2,
  Download,
  Loader2,
  RotateCw,
  Trash2,
  XCircle,
} from "lucide-react";
import { getDownloadUrl } from "../lib/api";
import { formatBytes, formatDuration } from "../lib/formatters";
import type { JobResponse } from "../types";
import { AudioPreviewPlayer } from "./AudioPreviewPlayer";

interface JobProgressCardProps {
  job: JobResponse;
  onCancel: (jobId: string) => void;
  onRetry?: () => void;
  onDismiss: (jobId: string) => void;
}

export function JobProgressCard({
  job,
  onCancel,
  onRetry,
  onDismiss,
}: JobProgressCardProps) {
  const isActive =
    job.status === "queued" ||
    job.status === "analyzing" ||
    job.status === "downloading" ||
    job.status === "converting";

  const isDone = job.status === "completed";
  const isFailed = job.status === "failed";
  const isCancelled = job.status === "cancelled";

  return (
    <div className="animate-fade-slide-up rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {isActive && <Loader2 className="h-4 w-4 animate-spin text-white" />}
            {isDone && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
            {isFailed && <AlertCircle className="h-4 w-4 text-red-400" />}
            {isCancelled && <XCircle className="h-4 w-4 text-neutral-500" />}
            <h3 className="truncate text-sm font-semibold text-white">
              {job.title}
            </h3>
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-neutral-400">
            <span className="uppercase">{job.output_format}</span>
            <span>{job.quality}{["mp3", "mp4", "m4a", "opus"].includes(job.output_format) ? " kbps" : ""}</span>
            {job.platform && <span>{job.platform}</span>}
            {job.duration != null && <span>{formatDuration(job.duration)}</span>}
            {job.file_size_bytes != null && (
              <span className="text-neutral-200">{formatBytes(job.file_size_bytes)}</span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isActive && (
            <button
              type="button"
              onClick={() => onCancel(job.job_id)}
              className="rounded-lg border border-[#2a2a2a] bg-[#141414] px-3 py-1.5 text-xs font-medium text-neutral-300 transition-colors hover:border-red-500/40 hover:text-red-400"
            >
              Cancel
            </button>
          )}
          {isFailed && onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="flex items-center gap-1.5 rounded-lg border border-[#2a2a2a] bg-[#141414] px-3 py-1.5 text-xs font-medium text-neutral-200 transition-colors hover:border-[#444]"
            >
              <RotateCw className="h-3.5 w-3.5" />
              <span>Retry</span>
            </button>
          )}
          {isDone && (
            <a
              href={getDownloadUrl(job.job_id, false)}
              download={job.output_filename || undefined}
              className="flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-1.5 text-xs font-semibold text-black transition-opacity hover:opacity-90"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Download</span>
            </a>
          )}
          {!isActive && (
            <button
              type="button"
              onClick={() => onDismiss(job.job_id)}
              title="Remove job and clean temp files"
              className="rounded-lg border border-[#222222] bg-[#080808] p-1.5 text-neutral-500 transition-colors hover:text-neutral-200"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Progress bar */}
      <div className="mt-4">
        <div className="mb-1.5 flex items-center justify-between text-xs">
          <span className={isFailed ? "text-red-400" : "text-neutral-400"}>
            {isFailed ? job.error || "Extraction failed" : job.stage_message}
          </span>
          <span className="font-mono text-neutral-300">
            {Math.round(job.progress)}%
          </span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#1a1a1a]">
          <div
            className={`h-full transition-all duration-200 ${
              isFailed
                ? "bg-red-500"
                : isCancelled
                  ? "bg-neutral-600"
                  : isDone
                    ? "bg-emerald-400"
                    : "bg-white"
            }`}
            style={{ width: `${Math.max(isActive ? 4 : 0, job.progress)}%` }}
          />
        </div>
      </div>

      {isDone && (
        <div className="mt-4 space-y-3">
          <AudioPreviewPlayer
            src={getDownloadUrl(job.job_id, true)}
            title={job.title}
          />

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#222222] bg-[#080808] px-3.5 py-2.5">
            <div className="min-w-0">
              <p className="truncate font-mono text-xs text-neutral-200">
                {job.output_filename || `neuro-audio.${job.output_format}`}
              </p>
              <p className="mt-0.5 font-mono text-[11px] text-neutral-500">
                {job.output_format.toUpperCase()}
                {job.file_size_bytes != null ? ` · ${formatBytes(job.file_size_bytes)}` : ""}
              </p>
            </div>

            <a
              href={getDownloadUrl(job.job_id, false)}
              download={job.output_filename || undefined}
              className="flex items-center gap-2 rounded-lg bg-white px-4 py-2 text-xs font-semibold text-black transition-opacity hover:opacity-90"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Download {job.output_format.toUpperCase()}</span>
            </a>
          </div>
        </div>
      )}
    </div>
  );
}

import { Download, History, Trash2, X } from "lucide-react";
import { getDownloadUrl } from "../lib/api";
import { formatBytes, formatDuration, formatRelativeTime } from "../lib/formatters";
import type { HistoryItem } from "../types";

interface HistoryDrawerProps {
  open: boolean;
  items: HistoryItem[];
  onClose: () => void;
  onClearHistory: () => void;
  onRemoveItem: (jobId: string) => void;
}

export function HistoryDrawer({
  open,
  items,
  onClose,
  onClearHistory,
  onRemoveItem,
}: HistoryDrawerProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/75">
      <div
        className="flex h-full w-full max-w-md flex-col border-l border-[#1f1f1f] bg-[#080808]"
        role="dialog"
        aria-label="Download History"
      >
        <div className="flex items-center justify-between border-b border-[#1f1f1f] px-5 py-4">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-neutral-300" />
            <h2 className="text-sm font-semibold text-white">Download History</h2>
          </div>

          <div className="flex items-center gap-2">
            {items.length > 0 && (
              <button
                type="button"
                onClick={onClearHistory}
                className="rounded-md border border-[#262626] px-2.5 py-1 text-xs text-neutral-400 transition-colors hover:text-red-400"
              >
                Clear All
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close history"
              className="rounded-md p-1 text-neutral-400 hover:bg-[#161616] hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4">
          {items.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center text-center">
              <History className="mb-3 h-8 w-8 text-neutral-700" />
              <p className="text-sm font-medium text-neutral-300">
                No extractions yet
              </p>
              <p className="mt-1 max-w-xs text-xs text-neutral-500">
                Completed audio extractions will appear here for quick access.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {items.map((item) => {
                const isExpired =
                  item.expires_at != null &&
                  new Date(item.expires_at).getTime() < Date.now();

                return (
                  <div
                    key={item.job_id}
                    className="rounded-lg border border-[#1f1f1f] bg-[#0c0c0c] p-3.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-white">
                          {item.title}
                        </p>
                        <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-[11px] text-neutral-500">
                          <span className="uppercase text-neutral-300">
                            {item.output_format}
                          </span>
                          <span>{item.platform}</span>
                          {item.duration != null && (
                            <span>{formatDuration(item.duration)}</span>
                          )}
                          {item.file_size_bytes != null && (
                            <span>{formatBytes(item.file_size_bytes)}</span>
                          )}
                          <span>{formatRelativeTime(item.created_at)}</span>
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => onRemoveItem(item.job_id)}
                        aria-label="Remove history entry"
                        className="rounded p-1 text-neutral-600 hover:text-neutral-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    <div className="mt-3 flex items-center justify-between">
                      {isExpired ? (
                        <span className="font-mono text-[11px] text-neutral-500">
                          Temporary file expired
                        </span>
                      ) : (
                        <a
                          href={getDownloadUrl(item.job_id, false)}
                          download={item.output_filename || undefined}
                          className="inline-flex items-center gap-1.5 rounded-md border border-[#2a2a2a] bg-[#141414] px-2.5 py-1 text-xs font-medium text-neutral-200 transition-colors hover:border-white hover:text-white"
                        >
                          <Download className="h-3 w-3" />
                          <span>Download</span>
                        </a>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

import { useState } from "react";
import { Layers, Loader2, Play, Trash2 } from "lucide-react";
import { useJobSubscription } from "../hooks/useJobSocket";
import { deleteJobApi, startExtractionApi } from "../lib/api";
import { detectPlatformClient } from "../lib/platform";
import type { AudioFormat, BatchItem, JobResponse } from "../types";
import { JobProgressCard } from "./JobProgressCard";

interface BatchItemRowProps {
  item: BatchItem;
  onJobUpdate: (id: string, job: JobResponse) => void;
  onRetry: (item: BatchItem) => void;
  onRemove: (id: string, jobId?: string) => void;
}

function BatchItemRow({ item, onJobUpdate, onRetry, onRemove }: BatchItemRowProps) {
  useJobSubscription(
    item.job?.job_id ?? null,
    item.job?.status,
    (updated) => onJobUpdate(item.id, updated),
  );

  if (item.job) {
    return (
      <JobProgressCard
        job={item.job}
        onCancel={async (jobId) => {
          await deleteJobApi(jobId).catch(() => {});
          onRemove(item.id);
        }}
        onRetry={() => onRetry(item)}
        onDismiss={(jobId) => {
          deleteJobApi(jobId).catch(() => {});
          onRemove(item.id);
        }}
      />
    );
  }

  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <span className="rounded border border-[#262626] bg-[#141414] px-2 py-0.5 font-mono text-[10px] text-neutral-300">
            {item.platform}
          </span>
          <span className="truncate font-mono text-xs text-neutral-300">
            {item.url}
          </span>
        </div>
        {item.error && (
          <p className="mt-1 text-xs text-red-400">{item.error}</p>
        )}
      </div>

      <button
        type="button"
        onClick={() => onRemove(item.id)}
        className="rounded-lg border border-[#222222] bg-[#080808] p-1.5 text-neutral-500 hover:text-neutral-200"
      >
        <Trash2 className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

interface BatchQueuePanelProps {
  format: AudioFormat;
  quality: string;
  onJobCompleted: (job: JobResponse) => void;
}

export function BatchQueuePanel({
  format,
  quality,
  onJobCompleted,
}: BatchQueuePanelProps) {
  const [rawText, setRawText] = useState("");
  const [items, setItems] = useState<BatchItem[]>([]);
  const [isStarting, setIsStarting] = useState(false);

  const parsedLines = rawText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  const validUrls = parsedLines.filter((u) => detectPlatformClient(u).isValidUrl);

  const handleStartBatch = async () => {
    if (validUrls.length === 0) return;
    setIsStarting(true);

    const newItems: BatchItem[] = validUrls.map((url, idx) => ({
      id: `${Date.now()}-${idx}`,
      url,
      platform: detectPlatformClient(url).label,
    }));

    setItems((prev) => [...newItems, ...prev]);
    setRawText("");

    for (const item of newItems) {
      try {
        const job = await startExtractionApi({
          url: item.url,
          format,
          quality,
        });
        setItems((prev) =>
          prev.map((x) => (x.id === item.id ? { ...x, job } : x)),
        );
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to queue URL";
        setItems((prev) =>
          prev.map((x) => (x.id === item.id ? { ...x, error: msg } : x)),
        );
      }
    }

    setIsStarting(false);
  };

  const handleJobUpdate = (id: string, updated: JobResponse) => {
    setItems((prev) =>
      prev.map((x) => (x.id === id ? { ...x, job: updated } : x)),
    );
    if (updated.status === "completed") {
      onJobCompleted(updated);
    }
  };

  const handleRetry = async (item: BatchItem) => {
    try {
      const job = await startExtractionApi({
        url: item.url,
        format,
        quality,
      });
      setItems((prev) =>
        prev.map((x) => (x.id === item.id ? { ...x, job, error: undefined } : x)),
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Retry failed";
      setItems((prev) =>
        prev.map((x) => (x.id === item.id ? { ...x, error: msg } : x)),
      );
    }
  };

  const handleRemove = (id: string) => {
    setItems((prev) => prev.filter((x) => x.id !== id));
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-neutral-400" />
            <span className="text-xs font-medium text-neutral-300">
              Batch URL Queue (one URL per line)
            </span>
          </div>
          <span className="font-mono text-[11px] text-neutral-500">
            {validUrls.length} valid URL{validUrls.length === 1 ? "" : "s"}
          </span>
        </div>

        <textarea
          rows={4}
          value={rawText}
          onChange={(e) => setRawText(e.target.value)}
          placeholder={"https://www.youtube.com/watch?v=...\nhttps://vimeo.com/...\nhttps://cdn.example.com/clip.mp4"}
          className="w-full rounded-lg border border-[#262626] bg-[#050505] p-3 font-mono text-xs text-white placeholder-neutral-600 outline-none focus:border-neutral-400"
        />

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-neutral-500">
            All queued items will extract as{" "}
            <span className="font-mono text-neutral-300">
              {format.toUpperCase()} ({quality})
            </span>
            .
          </p>
          <button
            type="button"
            onClick={handleStartBatch}
            disabled={validUrls.length === 0 || isStarting}
            className="flex items-center gap-2 rounded-lg bg-white px-4 py-2 text-xs font-semibold text-black transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {isStarting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5 fill-current" />
            )}
            <span>Start Batch ({validUrls.length})</span>
          </button>
        </div>
      </div>

      {items.length > 0 && (
        <div className="space-y-3">
          {items.map((item) => (
            <BatchItemRow
              key={item.id}
              item={item}
              onJobUpdate={handleJobUpdate}
              onRetry={handleRetry}
              onRemove={handleRemove}
            />
          ))}
        </div>
      )}
    </div>
  );
}

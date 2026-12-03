import { useCallback, useEffect, useState } from "react";
import { AlertCircle, ArrowRight, Loader2, ShieldCheck, UploadCloud } from "lucide-react";
import { BatchQueuePanel } from "./components/BatchQueuePanel";
import { FormatSelector } from "./components/FormatSelector";
import { Header, type WorkspaceMode } from "./components/Header";
import { HistoryDrawer } from "./components/HistoryDrawer";
import { JobProgressCard } from "./components/JobProgressCard";
import { LocalUploadPanel } from "./components/LocalUploadPanel";
import { MediaPreviewCard } from "./components/MediaPreviewCard";
import { TrimControls } from "./components/TrimControls";
import { UrlInputPanel } from "./components/UrlInputPanel";
import { useJobSubscription } from "./hooks/useJobSocket";
import {
  analyzeUrlApi,
  deleteJobApi,
  startExtractionApi,
  uploadLocalFileApi,
} from "./lib/api";
import { parseTimestampInput } from "./lib/formatters";
import type {
  AnalyzeResponse,
  AudioFormat,
  HistoryItem,
  JobResponse,
  UploadResponse,
} from "./types";

const HISTORY_KEY = "neuro_audio_history_v1";

function loadHistory(): HistoryItem[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function App() {
  const [mode, setMode] = useState<WorkspaceMode>("url");

  // Single URL state
  const [url, setUrl] = useState("");
  const [clipboardError, setClipboardError] = useState<string | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null);

  // Local upload state
  const [uploaded, setUploaded] = useState<UploadResponse | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Format & Trim state
  const [format, setFormat] = useState<AudioFormat>("mp3");
  const [quality, setQuality] = useState("192");
  const [trimEnabled, setTrimEnabled] = useState(false);
  const [trimStart, setTrimStart] = useState("");
  const [trimEnd, setTrimEnd] = useState("");

  // Active single job
  const [isStartingExtract, setIsStartingExtract] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<JobResponse | null>(null);

  // History
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>(loadHistory);

  useEffect(() => {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 50)));
    } catch {
      // ignore storage quota errors
    }
  }, [history]);

  const recordCompletedJob = useCallback((job: JobResponse) => {
    if (job.status !== "completed") return;
    setHistory((prev) => {
      if (prev.some((h) => h.job_id === job.job_id)) return prev;
      const entry: HistoryItem = {
        job_id: job.job_id,
        title: job.title,
        platform: job.platform || "Audio",
        output_format: job.output_format,
        quality: job.quality,
        file_size_bytes: job.file_size_bytes,
        duration: job.duration,
        output_filename: job.output_filename,
        download_url: job.download_url,
        created_at: job.created_at,
        expires_at: job.expires_at,
      };
      return [entry, ...prev].slice(0, 50);
    });
  }, []);

  useJobSubscription(
    activeJob?.job_id ?? null,
    activeJob?.status,
    (updated) => {
      setActiveJob(updated);
      if (updated.status === "completed") {
        recordCompletedJob(updated);
      }
    },
  );

  const handlePasteClick = async () => {
    setClipboardError(null);
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        setUrl(text.trim());
        setAnalysis(null);
        setAnalyzeError(null);
      } else {
        setClipboardError("Clipboard is empty.");
      }
    } catch {
      setClipboardError("Clipboard access denied. Paste manually with Ctrl+V / Cmd+V.");
    }
  };

  const handleAnalyze = async () => {
    setAnalyzeError(null);
    setExtractError(null);
    setIsAnalyzing(true);
    try {
      const data = await analyzeUrlApi(url.trim());
      setAnalysis(data);
    } catch (err) {
      setAnalysis(null);
      setAnalyzeError(err instanceof Error ? err.message : "Failed to analyze URL.");
    } finally {
      setIsAnalyzing(false);
    }
  };

  const buildTrimBounds = (): { start?: number; end?: number } | null => {
    if (!trimEnabled) return {};
    const s = trimStart.trim() ? parseTimestampInput(trimStart) : undefined;
    const e = trimEnd.trim() ? parseTimestampInput(trimEnd) : undefined;
    if (trimStart.trim() && s === null) {
      setExtractError("Invalid trim start timestamp.");
      return null;
    }
    if (trimEnd.trim() && e === null) {
      setExtractError("Invalid trim end timestamp.");
      return null;
    }
    if (s !== undefined && e !== undefined && e <= s) {
      setExtractError("Trim end timestamp must be greater than start timestamp.");
      return null;
    }
    return { start: s ?? undefined, end: e ?? undefined };
  };

  const handleExtractUrl = async () => {
    setExtractError(null);
    const bounds = buildTrimBounds();
    if (!bounds) return;

    setIsStartingExtract(true);
    try {
      const job = await startExtractionApi({
        url: url.trim(),
        format,
        quality,
        trim_start: bounds.start,
        trim_end: bounds.end,
        title_hint: analysis?.title,
        thumbnail_hint: analysis?.thumbnail ?? undefined,
      });
      setActiveJob(job);
    } catch (err) {
      setExtractError(err instanceof Error ? err.message : "Failed to start extraction.");
    } finally {
      setIsStartingExtract(false);
    }
  };

  const handleFileSelected = async (file: File) => {
    setMode("local");
    setUploadError(null);
    setExtractError(null);
    setIsUploading(true);
    setUploadProgress(0);
    try {
      const res = await uploadLocalFileApi(file, setUploadProgress);
      setUploaded(res);
    } catch (err) {
      setUploaded(null);
      setUploadError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleExtractLocal = async () => {
    if (!uploaded) return;
    setExtractError(null);
    const bounds = buildTrimBounds();
    if (!bounds) return;

    setIsStartingExtract(true);
    try {
      const job = await startExtractionApi({
        upload_id: uploaded.upload_id,
        format,
        quality,
        trim_start: bounds.start,
        trim_end: bounds.end,
        title_hint: uploaded.title,
      });
      setActiveJob(job);
    } catch (err) {
      setExtractError(err instanceof Error ? err.message : "Failed to start extraction.");
    } finally {
      setIsStartingExtract(false);
    }
  };

  const handleCancelOrDismissJob = async (jobId: string) => {
    await deleteJobApi(jobId).catch(() => {});
    setActiveJob(null);
  };

  const sourceBitrate =
    mode === "local"
      ? uploaded?.audio_bitrate_kbps
      : analysis?.source_audio_bitrate_kbps;
  const sourceCodec =
    mode === "local" ? uploaded?.audio_codec : analysis?.source_audio_codec;
  const maxDuration =
    mode === "local" ? uploaded?.duration : analysis?.duration;

  return (
    <div className="flex min-h-screen flex-col bg-[#050505] text-[#f5f5f5]">
      <Header
        mode={mode}
        onModeChange={(next) => {
          setMode(next);
          setExtractError(null);
        }}
        historyCount={history.length}
        onOpenHistory={() => setHistoryOpen(true)}
      />

      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-10 sm:px-6 sm:py-14">
        {/* Hero */}
        <section className="mb-8 text-center sm:mb-10">
          <h1 className="text-3xl font-semibold tracking-tight text-white sm:text-4xl">
            Extract audio. Keep what matters.
          </h1>
          <p className="mx-auto mt-2.5 max-w-xl text-sm text-neutral-400">
            High-precision audio extraction from public video URLs and local media files.
            Zero bloat, real-time progress, automatic temporary cleanup.
          </p>
        </section>

        {/* Workspace */}
        <div className="space-y-4">
          {mode === "url" && (
            <>
              <UrlInputPanel
                url={url}
                onUrlChange={(val) => {
                  setUrl(val);
                  if (analysis && analysis.url !== val) {
                    setAnalysis(null);
                  }
                  setAnalyzeError(null);
                  setExtractError(null);
                }}
                onAnalyze={handleAnalyze}
                onExtract={handleExtractUrl}
                isAnalyzing={isAnalyzing}
                isExtracting={isStartingExtract}
                clipboardError={clipboardError}
                onPasteClick={handlePasteClick}
              />

              {/* Quick drag-and-drop local upload strip on main screen */}
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  const file = e.dataTransfer.files?.[0];
                  if (file) handleFileSelected(file);
                }}
                onClick={() => setMode("local")}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") setMode("local");
                }}
                className="flex cursor-pointer items-center justify-between rounded-xl border border-dashed border-[#1f1f1f] bg-[#080808] px-4 py-3 text-xs text-neutral-400 transition-colors hover:border-[#333333] hover:text-neutral-200"
              >
                <span className="flex items-center gap-2">
                  <UploadCloud className="h-4 w-4 text-neutral-500" />
                  <span>
                    Have a local video file? Drop it here or click to upload.
                  </span>
                </span>
                <span className="font-mono text-[11px] text-neutral-500">
                  MP4 · MKV · MOV · WebM
                </span>
              </div>

              {analyzeError && (
                <div className="flex items-start gap-2.5 rounded-xl border border-red-500/30 bg-red-500/5 p-3.5 text-xs text-red-300">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
                  <span>{analyzeError}</span>
                </div>
              )}

              {analysis && <MediaPreviewCard analysis={analysis} />}
            </>
          )}

          {mode === "local" && (
            <LocalUploadPanel
              uploaded={uploaded}
              isUploading={isUploading}
              uploadProgress={uploadProgress}
              uploadError={uploadError}
              onFileSelected={handleFileSelected}
              onClearUpload={() => setUploaded(null)}
            />
          )}

          {mode !== "batch" && (
            <>
              <FormatSelector
                format={format}
                quality={quality}
                sourceBitrateKbps={sourceBitrate}
                sourceCodec={sourceCodec}
                onFormatChange={(fmt, defQ) => {
                  setFormat(fmt);
                  setQuality(defQ);
                }}
                onQualityChange={setQuality}
              />

              <TrimControls
                enabled={trimEnabled}
                onToggle={setTrimEnabled}
                startInput={trimStart}
                endInput={trimEnd}
                onStartChange={setTrimStart}
                onEndChange={setTrimEnd}
                maxDuration={maxDuration}
              />

              {mode === "local" && uploaded && (
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleExtractLocal}
                    disabled={isStartingExtract}
                    className="flex h-11 items-center gap-2 rounded-lg bg-white px-6 text-sm font-semibold text-black transition-opacity hover:opacity-90 disabled:opacity-40"
                  >
                    {isStartingExtract ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <ArrowRight className="h-4 w-4" />
                    )}
                    <span>Extract Audio from File</span>
                  </button>
                </div>
              )}
            </>
          )}

          {mode === "batch" && (
            <>
              <FormatSelector
                format={format}
                quality={quality}
                onFormatChange={(fmt, defQ) => {
                  setFormat(fmt);
                  setQuality(defQ);
                }}
                onQualityChange={setQuality}
              />
              <BatchQueuePanel
                format={format}
                quality={quality}
                onJobCompleted={recordCompletedJob}
              />
            </>
          )}

          {extractError && (
            <div className="flex items-start gap-2.5 rounded-xl border border-red-500/30 bg-red-500/5 p-3.5 text-xs text-red-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
              <span>{extractError}</span>
            </div>
          )}

          {mode !== "batch" && activeJob && (
            <JobProgressCard
              job={activeJob}
              onCancel={handleCancelOrDismissJob}
              onRetry={mode === "local" ? handleExtractLocal : handleExtractUrl}
              onDismiss={handleCancelOrDismissJob}
            />
          )}
        </div>
      </main>

      <footer className="border-t border-[#141414] py-5">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-2 px-4 text-xs text-neutral-500 sm:px-6">
          <span className="flex items-center gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5 text-neutral-500" />
            <span>
              Only process content you are authorized to access. Temporary files auto-expire.
            </span>
          </span>
          <span className="font-mono text-[11px] text-neutral-600">
            Neuro Audio · MP3 / WAV / M4A / FLAC / OPUS
          </span>
        </div>
      </footer>

      <HistoryDrawer
        open={historyOpen}
        items={history}
        onClose={() => setHistoryOpen(false)}
        onClearHistory={() => setHistory([])}
        onRemoveItem={(jobId) =>
          setHistory((prev) => prev.filter((item) => item.job_id !== jobId))
        }
      />
    </div>
  );
}

export default App;

export type AudioFormat = "mp3" | "mp4" | "wav" | "m4a" | "flac" | "opus";

export type JobStatus =
  | "queued"
  | "analyzing"
  | "downloading"
  | "converting"
  | "completed"
  | "failed"
  | "cancelled";

export type SourceType = "platform" | "direct" | "local";

export type ExecutionTarget = "auto" | "cloud" | "local_agent";

export interface SourceAudioFormatInfo {
  format_id: string;
  ext: string;
  acodec?: string | null;
  abr_kbps?: number | null;
  asr_hz?: number | null;
  filesize_bytes?: number | null;
  format_note?: string | null;
}

export interface AnalyzeResponse {
  url: string;
  platform: string;
  source_type: SourceType;
  title: string;
  thumbnail?: string | null;
  duration?: number | null;
  uploader?: string | null;
  source_audio_codec?: string | null;
  source_audio_bitrate_kbps?: number | null;
  source_sample_rate_hz?: number | null;
  estimated_size_bytes?: number | null;
  available_formats: SourceAudioFormatInfo[];
  is_live: boolean;
  warnings: string[];
}

export interface UploadResponse {
  upload_id: string;
  filename: string;
  file_size_bytes: number;
  duration?: number | null;
  title: string;
  audio_codec?: string | null;
  audio_bitrate_kbps?: number | null;
  sample_rate_hz?: number | null;
  channels?: number | null;
  has_audio: boolean;
}

export interface ExtractPayload {
  url?: string;
  upload_id?: string;
  format: AudioFormat;
  quality: string;
  trim_start?: number;
  trim_end?: number;
  title_hint?: string;
  thumbnail_hint?: string;
  execution_target?: ExecutionTarget;
  device_id?: string;
}

export interface JobResponse {
  job_id: string;
  status: JobStatus;
  progress: number;
  stage_message: string;
  source_type: SourceType;
  execution_target?: ExecutionTarget;
  device_id?: string | null;
  platform?: string | null;
  title: string;
  thumbnail?: string | null;
  duration?: number | null;
  output_format: AudioFormat;
  quality: string;
  trim_start?: number | null;
  trim_end?: number | null;
  file_size_bytes?: number | null;
  output_filename?: string | null;
  download_url?: string | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
  expires_at?: string | null;
}

export interface HistoryItem {
  job_id: string;
  title: string;
  platform: string;
  output_format: AudioFormat;
  quality: string;
  file_size_bytes?: number | null;
  duration?: number | null;
  output_filename?: string | null;
  download_url?: string | null;
  created_at: string;
  expires_at?: string | null;
}

export interface BatchItem {
  id: string;
  url: string;
  platform: string;
  job?: JobResponse;
  error?: string;
}

export interface PairingCodeResponse {
  code: string;
  expires_at: string;
  ttl_seconds: number;
}

export interface DeviceInfoResponse {
  device_id: string;
  name: string;
  os_info?: string | null;
  agent_version?: string | null;
  online: boolean;
  last_seen_at?: string | null;
  created_at: string;
  revoked_at?: string | null;
}

import type {
  AnalyzeResponse,
  DeviceInfoResponse,
  ExtractPayload,
  JobResponse,
  PairingCodeResponse,
  UploadResponse,
} from "../types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export function wsUrl(path: string): string {
  if (API_BASE) {
    const url = new URL(API_BASE);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return `${url.origin}${path}`;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        detail = data.detail[0].msg;
      }
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export async function analyzeUrlApi(url: string): Promise<AnalyzeResponse> {
  const res = await fetch(apiUrl("/api/analyze"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  return handleJson<AnalyzeResponse>(res);
}

export async function uploadLocalFileApi(
  file: File,
  onProgress?: (pct: number) => void,
): Promise<UploadResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl("/api/upload"));

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && onProgress) {
        onProgress(Math.round((ev.loaded / ev.total) * 100));
      }
    };

    xhr.onload = () => {
      try {
        const parsed = JSON.parse(xhr.responseText || "{}");
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(parsed as UploadResponse);
        } else {
          reject(new Error(parsed.detail || `Upload failed (${xhr.status})`));
        }
      } catch {
        reject(new Error(`Upload failed (${xhr.status})`));
      }
    };

    xhr.onerror = () => reject(new Error("Network error during file upload."));

    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

export async function startExtractionApi(
  payload: ExtractPayload,
  token?: string | null,
): Promise<JobResponse> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(apiUrl("/api/extract"), {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  return handleJson<JobResponse>(res);
}

export async function createPairingCodeApi(token: string): Promise<PairingCodeResponse> {
  const res = await fetch(apiUrl("/api/devices/pair/code"), {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  return handleJson<PairingCodeResponse>(res);
}

export async function listDevicesApi(token: string): Promise<DeviceInfoResponse[]> {
  const res = await fetch(apiUrl("/api/devices"), {
    headers: { Authorization: `Bearer ${token}` },
  });
  return handleJson<DeviceInfoResponse[]>(res);
}

export async function revokeDeviceApi(deviceId: string, token: string): Promise<void> {
  const res = await fetch(apiUrl(`/api/devices/${deviceId}`), {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    await handleJson(res);
  }
}

export async function getJobStatusApi(jobId: string): Promise<JobResponse> {
  const res = await fetch(apiUrl(`/api/jobs/${jobId}`));
  return handleJson<JobResponse>(res);
}

export async function deleteJobApi(jobId: string): Promise<void> {
  const res = await fetch(apiUrl(`/api/jobs/${jobId}`), {
    method: "DELETE",
  });
  if (!res.ok && res.status !== 404) {
    await handleJson(res);
  }
}

export function getDownloadUrl(jobId: string, inline = false): string {
  return apiUrl(`/api/jobs/${jobId}/download${inline ? "?inline=true" : ""}`);
}

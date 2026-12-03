import { useEffect, useRef } from "react";
import { getJobStatusApi, wsUrl } from "../lib/api";
import type { JobResponse } from "../types";

const TERMINAL_STATES = new Set(["completed", "failed", "cancelled"]);

export function useJobSubscription(
  jobId: string | null,
  status: string | undefined,
  onUpdate: (job: JobResponse) => void,
) {
  const onUpdateRef = useRef(onUpdate);
  onUpdateRef.current = onUpdate;

  useEffect(() => {
    if (!jobId || (status && TERMINAL_STATES.has(status))) {
      return;
    }

    let closed = false;
    let ws: WebSocket | null = null;
    let pollTimer: number | null = null;

    const startPolling = () => {
      if (pollTimer !== null || closed) return;
      pollTimer = window.setInterval(async () => {
        if (closed) return;
        try {
          const latest = await getJobStatusApi(jobId);
          if (!closed) {
            onUpdateRef.current(latest);
            if (TERMINAL_STATES.has(latest.status) && pollTimer !== null) {
              clearInterval(pollTimer);
              pollTimer = null;
            }
          }
        } catch {
          // transient poll failure
        }
      }, 1500);
    };

    try {
      ws = new WebSocket(wsUrl(`/ws/jobs/${jobId}`));
      ws.onmessage = (event) => {
        if (closed) return;
        try {
          const data = JSON.parse(event.data) as JobResponse;
          onUpdateRef.current(data);
          if (TERMINAL_STATES.has(data.status)) {
            ws?.close();
          }
        } catch {
          // ignore malformed frames
        }
      };
      ws.onerror = () => {
        startPolling();
      };
      ws.onclose = () => {
        if (!closed) {
          startPolling();
        }
      };
    } catch {
      startPolling();
    }

    return () => {
      closed = true;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.close();
      } else if (ws && ws.readyState === WebSocket.CONNECTING) {
        ws.close();
      }
      if (pollTimer !== null) {
        clearInterval(pollTimer);
      }
    };
  }, [jobId, status]);
}

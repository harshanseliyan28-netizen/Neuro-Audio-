import { useEffect, useState } from "react";
import { SignInButton, SignUpButton } from "@clerk/clerk-react";
import {
  Check,
  Copy,
  KeyRound,
  Laptop,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import {
  createPairingCodeApi,
  revokeDeviceApi,
} from "../lib/api";
import { formatRelativeTime } from "../lib/formatters";
import type { DeviceInfoResponse, PairingCodeResponse } from "../types";

interface AgentDashboardProps {
  open: boolean;
  clerkEnabled: boolean;
  isSignedIn: boolean;
  getToken: () => Promise<string | null>;
  devices: DeviceInfoResponse[];
  onRefreshDevices: () => Promise<void>;
  onClose: () => void;
}

export function AgentDashboard({
  open,
  clerkEnabled,
  isSignedIn,
  getToken,
  devices,
  onRefreshDevices,
  onClose,
}: AgentDashboardProps) {
  const [pairing, setPairing] = useState<PairingCodeResponse | null>(null);
  const [remainingSec, setRemainingSec] = useState(0);
  const [generating, setGenerating] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!pairing) {
      setRemainingSec(0);
      return;
    }
    const update = () => {
      const diff = Math.max(
        0,
        Math.floor((new Date(pairing.expires_at).getTime() - Date.now()) / 1000),
      );
      setRemainingSec(diff);
      if (diff === 0) {
        setPairing(null);
      }
    };
    update();
    const timer = window.setInterval(update, 1000);
    return () => clearInterval(timer);
  }, [pairing]);

  if (!open) return null;

  const handleGenerateCode = async () => {
    setError(null);
    setGenerating(true);
    try {
      const token = await getToken();
      if (!token) throw new Error("Sign in to generate a pairing code.");
      const res = await createPairingCodeApi(token);
      setPairing(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate pairing code.");
    } finally {
      setGenerating(false);
    }
  };

  const handleRevoke = async (deviceId: string) => {
    setError(null);
    setRevokingId(deviceId);
    try {
      const token = await getToken();
      if (!token) throw new Error("Authentication required.");
      await revokeDeviceApi(deviceId, token);
      await onRefreshDevices();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke device.");
    } finally {
      setRevokingId(null);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshDevices();
    } finally {
      setRefreshing(false);
    }
  };

  const serverOrigin = window.location.origin;
  const pairCommand = pairing
    ? `NeuroAgent.exe pair --server ${serverOrigin} --code ${pairing.code}`
    : "";

  const copyCommand = async () => {
    if (!pairCommand) return;
    try {
      await navigator.clipboard.writeText(pairCommand);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
      <div
        role="dialog"
        aria-label="Windows Local Agent Dashboard"
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-[#1f1f1f] bg-[#080808]"
      >
        <div className="flex items-center justify-between border-b border-[#1f1f1f] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Laptop className="h-4 w-4 text-white" />
            <h2 className="text-sm font-semibold text-white">
              Windows Local Extraction Agent
            </h2>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close agent dashboard"
            className="rounded-md p-1 text-neutral-400 hover:bg-[#161616] hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {!clerkEnabled ? (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-4 text-xs text-amber-200">
              <div className="flex items-start gap-2">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <div>
                  <p className="font-medium">Clerk authentication is not configured yet.</p>
                  <p className="mt-1 text-amber-300/80">
                    Set <code className="font-mono">VITE_CLERK_PUBLISHABLE_KEY</code> on the frontend and{" "}
                    <code className="font-mono">CLERK_ISSUER</code> on the backend to enable account sign-in and Windows device pairing.
                  </p>
                </div>
              </div>
            </div>
          ) : !isSignedIn ? (
            <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-6 text-center">
              <Laptop className="mx-auto mb-3 h-8 w-8 text-neutral-400" />
              <h3 className="text-sm font-semibold text-white">
                Sign in to manage paired Windows devices
              </h3>
              <p className="mx-auto mt-1.5 max-w-md text-xs text-neutral-400">
                Your Windows Local Agent pairs with your Clerk account over an encrypted WSS connection so extractions run on your own PC network.
              </p>
              <div className="mt-4 flex items-center justify-center gap-3">
                <SignInButton mode="modal">
                  <button
                    type="button"
                    className="rounded-lg bg-white px-4 py-2 text-xs font-semibold text-black hover:opacity-90"
                  >
                    Sign In
                  </button>
                </SignInButton>
                <SignUpButton mode="modal">
                  <button
                    type="button"
                    className="rounded-lg border border-[#262626] bg-[#121212] px-4 py-2 text-xs font-medium text-white hover:border-[#3a3a3a]"
                  >
                    Create Account
                  </button>
                </SignUpButton>
              </div>
            </div>
          ) : (
            <>
              {/* Pairing Code Generator */}
              <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-300">
                      Pair a New Windows Device
                    </h3>
                    <p className="mt-0.5 text-xs text-neutral-500">
                      One-time code expires in 5 minutes and is invalidated after use.
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={handleGenerateCode}
                    disabled={generating}
                    className="flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-xs font-semibold text-black transition-opacity hover:opacity-90 disabled:opacity-40"
                  >
                    {generating ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <KeyRound className="h-3.5 w-3.5" />
                    )}
                    <span>Generate Pairing Code</span>
                  </button>
                </div>

                {pairing && (
                  <div className="mt-4 rounded-lg border border-[#262626] bg-[#050505] p-3.5">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xl font-bold tracking-widest text-white">
                        {pairing.code}
                      </span>
                      <span className="font-mono text-xs text-amber-300">
                        Expires in {Math.floor(remainingSec / 60)}:
                        {String(remainingSec % 60).padStart(2, "0")}
                      </span>
                    </div>

                    <div className="mt-3 flex items-center justify-between gap-2 rounded border border-[#1f1f1f] bg-[#0b0b0b] px-3 py-2">
                      <code className="truncate font-mono text-[11px] text-neutral-300">
                        {pairCommand}
                      </code>
                      <button
                        type="button"
                        onClick={copyCommand}
                        className="flex shrink-0 items-center gap-1 rounded border border-[#262626] px-2 py-1 text-[11px] text-neutral-300 hover:text-white"
                      >
                        {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                        <span>{copied ? "Copied" : "Copy"}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Paired Devices */}
              <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-300">
                    Paired Devices ({devices.length})
                  </h3>
                  <button
                    type="button"
                    onClick={handleRefresh}
                    className="flex items-center gap-1 rounded border border-[#262626] px-2.5 py-1 text-[11px] text-neutral-300 hover:text-white"
                  >
                    <RefreshCw className={`h-3 w-3 ${refreshing ? "animate-spin" : ""}`} />
                    <span>Refresh</span>
                  </button>
                </div>

                {devices.length === 0 ? (
                  <p className="py-4 text-center text-xs text-neutral-500">
                    No devices paired yet. Generate a pairing code above and run{" "}
                    <code className="font-mono text-neutral-300">NeuroAgent.exe pair</code> on your Windows PC.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {devices.map((dev) => (
                      <div
                        key={dev.device_id}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#1f1f1f] bg-[#080808] p-3"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span
                              className={`h-2 w-2 rounded-full ${
                                dev.online ? "bg-emerald-400" : "bg-neutral-600"
                              }`}
                            />
                            <span className="text-sm font-medium text-white">
                              {dev.name}
                            </span>
                            <span className="font-mono text-[10px] uppercase text-neutral-400">
                              {dev.online ? "Online" : "Offline"}
                            </span>
                          </div>
                          <div className="mt-1 flex flex-wrap gap-x-3 font-mono text-[11px] text-neutral-500">
                            <span>ID: {dev.device_id.slice(0, 10)}...</span>
                            {dev.os_info && <span>{dev.os_info}</span>}
                            {dev.agent_version && <span>v{dev.agent_version}</span>}
                            {dev.last_seen_at && (
                              <span>Last seen {formatRelativeTime(dev.last_seen_at)}</span>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          onClick={() => handleRevoke(dev.device_id)}
                          disabled={revokingId === dev.device_id}
                          className="flex items-center gap-1 rounded-md border border-[#262626] px-2.5 py-1.5 text-xs text-neutral-300 transition-colors hover:border-red-500/40 hover:text-red-400 disabled:opacity-40"
                        >
                          {revokingId === dev.device_id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Trash2 className="h-3.5 w-3.5" />
                          )}
                          <span>Revoke</span>
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Installation Instructions */}
              <div className="rounded-xl border border-[#1f1f1f] bg-[#0c0c0c] p-4">
                <div className="mb-2 flex items-center gap-2">
                  <Terminal className="h-4 w-4 text-neutral-400" />
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-300">
                    Windows Agent Setup
                  </h3>
                </div>
                <ol className="list-inside list-decimal space-y-1.5 text-xs text-neutral-400">
                  <li>
                    Install FFmpeg on Windows (<code className="font-mono text-neutral-300">winget install Gyan.FFmpeg</code>).
                  </li>
                  <li>
                    Build or download <code className="font-mono text-neutral-300">NeuroAgent.exe</code> from <code className="font-mono text-neutral-300">agent/</code> (or run <code className="font-mono text-neutral-300">python -m neuro_agent.cli</code>).
                  </li>
                  <li>
                    Generate a pairing code above and run <code className="font-mono text-neutral-300">NeuroAgent.exe pair --server {serverOrigin} --code XXXX-XXXX</code>.
                  </li>
                  <li>
                    Start the background agent with <code className="font-mono text-neutral-300">NeuroAgent.exe run</code>.
                  </li>
                </ol>
              </div>
            </>
          )}

          {error && <p className="text-xs text-red-400">{error}</p>}
        </div>
      </div>
    </div>
  );
}

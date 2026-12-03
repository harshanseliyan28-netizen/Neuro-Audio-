import { SignInButton, SignedIn, SignedOut, UserButton } from "@clerk/clerk-react";
import { History, Laptop, Layers, Link2, Upload } from "lucide-react";

export type WorkspaceMode = "url" | "batch" | "local";

interface HeaderProps {
  mode: WorkspaceMode;
  onModeChange: (mode: WorkspaceMode) => void;
  historyCount: number;
  onOpenHistory: () => void;
  clerkEnabled: boolean;
  onlineAgentCount: number;
  onOpenAgentDashboard: () => void;
}

export function Header({
  mode,
  onModeChange,
  historyCount,
  onOpenHistory,
  clerkEnabled,
  onlineAgentCount,
  onOpenAgentDashboard,
}: HeaderProps) {
  const tabs: Array<{ id: WorkspaceMode; label: string; icon: typeof Link2 }> = [
    { id: "url", label: "Single URL", icon: Link2 },
    { id: "batch", label: "Batch", icon: Layers },
    { id: "local", label: "Local File", icon: Upload },
  ];

  return (
    <header className="border-b border-[#1f1f1f] bg-[#050505]">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#262626] bg-[#0c0c0c]">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              className="h-5 w-5 text-white"
              aria-hidden="true"
            >
              <path
                d="M4 12h2.5l2-5.5 3 11 3-8.5 2 4.5H20"
                stroke="currentColor"
                strokeWidth="1.75"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
          <div>
            <span className="text-sm font-semibold tracking-tight text-white">
              Neuro Audio
            </span>
            <span className="ml-2 hidden rounded border border-[#262626] bg-[#0c0c0c] px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-neutral-400 sm:inline-block">
              Studio
            </span>
          </div>
        </div>

        <nav
          aria-label="Extraction mode"
          className="flex items-center rounded-lg border border-[#1f1f1f] bg-[#0c0c0c] p-1"
        >
          {tabs.map(({ id, label, icon: Icon }) => {
            const active = mode === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => onModeChange(id)}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "bg-white text-black"
                    : "text-neutral-400 hover:text-white"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpenAgentDashboard}
            className="flex items-center gap-2 rounded-lg border border-[#1f1f1f] bg-[#0c0c0c] px-3 py-1.5 text-xs font-medium text-neutral-300 transition-colors hover:border-[#333333] hover:text-white"
          >
            <span
              className={`h-2 w-2 rounded-full ${
                onlineAgentCount > 0 ? "bg-emerald-400" : "bg-neutral-600"
              }`}
            />
            <Laptop className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">
              {onlineAgentCount > 0 ? `Agent Online (${onlineAgentCount})` : "Local Agent"}
            </span>
          </button>

          <button
            type="button"
            onClick={onOpenHistory}
            className="flex items-center gap-2 rounded-lg border border-[#1f1f1f] bg-[#0c0c0c] px-3 py-1.5 text-xs font-medium text-neutral-300 transition-colors hover:border-[#333333] hover:text-white"
          >
            <History className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">History</span>
            {historyCount > 0 && (
              <span className="rounded bg-[#1f1f1f] px-1.5 py-0.5 font-mono text-[10px] text-neutral-200">
                {historyCount}
              </span>
            )}
          </button>

          {clerkEnabled && (
            <>
              <SignedOut>
                <SignInButton mode="modal">
                  <button
                    type="button"
                    className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-black transition-opacity hover:opacity-90"
                  >
                    Sign In
                  </button>
                </SignInButton>
              </SignedOut>
              <SignedIn>
                <UserButton
                  appearance={{
                    elements: {
                      avatarBox: "h-7 w-7 border border-[#262626]",
                    },
                  }}
                />
              </SignedIn>
            </>
          )}
        </div>
      </div>
    </header>
  );
}

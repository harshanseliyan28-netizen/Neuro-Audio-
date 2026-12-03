const DIRECT_EXTENSIONS = [
  ".mp4",
  ".webm",
  ".mov",
  ".mkv",
  ".avi",
  ".m4v",
  ".mp3",
  ".wav",
  ".m4a",
  ".flac",
  ".ogg",
  ".opus",
  ".aac",
];

export interface DetectedPlatform {
  label: string;
  isDirect: boolean;
  isValidUrl: boolean;
}

export function detectPlatformClient(raw: string): DetectedPlatform {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { label: "Waiting for URL", isDirect: false, isValidUrl: false };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { label: "Invalid URL", isDirect: false, isValidUrl: false };
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { label: "Unsupported protocol", isDirect: false, isValidUrl: false };
  }

  const host = parsed.hostname.toLowerCase();
  const path = parsed.pathname.toLowerCase();

  if (DIRECT_EXTENSIONS.some((ext) => path.endsWith(ext))) {
    return { label: "Direct Media", isDirect: true, isValidUrl: true };
  }

  const rules: Array<[string[], string]> = [
    [["youtube.com", "youtu.be", "music.youtube.com"], "YouTube"],
    [["vimeo.com", "player.vimeo.com"], "Vimeo"],
    [["soundcloud.com", "on.soundcloud.com"], "SoundCloud"],
    [["twitch.tv", "clips.twitch.tv"], "Twitch"],
    [["tiktok.com", "vm.tiktok.com"], "TikTok"],
    [["instagram.com"], "Instagram"],
    [["x.com", "twitter.com"], "X / Twitter"],
    [["reddit.com", "v.redd.it"], "Reddit"],
    [["dailymotion.com", "dai.ly"], "Dailymotion"],
    [["bandcamp.com"], "Bandcamp"],
    [["bilibili.com", "b23.tv"], "Bilibili"],
    [["facebook.com", "fb.watch"], "Facebook"],
    [["loom.com"], "Loom"],
    [["streamable.com"], "Streamable"],
  ];

  for (const [domains, label] of rules) {
    if (domains.some((d) => host === d || host.endsWith(`.${d}`))) {
      return { label, isDirect: false, isValidUrl: true };
    }
  }

  return { label: "Web Video", isDirect: false, isValidUrl: true };
}

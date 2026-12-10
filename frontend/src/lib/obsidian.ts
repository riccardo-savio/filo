export function obsidianUrl(absPath: string): string {
  return `obsidian://open?path=${encodeURIComponent(absPath)}`;
}

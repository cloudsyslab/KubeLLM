/** Check the exact bytes shown to the reviewer against this preview's manifest. */
export async function checkedContent(content: string, expected: string | undefined): Promise<string> {
  if (!expected || !globalThis.crypto?.subtle) throw new Error("Cannot verify this file against the preview hash. Prepare a fresh preview in a secure browser context.");
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(content));
  const hash = Array.from(new Uint8Array(digest), (value) => value.toString(16).padStart(2, "0")).join("");
  if (hash !== expected.toLowerCase()) throw new Error("This content no longer matches the reviewed preview. Prepare a fresh preview.");
  return content;
}

/** Missing or malformed expiration is never treated as an indefinite preview. */
export function previewIsValid(expiresAt: string | undefined, now: number): boolean {
  const expiry = expiresAt ? Date.parse(expiresAt) : NaN;
  return Number.isFinite(expiry) && now < expiry;
}

export function isHomeServerRelease(version: string): boolean {
  return /^v\d+\.\d+\.\d+-hs\.[1-9]\d*$/.test(version);
}

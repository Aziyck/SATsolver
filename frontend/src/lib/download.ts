/** Starts a download of `href` without leaving the page. */
export function download(href: string, filename = "") {
  const link = document.createElement("a");
  link.href = href;
  link.setAttribute("download", filename);
  document.body.appendChild(link);
  link.click();
  link.remove();
}

/** Downloads `data` as a JSON file. */
export function downloadJson(data: unknown, filename: string) {
  downloadBlob(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), filename);
}

/** Downloads `blob` as a file. */
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  download(url, filename);
  // Some browsers fail the download when the URL is revoked in the same task as the click.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

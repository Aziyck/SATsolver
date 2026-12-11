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
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  download(url, filename);
  URL.revokeObjectURL(url);
}

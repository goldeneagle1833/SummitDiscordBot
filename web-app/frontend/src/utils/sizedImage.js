// Web-sized copy of a site image. Avatar art and store photos are stored at
// full size (up to several MB); /img/<width>/... serves a small WEBP copy
// made on the server (web-app/utils/resized_images.py). Any other URL
// (YouTube thumbnails, Discord avatars) comes back unchanged.
export const IMAGE_WIDTHS = [96, 200, 400, 800, 1200]

export function sizedImage(url, width) {
  if (!url || typeof url !== 'string') return url
  const w = IMAGE_WIDTHS.find((n) => n >= width) || IMAGE_WIDTHS[IMAGE_WIDTHS.length - 1]
  const path = url.replace(/^https?:\/\/(www\.)?sorcererssummit\.com/, '')
  let m = path.match(/^\/avatar-images\/([^?#]+)$/)
  if (m) return `/img/${w}/avatar/${m[1]}`
  m = path.match(/^\/card-images\/([^?#]+)$/)
  if (m) return `/img/${w}/cards/${m[1]}`
  m = path.match(/^\/static\/uploads\/([^?#]+)$/)
  if (m) return `/img/${w}/uploads/${m[1]}`
  return url
}

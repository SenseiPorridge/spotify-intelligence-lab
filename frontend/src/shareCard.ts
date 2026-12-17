// Shareable recap image, drawn client-side on a canvas (no server, no paid service).
// Every figure on the card is passed in from the exact backend calculation; nothing is computed here
// except layout and text fitting.
import { SERIES } from "./Chart";

export interface CardData {
  kicker: string;                       // e.g. "MONTH RECAP"
  title: string;                        // e.g. "March 2025"
  stats: [string, string][];            // up to 4 big numbers: [label, value]
  lists: { heading: string; rows: [string, string][] }[]; // up to 3 lists, 5 rows each
  bars?: { label: string; value: number }[]; // optional bar strip (daily or monthly hours)
  barsCaption?: string;
  footnote?: string;
}

const W = 1080, H = 1620, PAD = 72;
const BG = "#0f1115", PANEL = "#1a1d24", TEXT = "#f2f4f8", MUTED = "#9aa3b2";
const FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";

function fit(ctx: CanvasRenderingContext2D, text: string, maxW: number): string {
  if (ctx.measureText(text).width <= maxW) return text;
  let t = text;
  while (t.length > 1 && ctx.measureText(t + "…").width > maxW) t = t.slice(0, -1);
  return t.trimEnd() + "…";
}

export function drawCard(canvas: HTMLCanvasElement, c: CardData): void {
  canvas.width = W; canvas.height = H;
  const ctx = canvas.getContext("2d")!;
  const g = ctx.createLinearGradient(0, 0, W, H);
  g.addColorStop(0, "#14233a"); g.addColorStop(0.55, BG); g.addColorStop(1, "#2a1710");
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  ctx.textBaseline = "alphabetic";

  ctx.fillStyle = SERIES[0]; ctx.font = `700 30px ${FONT}`; ctx.fillText(c.kicker.toUpperCase(), PAD, 110);
  ctx.fillStyle = TEXT;
  let tsz = 84;
  do { ctx.font = `800 ${tsz}px ${FONT}`; tsz -= 4; } while (ctx.measureText(c.title).width > W - 2 * PAD && tsz > 40);
  ctx.fillText(fit(ctx, c.title, W - 2 * PAD), PAD, 205);

  // big numbers
  const n = Math.max(1, c.stats.length), gap = 20, bw = (W - 2 * PAD - gap * (n - 1)) / n;
  c.stats.forEach(([label, value], i) => {
    const x = PAD + i * (bw + gap);
    ctx.fillStyle = PANEL; ctx.beginPath(); ctx.roundRect(x, 250, bw, 150, 20); ctx.fill();
    ctx.fillStyle = TEXT; ctx.font = `800 48px ${FONT}`; ctx.fillText(fit(ctx, value, bw - 32), x + 20, 325);
    ctx.fillStyle = MUTED; ctx.font = `500 24px ${FONT}`; ctx.fillText(fit(ctx, label, bw - 32), x + 20, 370);
  });

  // lists
  let y = 470;
  for (const list of c.lists.slice(0, 3)) {
    ctx.fillStyle = SERIES[1]; ctx.font = `700 26px ${FONT}`; ctx.fillText(list.heading.toUpperCase(), PAD, y);
    y += 20;
    list.rows.slice(0, 5).forEach(([name, detail], i) => {
      y += 42;
      ctx.fillStyle = MUTED; ctx.font = `700 28px ${FONT}`; ctx.fillText(String(i + 1), PAD, y);
      ctx.font = `500 22px ${FONT}`; ctx.textAlign = "right"; ctx.fillStyle = MUTED;
      const dw = ctx.measureText(detail).width;
      ctx.fillText(detail, W - PAD, y); ctx.textAlign = "left";
      ctx.fillStyle = TEXT; ctx.font = `600 30px ${FONT}`;
      ctx.fillText(fit(ctx, name, W - 2 * PAD - 50 - dw - 20), PAD + 50, y);
    });
    y += 40;
  }

  // bar strip
  if (c.bars && c.bars.length) {
    const top = y + 10, bottom = H - 120, max = Math.max(...c.bars.map((b) => b.value), 1e-9);
    const k = c.bars.length, slot = (W - 2 * PAD) / k, bar = Math.min(slot * 0.7, 40);
    c.bars.forEach((b, i) => {
      const h = Math.max(b.value > 0 ? 4 : 0, ((bottom - top) * b.value) / max);
      ctx.fillStyle = SERIES[0]; ctx.beginPath();
      ctx.roundRect(PAD + i * slot + (slot - bar) / 2, bottom - h, bar, h, 4); ctx.fill();
    });
    ctx.fillStyle = MUTED; ctx.font = `500 22px ${FONT}`;
    ctx.fillText(c.barsCaption ?? "", PAD, bottom + 36);
  }
  ctx.fillStyle = MUTED; ctx.font = `500 22px ${FONT}`;
  ctx.fillText(c.footnote ?? "Spotify Intelligence Lab · every number is an exact calculation", PAD, H - 50);
}

export function downloadCard(c: CardData, filename: string): Promise<void> {
  const canvas = document.createElement("canvas");
  drawCard(canvas, c);
  return new Promise((resolve, reject) => canvas.toBlob((blob) => {
    if (!blob) return reject(new Error("Could not make the image"));
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    resolve();
  }, "image/png"));
}

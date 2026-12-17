import { useEffect, useRef, useState } from "react";
import { CardData, downloadCard, drawCard } from "./shareCard";

export function ShareButton({ card, filename }: { card: CardData; filename: string }) {
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => { if (open && ref.current) drawCard(ref.current, card); }, [open, card]);
  return (
    <>
      <button className="ghost" onClick={() => setOpen(true)}>Share image</button>
      {open && (
        <div className="modal" role="dialog" aria-modal="true" aria-label="Share image preview" onClick={() => setOpen(false)}>
          <div className="modal-body" onClick={(e) => e.stopPropagation()}>
            <canvas ref={ref} style={{ width: "100%", maxHeight: "70vh", objectFit: "contain", borderRadius: 12 }} />
            {err && <div className="callout warn" role="alert">{err}</div>}
            <div className="row">
              <button onClick={() => downloadCard(card, filename).catch((e) => setErr(String(e)))}>Download PNG</button>
              <button className="ghost" onClick={() => setOpen(false)}>Close</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

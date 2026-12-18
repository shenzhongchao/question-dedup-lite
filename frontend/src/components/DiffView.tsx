import type { DiffSegment } from "../api/client";

export function DiffView({ segments }: { segments: DiffSegment[] }) {
  if (!segments || segments.length === 0) {
    return <span className="muted">完全一致，无字符差异</span>;
  }
  return (
    <div className="diff-box">
      {segments.map((seg, idx) => {
        if (seg.op === "delete") {
          return (
            <span key={idx} className="diff-del">
              {seg.text}
            </span>
          );
        }
        if (seg.op === "insert") {
          return (
            <span key={idx} className="diff-ins">
              {seg.text}
            </span>
          );
        }
        return <span key={idx}>{seg.text}</span>;
      })}
    </div>
  );
}

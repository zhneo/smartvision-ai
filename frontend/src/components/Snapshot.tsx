import { useState } from "react";

type Box = { x1: number; y1: number; x2: number; y2: number } | null | undefined;

/** Миниатюра снимка, обрезанная так, чтобы выделенный покупатель был в центре. */
export function SnapshotThumb({ src, bbox, className = "" }: { src: string; bbox?: Box; className?: string }) {
  const [position, setPosition] = useState("50% 50%");
  return (
    <img
      src={src}
      alt=""
      loading="lazy"
      className={`object-cover ${className}`}
      style={{ objectPosition: position }}
      onLoad={(e) => {
        const img = e.currentTarget;
        if (!bbox || !img.naturalWidth) return;
        const cx = ((bbox.x1 + bbox.x2) / 2 / img.naturalWidth) * 100;
        const cy = ((bbox.y1 + bbox.y2) / 2 / img.naturalHeight) * 100;
        setPosition(`${Math.min(100, Math.max(0, cx)).toFixed(1)}% ${Math.min(100, Math.max(0, cy)).toFixed(1)}%`);
      }}
    />
  );
}

// A side's colours: the British Red Ensign (the 1801 Union in the canton) or the French tricolour

import { useId } from "react";
import type { Nationality } from "../types/game";

interface FlagProps {
  nationality: Nationality;
  // Height in px; the width follows the flag's proportions
  height?: number;
}

const FLAG_NAMES: Record<Nationality, string> = {
  british: "British ensign",
  french: "French tricolour",
};

const RED = "#c8102e";
const BLUE = "#012169";

// The Union of 1801 on a 60 x 30 field: St Andrew's and St Patrick's saltires (the red
// one counterchanged) under St George's cross
function Union({ clipId }: { clipId: string }) {
  const diagonals = "M0,0 L60,30 M60,0 L0,30";
  const cross = "M30,0 V30 M0,15 H60";
  return (
    <g>
      <clipPath id={clipId}>
        <path d="M30,15 H60 V30 Z M30,15 V30 H0 Z M30,15 H0 V0 Z M30,15 V0 H60 Z" />
      </clipPath>
      <rect width="60" height="30" fill={BLUE} />
      <path d={diagonals} stroke="#fff" strokeWidth="6" />
      <path d={diagonals} stroke={RED} strokeWidth="2" clipPath={`url(#${clipId})`} />
      <path d={cross} stroke="#fff" strokeWidth="10" />
      <path d={cross} stroke={RED} strokeWidth="6" />
    </g>
  );
}

export function Flag({ nationality, height = 16 }: FlagProps) {
  const clipId = `union-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const ensign = nationality === "british";
  const viewWidth = ensign ? 120 : 90;
  return (
    <svg
      role="img"
      aria-label={FLAG_NAMES[nationality]}
      width={(height * viewWidth) / 60}
      height={height}
      viewBox={`0 0 ${viewWidth} 60`}
      style={{ display: "inline-block", verticalAlign: "middle", flexShrink: 0 }}
    >
      {ensign ? (
        <>
          <rect width="120" height="60" fill={RED} />
          <svg width="60" height="30" viewBox="0 0 60 30" overflow="hidden">
            <Union clipId={clipId} />
          </svg>
        </>
      ) : (
        <>
          <rect width="30" height="60" fill="#002395" />
          <rect x="30" width="30" height="60" fill="#fff" />
          <rect x="60" width="30" height="60" fill="#ed2939" />
        </>
      )}
      <rect
        width={viewWidth}
        height="60"
        fill="none"
        stroke="rgba(0, 0, 0, 0.35)"
        strokeWidth="2"
      />
    </svg>
  );
}

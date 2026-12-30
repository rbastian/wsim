// WindRose SVG component: an arrow that shows which way the wind blows, and the selected ship's heading

import type { Facing, WindDirection } from '../types/game';
import { FACINGS, FACING_SCREEN_ANGLES } from '../types/facing';
import type { Attitude } from '../utils/windMovement';

export interface WindRoseHeading {
  name: string;
  facing: Facing;
  sideColor: string;
  attitude: Attitude;
}

interface WindRoseProps {
  direction: WindDirection;
  size?: number;
  heading?: WindRoseHeading;
}

const NEEDLE_LENGTH = 26;

// Compass angle (N = 0, clockwise) of a hex direction: its screen angle turned so N points up
function compassAngle(direction: WindDirection): number {
  return FACING_SCREEN_ANGLES[direction] + 90;
}

// The direction 180 degrees from this one
function opposite(direction: WindDirection): WindDirection {
  return FACINGS[(FACINGS.indexOf(direction) + 3) % 6];
}

export function WindRose({ direction, size = 60, heading }: WindRoseProps) {
  const downwind = opposite(direction);
  const arrowAngle = compassAngle(downwind);
  const needleAngle = heading ? compassAngle(heading.facing) : 0;
  const needleRadians = (needleAngle * Math.PI) / 180;
  const needleTip = {
    x: 50 + NEEDLE_LENGTH * Math.sin(needleRadians),
    y: 50 - NEEDLE_LENGTH * Math.cos(needleRadians),
  };
  const label =
    `Wind from ${direction}, blowing toward ${downwind}` +
    (heading ? `, ${heading.name} heading ${heading.facing}, attitude ${heading.attitude}` : '');

  return (
    <div style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
      <div className="wind-rose-container" style={{ width: size, height: size, flexShrink: 0 }}>
      <svg
        width="100%"
        height="100%"
        viewBox="0 0 100 100"
        role="img"
        aria-label={label}
        style={{
          display: 'block',
          filter: 'drop-shadow(0 2px 4px rgba(0, 0, 0, 0.2))',
        }}
      >
      <title>{label}</title>
      {/* Outer circle */}
      <circle
        cx="50"
        cy="50"
        r="45"
        fill="none"
        stroke="#8b7355"
        strokeWidth="2"
      />

      {/* Inner decorative circle */}
      <circle
        cx="50"
        cy="50"
        r="35"
        fill="none"
        stroke="#d4c5a9"
        strokeWidth="1"
        opacity="0.5"
      />

      {/* Six hex directions background */}
      {FACINGS.map((d) => (
        <line
          key={`direction-${d}`}
          x1="50"
          y1="50"
          x2="50"
          y2="10"
          stroke="#8b7355"
          strokeWidth="2"
          opacity="0.3"
          transform={`rotate(${compassAngle(d)} 50 50)`}
        />
      ))}

      {/* Wind arrow, drawn head up and turned so the head points downwind and the tail upwind */}
      <g data-testid="wind-arrow" transform={`rotate(${arrowAngle} 50 50)`}>
        {/* Tail feathers on the upwind rim */}
        <path
          d="M 43 95 L 50 88 L 57 95"
          fill="none"
          stroke="#1a4d5c"
          strokeWidth="3"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {/* Shaft */}
        <line
          x1="50"
          y1="89"
          x2="50"
          y2="18"
          stroke="#1a4d5c"
          strokeWidth="6"
          strokeLinecap="round"
        />

        {/* Arrowhead on the downwind rim */}
        <path
          d="M 50 4 L 40 24 L 50 19 L 60 24 Z"
          fill="#1a4d5c"
          stroke="none"
        />
      </g>

      {/* Selected ship's heading needle, with its attitude letter at the tip */}
      {heading && (
        <>
          <g data-testid="heading-needle" transform={`rotate(${needleAngle} 50 50)`}>
            <line
              x1="50"
              y1="50"
              x2="50"
              y2={50 - NEEDLE_LENGTH}
              stroke={heading.sideColor}
              strokeWidth="4"
              strokeLinecap="round"
            />
          </g>
          <circle cx={needleTip.x} cy={needleTip.y} r="9" fill="#f2ebdc" stroke={heading.sideColor} strokeWidth="2" />
          <text
            data-testid="heading-attitude"
            x={needleTip.x}
            y={needleTip.y}
            textAnchor="middle"
            dominantBaseline="central"
            fill="#2c1810"
            fontSize="12"
            fontWeight="700"
            fontFamily="'Cinzel', serif"
          >
            {heading.attitude}
          </text>
        </>
      )}

      {/* Center dot */}
      <circle
        cx="50"
        cy="50"
        r="4"
        fill="#1a4d5c"
      />
    </svg>
    </div>
    {/* The svg's label already reads all of this to a screen reader */}
    <div
      className="wind-rose-caption"
      aria-hidden="true"
      style={{
        fontSize: '12px',
        fontWeight: 600,
        color: '#2c1810',
        fontFamily: "'Cinzel', serif",
        letterSpacing: '0.5px',
        lineHeight: 1.4,
        whiteSpace: 'nowrap',
      }}
    >
      <div>
        Wind from <strong>{direction}</strong>
      </div>
      {heading && (
        <div className="wind-rose-caption-ship">
          {heading.name}: attitude {heading.attitude}
        </div>
      )}
    </div>
  </div>
  );
}

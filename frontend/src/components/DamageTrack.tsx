// Damage track drawn like the paper ship log: one box per starting point,
// with an X in each box for a point lost.

interface DamageTrackProps {
  label: string;
  current: number;
  max: number;
}

export function DamageTrack({ label, current, max }: DamageTrackProps) {
  const shown = Math.min(Math.max(current, 0), max);

  return (
    <div>
      <div className="damage-track-label">
        <span>{label}</span>
        <span>
          {current} of {max}
        </span>
      </div>
      <div
        className="damage-track"
        role="progressbar"
        aria-label={`${label} ${current} of ${max}`}
        aria-valuenow={current}
        aria-valuemin={0}
        aria-valuemax={max}
      >
        {max === 0 ? (
          <span className="damage-track-none">None</span>
        ) : (
          <div className="damage-track-boxes" aria-hidden="true">
            {Array.from({ length: max }, (_, i) => {
              const lost = i >= shown;
              return (
                <span key={i} className={lost ? "damage-box damage-box--lost" : "damage-box"}>
                  {lost && (
                    <svg viewBox="0 0 20 20" width="100%" height="100%" focusable="false">
                      <path d="M4 4 L16 16 M16 4 L4 16" />
                    </svg>
                  )}
                </span>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

// Legend for the range bands of the firing arc: the six Hit Determination Table
// range columns, and the hatch that marks rigging only
import { ARC_RGB, HULL_MAX_RANGE, RANGE_BANDS } from "../utils/rangeBands";

const swatchStyle = {
  display: "inline-block",
  width: "14px",
  height: "14px",
  marginRight: "6px",
  verticalAlign: "middle",
  border: "1px solid #a74a4a",
};

const hatch = "repeating-linear-gradient(45deg, rgba(167, 74, 74, 0.6) 0 1.5px, transparent 1.5px 6px)";

export function RangeBandLegend() {
  return (
    <ul
      aria-label="Range bands"
      style={{
        listStyle: "none",
        margin: "12px 0 0 0",
        padding: 0,
        display: "flex",
        flexWrap: "wrap",
        gap: "6px 12px",
        fontSize: "11px",
        color: "#2c1810",
      }}
    >
      {RANGE_BANDS.map((band) => (
        <li key={band.label}>
          <span
            aria-hidden="true"
            style={{ ...swatchStyle, background: `rgba(${ARC_RGB}, ${band.opacity})` }}
          />
          Range {band.label}
        </li>
      ))}
      <li>
        <span aria-hidden="true" style={{ ...swatchStyle, background: hatch }} />
        Hatched: rigging only, beyond range {HULL_MAX_RANGE}
      </li>
    </ul>
  );
}

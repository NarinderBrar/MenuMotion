import type { FigureTreatment } from "../pages/check-logic.ts";

interface Props {
  id: string;
  label: string;
  value: FigureTreatment;
  disabled?: boolean;
  onChange: (value: FigureTreatment) => void;
}

export function FigureTreatmentPicker({
  id,
  label,
  value,
  disabled,
  onChange,
}: Props) {
  const animation = value === "animate" || value === "animate_original";
  return (
    <div className="figure-treatment-picker">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        data-figure-choice
        value={
          animation ? "animate" : value === "exclude" ? "exclude" : "original"
        }
        disabled={disabled}
        onChange={(event) => {
          const next = event.currentTarget.value;
          if (next === "original" || next === "exclude") onChange(next);
          else if (next === "animate") onChange(animation ? value : "animate");
        }}
      >
        <option value="original">Keep original</option>
        <option value="animate">Animate</option>
        <option value="exclude">Exclude from video</option>
      </select>
      {animation && (
        <>
          <label htmlFor={`${id}-animation`}>Animation treatment</label>
          <select
            id={`${id}-animation`}
            value={value}
            disabled={disabled}
            onChange={(event) => {
              const next = event.currentTarget.value;
              if (next === "animate" || next === "animate_original")
                onChange(next);
            }}
          >
            <option value="animate">Recreate as animation</option>
            <option value="animate_original">Animate original image</option>
          </select>
        </>
      )}
      <p className="figure-treatment-hint">
        {value === "exclude"
          ? "Omit it from the video; retain its evidence for the lab and page."
          : value === "animate_original"
            ? "Guide attention with pans, zooms and annotations while preserving the source image."
            : value === "animate"
              ? "Rebuild supported visuals from the data, paper or figure. Review available sources and missing inputs in the storyboard."
              : "Show the complete original figure unchanged, without crops or callouts."}
      </p>
    </div>
  );
}

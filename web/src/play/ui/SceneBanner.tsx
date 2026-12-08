/** Where the party is, across the top of the story: the place's picture, its name, and the
 * time of day, which tints the banner (and the picture under it) from dawn to night. */
import type { StatusLine } from "../../protocol";
import { Picture } from "../../ui/Picture";
import { clock } from "./StatusBar";

export type Phase = "dawn" | "morning" | "afternoon" | "dusk" | "night";

const LABEL: Record<Phase, string> = {
  dawn: "Dawn",
  morning: "Morning",
  afternoon: "Afternoon",
  dusk: "Dusk",
  night: "Night",
};

const MARK: Record<Phase, string> = {
  dawn: "◒",
  morning: "☀",
  afternoon: "☀",
  dusk: "◓",
  night: "☾",
};

/** The part of the day an hour (0–23) falls in. */
export function phaseOf(hour: number): Phase {
  if (hour >= 5 && hour < 8) return "dawn";
  if (hour >= 8 && hour < 12) return "morning";
  if (hour >= 12 && hour < 17) return "afternoon";
  if (hour >= 17 && hour < 21) return "dusk";
  return "night";
}

export const BANNER_HEIGHT = 128;

export function SceneBanner({ status }: { status: StatusLine | null }) {
  if (status === null) return null;
  const phase = phaseOf(status.hour);
  const place = status.place || "Somewhere";
  return (
    <section className={`scene phase-${phase}`} aria-label="Where you are">
      <div className="scene-art">
        <Picture src={status.place_picture} name={place} size={BANNER_HEIGHT} shape="banner" />
      </div>
      <div className="scene-text">
        <h2 className="scene-place">{place}</h2>
        <p className="scene-time">
          <span className="scene-mark" aria-hidden="true">
            {MARK[phase]}
          </span>
          {LABEL[phase]} · {clock(status.day, status.hour)}
        </p>
      </div>
    </section>
  );
}

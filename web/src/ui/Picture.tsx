/** A picture the server makes on demand: the sigil until it is there, then the picture. */
import { createContext, useContext, useEffect, useState } from "react";
import { fetchPicture } from "../api/http";
import { Sigil } from "./index";

/** Whether this server makes pictures (UserInfo.pictures): when off, nothing is fetched. */
export const PicturesContext = createContext(false);

/** How long to keep asking while a picture is being made. */
export const GIVE_UP_MS = 180_000;
const DEFAULT_WAIT_S = 5;

type Shape = "round" | "card" | "banner";

/** The picture at `src`, or null while it isn't there (being made, none, pictures off). */
function usePicture(src: string): string | null {
  const on = useContext(PicturesContext);
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!on || !src) return;
    const controller = new AbortController();
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let made: string | null = null;
    const attempt = async () => {
      try {
        const response = await fetchPicture(src, controller.signal);
        if (response.status === 200) {
          const blob = await response.blob();
          if (controller.signal.aborted) return;
          made = URL.createObjectURL(blob);
          setUrl(made);
        } else if (response.status === 202) {
          const wait = (Number(response.headers.get("Retry-After")) || DEFAULT_WAIT_S) * 1000;
          if (Date.now() + wait - started <= GIVE_UP_MS) timer = setTimeout(() => void attempt(), wait);
        } // 404 or anything else: no picture, for good
      } catch {
        // offline or aborted: keep the sigil
      }
    };
    void attempt();
    return () => {
      controller.abort();
      clearTimeout(timer);
      if (made) URL.revokeObjectURL(made);
      setUrl(null);
    };
  }, [on, src]);
  return url;
}

const HEIGHT: Record<Shape, (size: number) => number> = {
  round: (size) => size,
  card: (size) => Math.round((size * 1216) / 832), // a portrait's proportions
  banner: (size) => size,
};

/**
 * `size` is the width of a round or card picture and the height of a banner (which fills
 * its row). A round picture stands in for the sigil; a card or banner takes no room until
 * its picture is there.
 */
export function Picture({
  src,
  name,
  size = 40,
  foe = false,
  shape = "round",
}: {
  src: string;
  name: string;
  size?: number;
  foe?: boolean;
  shape?: Shape;
}) {
  const url = usePicture(src);
  const [shown, setShown] = useState(false);
  useEffect(() => setShown(false), [url]);
  if (url === null && shape !== "round") return null;
  const style = shape === "banner" ? { height: size } : { width: size, height: HEIGHT[shape](size) };
  return (
    <span className={`picture picture-${shape}${foe ? " picture-foe" : ""}`} style={style} data-picture={src}>
      {url === null ? (
        <Sigil name={name} size={size} foe={foe} />
      ) : (
        <img
          src={url}
          alt=""
          className={`picture-img${shown ? " shown" : ""}`}
          onLoad={() => setShown(true)}
        />
      )}
    </span>
  );
}

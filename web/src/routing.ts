import { useCallback, useEffect, useState } from "react";

/** The app's pages. A test game's first command rides along in memory, never in the
 * address: reloading the page must not send it again. */
export type Route =
  | { page: "login" }
  | { page: "games" }
  | { page: "new" }
  | { page: "test" }
  | { page: "play"; gameId: string; command?: string };

export type Navigate = (route: Route, options?: { replace?: boolean }) => void;

export function parseRoute(path: string): Route {
  const parts = path.split("/").filter(Boolean);
  if (parts.length === 1 && parts[0] === "login") return { page: "login" };
  if (parts.length === 1 && parts[0] === "new") return { page: "new" };
  if (parts.length === 1 && parts[0] === "test") return { page: "test" };
  if (parts.length === 2 && parts[0] === "play" && parts[1]) return { page: "play", gameId: parts[1] };
  return { page: "games" };
}

export function pathOf(route: Route): string {
  switch (route.page) {
    case "games":
      return "/";
    case "play":
      return `/play/${route.gameId}`;
    default:
      return `/${route.page}`;
  }
}

export function useRoute(): [Route, Navigate] {
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.pathname));
  useEffect(() => {
    const onPop = () => setRoute(parseRoute(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const navigate = useCallback<Navigate>((next, options) => {
    const path = pathOf(next);
    if (path !== window.location.pathname) {
      if (options?.replace) window.history.replaceState(null, "", path);
      else window.history.pushState(null, "", path);
    }
    setRoute(next);
  }, []);
  return [route, navigate];
}

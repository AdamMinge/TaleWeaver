import { useCallback, useEffect, useState } from "react";
import { ApiError, api, setUnauthorizedHandler } from "./api/http";
import { PageFrame, Wordmark, messageOf } from "./pages/Frame";
import { Games } from "./pages/Games";
import { Login } from "./pages/Login";
import { NewGame } from "./pages/NewGame";
import { Play } from "./pages/Play";
import { TestMode } from "./pages/TestMode";
import { PicturesContext } from "./ui/Picture";
import type { UserInfo } from "./protocol";
import { useRoute } from "./routing";

type Who = UserInfo | null | undefined | { unreachable: string }; // undefined: still asking

export function App() {
  const [route, navigate] = useRoute();
  const [who, setWho] = useState<Who>(undefined);
  const [logoutError, setLogoutError] = useState("");

  const ask = useCallback(() => {
    setWho(undefined);
    api
      .me()
      .then(setWho)
      .catch((e: unknown) =>
        setWho(e instanceof ApiError && e.status === 401 ? null : { unreachable: messageOf(e) }),
      );
  }, []);

  useEffect(ask, [ask]);
  useEffect(
    () =>
      setUnauthorizedHandler(() => {
        setWho(null);
        navigate({ page: "login" }, { replace: true });
      }),
    [navigate],
  );

  if (who === undefined) {
    return (
      <div className="login">
        <Wordmark />
      </div>
    );
  }
  if (who !== null && "unreachable" in who) {
    return (
      <div className="login">
        <div className="login-card">
          <Wordmark />
          <p role="alert" className="error-line">
            {who.unreachable}
          </p>
          <button type="button" className="btn" onClick={ask}>
            Try again
          </button>
        </div>
      </div>
    );
  }
  if (who === null) {
    return (
      <Login
        onLoggedIn={(user) => {
          setWho(user);
          if (route.page === "login") navigate({ page: "games" }, { replace: true });
        }}
      />
    );
  }
  const logout = async () => {
    setLogoutError("");
    try {
      await api.logout();
    } catch (e) {
      // a 401 means the session was already gone; anything else: the cookie may still work
      if (!(e instanceof ApiError && e.status === 401)) {
        setLogoutError(`You're still logged in: ${messageOf(e)}`);
        return;
      }
    }
    setWho(null);
    navigate({ page: "login" }, { replace: true });
  };
  const page =
    route.page === "play" ? (
      <Play
        key={route.gameId}
        user={who}
        gameId={route.gameId}
        command={route.command ?? ""}
        navigate={navigate}
      />
    ) : (
      <PageFrame user={who} onLogout={() => void logout()} alert={logoutError}>
        {route.page === "new" ? (
          <NewGame navigate={navigate} />
        ) : route.page === "test" ? (
          <TestMode navigate={navigate} />
        ) : (
          <Games user={who} navigate={navigate} />
        )}
      </PageFrame>
    );
  return <PicturesContext.Provider value={who.pictures}>{page}</PicturesContext.Provider>;
}

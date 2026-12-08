import { act, render, screen } from "@testing-library/react";
import { Picture, PicturesContext } from "./Picture";

const PATH = "games/g1/pictures/member/hero";

/** Raw bytes, never a Blob: jsdom's Blob has no stream(), which newer Node versions' Response
 * calls on any blob-like body ("object.stream is not a function" on CI). */
function reply(status: number, headers: Record<string, string> = {}): Response {
  if (status !== 200) return new Response(null, { status, headers });
  const body = new Uint8Array([1, 2, 3]);
  return new Response(body, { status, headers: { "Content-Type": "image/webp", ...headers } });
}

function on(ui: React.ReactNode) {
  return render(<PicturesContext.Provider value={true}>{ui}</PicturesContext.Provider>);
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.useFakeTimers();
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  URL.createObjectURL = vi.fn(() => "blob:picture");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** Let pending promises (fetch, blob) settle without moving the clock. */
const settle = () => act(async () => {
  await vi.advanceTimersByTimeAsync(0);
});

test("shows the sigil and never fetches when pictures are off", async () => {
  const { container } = render(<Picture src={PATH} name="Mira Vale" />);
  await settle();
  expect(screen.getByText("MV")).toBeInTheDocument();
  expect(container.querySelector("[data-picture]")).toHaveAttribute("data-picture", PATH);
  expect(fetchMock).not.toHaveBeenCalled();
});

test("swaps in the picture after a 202 then 200", async () => {
  fetchMock.mockResolvedValueOnce(reply(202, { "Retry-After": "5" })).mockResolvedValueOnce(reply(200));
  const { container } = on(<Picture src={PATH} name="Mira Vale" />);
  await settle();
  expect(screen.getByText("MV")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const [url, init] = fetchMock.mock.calls[0]!;
  expect(url).toBe(`/api/v1/${PATH}`);
  expect(init).toMatchObject({ credentials: "same-origin", headers: { "X-TaleWeaver": "web" } });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(fetchMock).toHaveBeenCalledTimes(2);
  const img = container.querySelector("img")!;
  expect(img).toHaveAttribute("src", "blob:picture");
  expect(img).toHaveAttribute("alt", "");
  expect(screen.queryByText("MV")).not.toBeInTheDocument();
});

test("gives up after three minutes", async () => {
  fetchMock.mockImplementation(() => Promise.resolve(reply(202, { "Retry-After": "5" })));
  on(<Picture src={PATH} name="Mira Vale" />);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10 * 60 * 1000);
  });
  expect(fetchMock.mock.calls.length).toBeLessThanOrEqual(37);
  expect(fetchMock.mock.calls.length).toBeGreaterThan(30);
  expect(screen.getByText("MV")).toBeInTheDocument();
});

test("a 404 keeps the sigil", async () => {
  fetchMock.mockResolvedValue(reply(404));
  on(<Picture src={PATH} name="Mira Vale" />);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(60_000);
  });
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(screen.getByText("MV")).toBeInTheDocument();
});

test("the object URL is revoked on unmount", async () => {
  fetchMock.mockResolvedValue(reply(200));
  const { unmount } = on(<Picture src={PATH} name="Mira Vale" />);
  await settle();
  unmount();
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:picture");
});

test("a card or banner takes no room until its picture is there", async () => {
  const { container } = render(<Picture src={PATH} name="Wendt" shape="banner" />);
  await settle();
  expect(container).toBeEmptyDOMElement();
});

test("no path, no fetch", async () => {
  on(<Picture src="" name="Mira Vale" />);
  await settle();
  expect(fetchMock).not.toHaveBeenCalled();
  expect(screen.getByText("MV")).toBeInTheDocument();
});

test("at most four pictures are fetched at once", async () => {
  const pending: ((r: Response) => void)[] = [];
  fetchMock.mockImplementation(() => new Promise<Response>((resolve) => pending.push(resolve)));
  on(
    <>
      {Array.from({ length: 10 }, (_, i) => (
        <Picture key={i} src={`${PATH}${i}`} name="Mira Vale" />
      ))}
    </>,
  );
  await settle();
  expect(fetchMock).toHaveBeenCalledTimes(4);
  await act(async () => {
    pending.shift()!(reply(404));
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(fetchMock).toHaveBeenCalledTimes(5);
});

test("a thumbnail out of sight waits until it scrolls into view", async () => {
  let seen: ((entries: { isIntersecting: boolean }[]) => void) | undefined;
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
        seen = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  fetchMock.mockResolvedValue(reply(404));
  on(<Picture src={PATH} name="Mira Vale" />);
  await settle();
  expect(fetchMock).not.toHaveBeenCalled();
  await act(async () => {
    seen!([{ isIntersecting: true }]);
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

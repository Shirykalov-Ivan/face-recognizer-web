import {
  useState,
  useEffect,
  useRef,
  createContext,
  useContext,
  ReactNode,
  FormEvent,
} from "react";
import { QueryClient, useQuery, useInfiniteQuery } from "@tanstack/react-query";

export const cache = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false, staleTime: 10000 },
  },
});
export type Row = { id: number; [prop: string]: any };
export type Scope = {
  id: number;
  title: string;
  role: string;
  original: boolean;
  analysis: boolean;
};
export type Screen = {
  username: string;
  message: string;
  archive: Scope;
  go: (page: string) => void;
  photo: (id: number, employee?: number) => void;
  group: (id: number) => void;
  note: (message: string) => void;
};
export const Context = createContext<Screen>(null!);
export const useScreen = () => useContext(Context);
export const root = (id: number) => "/archives/" + id;
export const api = "/api/v1";
let csrf = "";
export async function call<T = Row>(
  url: string,
  body?: unknown,
  method = body === undefined ? "GET" : "POST",
  key = crypto.randomUUID() as string,
): Promise<T> {
  const upload = body instanceof FormData;
  let res: Response;
  try {
    res = await fetch(api + url, {
      method,
      headers: {
        ...(upload ? {} : { "Content-Type": "application/json" }),
        "X-CSRFToken": csrf,
        "Idempotency-Key": key,
      },
      body: upload ? body : JSON.stringify(body),
    });
  } catch {
    throw Error("Соединение потеряно. Проверьте сеть и повторите действие.");
  }
  const data = await res.json().catch(() => null);
  if (!data)
    throw Error(
      res.status === 413
        ? "Файл больше 25 МБ"
        : res.status === 403
          ? "Обновите страницу для повторного входа."
          : "Нет ответа от сервера. Повторите позже.",
    );
  if (!res.ok) {
    if (res.status === 403 && url != "/session")
      void cache.invalidateQueries({ queryKey: ["/session"] });
    throw Error(
      data.detail ||
        (
          {
            403: "Доступ закрыт. Войдите заново.",
            413: "Файл больше 25 МБ",
            409: "Данные изменились",
            429: "Слишком много запросов. Повторите позже.",
          } as Record<number, string>
        )[res.status] ||
        "Сервер не ответил. Повторите позже.",
    );
  }
  if (data.csrf) csrf = data.csrf;
  return data;
}
export function useLoad<T = Row>(
  path: string,
  enabled = true,
  interval?: number,
) {
  const { archive, username } = useScreen();
  const url = root(archive.id) + path;
  return useQuery({
    queryKey: [url, username, archive.role, archive.original],
    enabled,
    queryFn: () => call<T>(url),
    refetchInterval: interval || false,
  });
}
export function usePages(
  path: string,
  filters: Record<string, string> = {},
  enabled = true,
) {
  const { archive, username } = useScreen();
  const params = new URLSearchParams(
    Object.entries(filters).filter(([, v]) => v),
  );
  const url = root(archive.id) + path + "?" + params;
  const q = useInfiniteQuery({
    queryKey: [url, username, archive.role, archive.original],
    enabled,
    initialPageParam: "",
    refetchInterval: path === "/groups" || path === "/photos" ? 10000 : false,
    queryFn: ({ pageParam }) =>
      call<{ results: Row[]; next: number | null }>(
        url + "&cursor=" + pageParam,
      ),
    getNextPageParam: (last) => (last.next ? String(last.next) : undefined),
  });
  const rows = q.data?.pages.flatMap((x) => x.results) || [];
  const more = (
    <>
      {q.error ? (
        <ErrorBox error={q.error} retry={() => q.refetch()} />
      ) : q.hasNextPage ? (
        <button
          disabled={q.isFetchingNextPage}
          onClick={() => q.fetchNextPage()}
        >
          Показать ещё
        </button>
      ) : null}
    </>
  );
  return { rows, more, loading: q.isLoading, error: q.error };
}
export function useAction() {
  const { archive, note } = useScreen();
  const [busy, set] = useState(false);
  const lock = useRef(false);
  const last = useRef({ sig: "", key: "" });
  return {
    busy,
    run: async (
      path: string,
      body: unknown = {},
      ok?: (r: Row) => void,
      method = "POST",
    ) => {
      if (lock.current) return;
      lock.current = true;
      set(true);
      const sig = JSON.stringify([path, body, method]);
      if (sig !== last.current.sig)
        last.current = { sig, key: crypto.randomUUID() };
      try {
        const result = await call(
          root(archive.id) + path,
          body,
          method,
          last.current.key,
        );
        last.current.sig = "";
        ok?.(result);
        void cache.invalidateQueries({
          predicate: (q) => q.queryKey[0] !== "/session",
        });
      } catch (e) {
        note((e as Error).message);
        void cache.invalidateQueries({
          predicate: (q) => q.queryKey[0] !== "/session",
        });
      } finally {
        set(false);
        lock.current = false;
      }
    },
  };
}
export function ErrorBox({
  error,
  retry,
}: {
  error: Error;
  retry?: () => void;
}) {
  return (
    <div role="alert" className="warning">
      {error.message} {retry && <button onClick={retry}>Повторить</button>}
    </div>
  );
}
export function Empty({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <Icon name="frame" />
      <h3>{title}</h3>
      {hint && <p>{hint}</p>}
      {children}
    </div>
  );
}
export function Modal({
  title,
  children,
  close,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  wide?: boolean;
}) {
  const screen = useContext(Context);
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={wide ? "wide" : ""}
      onCancel={close}
      aria-label={title}
    >
      <div className="heading">
        <h2>{title}</h2>
        <button className="icon" aria-label="Закрыть" onClick={close}>
          <Icon name="close" />
        </button>
      </div>
      {children}
      {screen?.message && (
        <div className="warning" role="status">
          {screen.message}
        </div>
      )}
    </dialog>
  );
}
export function form(e: FormEvent<HTMLFormElement>) {
  e.preventDefault();
  return Object.fromEntries(new FormData(e.currentTarget)) as Record<
    string,
    string
  >;
}
export const roles: Record<string, string> = {
  manager: "Управляющий",
  reader: "Читатель",
  editor: "Редактор",
};
export function pretty(d: string) {
  return new Date(d + "T00:00:00").toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}
const paths: Record<string, string> = {
  frame:
    "M3 9V5Q3 3 5 3H9 M15 3H19Q21 3 21 5V9 M21 15V19Q21 21 19 21H15 M9 21H5Q3 21 3 19V15 M9 10V11 M15 10V11 M9 15Q12 18 15 15",
  photo:
    "M3 5Q3 3 5 3H19Q21 3 21 5V19Q21 21 19 21H5Q3 21 3 19Z M3 18L9 12L13 16L16 13L21 18 M16 7a1.5 1.5 0 1 1-0.01 0",
  people:
    "M9 4a4 4 0 1 1-.01 0 M2 21V19Q2 15 9 15T16 19V21 M16 4Q22 8 16 12 M18 15Q22 16 22 21",
  history: "M3 11a9 9 0 1 1 2 7 M3 5V11H9 M12 7V12L16 14",
  storage: "M3 14L6 4H18L21 14V20H3Z M3 14H21 M6 17H7 M10 17H11",
  settings:
    "M3 6H8 M12 6H21 M3 17H13 M17 17H21 M10 4a2 2 0 1 0 .01 0 M15 15a2 2 0 1 0 .01 0",
  upload: "M4 16V19Q4 21 6 21H18Q20 21 20 19V16 M12 16V3L7 8 M12 3L17 8",
  close: "M6 6L18 18 M6 18L18 6",
  plus: "M4 12H20 M12 4V20",
  lock: "M6 10H18Q20 10 20 12V19Q20 21 18 21H6Q4 21 4 19V12Q4 10 6 10 M8 10V7a4 4 0 0 1 8 0V10 M12 14V17",
  exit: "M10 4H4V20H10 M9 12H21L16 7 M21 12L16 17",
  check: "M5 12L10 17L20 6",
  back: "M20 12H4L11 5 M4 12L11 19",
  search: "M11 3a8 8 0 1 1-.01 0 M17 17L22 22",
  logo: "M12 2a10 10 0 1 1-.01 0 M12 2L17 11 M21 8L12 8 M21 16L16 8 M12 22L7 13 M3 16H12 M3 8L8 16",
};
export function Icon({ name }: { name: string }) {
  return (
    <svg
      aria-hidden="true"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={paths[name]} />
    </svg>
  );
}
export function Brand() {
  return (
    <div className="brand">
      <Icon name="logo" />
      <span>Автоматический фотоархив</span>
    </div>
  );
}
export function Filters({
  value,
  change,
  children,
}: {
  value: Record<string, string>;
  change: (v: Record<string, string>) => void;
  children?: ReactNode;
}) {
  const events = usePages("/events");
  const update = (k: string, v: string) => change({ ...value, [k]: v });
  return (
    <div className="filters">
      <select
        aria-label="Мероприятие"
        value={value.event || ""}
        onChange={(e) => update("event", e.target.value)}
      >
        <option value="">Все мероприятия</option>
        {events.rows.map((x) => (
          <option key={x.id} value={x.id}>
            {x.title} · {pretty(x.day)}
          </option>
        ))}
      </select>
      {events.more}
      <label>
        С{" "}
        <input
          type="date"
          value={value.from || ""}
          onChange={(e) => update("from", e.target.value)}
        />
      </label>
      <label>
        По{" "}
        <input
          type="date"
          value={value.to || ""}
          onChange={(e) => update("to", e.target.value)}
        />
      </label>
      {children}
      {Object.values(value).some(Boolean) && (
        <button className="link" onClick={() => change({})}>
          Сбросить
        </button>
      )}
    </div>
  );
}
export function media(archive: Scope, path: string) {
  return api + root(archive.id) + path;
}
export function Face({ id }: { id: number }) {
  const { archive } = useScreen();
  return (
    <img
      loading="lazy"
      src={media(archive, "/faces/" + id + "/crop")}
      alt="Фрагмент лица"
    />
  );
}

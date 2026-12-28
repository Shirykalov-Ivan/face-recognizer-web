import { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  call,
  cache,
  Icon,
  Brand,
  Context,
  Scope,
  form,
  roles,
  Modal,
  ErrorBox,
  Empty,
  useLoad,
  useScreen,
} from "./shared";
import { Review } from "./review";
import { People, Viewer, Gallery } from "./people";
import { Uploads } from "./import";
import { History, Settings, StoragePanel } from "./admin";
import "./style.css";

type Account = { username: string | null; admin: boolean };
const pages: Record<string, string> = {
  frame: "Разбор лиц",
  photo: "Фотографии",
  people: "Сотрудники",
  upload: "Загрузка",
  history: "История",
  settings: "Настройки",
  storage: "Хранилище",
};
function Login() {
  const [error, set] = useState(""),
    [busy, lock] = useState(false);
  return (
    <div className="login">
      <div className="poster">
        <Brand />
        <div className="sun" />
        <div className="mount far" />
        <div className="mount near" />
        <div className="mount last" />
        <div className="brackets">
          <i />
          <i />
          <i />
          <i />
        </div>
      </div>
      <div className="welcome">
        <form
          onSubmit={async (e) => {
            const data = form(e);
            lock(true);
            try {
              const session = await call<Account>("/session", data);
              cache.setQueryData(["/session"], session);
            } catch (e) {
              set((e as Error).message);
            } finally {
              lock(false);
            }
          }}
        >
          <Brand />
          <h1>Вход в архив</h1>
          <p>Используйте учётную запись организации.</p>
          <label>
            Логин
            <input
              name="username"
              required
              autoComplete="username"
              autoFocus
              placeholder="Введите логин"
            />
          </label>
          <label>
            Пароль
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              placeholder="Введите пароль"
            />
          </label>
          {error && (
            <div role="alert" className="warning">
              {error}
            </div>
          )}
          <button disabled={busy} className="primary">
            {busy ? "Проверяем…" : "Войти"}
          </button>
          <small>Для получения доступа обратитесь к администратору.</small>
        </form>
      </div>
    </div>
  );
}
function ChangePassword({ compact = false }: { compact?: boolean }) {
  const [open, show] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const close = () => {
    if (!busy) show(false);
  };
  return (
    <>
      <button
        title="Сменить пароль"
        aria-label="Сменить пароль"
        onClick={() => {
          setError("");
          setDone(false);
          show(true);
        }}
      >
        {compact ? <Icon name="lock" /> : "Сменить пароль"}
      </button>
      {open &&
        createPortal(
          <Modal title="Смена пароля" close={close}>
            {done ? (
              <div className="stack">
                <p role="status">
                  Пароль изменён. На других устройствах потребуется войти
                  заново.
                </p>
                <button className="primary" onClick={close}>
                  Готово
                </button>
              </div>
            ) : (
              <form
                className="stack"
                onSubmit={async (e) => {
                  const data = form(e);
                  if (busy) return;
                  setError("");
                  if (data.new_password1 !== data.new_password2) {
                    setError("Новые пароли не совпадают");
                    return;
                  }
                  setBusy(true);
                  try {
                    await call("/session/password", data);
                    setDone(true);
                  } catch (e) {
                    setError((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <label>
                  Текущий пароль
                  <input
                    name="old_password"
                    type="password"
                    autoComplete="current-password"
                    required
                    autoFocus
                  />
                </label>
                <label>
                  Новый пароль
                  <input
                    name="new_password1"
                    type="password"
                    autoComplete="new-password"
                    minLength={8}
                    required
                  />
                </label>
                <small>Минимум 8 символов. Используйте буквы и цифры.</small>
                <label>
                  Повторите новый пароль
                  <input
                    name="new_password2"
                    type="password"
                    autoComplete="new-password"
                    minLength={8}
                    required
                  />
                </label>
                {error && (
                  <div role="alert" className="warning">
                    {error}
                  </div>
                )}
                <button className="primary" disabled={busy}>
                  {busy ? "Сохраняем…" : "Сохранить пароль"}
                </button>
              </form>
            )}
          </Modal>,
          document.body,
        )}
    </>
  );
}
function Status() {
  const { archive } = useScreen(),
    s = useLoad("/status", archive.role !== "reader", 10000);
  if (!s.data) return s.error ? <ErrorBox error={s.error} /> : null;
  const { worker, pending, failed } = s.data;
  const label = !worker
    ? "Обработчик не отвечает"
    : !archive.analysis
      ? "Ручная разметка" + (worker.reason ? " · " + worker.reason : "")
      : worker.reason ||
        (!worker.calibrated
          ? "Экспериментальная группировка · именные подсказки отключены"
          : "Анализ включён");
  return (
    <div className="status">
      <i className={!worker || worker.reason ? "offline" : ""} />
      {label}
      {pending > 0 && " · В очереди " + pending}
      {failed > 0 && " · Ошибок " + failed}
    </div>
  );
}
function Workspace({
  archive,
  all,
  switchTo,
  account,
  create,
  logout,
}: {
  archive: Scope;
  all: Scope[];
  switchTo: (i: number) => void;
  account: Account;
  create: () => void;
  logout: () => void;
}) {
  const reader = archive.role === "reader";
  const [page, set] = useState(reader ? "people" : "frame"),
    [id, group] = useState<number>(),
    [image, photo] = useState<{ id: number; employee?: number }>(),
    [message, note] = useState("");
  function go(p: string) {
    group(undefined);
    set(p);
  }
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [page, id]);
  useEffect(() => {
    const timer = setTimeout(() => note(""), 6000);
    return () => clearTimeout(timer);
  }, [message]);
  useEffect(() => {
    function offline() {
      note("Соединение потеряно. Проверьте сеть.");
    }
    window.addEventListener("offline", offline);
    return () => window.removeEventListener("offline", offline);
  }, []);
  return (
    <Context.Provider
      value={{
        username: account.username!,
        archive,
        go,
        photo: (id, employee) => photo({ id, employee }),
        group: (id) => {
          set("frame");
          group(id);
        },
        note,
        message,
      }}
    >
      <div className="layout">
        <nav>
          <Brand />
          <div className="switch">
            <select
              aria-label="Архив"
              value={archive.id}
              onChange={(e) => switchTo(+e.target.value)}
            >
              {all.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.title}
                </option>
              ))}
            </select>
            {account.admin && (
              <button
                title="Новый архив"
                aria-label="Новый архив"
                onClick={create}
              >
                <Icon name="plus" />
              </button>
            )}
          </div>
          <div className="links">
            {Object.entries(pages)
              .filter(([k]) =>
                k === "storage"
                  ? account.admin
                  : reader
                    ? k === "people"
                    : k !== "settings" || archive.role === "manager",
              )
              .map(([k, v]) => (
                <button
                  key={k}
                  className={page === k ? "active" : ""}
                  onClick={() => go(k)}
                >
                  <Icon name={k} />
                  {v}
                </button>
              ))}
          </div>
          <div className="profile">
            <b className="avatar">{account.username?.[0].toUpperCase()}</b>
            <span>
              {account.username}
              <small>{roles[archive.role]}</small>
            </span>
            <ChangePassword compact />
            <button aria-label="Выйти" title="Выйти" onClick={logout}>
              <Icon name="exit" />
            </button>
          </div>
        </nav>
        <main>
          <div className="heading">
            <h1>{pages[page]}</h1>
            {!reader && page !== "upload" && page !== "storage" && (
              <button className="primary" onClick={() => go("upload")}>
                <Icon name="upload" />
                Загрузить фото
              </button>
            )}
          </div>
          {!reader && page !== "storage" && <Status />}
          {page === "storage" && account.admin ? (
            <StoragePanel />
          ) : page === "frame" ? (
            <Review id={id} back={() => group(undefined)} />
          ) : page === "photo" ? (
            <Gallery />
          ) : page === "people" ? (
            <People />
          ) : page === "upload" ? (
            <Uploads />
          ) : page === "history" ? (
            <History />
          ) : (
            <Settings />
          )}
        </main>
      </div>
      {image && <Viewer {...image} close={() => photo(undefined)} />}
      {message && (
        <button className="toast" role="status" onClick={() => note("")}>
          {message}
        </button>
      )}
    </Context.Provider>
  );
}
function App() {
  const auth = useQuery({
    queryKey: ["/session"],
    queryFn: () => call<Account>("/session"),
    refetchOnWindowFocus: "always",
  });
  const account = auth.data;
  useEffect(() => {
    // Never serve entries from the last signed-in account after session expiry.
    if (account && !account.username)
      cache.removeQueries({ predicate: (q) => q.queryKey[0] !== "/session" });
  }, [account?.username]);
  const all = useQuery({
    queryKey: ["/archives", account?.username],
    enabled: !!account?.username,
    queryFn: () => call<Scope[]>("/archives"),
    refetchOnWindowFocus: "always",
  });
  const [id, pick] = useState(0),
    [adding, add] = useState(false),
    [error, set] = useState("");
  const archive = all.data?.find((x) => x.id === id) || all.data?.[0];
  if (auth.error)
    return <ErrorBox error={auth.error} retry={() => auth.refetch()} />;
  if (!account) return <div className="empty">Открываем архив…</div>;
  if (!account.username) return <Login />;
  if (all.error)
    return <ErrorBox error={all.error} retry={() => all.refetch()} />;
  if (!all.data) return <div className="empty">Загрузка…</div>;
  async function logout() {
    try {
      await call("/session", {}, "DELETE");
      cache.clear();
      sessionStorage.clear();
      location.reload();
    } catch (e) {
      set((e as Error).message);
    }
  }
  return (
    <>
      {archive ? (
        <Workspace
          key={JSON.stringify([
            account.username,
            account.admin,
            archive.id,
            archive.role,
            archive.original,
          ])}
          account={account}
          all={all.data}
          archive={archive}
          switchTo={pick}
          create={() => add(true)}
          logout={logout}
        />
      ) : (
        <Empty
          title={
            account.admin ? "Создайте первый архив" : "Нет доступных архивов"
          }
          hint={
            account.admin
              ? "Внутри архива будут свои фотографии, сотрудники и участники."
              : "Обратитесь к управляющему архивом."
          }
        >
          {account.admin && (
            <button className="primary" onClick={() => add(true)}>
              Создать архив
            </button>
          )}
          <ChangePassword />
          <button onClick={logout}>Выйти</button>
          {account.admin && <StoragePanel />}
        </Empty>
      )}
      {adding && (
        <Modal
          title="Новый архив"
          close={() => {
            add(false);
            set("");
          }}
        >
          <form
            className="stack"
            onSubmit={async (e) => {
              try {
                const a = await call("/archives", form(e));
                await all.refetch();
                pick(a.id);
                add(false);
                set("");
              } catch (e) {
                set((e as Error).message);
              }
            }}
          >
            <label>
              Название
              <input autoFocus required name="title" maxLength={150} />
            </label>
            {error && <div className="warning">{error}</div>}
            <button className="primary">Создать</button>
          </form>
        </Modal>
      )}
      {!adding && error && <div className="toast">{error}</div>}
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={cache}>
    <App />
  </QueryClientProvider>,
);

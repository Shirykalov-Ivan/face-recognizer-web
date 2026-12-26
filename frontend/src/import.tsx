import { useState, useRef, useEffect } from "react";
import {
  useScreen,
  usePages,
  useLoad,
  useAction,
  root,
  call,
  form,
  cache,
  Icon,
  pretty,
  Row,
  ErrorBox,
  Empty,
} from "./shared";
type Upload = { file: File; key: string; error?: string; sent?: boolean };
const status: Record<string, string> = {
  queued: "В очереди",
  invalid: "Ошибка файла",
  manual: "Ручная разметка",
  ready: "Готово",
  error: "Ошибка",
  empty: "Лица не найдены",
  deleted: "Удалено",
};

export function Uploads() {
  const { archive, photo, note, username } = useScreen(),
    base = root(archive.id);
  const events = usePages("/events"),
    batches = usePages("/imports");
  const last = "focus-batch-" + username + "-" + archive.id;
  const [event, pick] = useState(0),
    [batch, show] = useState(Number(sessionStorage.getItem(last)));
  const [files, queue] = useState<Upload[]>([]),
    [busy, lock] = useState(false),
    [drag, highlight] = useState(false);
  const { run } = useAction();
  const data = useLoad("/imports/" + batch, !!batch, batch ? 3000 : undefined);
  const items: Row[] = data.data?.items || [];
  const processed = items.filter((x) => x.status !== "queued").length;
  const file = useRef<HTMLInputElement>(null),
    folder = useRef<HTMLInputElement>(null);
  useEffect(() => {
    folder.current?.setAttribute("webkitdirectory", "");
  }, []);
  useEffect(() => {
    if (batch) sessionStorage.setItem(last, String(batch));
    else sessionStorage.removeItem(last);
  }, [batch, last]);
  useEffect(() => {
    if (data.data?.event_id && data.data.id === batch) pick(data.data.event_id);
  }, [batch, data.data?.event_id]);
  function add(input: FileList | null) {
    if (!input || busy) return;
    const selected = Array.from(input).filter((x) =>
      /\.(jpe?g|png|webp)$/i.test(x.name),
    );
    if (selected.length !== input.length)
      note("Файлы других форматов пропущены");
    if (selected.length > 2000) {
      note("Выберите до 2000 файлов");
      return;
    }
    if (selected.length) {
      queue(selected.map((file) => ({ file, key: crypto.randomUUID() })));
      show(0);
    }
  }
  async function upload() {
    lock(true);
    try {
      const id =
        batch || (await call(base + "/events/" + event + "/imports", {})).id;
      show(id);
      const jobs = files.filter((x) => !x.sent);
      async function send() {
        while (jobs.length) {
          const job = jobs.shift()!;
          const body = new FormData();
          body.set("file", job.file);
          try {
            await call(
              base + "/imports/" + id + "/items",
              body,
              "POST",
              job.key,
            );
            job.sent = true;
            job.error = "";
          } catch (e) {
            job.error = (e as Error).message;
          }
          queue([...files]);
        }
      }
      await Promise.all([send(), send(), send()]);
      if (files.every((x) => x.sent)) note("Передача завершена");
      void cache.invalidateQueries();
    } catch (e) {
      note((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <div className="stack">
      <form
        className="panel row"
        onSubmit={(e) => {
          const formEl = e.currentTarget;
          run("/events", form(e), (r) => {
            pick(r.id);
            formEl.reset();
          });
        }}
      >
        <input
          aria-label="Название мероприятия"
          required
          name="title"
          placeholder="Название мероприятия"
          maxLength={150}
        />
        <input
          required
          aria-label="Дата мероприятия"
          type="date"
          name="day"
          defaultValue={new Date().toLocaleDateString("sv-SE")}
        />
        <button disabled={busy}>
          <Icon name="plus" />
          Создать мероприятие
        </button>
      </form>
      <div className="row">
        <label>
          Мероприятие{" "}
          <select
            aria-label="Выберите мероприятие"
            disabled={busy || (!!batch && !!files.length)}
            value={event}
            onChange={(e) => pick(+e.target.value)}
          >
            <option value={0}>Выберите съёмку</option>
            {events.rows.map((x) => (
              <option key={x.id} value={x.id}>
                {x.title} · {pretty(x.day)}
              </option>
            ))}
          </select>
        </label>
        {events.more}
        {!!batch && files.length > 0 && (
          <button
            disabled={busy}
            onClick={() => {
              queue([]);
              show(0);
            }}
          >
            Новый пакет
          </button>
        )}
      </div>
      <div
        className={"drop " + (drag ? "drag" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          highlight(true);
        }}
        onDragLeave={() => highlight(false)}
        onDrop={(e) => {
          e.preventDefault();
          highlight(false);
          add(e.dataTransfer.files);
        }}
      >
        <Icon name="upload" />
        <h3>Перетащите фотографии сюда</h3>
        <p>JPEG, PNG и WebP · до 25 МБ и 32 Мп на снимок</p>
        <div className="row">
          <button disabled={busy} onClick={() => file.current?.click()}>
            Выбрать файлы
          </button>
          <button disabled={busy} onClick={() => folder.current?.click()}>
            Выбрать папку
          </button>
        </div>
        {[file, folder].map((r, i) => (
          <input
            key={i}
            hidden
            multiple
            type="file"
            accept="image/jpeg,image/png,image/webp"
            ref={r}
            onChange={(e) => {
              add(e.target.files);
              e.target.value = "";
            }}
          />
        ))}
      </div>
      {!!files.length && (
        <div className="panel stack">
          <b>
            Передано {files.filter((x) => x.sent).length} из {files.length}
          </b>
          <progress
            max={files.length}
            value={files.filter((x) => x.sent).length}
          />
          <button
            className="primary"
            onClick={upload}
            disabled={busy || !event || files.every((x) => x.sent)}
          >
            {busy
              ? "Передача…"
              : files.every((x) => x.sent)
                ? "Передано"
                : !event
                  ? "Сначала выберите мероприятие"
                  : batch
                    ? "Повторить непереданные"
                    : "Загрузить (" + files.length + ")"}
          </button>
          {files
            .filter((x) => x.error)
            .map((x) => (
              <small key={x.key}>
                {x.file.name} · {x.error}
              </small>
            ))}
        </div>
      )}
      <div className="row">
        <h3>Серверная обработка</h3>
        <select
          value={batch}
          disabled={busy}
          aria-label="Пакет"
          onChange={(e) => {
            queue([]);
            show(+e.target.value);
          }}
        >
          <option value={0}>История загрузок</option>
          {batches.rows.map((x) => (
            <option key={x.id} value={x.id}>
              Пакет №{x.id} · {new Date(x.created).toLocaleString("ru-RU")}
            </option>
          ))}
        </select>
        {batches.more}
      </div>
      {data.error && <ErrorBox error={data.error} />}
      {batch ? (
        <>
          <span>
            Обработано {processed} из {items.length}
          </span>
          <progress max={items.length || 1} value={processed} />
          <div className="list">
            {items.map((i) => (
              <div key={i.id} className="row">
                <span>
                  {i.label}
                  <small>
                    {i.duplicate ? "Дубликат · " : ""}
                    {status[i.status]} {i.error}
                  </small>
                </span>
                {i.ready && (
                  <button className="end" onClick={() => photo(i.photo_id)}>
                    Открыть
                  </button>
                )}
                {!i.has_faces &&
                  ["manual", "error", "invalid"].includes(i.status) && (
                    <button
                      onClick={() => run("/photos/" + i.photo_id + "/retry")}
                    >
                      Повторить
                    </button>
                  )}
              </div>
            ))}
          </div>
        </>
      ) : (
        <Empty title="Выберите пакет для просмотра" />
      )}
    </div>
  );
}

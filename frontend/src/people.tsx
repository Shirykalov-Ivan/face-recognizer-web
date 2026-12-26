import { useState, useRef, PointerEvent } from "react";
import {
  Modal,
  Empty,
  useScreen,
  useLoad,
  usePages,
  useAction,
  form,
  Row,
  Face,
  media,
  pretty,
  Filters,
  Icon,
  ErrorBox,
} from "./shared";
export function EmployeeForm({
  person,
  done,
  close,
}: {
  person?: Row;
  done: (r: Row) => void;
  close: () => void;
}) {
  const { run, busy } = useAction();
  return (
    <Modal
      title={person ? "Изменить карточку" : "Новый сотрудник"}
      close={close}
    >
      <form
        className="stack"
        onSubmit={(e) => {
          const data = form(e);
          run(
            "/employees" + (person ? "/" + person.id : ""),
            { ...data, archived: data.archived === "on" },
            done,
          );
        }}
      >
        <label>
          Фамилия и имя
          <input
            name="name"
            autoFocus
            defaultValue={person?.name}
            required
            maxLength={150}
          />
        </label>
        <label>
          Код сотрудника
          <input
            name="code"
            defaultValue={person?.code}
            required
            maxLength={50}
          />
        </label>
        <label>
          Подразделение
          <input
            name="department"
            defaultValue={person?.department}
            maxLength={150}
          />
        </label>
        {person && (
          <label className="row">
            <input
              type="checkbox"
              name="archived"
              defaultChecked={person.archived}
            />
            Скрыть из справочника и поиска
          </label>
        )}
        <button className="primary" disabled={busy}>
          Сохранить
        </button>
      </form>
    </Modal>
  );
}
export function Picker({
  chosen,
  choose,
}: {
  chosen?: Row;
  choose: (v?: Row) => void;
}) {
  const [q, set] = useState(""),
    [adding, add] = useState(false);
  const people = usePages("/employees", { q }, !chosen);
  const refs = useLoad<Row[]>(
    "/employees/" + chosen?.id + "/references",
    !!chosen,
  );
  return (
    <div className="stack picker">
      {chosen ? (
        <>
          <div className="row between">
            <strong>
              {chosen.name} · {chosen.code}
            </strong>
            <button className="link" onClick={() => choose()}>
              Сменить
            </button>
          </div>
          <div className="row samples">
            {refs.data?.map((x) => (
              <Face key={x.id} id={x.id} />
            ))}
            {refs.data?.length === 0 && <small>Пока нет образцов</small>}
          </div>
        </>
      ) : (
        <>
          <input
            aria-label="Найти сотрудника"
            placeholder="Имя, код или подразделение"
            value={q}
            onChange={(e) => set(e.target.value)}
          />
          <div className="choices">
            {people.rows.map((p) => (
              <button key={p.id} onClick={() => choose(p)}>
                {p.name}
                <small>
                  {p.code} · {p.department}
                </small>
              </button>
            ))}
            {people.more}
          </div>
          <button onClick={() => add(true)}>
            <Icon name="plus" />
            Создать сотрудника
          </button>
        </>
      )}
      {adding && (
        <EmployeeForm
          done={(r) => {
            add(false);
            choose(r);
          }}
          close={() => add(false)}
        />
      )}
    </div>
  );
}
export function People() {
  const [q, set] = useState(""),
    [archived, toggle] = useState(false),
    [person, pick] = useState<Row>(),
    [editing, edit] = useState(false);
  const { archive } = useScreen(),
    editor = archive.role !== "reader";
  const people = usePages("/employees", { q, archived: archived ? "1" : "" });
  const refs = useLoad<Row[]>(
    "/employees/" + person?.id + "/references",
    !!person && editor,
  );
  const { run } = useAction();
  return (
    <>
      {person ? (
        <>
          <div className="row">
            <button onClick={() => pick(undefined)}>
              <Icon name="back" />К списку
            </button>
            {editor && <button onClick={() => edit(true)}>Изменить</button>}
            {archive.role === "manager" && (
              <button
                className="danger"
                onClick={() =>
                  confirm(
                    "Удалить профиль, разметку и векторы сотрудника? Оригиналы останутся.",
                  ) &&
                  run(
                    "/employees/" + person.id,
                    {},
                    () => pick(undefined),
                    "DELETE",
                  )
                }
              >
                Удалить профиль
              </button>
            )}
          </div>
          <h2>{person.name}</h2>
          <p>
            {person.code} · {person.department || "Подразделение не указано"}
          </p>
          {editor && (
            <div className="row samples">
              <small>Образцы</small>
              {refs.data?.map((x) => (
                <button
                  title="Отозвать образец"
                  key={x.id}
                  onClick={() =>
                    confirm("Отозвать образец?") &&
                    run(
                      "/employees/" + person.id + "/references",
                      { face_id: x.id },
                      undefined,
                      "DELETE",
                    )
                  }
                >
                  <Face id={x.id} />
                  <Icon name="close" />
                </button>
              ))}
              {refs.data?.length === 0 && (
                <small>
                  Откройте подтверждённый снимок, чтобы выбрать образец
                </small>
              )}
            </div>
          )}
          <Gallery employee={person.id} />
        </>
      ) : (
        <>
          <div className="filters">
            <input
              type="search"
              placeholder="Имя, код или подразделение"
              aria-label="Поиск по справочнику"
              value={q}
              onChange={(e) => set(e.target.value)}
            />
            {editor && (
              <>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={archived}
                    onChange={(e) => toggle(e.target.checked)}
                  />
                  Включая скрытых
                </label>
                <button className="primary" onClick={() => edit(true)}>
                  <Icon name="plus" />
                  Новая карточка
                </button>
              </>
            )}
          </div>
          <div className="list">
            {people.rows.map((p) => (
              <button key={p.id} onClick={() => pick(p)}>
                <b className="avatar">{p.name[0]}</b>
                <span>
                  {p.name}
                  {p.archived ? " · скрыт" : ""}
                  <small>
                    {p.code} · {p.department}
                  </small>
                </span>
                <span className="end">{p.total} фото</span>
              </button>
            ))}
          </div>
          {!people.rows.length && !people.loading && !people.error && (
            <Empty
              title={q ? "Совпадений нет" : "В справочнике пока пусто"}
              hint={
                editor
                  ? "Создайте карточку здесь или во время разбора групп."
                  : "После публикации здесь появятся подборки."
              }
            />
          )}
          {people.more}
        </>
      )}
      {editing && (
        <EmployeeForm
          person={person}
          close={() => edit(false)}
          done={(r) => {
            edit(false);
            pick(r);
          }}
        />
      )}
    </>
  );
}
export function Gallery({ employee }: { employee?: number }) {
  const { archive, photo } = useScreen();
  const [filters, set] = useState<Record<string, string>>({});
  const images = usePages(
    employee ? "/employees/" + employee + "/photos" : "/photos",
    filters,
  );
  const sets = new Map<string, Row[]>();
  for (const p of images.rows) {
    const ev =
      p.events?.find(
        (x: Row) =>
          (!filters.event || x.id === Number(filters.event)) &&
          (!filters.from || x.day >= filters.from) &&
          (!filters.to || x.day <= filters.to),
      ) || p.events?.[0];
    const key = ev ? ev.title + " · " + pretty(ev.day) : "Вне мероприятий";
    if (!sets.has(key)) sets.set(key, []);
    sets.get(key)!.push(p);
  }
  return (
    <>
      <Filters value={filters} change={set} />
      {Array.from(sets).map(([k, photos]) => (
        <section key={k}>
          <h3>{k}</h3>
          <div className="grid photos">
            {photos.map((p) => (
              <button
                key={p.id}
                disabled={!p.ready}
                onClick={() => photo(p.id, employee)}
              >
                {p.ready ? (
                  <img
                    loading="lazy"
                    src={media(archive, "/photos/" + p.id + "/thumb")}
                    alt={"Снимок " + p.id}
                  />
                ) : p.status === "queued" ? (
                  "Обработка"
                ) : (
                  "Недоступно"
                )}
              </button>
            ))}
          </div>
        </section>
      ))}
      {images.loading
        ? "Загрузка…"
        : !images.rows.length &&
          !images.error && (
            <Empty
              title="Здесь пока нет снимков"
              hint={
                employee
                  ? "Здесь появятся подтверждённые фотографии."
                  : "Загрузите съёмку или измените фильтры."
              }
            />
          )}
      {images.more}
    </>
  );
}
export function Viewer({
  id,
  employee,
  close,
}: {
  id: number;
  employee?: number;
  close: () => void;
}) {
  const { archive, group, note } = useScreen();
  const base = "/photos/" + id,
    editor = archive.role !== "reader";
  const info = useLoad(base + (employee ? "?employee=" + employee : ""));
  const [zoom, scale] = useState(1),
    [drawing, draw] = useState(false),
    [box, mark] = useState<number[]>(),
    [chosen, choose] = useState<Row>();
  const start = useRef<number[] | undefined>(undefined);
  const { run, busy } = useAction();
  function point(e: PointerEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    return [
      Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
      Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)),
    ];
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    if (!start.current) return;
    const [x, y] = start.current,
      [a, b] = point(e);
    mark([Math.min(x, a), Math.min(y, b), Math.abs(x - a), Math.abs(y - b)]);
  }
  function rect(b: number[]) {
    return {
      left: b[0] * 100 + "%",
      top: b[1] * 100 + "%",
      width: b[2] * 100 + "%",
      height: b[3] * 100 + "%",
    };
  }
  const faces: Row[] = info.data?.faces || [];
  return (
    <Modal title="Просмотр снимка" wide close={close}>
      <div className="row">
        <button
          aria-label="Уменьшить"
          disabled={zoom === 1}
          onClick={() => scale(zoom - 0.5)}
        >
          −
        </button>
        {zoom * 100}%
        <button
          aria-label="Увеличить"
          disabled={zoom >= 4}
          onClick={() => scale(zoom + 0.5)}
        >
          +
        </button>
        {editor && (
          <button
            onClick={() => {
              draw(!drawing);
              mark(undefined);
            }}
          >
            {drawing ? "Отменить выделение" : "Выделить лицо"}
          </button>
        )}
        {archive.original && (
          <a href={media(archive, base + "/original")} download>
            Скачать оригинал
          </a>
        )}
      </div>
      <p className="muted">
        При просмотре группового снимка видны все люди в кадре.
      </p>
      {info.error ? (
        <ErrorBox error={info.error} />
      ) : (
        <div className="viewport">
          <div
            className={"canvas " + (drawing ? "drawing" : "")}
            style={{ width: zoom * 100 + "%" }}
            onPointerDown={(e) => {
              if (drawing) {
                start.current = point(e);
                e.currentTarget.setPointerCapture(e.pointerId);
              }
            }}
            onPointerMove={move}
            onPointerUp={(e) => {
              move(e);
              start.current = undefined;
            }}
            onPointerCancel={() => (start.current = undefined)}
          >
            <img
              src={media(archive, base + "/preview")}
              alt="Кадр"
              draggable={false}
            />
            {faces
              .filter((f) => !employee || !editor || f.employee_id === employee)
              .map((f, i) => (
                <div key={i} style={rect(f.box)} className="rect">
                  <span>{f.name || ""}</span>
                </div>
              ))}
            {box && <div className="rect fresh" style={rect(box)} />}
          </div>
        </div>
      )}
      {drawing && (
        <div className="panel stack">
          <b>Обведите лицо на снимке и выберите сотрудника</b>
          <Picker chosen={chosen} choose={choose} />
          <button
            className="primary"
            disabled={busy || !box}
            onClick={() =>
              run(base + "/manual", { box, employee_id: chosen?.id }, () => {
                draw(false);
                mark(undefined);
                note(chosen ? "Лицо подписано" : "Фрагмент добавлен в разбор");
              })
            }
          >
            {chosen ? "Подписать" : "Добавить без имени"}
          </button>
        </div>
      )}
      {editor &&
        !drawing &&
        faces.map((f) => (
          <div className="row samples" key={f.id}>
            <Face id={f.id} />
            {f.name ? (
              <>
                <b>
                  {f.name} · {f.code}
                </b>
                {f.eligible && (
                  <button
                    onClick={() =>
                      run(
                        "/employees/" + f.employee_id + "/references",
                        { face_id: f.id },
                        undefined,
                        f.approved ? "DELETE" : "POST",
                      )
                    }
                  >
                    {f.approved ? "Отозвать образец" : "Сделать образцом"}
                  </button>
                )}
                <button
                  onClick={() =>
                    confirm("Снять подпись и вернуть лицо в разбор?") &&
                    run("/unassign", {
                      employee_id: f.employee_id,
                      face_ids: [f.id],
                      version: f.version,
                    })
                  }
                >
                  Снять подпись
                </button>
              </>
            ) : (
              <button
                onClick={() => {
                  close();
                  group(f.group_id);
                }}
              >
                Разобрать группу
              </button>
            )}
          </div>
        ))}
      {editor && (
        <div className="row">
          {info.data?.events?.map((e: Row) => (
            <button
              key={e.id}
              onClick={() =>
                confirm(
                  "Убрать фотографию из мероприятия «" +
                    e.title +
                    "»? Она останется в архиве.",
                ) && run(base + "/detach", { event_id: e.id })
              }
            >
              Убрать из «{e.title}»
            </button>
          ))}
        </div>
      )}
      {archive.role === "manager" && (
        <div className="row foot">
          <button
            className="danger"
            onClick={() =>
              confirm("Полностью удалить снимок, лица и образцы из архива?") &&
              run(base, {}, close, "DELETE")
            }
          >
            Удалить из архива
          </button>
        </div>
      )}
    </Modal>
  );
}

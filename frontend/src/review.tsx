import { useState, useRef } from "react";
import {
  useScreen,
  usePages,
  useLoad,
  useAction,
  Filters,
  Empty,
  Face,
  Row,
  Modal,
  Icon,
  pretty,
  ErrorBox,
} from "./shared";
import { Picker } from "./people";
import { range } from "./select.js";

export function Review({ id, back }: { id?: number; back: () => void }) {
  const { group, go } = useScreen(),
    [filter, set] = useState<Record<string, string>>({});
  const groups = usePages("/groups", filter);
  const selected = useLoad("/groups/" + id, !!id, 10000);
  if (id)
    return (
      <>
        <button onClick={back}>
          <Icon name="back" />К группам
        </button>
        {selected.error ? (
          <ErrorBox error={selected.error} retry={() => selected.refetch()} />
        ) : selected.data?.faces.length ? (
          <ReviewGroup
            key={id}
            initial={selected.data!}
            current={selected.data!}
            back={back}
          />
        ) : selected.isLoading ? (
          "Загрузка…"
        ) : (
          <Empty title="Группа уже разобрана" />
        )}
      </>
    );
  return (
    <>
      <Filters value={filter} change={set}>
        <select
          value={filter.state || ""}
          aria-label="Статус"
          onChange={(e) => set({ ...filter, state: e.target.value })}
        >
          <option value="">На разборе</option>
          <option value="deferred">Отложенные</option>
          <option value="all">Все группы</option>
        </select>
        <select
          aria-label="Размер"
          value={filter.min || ""}
          onChange={(e) => set({ ...filter, min: e.target.value })}
        >
          <option value="">Любой размер</option>
          <option value="2">От 2 лиц</option>
          <option value="5">От 5 лиц</option>
          <option value="10">От 10 лиц</option>
        </select>
      </Filters>
      {groups.loading ? (
        "Ищем группы…"
      ) : !groups.rows.length && !groups.error ? (
        <Empty
          title="Групп для разбора пока нет"
          hint="Загрузите съёмку или выделите лицо на снимке вручную."
        >
          <button onClick={() => go("photo")}>Открыть фотографии</button>
        </Empty>
      ) : (
        <div className="grid groups">
          {groups.rows.map((g) => (
            <button key={g.id} onClick={() => group(g.id)}>
              <div className={"cover n" + g.covers.length}>
                {g.covers.map((id: number) => (
                  <Face key={id} id={id} />
                ))}
                <b>{g.total}</b>
              </div>
              <div className="caption">
                {g.title}
                <small>
                  {pretty(g.day)} {g.deferred ? " · Отложено" : ""}
                </small>
              </div>
            </button>
          ))}
        </div>
      )}
      {groups.more}
    </>
  );
}

function ReviewGroup({
  initial,
  current,
  back,
}: {
  initial: Row;
  current: Row;
  back: () => void;
}) {
  const { photo, note } = useScreen();
  const [snapshot, sync] = useState(initial);
  const conflict = current.version !== snapshot.version;
  const g = conflict ? snapshot : current;
  const faces: Row[] = g.faces,
    ids = faces.map((f) => f.id);
  const first = faces[0];
  const [manualChoice, setChoice] = useState<Row | null>();
  const choose = (value?: Row) => setChoice(value ?? null);
  const chosen: Row | undefined =
    manualChoice === undefined
      ? g.candidate_id
        ? { ...first, id: first.candidate_id }
        : undefined
      : (manualChoice ?? undefined);
  const [selected, set] = useState(ids),
    anchor = useRef(0);
  const [merging, merge] = useState(false);
  const targets = usePages(
    "/groups",
    { event: String(g.event_id), state: "all" },
    merging,
  );
  const { busy, run } = useAction();

  const decide = (action: string, target?: Row) => {
    const names: Record<string, string> = {
      assign: "Подписать выбранные лица",
      split: "Отделить выбранные лица",
      merge: "Перенести в другую группу",
      reject: "Отклонить кандидата",
      ignore: "Исключить из подбора",
      defer: "Отложить группу",
      resume: "Вернуть в разбор",
    };
    const list = ["defer", "resume"].includes(action) ? ids : selected;
    if (
      !confirm(
        names[action] +
          " (" +
          list.length +
          ")" +
          (["assign", "reject"].includes(action) ? " · " + chosen?.name : "") +
          "?",
      )
    )
      return;
    run(
      "/groups/" +
        g.id +
        "/" +
        (["split", "merge"].includes(action) ? action : "decisions"),
      {
        action,
        face_ids: list,
        group_version: g.version,
        employee_id: chosen?.id,
        target_id: target?.id,
        target_version: target?.version,
      },
      () => {
        back();
        note(
          "Готово. Обработано лиц — " +
            list.length +
            ". Отменить можно в истории.",
        );
      },
    );
  };
  function toggle(i: number, shift: boolean) {
    set(range(selected, ids, i, anchor.current, shift));
    if (!shift) anchor.current = i;
  }
  return (
    <>
      <div className="heading">
        <h2>{g.title}</h2>
        <span>{pretty(g.day)}</span>
      </div>
      {conflict && (
        <div className="warning">
          Состав группы изменился.{" "}
          <button
            onClick={() => {
              sync(current);
              set(
                selected.filter((id) =>
                  current.faces.some((f: Row) => f.id === id),
                ),
              );
              anchor.current = 0;
              choose(undefined);
            }}
          >
            Обновить и проверить выделение
          </button>
        </div>
      )}
      <div className="split">
        <div>
          <div className="row tools">
            <strong>
              Выбрано {selected.length} из {ids.length}
            </strong>
            <button
              className="link"
              onClick={() => set(selected.length === ids.length ? [] : ids)}
            >
              {selected.length === ids.length ? "Снять всё" : "Выбрать всё"}
            </button>
            <small>Shift для диапазона</small>
          </div>
          <div className="grid fragments">
            {faces.map((f, i) => (
              <div className="fragment" key={f.id}>
                <button
                  className="face"
                  aria-label={"Лицо " + (i + 1)}
                  aria-pressed={selected.includes(f.id)}
                  onClick={(e) => toggle(i, e.shiftKey)}
                  onKeyDown={(e) => {
                    if (e.shiftKey && e.key === " ") {
                      e.preventDefault();
                      toggle(i, true);
                    }
                  }}
                >
                  <Face id={f.id} />
                  <span>
                    {selected.includes(f.id) && <Icon name="check" />}
                  </span>
                </button>
                {f.candidate_id && (
                  <button
                    className="link"
                    onClick={() => choose({ ...f, id: f.candidate_id })}
                  >
                    {!g.candidate_id ? "Проверить · " : ""}
                    {f.name}
                  </button>
                )}
                {f.quality < 0.35 && <small>Низкая чёткость</small>}
                <button className="link" onClick={() => photo(f.photo_id)}>
                  Кадр ↗
                </button>
              </div>
            ))}
          </div>
        </div>
        <aside className="panel stack">
          <h3>Сотрудник</h3>
          {g.candidate_id && chosen?.id === g.candidate_id && (
            <small>
              Все фрагменты похожи на утверждённые образцы. Проверьте выбор.
            </small>
          )}
          <Picker chosen={chosen} choose={choose} />
          <fieldset
            className="stack"
            disabled={busy || conflict || !selected.length}
          >
            <button
              disabled={!chosen}
              className="primary"
              onClick={() => decide("assign")}
            >
              Подписать ({selected.length})
            </button>
            {chosen && (
              <button onClick={() => decide("reject")}>
                Не этот сотрудник
              </button>
            )}
            <button
              disabled={selected.length === ids.length}
              onClick={() => decide("split")}
            >
              Отделить в новую группу
            </button>
            <button onClick={() => merge(true)}>Объединить с группой</button>
            <button onClick={() => decide("ignore")}>Не учитывать</button>
          </fieldset>
          <button
            disabled={busy || conflict}
            onClick={() => decide(g.deferred ? "resume" : "defer")}
          >
            {g.deferred ? "Взять в работу" : "Отложить группу"}
          </button>
        </aside>
      </div>
      {merging && (
        <Modal title="Выберите группу" close={() => merge(false)}>
          <div className="choices samples">
            {targets.rows
              .filter((x) => x.id !== g.id)
              .map((t) => (
                <button
                  disabled={busy || conflict}
                  key={t.id}
                  onClick={() => decide("merge", t)}
                >
                  <Face id={t.covers[0]} />
                  {t.title} · {t.total}
                </button>
              ))}
            {targets.rows.length < 2 && !targets.loading && (
              <p>Других групп в этом мероприятии нет.</p>
            )}
            {targets.more}
          </div>
        </Modal>
      )}
    </>
  );
}

import { useQuery } from "@tanstack/react-query";
import {
  call,
  useScreen,
  useAction,
  usePages,
  useLoad,
  roles,
  Row,
  form,
  ErrorBox,
  Empty,
} from "./shared";

type Usage = {
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  mount: "bind" | "volume";
};

function bytes(value: number) {
  const units = ["Б", "КиБ", "МиБ", "ГиБ", "ТиБ", "ПиБ"];
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  return (
    value.toLocaleString("ru-RU", { maximumFractionDigits: 1 }) +
    " " +
    units[unit]
  );
}

export function StoragePanel() {
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["/storage"],
    queryFn: () => call<Usage>("/storage"),
    refetchInterval: 60000,
    refetchOnWindowFocus: true,
  });
  const reserved = data
    ? data.total_bytes - data.used_bytes - data.free_bytes
    : 0;
  return (
    <section className="panel stack storage" aria-label="Диск фотоархива">
      <div className="row between">
        <h3>Диск фотоархива</h3>
        <button disabled={isFetching} onClick={() => void refetch()}>
          {isFetching ? "Обновляем…" : "Обновить"}
        </button>
      </div>
      {error ? (
        <ErrorBox error={error} />
      ) : data ? (
        <>
          <div className="usage">
            <div>
              <small>Занято на диске</small>
              <strong>{bytes(data.used_bytes)}</strong>
            </div>
            <div>
              <small>Доступно приложению</small>
              <strong>{bytes(data.free_bytes)}</strong>
            </div>
            <div>
              <small>Всего</small>
              <strong>{bytes(data.total_bytes)}</strong>
            </div>
          </div>
          <progress
            aria-label="Занято на диске"
            value={data.used_bytes}
            max={data.total_bytes || 1}
          />
          <small>
            {data.mount === "bind" ? "Папка на сервере" : "Том Docker media"} ·
            Общее хранилище всех архивов. Учтены все файлы на диске, включая
            данные других приложений.
            {reserved > 0 &&
              " Зарезервировано системой " + bytes(reserved) + "."}
          </small>
        </>
      ) : (
        <small>Проверяем свободное место…</small>
      )}
    </section>
  );
}

const actions: Record<string, string> = {
  event: "Создание мероприятия",
  import: "Создание пакета импорта",
  retry: "Повтор обработки",
  employee: "Изменение справочника",
  archive: "Создание архива",
  assign: "Подпись",
  manual: "Ручное выделение",
  unassign: "Снятие подписи",
  undo: "Отмена действия",
  ignore: "Исключение",
  reject: "Отклонение кандидата",
  split: "Разделение",
  merge: "Объединение",
  defer: "Отложенная группа",
  resume: "Возврат в разбор",
  reference: "Добавление образца",
  revoke: "Отзыв образца",
  membership: "Изменение прав",
  settings: "Настройки",
  delete_photo: "Удаление снимка",
  delete_employee: "Удаление профиля",
  delete_face: "Удаление лица",
  detach: "Отвязка от мероприятия",
};
export function History() {
  const items = usePages("/history"),
    { run, busy } = useAction();
  return (
    <>
      <div className="list">
        {items.rows.map((x) => (
          <div key={x.id} className="row">
            <span>
              {actions[x.action]} {x.employee} {x.total ? " · " + x.total : ""}
              <small>
                {x.actor} · {new Date(x.created).toLocaleString("ru-RU")}
              </small>
            </span>
            {x.undone ? (
              <small className="end">Отменено</small>
            ) : (
              x.can_undo && (
                <button
                  className="end"
                  disabled={busy}
                  onClick={() =>
                    confirm("Отменить действие «" + actions[x.action] + "»?") &&
                    run("/decisions/" + x.id + "/undo")
                  }
                >
                  Отменить
                </button>
              )
            )}
          </div>
        ))}
      </div>
      {!items.loading && !items.rows.length && <Empty title="История пуста" />}
      {items.more}
    </>
  );
}
const days: Record<string, string> = {
  photo_days: "Оригиналы",
  unknown_days: "Неподписанные лица",
  audit_days: "Журнал",
  quarantine_days: "Карантин",
  backup_days: "Резервные копии",
};
export function Settings() {
  const settings = useLoad("/settings"),
    people = useLoad<Row[]>("/members"),
    { note, username } = useScreen(),
    { run, busy } = useAction();
  const error = settings.error || people.error;
  if (error) return <ErrorBox error={error} />;
  return (
    <div className="stack">
      {settings.data && (
        <form
          className="panel stack"
          onSubmit={(e) => {
            const d = form(e);
            if (
              confirm(
                "Применить настройки? При ближайшей очистке данные старше заданных сроков будут удалены.",
              )
            )
              run("/settings", { ...d, analysis: d.analysis === "on" }, () =>
                note("Настройки сохранены"),
              );
          }}
        >
          <h3>Обработка и хранение</h3>
          <label className="row">
            <input
              type="checkbox"
              name="analysis"
              defaultChecked={settings.data.analysis}
            />
            Разрешить автоматический анализ лиц в этом архиве
          </label>
          <small>
            Только для разрешённых материалов. Для ранее загруженных снимков
            анализ запускается вручную из пакета.
          </small>
          <div className="row">
            {Object.entries(days).map(([k, v]) => (
              <label key={k}>
                {v}
                <input
                  type="number"
                  placeholder="Дней"
                  min="1"
                  max="36500"
                  required={k === "quarantine_days"}
                  name={k}
                  defaultValue={settings.data?.[k] || ""}
                />
              </label>
            ))}
          </div>
          <small>
            Пустое поле оставляет данные без автоматического удаления. Срок
            резервных копий применяется при запуске скрипта копирования.
          </small>
          <button className="primary" disabled={busy}>
            Сохранить настройки
          </button>
        </form>
      )}
      <div className="panel stack">
        <h3>Участники архива</h3>
        <form
          className="row"
          onSubmit={(e) => {
            const d = form(e);
            run("/members", { ...d, original: d.original === "on" }, () =>
              note("Права обновлены"),
            );
          }}
        >
          <input name="username" placeholder="Логин пользователя" required />
          <select name="role" defaultValue="reader">
            {Object.entries(roles).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <label className="row">
            <input type="checkbox" name="original" />
            Скачивание оригиналов
          </label>
          <button disabled={busy}>Назначить права</button>
        </form>
        <div className="list">
          {people.data?.map((x) => (
            <div className="row" key={x.username}>
              <b>{x.username}</b> {roles[x.role]}{" "}
              {x.original ? " · оригиналы разрешены" : ""}
              {x.username !== username && (
                <button
                  className="end"
                  onClick={() =>
                    confirm("Закрыть доступ участнику?") &&
                    run("/members", { username: x.username, role: "remove" })
                  }
                >
                  Убрать
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Button, ErrorNote, Input, PageHeader, Panel } from "../components/ui";
import { api, del, post, type LinkCode, type Subscription } from "../lib/api";
import { dateTime } from "../lib/format";
import { useSession } from "../lib/session";

const notifyText: Record<string, string> = {
  customer_detected: "новый покупатель",
  customer_left_view: "покупатель пропал из кадра",
};

function TelegramPanel() {
  const { store, canManage, system } = useSession();
  const client = useQueryClient();
  const [code, setCode] = useState<LinkCode | null>(null);
  const subs = useQuery({
    queryKey: ["subscriptions", store?.id],
    queryFn: () => api<Subscription[]>(`/api/v1/stores/${store!.id}/telegram/subscriptions`),
    enabled: Boolean(store),
  });
  const newCode = useMutation({
    mutationFn: () => post<LinkCode>(`/api/v1/stores/${store!.id}/telegram/link-codes`),
    onSuccess: setCode,
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/v1/telegram/subscriptions/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["subscriptions"] }),
  });

  if (!store) {
    return (
      <Panel title="Telegram">
        <p className="text-sm text-muted">Выберите магазин в меню слева, чтобы управлять уведомлениями.</p>
      </Panel>
    );
  }

  return (
    <Panel title="Telegram">
      <p className="text-sm text-muted">
        {system?.telegram_enabled
          ? `Бот${system.telegram_bot ? ` @${system.telegram_bot}` : ""} запущен.`
          : "Бот выключен: укажите SVB_TELEGRAM_BOT_TOKEN в .env и перезапустите Backend."}{" "}
        Каждый сотрудник подключается своим одноразовым кодом.
      </p>

      {canManage && (
        <div className="mt-4">
          <Button kind="primary" onClick={() => newCode.mutate()} disabled={newCode.isPending}>
            Выдать код подключения
          </Button>
          <ErrorNote error={newCode.error} />
          {code && (
            <div className="mt-4 rounded-lg border border-line bg-tile p-4">
              <div className="text-[28px] font-semibold tracking-wider">{code.code}</div>
              <p className="mt-1 text-sm text-muted">
                Одноразовый, действует до {dateTime(code.expires_at)}. Отправьте его боту, в группе —
                командой /link {code.code}.
              </p>
              {code.deep_link && (
                <a href={code.deep_link} target="_blank" rel="noreferrer" className="mt-2 inline-block text-sm font-medium text-pine hover:underline">
                  Открыть в Telegram
                </a>
              )}
            </div>
          )}
        </div>
      )}

      <h3 className="mt-6 text-sm font-semibold">Подключённые чаты</h3>
      {subs.data?.length ? (
        <ul className="mt-2 divide-y divide-line rounded-lg border border-line">
          {subs.data.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div>
                <div className="text-[15px]">{s.chat_title}</div>
                <div className="text-sm text-muted">
                  {s.chat_type === "private" ? "Личный чат" : "Группа"}, уведомления:{" "}
                  {s.notify_types.map((t) => notifyText[t] ?? t).join(", ") || "выключены"}
                </div>
              </div>
              {canManage && (
                <Button kind="danger" onClick={() => remove.mutate(s.id)} disabled={remove.isPending}>
                  Отключить
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-sm text-muted">Пока ни одного чата.</p>
      )}
    </Panel>
  );
}

function PasswordPanel() {
  const { me } = useSession();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [done, setDone] = useState(false);
  const change = useMutation({
    mutationFn: () => post("/api/v1/auth/password", { current_password: current, new_password: next }),
    onSuccess: () => {
      setDone(true);
      setCurrent("");
      setNext("");
    },
  });

  if (me.id === null) return null;
  function submit(e: FormEvent) {
    e.preventDefault();
    setDone(false);
    change.mutate();
  }
  return (
    <Panel title="Пароль">
      <form onSubmit={submit} className="max-w-sm space-y-3">
        <label className="block space-y-1.5">
          <span className="text-sm font-medium">Текущий пароль</span>
          <Input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required />
        </label>
        <label className="block space-y-1.5">
          <span className="text-sm font-medium">Новый пароль</span>
          <Input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" minLength={8} required />
          <span className="text-xs text-muted">Не короче 8 символов. Другие входы с этим паролем завершатся.</span>
        </label>
        <ErrorNote error={change.error} />
        {done && <p className="text-sm text-pine">Пароль изменён.</p>}
        <Button kind="primary" type="submit" disabled={change.isPending}>Сменить пароль</Button>
      </form>
    </Panel>
  );
}

export function SettingsPage() {
  const { system } = useSession();
  return (
    <>
      <PageHeader title="Настройки" />
      <div className="grid gap-6 xl:grid-cols-2">
        <TelegramPanel />
        <div className="space-y-6">
          <Panel title="Данные и приватность">
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
              <dt className="text-muted">Хранение событий и снимков</dt>
              <dd>{system ? `${system.retention_days} дней, затем удаляются автоматически` : "—"}</dd>
              <dt className="text-muted">Часовой пояс</dt>
              <dd>{system?.timezone ?? "—"}</dd>
              <dt className="text-muted">Версия</dt>
              <dd>{system?.version ?? "—"}</dd>
            </dl>
            <p className="mt-4 text-sm text-muted">
              Система не распознаёт лица и не хранит видео: на сервер попадают только события и по
              одному снимку на событие. Срок хранения меняется в .env (SVB_RETENTION_DAYS).
            </p>
          </Panel>
          <Panel title="Источник видео">
            <p className="text-sm text-muted">
              Веб-камера, видеофайл или IP-камера выбирается в файле .env на компьютере Agent, чтобы
              пароль от камеры не хранился на сервере:
            </p>
            <pre className="mt-3 overflow-x-auto rounded-lg bg-tile p-3 text-xs leading-relaxed">{`SV_SOURCE_TYPE=webcam     # webcam / file / rtsp
SV_VIDEO_FILE=samples\\demo.mp4
SV_RTSP_URL=rtsp://логин:пароль@192.168.1.10:554/stream`}</pre>
            <p className="mt-3 text-sm text-muted">
              Видеофайл можно запустить сначала кнопкой на странице «Наблюдение».
            </p>
          </Panel>
          <PasswordPanel />
        </div>
      </div>
    </>
  );
}

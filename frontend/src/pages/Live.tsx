import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { CustomerTag } from "../components/CustomerTag";
import {
  Button,
  ConnectionBadge,
  Empty,
  ErrorNote,
  Loading,
  PageHeader,
  Panel,
  Select,
  sourceTypeText,
  videoStatus,
} from "../components/ui";
import { api, query, type Camera, type LiveState } from "../lib/api";
import { duration, plural } from "../lib/format";
import { useSession } from "../lib/session";

/** Адреса локального просмотра Agent: видео идёт в браузер напрямую, минуя сервер. */
function agentUrls(liveUrl: string) {
  const url = new URL(liveUrl);
  const token = url.searchParams.get("token") ?? "";
  const base = url.origin;
  const t = `token=${encodeURIComponent(token)}`;
  return {
    stream: `${base}/stream.mjpg?${t}`,
    state: `${base}/state.json?${t}`,
    control: (action: string) => `${base}/control?${t}&action=${action}`,
  };
}

function LiveView({ camera }: { camera: Camera }) {
  const urls = useMemo(() => agentUrls(camera.live_url!), [camera.live_url]);
  const [videoFailed, setVideoFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [streamKey, setStreamKey] = useState(0);

  useEffect(() => setVideoFailed(false), [urls.stream]);

  const state = useQuery({
    queryKey: ["live-state", urls.state],
    queryFn: async () => {
      const response = await fetch(urls.state, { cache: "no-store" });
      if (!response.ok) throw new Error(`Agent ответил ${response.status}`);
      return (await response.json()) as LiveState;
    },
    refetchInterval: 1000,
    retry: false,
  });

  async function control(action: "restart" | "pause" | "resume") {
    setBusy(true);
    try {
      await fetch(urls.control(action), { method: "POST" });
      if (action === "restart") setStreamKey((k) => k + 1);
      // Agent выполняет команду в своём цикле — даём ему мгновение, чтобы кнопки не отставали
      await new Promise((resolve) => setTimeout(resolve, 500));
      await state.refetch();
    } finally {
      setBusy(false);
    }
  }

  const live = state.data;
  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_320px]">
      <div className="overflow-hidden rounded-[var(--radius-panel)] bg-ink">
        {videoFailed ? (
          <div className="flex aspect-video items-center justify-center p-8 text-center text-white/80">
            <div className="max-w-md space-y-2">
              <p className="font-medium text-white">Видео с компьютера Agent не открылось</p>
              <p className="text-sm">
                Просмотр работает на том же компьютере, где запущен Agent. Чтобы смотреть с другого
                устройства в сети, укажите в .env Agent SV_LIVE_HOST=0.0.0.0 и SV_LIVE_PUBLIC_URL.
              </p>
              <Button kind="secondary" onClick={() => { setVideoFailed(false); setStreamKey((k) => k + 1); }}>
                Повторить
              </Button>
            </div>
          </div>
        ) : (
          <img
            key={streamKey}
            src={`${urls.stream}&r=${streamKey}`}
            alt={`Видео: ${camera.name}, рамки вокруг покупателей`}
            className="block aspect-video w-full object-contain"
            onError={() => setVideoFailed(true)}
          />
        )}
      </div>

      <div className="space-y-6">
        <Panel
          title="Сейчас в кадре"
          aside={
            live && (
              <span className="text-sm text-muted">{live.in_view.length}</span>
            )
          }
          padded={false}
        >
          {state.isError ? (
            <p className="px-5 py-6 text-sm text-muted">Нет данных от Agent.</p>
          ) : !live ? (
            <Loading />
          ) : live.in_view.length ? (
            <ul className="divide-y divide-line">
              {live.in_view.map((p) => (
                <li key={p.number} className="flex items-center justify-between px-5 py-2.5">
                  <CustomerTag number={p.number} />
                  <span className="text-sm text-muted">{duration(p.seconds)} в кадре</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-5 py-6 text-sm text-muted">В кадре никого нет.</p>
          )}
        </Panel>

        {live && (
          <Panel title="Камера">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
              <dt className="text-muted">Состояние</dt>
              <dd className="flex items-center gap-2">
                {live.status === "streaming" && <span className="live-pulse size-2 rounded-full bg-alert" aria-hidden />}
                {videoStatus(live.status)}
              </dd>
              <dt className="text-muted">Анализ</dt>
              <dd>{live.paused ? "—" : `${live.fps.toFixed(1)} кадр/с`}</dd>
              <dt className="text-muted">Разрешение</dt>
              <dd>{live.frame_width ? `${live.frame_width}×${live.frame_height}` : "—"}</dd>
              <dt className="text-muted">За сессию</dt>
              <dd>
                {live.customers_session} {plural(live.customers_session, "покупатель", "покупателя", "покупателей")},{" "}
                {live.events} {plural(live.events, "событие", "события", "событий")}
              </dd>
              <dt className="text-muted">Модель</dt>
              <dd className="truncate">{live.detector}</dd>
            </dl>
            <div className="mt-4 flex flex-wrap gap-2">
              {live.paused ? (
                <Button kind="primary" disabled={busy} onClick={() => control("resume")}>Продолжить</Button>
              ) : (
                <Button disabled={busy} onClick={() => control("pause")}>Пауза</Button>
              )}
              {live.can_restart && (
                <Button disabled={busy} onClick={() => control("restart")}>Запустить видео сначала</Button>
              )}
            </div>
            {live.can_restart && (
              <p className="mt-3 text-xs text-muted">
                При перезапуске номера покупателей снова начнутся с №001.
              </p>
            )}
          </Panel>
        )}
      </div>
    </div>
  );
}

export function LivePage() {
  const { storeId } = useSession();
  const cameras = useQuery({
    queryKey: ["cameras", storeId],
    queryFn: () => api<Camera[]>(`/api/v1/cameras${query({ store_id: storeId })}`),
    refetchInterval: 5000,
  });
  const [selected, setSelected] = useState<number | null>(null);

  const list = cameras.data ?? [];
  const camera =
    list.find((c) => c.id === selected) ?? list.find((c) => c.live_url) ?? list[0] ?? null;

  return (
    <>
      <PageHeader title="Наблюдение">
        {list.length > 1 && (
          <Select value={camera?.id ?? ""} onChange={(e) => setSelected(Number(e.target.value))} aria-label="Камера">
            {list.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
        )}
      </PageHeader>
      <ErrorNote error={cameras.error} />
      {cameras.isPending ? (
        <Loading />
      ) : !camera ? (
        <Panel>
          <Empty title="Камер пока нет">
            Камера появится здесь, когда Agent подключится к Backend:{" "}
            <code className="rounded bg-tile px-1">.\scripts\run-agent.ps1</code>
          </Empty>
        </Panel>
      ) : camera.live_url ? (
        <LiveView camera={camera} />
      ) : (
        <Panel>
          <div className="mb-2 flex justify-center">
            <ConnectionBadge connection={camera.connection} />
          </div>
          <Empty title={`${camera.name}: видео недоступно`}>
            {camera.connection === "online"
              ? "Agent работает, но локальный просмотр выключен (SV_LIVE_ENABLED=false) или его порт занят."
              : `Agent для этой камеры сейчас не запущен${camera.source_type ? ` (источник: ${sourceTypeText[camera.source_type] ?? camera.source_type})` : ""}. Запустите .\\scripts\\run-agent.ps1 на компьютере магазина.`}
          </Empty>
        </Panel>
      )}
    </>
  );
}

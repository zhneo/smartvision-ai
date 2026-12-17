import { useQuery } from "@tanstack/react-query";
import { ConnectionBadge, Empty, ErrorNote, Loading, PageHeader, Panel, sourceTypeText, videoStatus } from "../components/ui";
import { api, cameraRoleText, query, type Camera } from "../lib/api";
import { ago } from "../lib/format";
import { useSession } from "../lib/session";

export function CamerasPage() {
  const { storeId, me } = useSession();
  const cameras = useQuery({
    queryKey: ["cameras", storeId],
    queryFn: () => api<Camera[]>(`/api/v1/cameras${query({ store_id: storeId })}`),
    refetchInterval: 5000,
  });
  const storeName = (id: string) => me.stores.find((s) => s.id === id)?.name ?? "";
  const showStore = !storeId && me.stores.length > 1;

  return (
    <>
      <PageHeader title="Камеры" />
      <ErrorNote error={cameras.error} />
      {cameras.isPending ? (
        <Loading />
      ) : !cameras.data?.length ? (
        <Panel>
          <Empty title="Камер пока нет">
            Камера добавляется сама, когда Agent подключается к Backend. Источник видео
            (веб-камера, файл или RTSP) выбирается в .env на компьютере Agent.
          </Empty>
        </Panel>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {cameras.data.map((c) => {
            const online = c.connection === "online";
            return (
              <Panel key={c.id} padded={false}>
                <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
                  <div>
                    <h2 className="text-[17px] font-semibold">{c.name}</h2>
                    <div className="text-sm text-muted">
                      {c.camera_key}
                      {showStore ? `, ${storeName(c.store_id)}` : ""}
                    </div>
                  </div>
                  <div className="text-right">
                    <ConnectionBadge connection={c.connection} />
                    <div className="mt-0.5 text-xs text-muted">сигнал {ago(c.last_heartbeat_at)}</div>
                  </div>
                </div>
                <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 px-5 py-4 text-sm">
                  <dt className="text-muted">Роль</dt>
                  <dd>
                    {c.role ? cameraRoleText[c.role] : "—"}
                    {c.role === "entrance" && <span className="block text-muted">события «вошёл» и «вышел»</span>}
                    {c.role === "checkout" && <span className="block text-muted">событие «подошёл к кассе»</span>}
                    {c.actions_enabled && (
                      <span className="block text-muted">действия с товаром (эксперимент)</span>
                    )}
                  </dd>
                  <dt className="text-muted">Видео</dt>
                  <dd>{online ? videoStatus(c.status) : "—"}</dd>
                  <dt className="text-muted">Разрешение</dt>
                  <dd>{c.frame_width ? `${c.frame_width}×${c.frame_height}` : "—"}</dd>
                  <dt className="text-muted">Анализ</dt>
                  <dd>{online && c.fps !== null ? `${c.fps.toFixed(1)} кадр/с` : "—"}</dd>
                  <dt className="text-muted">Источник</dt>
                  <dd className="min-w-0">
                    {c.source_type ? (sourceTypeText[c.source_type] ?? c.source_type) : "—"}
                    {c.source_label && (
                      <span className="block truncate text-muted" title={c.source_label}>{c.source_label}</span>
                    )}
                  </dd>
                  <dt className="text-muted">Последнее событие</dt>
                  <dd>{ago(c.last_event_at)}</dd>
                </dl>
              </Panel>
            );
          })}
        </div>
      )}
      <p className="mt-4 max-w-[68ch] text-sm text-muted">
        Источник видео и частота анализа задаются в файле .env на компьютере, где работает Agent
        (SV_SOURCE_TYPE, SV_RTSP_URL, SV_TARGET_FPS), там же — роль камеры (SV_CAMERA_ROLE: зал,
        вход или касса). Пароль от IP-камеры на сервер не передаётся.
      </p>
    </>
  );
}

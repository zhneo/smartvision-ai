import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CustomerTag } from "../components/CustomerTag";
import { SnapshotThumb } from "../components/Snapshot";
import {
  Button,
  Empty,
  ErrorNote,
  Experimental,
  Input,
  Loading,
  Modal,
  PageHeader,
  Panel,
  Select,
} from "../components/ui";
import {
  api,
  isExperimental,
  query,
  type Camera,
  type EventItem,
  type EventPage,
  type EventType,
} from "../lib/api";
import { duration, number, time } from "../lib/format";
import { useSession } from "../lib/session";

const PAGE = 24;

function nextDay(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

function EventDetails({ event }: { event: EventItem }) {
  const dwell = event.details.dwell_seconds;
  return (
    <div className="grid gap-0 md:grid-cols-[1fr_280px]">
      <div className="bg-ink">
        {event.snapshot_url ? (
          <img src={event.snapshot_url} alt={`Снимок: ${event.customer_label}`} className="block w-full" />
        ) : (
          <div className="flex aspect-video items-center justify-center text-sm text-white/70">Снимка нет</div>
        )}
      </div>
      <dl className="space-y-3 p-5 text-sm">
        <div>
          <dt className="text-muted">Покупатель</dt>
          <dd className="mt-1"><CustomerTag number={event.customer_number} /></dd>
        </div>
        <div>
          <dt className="text-muted">Событие</dt>
          <dd className="mt-0.5 text-[15px]">{event.type_emoji} {event.type_title}</dd>
          {isExperimental(event) && (
            <dd className="mt-1.5 text-xs text-muted">
              <Experimental /> Определено экспериментально по движению рук — возможна ошибка.
              Конкретный товар не определяется.
            </dd>
          )}
        </div>
        <div>
          <dt className="text-muted">Камера</dt>
          <dd className="mt-0.5">{event.camera_name}</dd>
        </div>
        <div>
          <dt className="text-muted">Время</dt>
          <dd className="mt-0.5">{event.occurred_at_local}</dd>
        </div>
        {event.appearance && (
          <div>
            <dt className="text-muted">Одежда (примерно)</dt>
            <dd className="mt-0.5">{event.appearance}</dd>
          </div>
        )}
        {typeof dwell === "number" && (
          <div>
            <dt className="text-muted">Был в кадре</dt>
            <dd className="mt-0.5">{duration(dwell)}</dd>
          </div>
        )}
        {event.confidence !== null && (
          <div>
            <dt className="text-muted">Уверенность детектора</dt>
            <dd className="mt-0.5">{Math.round(event.confidence * 100)}%</dd>
          </div>
        )}
      </dl>
    </div>
  );
}

export function EventsPage() {
  const { storeId } = useSession();
  const [params, setParams] = useSearchParams();
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<EventItem | null>(null);

  const type = params.get("type") ?? "";
  const cameraId = params.get("camera") ?? "";
  const date = params.get("date") ?? "";
  const customerId = params.get("customer") ?? "";

  function setFilter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
    setOffset(0);
  }

  const types = useQuery({
    queryKey: ["event-types"],
    queryFn: () => api<EventType[]>("/api/v1/event-types"),
    staleTime: Infinity,
  });
  const cameras = useQuery({
    queryKey: ["cameras", storeId],
    queryFn: () => api<Camera[]>(`/api/v1/cameras${query({ store_id: storeId })}`),
  });
  const events = useQuery({
    queryKey: ["events", storeId, type, cameraId, date, customerId, offset],
    queryFn: () =>
      api<EventPage>(
        `/api/v1/events${query({
          store_id: storeId,
          type,
          camera_id: cameraId,
          customer_id: customerId,
          date_from: date ? `${date}T00:00:00` : null,
          date_to: date ? `${nextDay(date)}T00:00:00` : null,
          limit: PAGE,
          offset,
        })}`,
      ),
    placeholderData: keepPreviousData,
    refetchInterval: offset === 0 ? 10_000 : false,
  });

  const page = events.data;
  const filtered = Boolean(type || cameraId || date || customerId);
  return (
    <>
      <PageHeader title="События">
        <Select value={type} onChange={(e) => setFilter("type", e.target.value)} aria-label="Тип события">
          <option value="">Все типы</option>
          {types.data?.filter((t) => t.implemented).map((t) => (
            <option key={t.type} value={t.type}>
              {t.title}
              {t.experimental ? " (эксперимент)" : ""}
            </option>
          ))}
        </Select>
        {(cameras.data?.length ?? 0) > 1 && (
          <Select value={cameraId} onChange={(e) => setFilter("camera", e.target.value)} aria-label="Камера">
            <option value="">Все камеры</option>
            {cameras.data!.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
        )}
        <Input
          type="date"
          value={date}
          onChange={(e) => setFilter("date", e.target.value)}
          aria-label="Дата"
          className="h-9 w-40! text-sm"
        />
        {filtered && (
          <Button kind="ghost" onClick={() => { setParams({}, { replace: true }); setOffset(0); }}>
            Сбросить фильтры
          </Button>
        )}
      </PageHeader>

      {customerId && page?.items[0] && (
        <p className="mb-4 flex items-center gap-2 text-sm text-muted">
          События покупателя <CustomerTag number={page.items[0].customer_number} size="sm" /> ({page.items[0].camera_name})
        </p>
      )}

      <ErrorNote error={events.error} />
      {events.isPending ? (
        <Loading />
      ) : !page?.items.length ? (
        <Panel>
          <Empty title={filtered ? "Ничего не найдено" : "Событий пока нет"}>
            {filtered
              ? "Измените или сбросьте фильтры."
              : "События появятся, когда Agent увидит покупателей в кадре."}
          </Empty>
        </Panel>
      ) : (
        <>
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-4">
            {page.items.map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  onClick={() => setOpen(e)}
                  className="group block w-full overflow-hidden rounded-[var(--radius-panel)] border border-line bg-surface text-left hover:border-pine/50"
                >
                  <div className="relative aspect-[4/3] bg-tile">
                    {e.snapshot_url && (
                      <SnapshotThumb src={e.snapshot_url} bbox={e.bbox} className="size-full" />
                    )}
                    <div className="absolute left-2 top-2">
                      <CustomerTag number={e.customer_number} size="sm" />
                    </div>
                  </div>
                  <div className="space-y-0.5 px-3.5 py-3">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-[15px]">{e.type_emoji} {e.type_title}</span>
                      {isExperimental(e) && <Experimental />}
                    </div>
                    <div className="flex justify-between gap-2 text-sm text-muted">
                      <span className="truncate">{e.camera_name}</span>
                      <time dateTime={e.occurred_at}>{time(e.occurred_at)}</time>
                    </div>
                  </div>
                </button>
              </li>
            ))}
          </ul>
          <div className="mt-6 flex items-center justify-between text-sm text-muted">
            <span>
              {offset + 1}–{offset + page.items.length} из {number(page.total)}
            </span>
            <div className="flex gap-2">
              <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                Новее
              </Button>
              <Button disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>
                Старее
              </Button>
            </div>
          </div>
        </>
      )}

      <Modal open={open !== null} onClose={() => setOpen(null)} title={open?.customer_label ?? ""}>
        {open && <EventDetails event={open} />}
      </Modal>
    </>
  );
}

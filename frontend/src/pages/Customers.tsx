import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { CustomerTag } from "../components/CustomerTag";
import { SnapshotThumb } from "../components/Snapshot";
import { Empty, ErrorNote, Loading, PageHeader, Panel } from "../components/ui";
import { api, query, type Customer } from "../lib/api";
import { duration, plural, time } from "../lib/format";
import { useSession } from "../lib/session";

export function CustomersPage() {
  const { storeId } = useSession();
  const customers = useQuery({
    queryKey: ["customers", storeId],
    queryFn: () => api<Customer[]>(`/api/v1/customers${query({ store_id: storeId })}`),
    refetchInterval: 5000,
  });

  const list = customers.data ?? [];
  const byCamera = new Map<string, Customer[]>();
  for (const c of list) byCamera.set(c.camera_name, [...(byCamera.get(c.camera_name) ?? []), c]);

  return (
    <>
      <PageHeader title="Покупатели" />
      <p className="mb-6 max-w-[68ch] text-sm text-muted">
        Временные номера текущей сессии каждой камеры. Номер не связан с личностью: после
        перезапуска Agent или видео нумерация начинается с №001, а прежние номера остаются только в
        истории событий до срока автоудаления.
      </p>
      <ErrorNote error={customers.error} />
      {customers.isPending ? (
        <Loading />
      ) : !list.length ? (
        <Panel>
          <Empty title="Покупателей в текущей сессии нет">
            Они появятся, когда Agent обнаружит людей в кадре.
          </Empty>
        </Panel>
      ) : (
        <div className="space-y-6">
          {[...byCamera.entries()].map(([camera, items]) => {
            const inView = items.filter((c) => c.in_view).length;
            return (
              <Panel
                key={camera}
                title={camera}
                aside={
                  <span className="text-sm text-muted">
                    {items.length} {plural(items.length, "покупатель", "покупателя", "покупателей")}, в кадре {inView}
                  </span>
                }
                padded={false}
              >
                <ul className="divide-y divide-line">
                  {items.map((c) => (
                    <li key={c.id} className="flex flex-wrap items-center gap-4 px-5 py-3">
                      {c.snapshot_url ? (
                        <SnapshotThumb src={c.snapshot_url} bbox={c.snapshot_bbox} className="h-14 w-24 rounded-md bg-tile" />
                      ) : (
                        <div className="h-14 w-24 rounded-md bg-tile" />
                      )}
                      <CustomerTag number={c.number} dimmed={!c.in_view} />
                      <div className="min-w-[180px] flex-1">
                        <div className="text-[15px]">
                          {c.in_view ? "В кадре" : c.left_view ? "Ушёл из кадра" : "Камера не на связи"}
                          <span className="text-muted">, {duration(c.dwell_seconds)}</span>
                        </div>
                        <div className="text-sm text-muted">
                          {c.appearance ? `Одежда: ${c.appearance}` : "Цвет одежды не определён"}
                        </div>
                      </div>
                      <div className="text-sm text-muted">
                        {c.in_view ? `с ${time(c.first_seen_at)}` : `${time(c.first_seen_at)}–${time(c.last_seen_at)}`}
                      </div>
                      <Link
                        to={`/events?customer=${c.id}`}
                        className="text-sm font-medium text-pine hover:underline"
                      >
                        {c.events_count} {plural(c.events_count, "событие", "события", "событий")}
                      </Link>
                    </li>
                  ))}
                </ul>
              </Panel>
            );
          })}
        </div>
      )}
    </>
  );
}

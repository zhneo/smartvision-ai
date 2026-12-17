import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { CustomerTag } from "../components/CustomerTag";
import { SnapshotThumb } from "../components/Snapshot";
import { ErrorNote, Experimental, Loading, NotYet, PageHeader, Panel } from "../components/ui";
import { api, isExperimental, query, type EventPage, type Summary } from "../lib/api";
import { currentHour, duration, number, plural, time, weekday } from "../lib/format";
import { useSession } from "../lib/session";

function Figure({ value, label, note }: { value: string; label: string; note?: string }) {
  return (
    <div className="px-5 py-4">
      <div className="whitespace-nowrap text-[34px] font-semibold leading-none">{value}</div>
      <div className="mt-2 text-sm text-muted">{label}</div>
      {note && <div className="mt-0.5 text-xs text-muted">{note}</div>}
    </div>
  );
}

const chartTooltip = {
  contentStyle: { borderRadius: 10, border: "1px solid #d5ddd8", fontSize: 13 },
  cursor: { fill: "#e1ede8" },
};

export function OverviewPage() {
  const { storeId, store } = useSession();
  const scope = query({ store_id: storeId });
  const summary = useQuery({
    queryKey: ["summary", storeId],
    queryFn: () => api<Summary>(`/api/v1/stats/summary${scope}`),
    refetchInterval: 15_000,
  });
  const recent = useQuery({
    queryKey: ["events", "recent", storeId],
    queryFn: () => api<EventPage>(`/api/v1/events${query({ store_id: storeId, limit: 8 })}`),
    refetchInterval: 10_000,
  });

  const s = summary.data;
  const nowHour = currentHour();
  const missing = s
    ? [
        s.entered === null && "Вход и выход: нужна камера у входа.",
        s.checkout_approaches === null && "Подходы к кассе: нужна камера над кассой.",
        s.actions === null &&
          "Действия с товаром: экспериментальная функция, включается в Agent (SV_ACTIONS_ENABLED).",
      ].filter((x): x is string => Boolean(x))
    : [];
  return (
    <>
      <PageHeader title={store ? `Сегодня в магазине «${store.name}»` : "Сегодня во всех магазинах"} />
      <ErrorNote error={summary.error} />
      {!s ? (
        summary.isPending && <Loading />
      ) : (
        <div className="space-y-6">
          <Panel padded={false}>
            <div className="grid divide-y divide-line sm:grid-cols-3 sm:divide-x sm:divide-y-0">
              <Figure
                value={number(s.visitors)}
                label={plural(s.visitors, "посетитель", "посетителя", "посетителей")}
                note="по временным номерам, повторы возможны"
              />
              <Figure value={duration(s.avg_dwell_seconds)} label="в среднем в кадре" />
              <Figure value={`${s.cameras_online} из ${s.cameras_total}`} label="камер в сети" />
            </div>
            {(s.entered !== null || s.checkout_approaches !== null || s.actions !== null) && (
              <div className="grid divide-y divide-line border-t border-line sm:grid-cols-3 sm:divide-x sm:divide-y-0">
                {s.entered !== null && (
                  <Figure
                    value={`${number(s.entered)} / ${number(s.exits ?? 0)}`}
                    label="вошли / вышли"
                    note="по камере у входа"
                  />
                )}
                {s.checkout_approaches !== null && (
                  <Figure
                    value={number(s.checkout_approaches)}
                    label={plural(s.checkout_approaches, "подход к кассе", "подхода к кассе", "подходов к кассе")}
                    note="оплата не определяется"
                  />
                )}
                {s.actions !== null && (
                  <Figure value={number(s.actions)} label="действий с товаром" note="экспериментально" />
                )}
              </div>
            )}
            {missing.length > 0 && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line px-5 py-3 text-sm text-muted">
                <NotYet stage={0} label="не настроено" />
                {missing.join(" ")}
              </div>
            )}
          </Panel>

          <div className="grid gap-6 xl:grid-cols-[1.6fr_1fr]">
            <Panel title="Посетители по часам">
              <div className="h-64">
                <ResponsiveContainer>
                  <BarChart data={s.hourly} margin={{ left: -24, right: 4, top: 8 }}>
                    <CartesianGrid vertical={false} stroke="#e6ece8" />
                    <XAxis
                      dataKey="hour"
                      tickFormatter={(h: number) => (h % 3 === 0 ? `${h}:00` : "")}
                      tick={{ fontSize: 12, fill: "#5b6b67" }}
                      axisLine={false}
                      tickLine={false}
                      interval={0}
                    />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "#5b6b67" }} axisLine={false} tickLine={false} />
                    <Tooltip
                      {...chartTooltip}
                      labelFormatter={(h) => `${h}:00–${h}:59`}
                      formatter={(v) => [v, "посетителей"]}
                    />
                    <Bar dataKey="visitors" radius={[4, 4, 0, 0]} fill="#1f6f5c"
                      shape={(props: any) => {
                        const { x, y, width, height, payload } = props;
                        const fill = payload.hour === nowHour ? "#ffc800" : "#1f6f5c";
                        return <rect x={x} y={y} width={width} height={height} rx={3} fill={fill} />;
                      }}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="mt-2 text-xs text-muted">Текущий час выделен жёлтым.</p>
            </Panel>

            <Panel title="Последние 7 дней">
              <div className="h-64">
                <ResponsiveContainer>
                  <BarChart data={s.last_7_days} margin={{ left: -24, right: 4, top: 8 }}>
                    <CartesianGrid vertical={false} stroke="#e6ece8" />
                    <XAxis dataKey="date" tickFormatter={weekday} tick={{ fontSize: 12, fill: "#5b6b67" }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "#5b6b67" }} axisLine={false} tickLine={false} />
                    <Tooltip {...chartTooltip} labelFormatter={(d) => String(d)} formatter={(v) => [v, "посетителей"]} />
                    <Bar dataKey="visitors" fill="#1f6f5c" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
          </div>

          <Panel
            title="Последние события"
            padded={false}
            aside={
              <Link to="/events" className="text-sm font-medium text-pine hover:underline">
                Все события
              </Link>
            }
          >
            {recent.data?.items.length ? (
              <ul className="divide-y divide-line">
                {recent.data.items.map((e) => (
                  <li key={e.id} className="flex items-center gap-4 px-5 py-3">
                    {e.snapshot_url ? (
                      <SnapshotThumb src={e.snapshot_url} bbox={e.bbox} className="h-12 w-20 rounded-md bg-tile" />
                    ) : (
                      <div className="h-12 w-20 rounded-md bg-tile" />
                    )}
                    <CustomerTag number={e.customer_number} size="sm" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-[15px]">{e.type_emoji} {e.type_title}</span>
                        {isExperimental(e) && <Experimental />}
                      </div>
                      <div className="truncate text-sm text-muted">
                        {e.camera_name}
                        {e.appearance ? `, ${e.appearance}` : ""}
                      </div>
                    </div>
                    <time className="text-sm text-muted" dateTime={e.occurred_at}>{time(e.occurred_at)}</time>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="px-5 py-8 text-sm text-muted">
                Событий пока нет. Запустите Agent — события появятся, когда в кадре будут люди.
              </p>
            )}
          </Panel>
        </div>
      )}
    </>
  );
}

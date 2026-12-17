import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { post } from "../lib/api";
import { useSession } from "../lib/session";

const icons: Record<string, string> = {
  overview: "M4 13h6V4H4zm10 7h6v-9h-6zM4 20h6v-4H4zm10-12h6V4h-6z",
  live: "M4 7h11v10H4zm11 3.5 5-3v9l-5-3",
  events: "M5 4h14v16H5zM9 9h6M9 13h6M9 17h3",
  customers: "M7 9.5 12 4l5 5.5v8.5H7zM10.5 13h3",
  cameras: "M4 8h10l6-2v8l-6-2H4zm3 4v6",
  settings: "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21",
};

const nav = [
  { to: "/", label: "Обзор", icon: "overview", end: true },
  { to: "/live", label: "Наблюдение", icon: "live" },
  { to: "/events", label: "События", icon: "events" },
  { to: "/customers", label: "Покупатели", icon: "customers" },
  { to: "/cameras", label: "Камеры", icon: "cameras" },
  { to: "/settings", label: "Настройки", icon: "settings" },
];

function Icon({ name }: { name: string }) {
  return (
    <svg viewBox="0 0 24 24" className="size-[18px] shrink-0" fill="none" aria-hidden>
      <path d={icons[name]} stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-2">
      <img src="/favicon.svg" alt="" className="size-8" />
      <div className="leading-tight">
        <div className="text-[15px] font-semibold">SmartVision AI</div>
        <div className="text-xs text-white/60">видеоаналитика магазина</div>
      </div>
    </div>
  );
}

function StorePicker() {
  const { me, storeId, setStoreId } = useSession();
  if (me.stores.length === 0) return null;
  if (me.stores.length === 1) {
    return <div className="truncate px-2 text-sm text-white/80">{me.stores[0].name}</div>;
  }
  return (
    <label className="block px-2">
      <span className="sr-only">Магазин</span>
      <select
        value={storeId ?? ""}
        onChange={(e) => setStoreId(e.target.value || null)}
        className="h-9 w-full rounded-lg border border-white/15 bg-white/10 px-2.5 text-sm text-white"
      >
        <option value="" className="text-ink">Все магазины</option>
        {me.stores.map((s) => (
          <option key={s.id} value={s.id} className="text-ink">
            {s.name}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Layout() {
  const { me } = useSession();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);

  async function logout() {
    await post("/api/v1/auth/logout").catch(() => undefined);
    client.clear();
    client.setQueryData(["me"], null);
  }

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[240px_1fr]">
      <div className="flex items-center justify-between bg-pine-dark px-4 py-3 text-white lg:hidden">
        <Brand />
        <button
          type="button"
          className="rounded-lg px-3 py-1.5 text-sm hover:bg-white/10"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
        >
          Меню
        </button>
      </div>

      <aside
        className={`${open ? "flex" : "hidden"} flex-col gap-6 bg-pine-dark px-3 py-5 text-white lg:sticky lg:top-0 lg:flex lg:h-screen`}
      >
        <div className="hidden lg:block">
          <Brand />
        </div>
        <StorePicker />
        <nav className="flex flex-col gap-0.5" aria-label="Разделы">
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              onClick={() => setOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-[15px] transition-colors ${
                  isActive ? "bg-white text-pine-dark font-medium" : "text-white/80 hover:bg-white/10 hover:text-white"
                }`
              }
            >
              <Icon name={item.icon} />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto border-t border-white/15 px-2 pt-4">
          <div className="truncate text-sm font-medium">{me.name}</div>
          <div className="truncate text-xs text-white/60">
            {me.is_admin ? "Администратор" : me.email}
          </div>
          <button
            type="button"
            onClick={logout}
            className="mt-3 text-sm text-white/80 underline-offset-4 hover:text-white hover:underline"
          >
            Выйти
          </button>
        </div>
      </aside>

      <main className="mx-auto w-full max-w-[1280px] px-4 py-6 sm:px-8 sm:py-8">
        <Outlet />
      </main>
    </div>
  );
}

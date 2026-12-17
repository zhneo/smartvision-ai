// Форматирование времени и чисел. Время показывается в часовом поясе магазина.

let zone = "Asia/Almaty";
export function setTimeZone(tz: string) {
  zone = tz;
}

const cache = new Map<string, Intl.DateTimeFormat>();
function fmt(options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = zone + JSON.stringify(options);
  let formatter = cache.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat("ru-RU", { timeZone: zone, ...options });
    cache.set(key, formatter);
  }
  return formatter;
}

export function time(iso: string | null | undefined): string {
  if (!iso) return "—";
  return fmt({ hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(iso));
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  const today = fmt({ dateStyle: "short" }).format(new Date());
  const day = fmt({ dateStyle: "short" }).format(date);
  const clock = fmt({ hour: "2-digit", minute: "2-digit" }).format(date);
  return day === today ? `сегодня, ${clock}` : `${day}, ${clock}`;
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "никогда";
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 10) return "только что";
  if (seconds < 60) return `${Math.round(seconds)} с назад`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} мин назад`;
  return dateTime(iso);
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.round(seconds);
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes >= 60) return `${Math.floor(minutes / 60)} ч ${minutes % 60} мин`;
  if (minutes) return `${minutes} мин ${rest} с`;
  return `${rest} с`;
}

export function weekday(isoDate: string): string {
  const date = new Date(`${isoDate}T12:00:00Z`);
  return new Intl.DateTimeFormat("ru-RU", { weekday: "short", timeZone: "UTC" }).format(date);
}

export const number = (n: number) => new Intl.NumberFormat("ru-RU").format(n);

export function plural(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
  return many;
}

/** Текущий час в часовом поясе магазина. */
export function currentHour(): number {
  return Number(fmt({ hour: "2-digit", hourCycle: "h23" }).format(new Date()));
}

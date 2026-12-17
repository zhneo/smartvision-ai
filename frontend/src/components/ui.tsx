import { useEffect, type ReactNode } from "react";

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.01em]">{title}</h1>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

export function Panel({
  title,
  aside,
  children,
  className = "",
  padded = true,
}: {
  title?: string;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
  padded?: boolean;
}) {
  return (
    <section className={`rounded-[var(--radius-panel)] border border-line bg-surface ${className}`}>
      {title && (
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
          <h2 className="text-[15px] font-semibold">{title}</h2>
          {aside}
        </div>
      )}
      <div className={padded ? "p-5" : ""}>{children}</div>
    </section>
  );
}

type ButtonKind = "primary" | "secondary" | "ghost" | "danger";

const buttonKinds: Record<ButtonKind, string> = {
  primary: "bg-pine text-white hover:bg-pine-dark",
  secondary: "border border-line bg-surface text-ink hover:border-pine/50",
  ghost: "text-pine hover:bg-pine-soft",
  danger: "border border-line bg-surface text-alert hover:border-alert/50",
};

export function Button({
  kind = "secondary",
  className = "",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { kind?: ButtonKind }) {
  return (
    <button
      type="button"
      {...props}
      className={`inline-flex h-9 items-center justify-center gap-2 rounded-lg px-3.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${buttonKinds[kind]} ${className}`}
    />
  );
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      {...props}
      className={`h-9 rounded-lg border border-line bg-surface px-3 text-sm text-ink ${props.className ?? ""}`}
    />
  );
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={`h-10 w-full rounded-lg border border-line bg-surface px-3 text-[15px] text-ink placeholder:text-muted/70 ${props.className ?? ""}`}
    />
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-6 py-12 text-center">
      <p className="text-[15px] font-medium">{title}</p>
      {children && <div className="mx-auto mt-2 max-w-md text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const text = error instanceof Error ? error.message : String(error);
  return (
    <p role="alert" className="rounded-lg bg-alert-soft px-4 py-3 text-sm text-alert">
      {text}
    </p>
  );
}

export function Loading() {
  return <p className="px-5 py-10 text-center text-sm text-muted">Загрузка…</p>;
}

const connectionStyles = {
  online: { dot: "bg-pine", text: "В сети" },
  offline: { dot: "bg-alert", text: "Нет связи" },
  unknown: { dot: "bg-line", text: "Ещё не подключалась" },
} as const;

export function ConnectionBadge({ connection }: { connection: keyof typeof connectionStyles }) {
  const style = connectionStyles[connection];
  return (
    <span className="inline-flex items-center gap-2 text-sm">
      <span className={`size-2 rounded-full ${style.dot}`} aria-hidden />
      {style.text}
    </span>
  );
}

/** Метка для того, что система пока не умеет (честно, как требует ТЗ). */
export function NotYet({ stage = 5, label }: { stage?: number; label?: string }) {
  return (
    <span className="rounded-md bg-tile px-2 py-0.5 text-xs font-medium text-muted">
      {label ?? `этап ${stage}`}
    </span>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/55 p-4"
      onClick={onClose}
      role="presentation"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="max-h-[92vh] w-full max-w-4xl overflow-auto rounded-[var(--radius-panel)] bg-surface"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <h2 className="text-[15px] font-semibold">{title}</h2>
          <Button kind="ghost" onClick={onClose} aria-label="Закрыть">
            Закрыть
          </Button>
        </div>
        {children}
      </div>
    </div>
  );
}

const statusText: Record<string, string> = {
  streaming: "Видео идёт",
  connecting: "Подключение",
  reconnecting: "Переподключение",
  paused: "Пауза",
  finished: "Видео закончилось",
  error: "Ошибка источника",
};

export function videoStatus(status: string | null | undefined): string {
  return status ? (statusText[status] ?? status) : "—";
}

export const sourceTypeText: Record<string, string> = {
  webcam: "Веб-камера",
  file: "Видеофайл",
  rtsp: "IP-камера (RTSP)",
};

/** Метка экспериментального события. */
export function Experimental() {
  return (
    <span
      className="rounded-md bg-tag/25 px-1.5 py-0.5 text-xs font-medium text-ink"
      title="Экспериментальное определение действий: возможна ошибка"
    >
      эксперимент
    </span>
  );
}

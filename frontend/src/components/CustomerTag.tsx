// Номер покупателя в виде янтарного ценника — тот же цвет, что рамка на снимках и видео.

interface Props {
  number: number;
  size?: "sm" | "md" | "lg";
  dimmed?: boolean;
}

const sizes = {
  sm: "text-xs pl-3 pr-2 py-0.5",
  md: "text-sm pl-3.5 pr-2.5 py-1",
  lg: "text-lg pl-4 pr-3 py-1.5",
};

export function CustomerTag({ number, size = "md", dimmed = false }: Props) {
  const label = `№${String(number).padStart(3, "0")}`;
  return (
    <span
      className={`customer-tag inline-flex items-center font-semibold leading-none ${sizes[size]} ${
        dimmed ? "bg-line text-muted" : "bg-tag text-tag-ink"
      }`}
      title={`Покупатель ${label} — временный номер в текущей сессии камеры`}
    >
      {label}
    </span>
  );
}

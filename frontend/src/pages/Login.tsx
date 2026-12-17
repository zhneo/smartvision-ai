import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { CustomerTag } from "../components/CustomerTag";
import { Button, ErrorNote, Input } from "../components/ui";
import { post, type Me } from "../lib/api";

export function LoginPage() {
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await post<Me>("/api/v1/auth/login", { email, password });
      client.setQueryData(["me"], me);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <div className="relative hidden flex-col justify-between overflow-hidden bg-pine-dark p-12 text-white lg:flex">
        <div className="flex items-center gap-3">
          <img src="/favicon.svg" alt="" className="size-10" />
          <span className="text-lg font-semibold">SmartVision AI</span>
        </div>
        <div className="max-w-md">
          {/* Сцена: так выглядит покупатель в системе — рамка и ценник с временным номером */}
          <div className="mb-10 flex items-end gap-5" aria-hidden>
            {[1, 2, 3].map((n) => (
              <div key={n} className="flex flex-col items-start gap-2">
                <CustomerTag number={n} size={n === 2 ? "lg" : "md"} />
                <div
                  className={`border-2 border-tag ${n === 2 ? "h-40 w-20" : "h-28 w-14 opacity-60"}`}
                />
              </div>
            ))}
          </div>
          <p className="text-[28px] font-semibold leading-snug">
            Кто в зале, сколько покупателей за день и что происходит у полок.
          </p>
          <p className="mt-4 text-white/70">
            Система не распознаёт лица и не устанавливает личность. Номер покупателя временный и
            живёт только в текущей сессии камеры.
          </p>
        </div>
        <p className="text-sm text-white/50">Видео остаётся на компьютере магазина.</p>
      </div>

      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-5">
          <div>
            <h1 className="text-[28px] font-semibold">Вход</h1>
            <p className="mt-1 text-sm text-muted">Доступ выдаёт администратор SmartVision.</p>
          </div>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Логин или e-mail</span>
            <Input
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              autoFocus
              required
            />
          </label>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Пароль</span>
            <Input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          <ErrorNote error={error} />
          <Button kind="primary" type="submit" disabled={busy} className="h-10 w-full">
            {busy ? "Вход…" : "Войти"}
          </Button>
          <p className="text-xs leading-relaxed text-muted">
            Первый вход: логин <b>admin</b>, пароль показан при установке. Новый пароль:{" "}
            <code className="rounded bg-tile px-1">python -m smartvision_backend set-password admin</code>
          </p>
        </form>
      </div>
    </div>
  );
}

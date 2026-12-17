import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import { SessionProvider, useMe } from "./lib/session";
import { CamerasPage } from "./pages/Cameras";
import { CustomersPage } from "./pages/Customers";
import { EventsPage } from "./pages/Events";
import { LivePage } from "./pages/Live";
import { LoginPage } from "./pages/Login";
import { OverviewPage } from "./pages/Overview";
import { SettingsPage } from "./pages/Settings";

export function App() {
  const me = useMe();
  if (me.isPending) return <Loading />;
  if (!me.data) return <LoginPage />;
  return (
    <SessionProvider me={me.data}>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<OverviewPage />} />
            <Route path="live" element={<LivePage />} />
            <Route path="events" element={<EventsPage />} />
            <Route path="customers" element={<CustomersPage />} />
            <Route path="cameras" element={<CamerasPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </SessionProvider>
  );
}

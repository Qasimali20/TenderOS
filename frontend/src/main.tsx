import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";

import { ApiError } from "@/api/client";
import { RequireSession, SessionProvider } from "@/app/session";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Layout } from "@/components/Layout";
import { Spinner } from "@/components/ui";
import "@fontsource-variable/inter";
import "@fontsource/instrument-serif/400.css";
import "@fontsource/instrument-serif/400-italic.css";
import "./index.css";

const Landing = lazy(() => import("@/pages/Landing"));
const SignIn = lazy(() => import("@/pages/Auth").then((m) => ({ default: m.SignIn })));
const Register = lazy(() => import("@/pages/Auth").then((m) => ({ default: m.Register })));
const Overview = lazy(() => import("@/pages/Overview"));
const Discovery = lazy(() => import("@/pages/Discovery"));
const Workbench = lazy(() => import("@/pages/Workbench"));
const BidStudio = lazy(() => import("@/pages/BidStudio"));
const EvaluationRoom = lazy(() => import("@/pages/EvaluationRoom"));
const AgentControl = lazy(() => import("@/pages/AgentControl"));
const Audit = lazy(() => import("@/pages/Audit"));
const MarketBI = lazy(() => import("@/pages/MarketBI"));
const Organisations = lazy(() => import("@/pages/Organisations"));
const Organisation = lazy(() => import("@/pages/Organisation"));
const System = lazy(() => import("@/pages/System"));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      // Authorisation and not-found answers are final; only transient failures are retried.
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
    },
  },
});

function Workspace() {
  const { pathname } = useLocation();
  return (
    <RequireSession>
      <Layout><ErrorBoundary resetKey={pathname}><Suspense fallback={<Spinner />}><Outlet /></Suspense></ErrorBoundary></Layout>
    </RequireSession>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <SessionProvider>
          <ErrorBoundary><Suspense fallback={<div className="grid h-screen place-items-center"><Spinner /></div>}>
            <Routes>
              <Route path="/" element={<Landing />} />
              <Route path="/login" element={<SignIn />} />
              <Route path="/register" element={<Register />} />
              <Route path="/app" element={<Workspace />}>
                <Route index element={<Overview />} />
                <Route path="discovery" element={<Discovery />} />
                <Route path="insights" element={<MarketBI />} />
                <Route path="workbench/:tenderId?" element={<Workbench />} />
                <Route path="bid-studio/:tenderId?" element={<BidStudio />} />
                <Route path="evaluation/:tenderId?" element={<EvaluationRoom />} />
                <Route path="agents/:workflowId?" element={<AgentControl />} />
                <Route path="audit" element={<Audit />} />
                <Route path="organisation" element={<Organisation />} />
                <Route path="organisations" element={<Organisations />} />
                <Route path="system" element={<System />} />
                <Route path="*" element={<Navigate to="/app" replace />} />
              </Route>
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense></ErrorBoundary>
        </SessionProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);

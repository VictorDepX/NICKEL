import { lazy, Suspense, type ReactNode } from "react";
import { HashRouter, Route, Routes, useLocation } from "react-router";
import { ErrorBoundary, RouteFallback } from "@/components/error-boundary";
import { AppShell } from "@/components/app-shell";
import { Toaster } from "@/components/ui/sonner";
import Inicio from "@/routes/inicio";

// Início vem no pacote principal (é a primeira tela); as outras rotas carregam sob demanda.
const Conversa = lazy(() => import("@/routes/conversa"));
const Workspace = lazy(() => import("@/routes/workspace"));
const Pastas = lazy(() => import("@/routes/pastas"));
const Rotinas = lazy(() => import("@/routes/rotinas"));
const Lembretes = lazy(() => import("@/routes/lembretes"));
const Memoria = lazy(() => import("@/routes/memoria"));
const Monitor = lazy(() => import("@/routes/monitor"));
const Configuracoes = lazy(() => import("@/routes/configuracoes"));
const Conectores = lazy(() => import("@/routes/conectores"));

/** Enquanto a rota carrega: só o fundo, sem texto nem salto de layout. */
export function Lazy({ children }: { children: ReactNode }) {
  // A chave por rota zera a falha: o react-router reaproveita esta instância entre rotas.
  const { pathname } = useLocation();
  return (
    <ErrorBoundary key={pathname} fallback={<RouteFallback />}>
      <Suspense fallback={<div aria-busy="true" className="min-h-svh bg-background" />}>{children}</Suspense>
    </ErrorBoundary>
  );
}

export default function App() {
  return (
    <HashRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Inicio />} />
          <Route path="conversa" element={<Lazy><Conversa /></Lazy>} />
          <Route path="conversa/:chat" element={<Lazy><Conversa /></Lazy>} />
          <Route path="workspaces/:id" element={<Lazy><Workspace /></Lazy>} />
          <Route path="pastas" element={<Lazy><Pastas /></Lazy>} />
          <Route path="rotinas" element={<Lazy><Rotinas /></Lazy>} />
          <Route path="lembretes" element={<Lazy><Lembretes /></Lazy>} />
          <Route path="memoria" element={<Lazy><Memoria /></Lazy>} />
          <Route path="monitor" element={<Lazy><Monitor /></Lazy>} />
          <Route path="configuracoes" element={<Lazy><Configuracoes /></Lazy>} />
          <Route path="conectores" element={<Lazy><Conectores /></Lazy>} />
        </Route>
      </Routes>
      <Toaster />
    </HashRouter>
  );
}

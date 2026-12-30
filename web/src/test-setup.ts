import "@testing-library/jest-dom/vitest";

// jsdom não tem matchMedia (o shadcn `useIsMobile` usa).
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}

// jsdom não tem ResizeObserver (o use-stick-to-bottom da Conversa usa).
if (!("ResizeObserver" in window)) {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  (window as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;
}

// O jsdom não implementa rolagem; o cmdk chama ao marcar um item.
Element.prototype.scrollIntoView ??= () => undefined;

// O jsdom não desenha: sem isto, cada <canvas> imprime um aviso de "não implementado".
HTMLCanvasElement.prototype.getContext = () => null;

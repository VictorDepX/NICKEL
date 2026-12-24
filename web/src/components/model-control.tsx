import { useMutation, useQueryClient } from "@tanstack/react-query";
import { PowerIcon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { APP_STATE_KEY, useAppState } from "@/hooks/use-app-state";
import { startModel, stopModel, type ModelRuntime } from "@/lib/api";

export const MODEL_STATE: Record<ModelRuntime["state"], string> = {
  ready: "carregado",
  starting: "carregando…",
  sleeping: "em repouso",
  off: "desligado",
};

/** Estado do modelo local e o botão de ligar ou desligar. Some quando o NICKEL não controla o modelo. */
export function ModelControl() {
  const queryClient = useQueryClient();
  const { data } = useAppState();
  const runtime = data?.llm.runtime;
  const loaded = runtime?.state === "ready";

  const toggle = useMutation({
    mutationFn: async () => {
      if (loaded) await stopModel();
      else await startModel();
    },
    onSuccess: () => toast.success(loaded ? "Modelo desligado: a memória foi liberada." : "Ligando o modelo. Leva de 30 s a 2 min."),
    onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: APP_STATE_KEY }),
  });

  if (!runtime) return null;
  const starting = runtime.state === "starting";
  return (
    <div className="mt-1 text-[13px]">
      <p className="flex justify-between">
        <span className="text-muted-foreground">Estado</span>
        <span>{MODEL_STATE[runtime.state]}</span>
      </p>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={starting || toggle.isPending}
        onClick={() => toggle.mutate()}
        className="mt-2 min-h-11 w-full gap-1.5 rounded-[10px] text-[12.5px] md:min-h-9"
      >
        <PowerIcon className="size-3.5" aria-hidden="true" />
        {loaded ? "Desligar modelo" : "Ligar modelo"}
      </Button>
      <p className="mt-1.5 text-[11.5px] text-subtle-foreground">
        {runtime.idle_minutes > 0
          ? `Liga sozinho no primeiro pedido e descansa após ${runtime.idle_minutes} min sem uso.`
          : "Liga sozinho no primeiro pedido."}
      </p>
    </div>
  );
}

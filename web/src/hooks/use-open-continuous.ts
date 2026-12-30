import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { APP_STATE_KEY } from "@/hooks/use-app-state";
import { WORKSPACES_KEY } from "@/hooks/use-shell-data";
import { activateWorkspace } from "@/lib/api";
import { MESSAGES_KEY, chatPath } from "@/lib/conversa-prefs";

/** Abre a conversa contínua de um workspace, que passa a ser o ativo no PC. */
export function useOpenContinuous() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: activateWorkspace,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: APP_STATE_KEY });
      void queryClient.invalidateQueries({ queryKey: WORKSPACES_KEY });
      void queryClient.invalidateQueries({ queryKey: MESSAGES_KEY });
      navigate(chatPath(null));
    },
    onError: (error) => void toast.error(`Falha ao abrir: ${error instanceof Error ? error.message : String(error)}`),
  });
}

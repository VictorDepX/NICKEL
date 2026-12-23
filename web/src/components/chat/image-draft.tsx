import { XIcon } from "lucide-react";
import type { DraftImage } from "@/lib/images";

/** Miniaturas das fotos que vão com a mensagem. */
export function ImageDraft({ images, onRemove }: { images: DraftImage[]; onRemove: (id: string) => void }) {
  if (!images.length) return null;
  return (
    <ul aria-label="Fotos anexadas" className="flex w-full flex-wrap gap-2.5 px-4 pt-4">
      {images.map((image) => (
        <li key={image.id} className="relative">
          <img src={image.url} alt={image.name} className="size-16 rounded-lg border border-border object-cover" />
          <button
            type="button"
            aria-label={`Remover ${image.name}`}
            onClick={() => onRemove(image.id)}
            className="absolute -top-2 -right-2 inline-flex size-6 items-center justify-center rounded-full border border-border bg-popover text-foreground after:absolute after:-inset-2.5 after:content-[''] hover:bg-muted"
          >
            <XIcon className="size-3.5" aria-hidden="true" />
          </button>
        </li>
      ))}
    </ul>
  );
}

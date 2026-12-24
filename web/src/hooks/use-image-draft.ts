import { useCallback, useRef, useState } from "react";
import { toast } from "sonner";
import { MAX_IMAGES, imageFiles, shrinkImage, type DraftImage } from "@/lib/images";

/** Fotos anexadas à mensagem que está sendo escrita. */
export function useImageDraft() {
  const [images, setImages] = useState<DraftImage[]>([]);
  const nextId = useRef(0);
  const count = useRef(0);
  count.current = images.length;

  const add = useCallback(async (files: Iterable<File> | ArrayLike<File> | null | undefined) => {
    const incoming = imageFiles(files);
    const room = MAX_IMAGES - count.current;
    if (incoming.length > room) toast.warning(`Até ${MAX_IMAGES} fotos por mensagem.`);
    for (const file of incoming.slice(0, Math.max(0, room))) {
      try {
        const url = await shrinkImage(file);
        const image = { id: String(nextId.current++), name: file.name || "imagem colada", url };
        setImages((current) => (current.length >= MAX_IMAGES ? current : [...current, image]));
      } catch {
        toast.error(`Não foi possível abrir ${file.name || "a imagem"}.`);
      }
    }
  }, []);

  const remove = useCallback((id: string) => setImages((current) => current.filter((image) => image.id !== id)), []);

  return { images, add, remove, set: setImages, full: images.length >= MAX_IMAGES };
}

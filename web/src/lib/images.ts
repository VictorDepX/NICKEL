// Fotos da Conversa: escolhe os arquivos de imagem e reduz antes de enviar.

export const MAX_IMAGES = 4;
/** Lado maior depois da redução. O modelo usa ~280 tokens por foto: mais pixels só custariam tempo. */
export const MAX_SIDE = 1280;
const JPEG_QUALITY = 0.86;

export interface DraftImage {
  id: string;
  name: string;
  /** Data URL já reduzida: serve de miniatura e é o que vai para a API. */
  url: string;
}

/** Imagens de um colar, soltar ou seletor de arquivos. */
export function imageFiles(list: Iterable<File> | ArrayLike<File> | null | undefined): File[] {
  return Array.from(list ?? []).filter((file) => file.type.startsWith("image/"));
}

/** Tamanho final mantendo a proporção; nunca aumenta. */
export function fitSize(width: number, height: number, max = MAX_SIDE): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

export async function shrinkImage(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file); // já aplica a rotação EXIF da câmera
  try {
    const { width, height } = fitSize(bitmap.width, bitmap.height);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("o navegador não processou a imagem");
    context.fillStyle = "#fff"; // JPEG não tem transparência: sem isto, o fundo vira preto
    context.fillRect(0, 0, width, height);
    context.drawImage(bitmap, 0, 0, width, height);
    return canvas.toDataURL("image/jpeg", JPEG_QUALITY);
  } finally {
    bitmap.close();
  }
}

"use client";

import Image from "next/image";
import { useState } from "react";

type Props = {
  src: string | null;
  alt: string;
  sizes: string;
  priority?: boolean;
};

export function ImageWithFallback({
  src,
  alt,
  sizes,
  priority = false,
}: Props) {
  const [failedSource, setFailedSource] = useState<string | null>(null);
  if (!src || failedSource === src) {
    return (
      <div className="image-fallback" role="img" aria-label={alt}>
        <span aria-hidden="true">◇</span>
      </div>
    );
  }
  return (
    <Image
      src={src}
      alt={alt}
      fill
      sizes={sizes}
      priority={priority}
      unoptimized={src.endsWith(".svg")}
      onError={() => setFailedSource(src)}
    />
  );
}

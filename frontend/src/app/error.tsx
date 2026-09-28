"use client";

import { englishMessages } from "@/i18n/messages/en";

export default function ErrorPage({
  retry,
}: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  return (
    <main id="main-content" className="state-page">
      <p className="eyebrow">Temporary interruption</p>
      <h1>{englishMessages.states.errorTitle}</h1>
      <p>{englishMessages.states.errorDescription}</p>
      <button className="button button-primary" type="button" onClick={retry}>
        {englishMessages.states.retry}
      </button>
    </main>
  );
}

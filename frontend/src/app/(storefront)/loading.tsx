import { englishMessages } from "@/i18n/messages/en";

export default function Loading() {
  return (
    <main
      id="main-content"
      className="loading-state page-shell"
      aria-busy="true"
      aria-live="polite"
    >
      <p className="eyebrow">{englishMessages.states.loading}</p>
      <div className="loading-line wide" />
      <div className="loading-line" />
      <div className="loading-grid">
        {[0, 1, 2].map((item) => (
          <div key={item} />
        ))}
      </div>
    </main>
  );
}

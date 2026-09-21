import { englishMessages } from "@/i18n/messages/en";

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl items-center px-6 py-16 sm:px-10 lg:px-16">
      <section aria-labelledby="page-title" className="max-w-2xl space-y-4">
        <p className="text-sm font-semibold uppercase tracking-[0.2em] text-slate-600">
          {englishMessages.home.eyebrow}
        </p>
        <h1
          id="page-title"
          className="text-4xl font-semibold tracking-tight text-slate-950 sm:text-5xl"
        >
          {englishMessages.home.title}
        </h1>
        <p className="max-w-xl text-lg leading-8 text-slate-700">
          {englishMessages.home.description}
        </p>
      </section>
    </main>
  );
}

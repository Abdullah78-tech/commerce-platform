import Link from "next/link";

import { englishMessages } from "@/i18n/messages/en";

export default function NotFound() {
  return (
    <main id="main-content" className="state-page">
      <p className="eyebrow">404</p>
      <h1>{englishMessages.states.unavailableTitle}</h1>
      <p>{englishMessages.states.unavailableDescription}</p>
      <Link className="button button-secondary" href="/">
        {englishMessages.states.returnHome}
      </Link>
    </main>
  );
}

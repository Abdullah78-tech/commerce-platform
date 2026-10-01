import { StoreChooser } from "@/components/admin/store-chooser";

export default function AdminPage() {
  return (
    <main className="admin-entry">
      <div className="admin-entry-card">
        <p className="admin-eyebrow">Commerce Studio</p>
        <h1>Select an authorized store</h1>
        <p>
          Search the active stores your account is authorized to administer.
          Unauthorized stores are never returned to the browser.
        </p>
        <StoreChooser />
        <p className="admin-note">
          Platform super administrators can open any active store through the
          same authorization boundary.
        </p>
      </div>
    </main>
  );
}

import { SettingsForm } from "@/components/SettingsForm";

// Rendered after the browser-side session check, so there is no static shell to validate.
export const instant = false;

export default function SettingsPage() {
  return <SettingsForm />;
}

import {
  PlaceholderPage,
  placeholderMetadata,
} from "@/components/admin/placeholder-page";

export const metadata = placeholderMetadata("Customers");

export default function AdminCustomersPage() {
  return <PlaceholderPage title="Customers" permission="customers.read" />;
}

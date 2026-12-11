import {
  PlaceholderPage,
  placeholderMetadata,
} from "@/components/admin/placeholder-page";

export const metadata = placeholderMetadata("Orders");

export default function AdminOrdersPage() {
  return <PlaceholderPage title="Orders" permission="orders.read" />;
}
